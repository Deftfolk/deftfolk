"""Deftfolk SRE actions: the code ceilings, the catalog check and the signed proposal record (docs/SRE-AUTONOMY.md).

One source, standard library only, imported unchanged by both sides:
  - the bridge (pod deftfolk-sre) builds HolmesGPT's propose_* frontend tools from the catalog and checks each call
    before it hands the request to the actuator. It holds no signing key and never posts a card.
  - the host actuator (deploy/sre/actuator, launchd dev.deftfolk.sre-actuator) re-checks everything here, signs the
    proposal with its own key, posts the card to #ops as its own bot, verifies the owner's reaction with Mattermost
    itself and runs the action once.

The catalog (deploy/sre/actions.json) can only narrow what is written here. Every level is APPROVE: there is no code
path that sets or raises a level, and a catalog that names any other level is refused as a whole (fail closed).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import re
import secrets
from pathlib import Path
from typing import Any

# ── code ceilings (the catalog can only narrow these) ────────────────────────────────────────────────────────────────
# The one level an action may have today. AUTO-NOTIFY needs the contract's guards AND the owner's own change to this
# line in a reviewed release (docs/SRE-AUTONOMY.md, graduation); NEVER-AUTO items are never actions at all.
ACTION_LEVELS = frozenset({"APPROVE"})
LEVELS = ("OBSERVE", "AUTO-READ", "AUTO-NOTIFY", "APPROVE", "NEVER-AUTO")      # the contract's vocabulary

CONTAINERS = {"searxng": "deftfolk-searxng", "temporal-ui": "deftfolk-temporal-ui", "hermes": "deftfolk-hermes",
              "worker": "deftfolk-worker", "temporal": "deftfolk-temporal", "mattermost": "deftfolk-mattermost"}
# Every action that can ever exist, its executor, and the targets it may ever touch. Postgres, volumes, secrets, the
# stop switch, upgrades, GitHub writes: never here (NEVER-AUTO, docs/SRE-AUTONOMY.md).
CEILING: dict[str, dict[str, Any]] = {
    "restart_container": {"playbook": "actions/restart_container.yml", "targets": frozenset(CONTAINERS)},
    "restart_pod": {"playbook": "actions/restart_pod.yml", "targets": frozenset({"deftfolk", "deftfolk-sre"})},
    "restart_observer": {"playbook": "actions/restart_observer.yml", "targets": frozenset({"sre-observer"})},
    "configure": {"playbook": "actions/configure.yml", "targets": frozenset({"crew"})},
    "pause_cron": {"playbook": "actions/pause_cron.yml", "target_kind": "crew-job"},
    "resume_cron": {"playbook": "actions/resume_cron.yml", "target_kind": "crew-job"},
    "cancel_workflow": {"playbook": "actions/cancel_workflow.yml", "target_kind": "workflow-id"},
    "rerun_ghaw": {"playbook": None, "target_kind": "ghaw-run"},       # no GitHub credential: never executable
    "converge_sre": {"playbook": "sre.yml", "targets": frozenset({"sre"})},
}
NEVER_TARGETS = frozenset({"postgres", "deftfolk-postgres", "deftfolk-mm-db", "deftfolk-mm-data", "deftfolk-hermes-data",
                           "deftfolk-temporal-data", "deftfolk-sre-data", "deftfolk-openshell"})
PROPOSAL_TTL_MINUTES = 30            # signed into the record; the owner decides within this
MAX_PER_DAY = 3                      # executions per day across the stack (from the audit log)
PER_TARGET_HOURS = 6                 # at most one execution per action and target in this window
LOOP_WINDOW_MINUTES = 60             # the same alert again within this of an execution trips the loop breaker
CONFIRM_MIN_MINUTES = 5              # a non-human trigger: the alert firing in Alertmanager for at least this long
POSTCONDITION_MINUTES = 10           # the triggering alert must resolve within this after an execution
WORKFLOW_PREFIXES = ("delivery-", "request-", "draft-", "supervise-")   # never office: the long-lived loop
APPROVE_EMOJI, DENY_EMOJI = "white_check_mark", "x"

ID_RE = re.compile(r"^act-[0-9a-f]{16}$")
SIG_RE = re.compile(r"^[0-9a-f]{64}$")
MM_ID = re.compile(r"^[a-z0-9]{26}$")
JOB_RE = re.compile(r"^([a-z][a-z0-9-]{0,31})/([A-Za-z0-9][A-Za-z0-9_.-]{0,63})$")
WORKFLOW_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@-]{0,199}$")
GHAW_RE = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}#[0-9]{1,20}$")
ALERT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
FP_RE = re.compile(r"^[0-9a-f]{8,32}$")
DOMAIN = b"deftfolk-sre-action-proposal-v1\n"
FIELDS = ("id", "action", "target", "level", "reason", "trigger", "created_at", "expires_at")
TRIGGERS = ("alert", "owner")
_TEXT_DROP = re.compile(r"[^A-Za-z0-9 .,:;()'/+&?!_=#%<>\-–—]")


class PolicyError(ValueError):
    """The request is outside the code ceilings or the catalog. The message never holds a secret."""


def clean_text(text: Any, limit: int = 500) -> str:
    """Untrusted text (a model's reason, a card title) made safe for a card: one line, plain punctuation, no markup,
    mentions or links."""
    t = _TEXT_DROP.sub(" ", str(text or "")).replace("://", " ")
    return re.sub(r"\s+", " ", t).strip()[:limit].rstrip()


# ── the catalog ──────────────────────────────────────────────────────────────────────────────────────────────────────
def load_catalog(path: Path) -> dict[str, Any]:
    """deploy/sre/actions.json, checked against the ceilings. Any violation refuses the whole catalog (fail closed)."""
    try:
        cat = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise PolicyError(f"action catalog unreadable: {type(exc).__name__}") from None
    actions = cat.get("actions") if isinstance(cat, dict) else None
    if not isinstance(actions, dict) or not actions:
        raise PolicyError("action catalog has no actions")
    for name, a in actions.items():
        ceil = CEILING.get(name)
        if ceil is None:
            raise PolicyError(f"action {name!r} is not allowed by the code")
        if not isinstance(a, dict) or a.get("playbook") != ceil["playbook"]:
            raise PolicyError(f"action {name}: playbook must be {ceil['playbook']}")
        if a.get("target_kind") != ceil.get("target_kind"):
            raise PolicyError(f"action {name}: target_kind must be {ceil.get('target_kind')}")
        targets = a.get("targets")
        if not isinstance(targets, dict) or not targets:
            raise PolicyError(f"action {name}: no targets")
        allowed = ceil.get("targets") or {"*"}
        for t, spec in targets.items():
            if t not in allowed or t in NEVER_TARGETS:
                raise PolicyError(f"action {name}: target {t!r} is not allowed by the code")
            if not isinstance(spec, dict) or spec.get("level") not in ACTION_LEVELS:
                raise PolicyError(f"action {name} {t}: level must be one of {sorted(ACTION_LEVELS)}")
            if spec.get("candidate") not in (None, "AUTO-NOTIFY"):
                raise PolicyError(f"action {name} {t}: candidate may only note AUTO-NOTIFY")
            alerts = spec.get("alerts")
            if not isinstance(alerts, dict) or not all(ALERT_RE.match(k) and isinstance(v, dict) for k, v in alerts.items()):
                raise PolicyError(f"action {name} {t}: alerts must map alert names to required labels")
            if ceil["playbook"] is None and alerts:
                raise PolicyError(f"action {name}: not executable, so it cannot be proposed from an alert")
            if not isinstance(spec.get("crew_work"), bool):
                raise PolicyError(f"action {name} {t}: crew_work must be true or false")
    return cat


def target_spec(cat: dict[str, Any], action: str, target: str) -> dict[str, Any]:
    targets = cat["actions"][action]["targets"]
    return targets.get(target) or targets.get("*") or {}


def crew_jobs(pack: Path | None) -> dict[str, set[str]]:
    """Recurring jobs of the pinned crew pack by profile (crew/hermes/profiles.json); one-time jobs are not targets."""
    try:
        data = json.loads(Path(pack).read_text()) if pack else {}
    except (OSError, ValueError):
        return {}
    return {p: {j["name"] for j in s.get("jobs", []) if isinstance(j, dict) and j.get("name") and not j.get("repeat")}
            for p, s in (data.get("profiles") or {}).items() if isinstance(s, dict)}


def validate(cat: dict[str, Any], action: Any, target: Any, *, pack: Path | None = None, enabled: set[str] | None = None,
             executable: bool = True) -> tuple[str, str]:
    """(action, target), normalised, or PolicyError. `enabled` (config SRE_ACTUATOR_ACTIONS) can only narrow."""
    action, target = str(action or ""), str(target or "")
    if action not in CEILING:
        raise PolicyError(f"action {action!r} is not allow-listed")
    if action not in cat["actions"]:
        raise PolicyError(f"action {action} is not in the catalog")
    if enabled is not None and action not in enabled:
        raise PolicyError(f"action {action} is not enabled in SRE_ACTUATOR_ACTIONS")
    if executable and CEILING[action]["playbook"] is None:
        raise PolicyError(f"{action} cannot be run by the actuator: it holds no GitHub credential. "
                          f"The owner runs it ({cat['actions'][action].get('summary', '')[:160]})")
    kind = CEILING[action].get("target_kind")
    if target in NEVER_TARGETS:
        raise PolicyError(f"target {target} is never touched by an action")
    if kind is None:
        if target not in CEILING[action]["targets"] or target not in cat["actions"][action]["targets"]:
            raise PolicyError(f"target {target!r} is not allowed for {action}")
    elif kind == "crew-job":
        m = JOB_RE.match(target)
        if not m:
            raise PolicyError(f"{action}: target must be PROFILE/JOB")
        if m.group(2) not in crew_jobs(pack).get(m.group(1), set()):
            raise PolicyError(f"{action}: {target} is not a recurring job of the pinned crew pack")
    elif kind == "workflow-id":
        if not WORKFLOW_RE.match(target) or not target.startswith(WORKFLOW_PREFIXES):
            raise PolicyError(f"{action}: target must be a workflow id starting with {', '.join(WORKFLOW_PREFIXES)}")
    elif kind == "ghaw-run":
        if not GHAW_RE.match(target):
            raise PolicyError(f"{action}: target must be OWNER/REPO#RUN")
    return action, target


def alert_allows(cat: dict[str, Any], action: str, target: str, labels: dict[str, Any]) -> bool:
    """Whether this firing alert (its labels) may trigger a proposal of action on target."""
    spec = target_spec(cat, action, target)
    need = (spec.get("alerts") or {}).get(str((labels or {}).get("alertname") or ""))
    return need is not None and all(str((labels or {}).get(k, "")) == str(v) for k, v in need.items())


# ── HolmesGPT frontend tools (pause mode): what the model can propose, and nothing else ───────────────────────────────
TOOL_PREFIX = "propose_"


def frontend_tools(cat: dict[str, Any]) -> list[dict[str, Any]]:
    """One pause-mode tool per action with at least one target an alert may trigger. Their schemas mirror validate()."""
    tools = []
    for name, a in sorted(cat["actions"].items()):
        targets = sorted(t for t, s in a["targets"].items() if t != "*" and s.get("alerts"))
        if not targets or CEILING[name]["playbook"] is None:
            continue
        tools.append({
            "name": TOOL_PREFIX + name,
            "mode": "pause",
            "description": (f"PROPOSE (never run) this remediation for the owner's approval: {a['summary']} "
                            "Call it at most once, only after your tools returned data that shows this action fixes the "
                            "firing alert you are investigating, and only for a target listed in the enum. Proposing "
                            "changes nothing: a separate actuator re-checks it, the owner approves or denies it in #ops, "
                            "and you are told what happened. Do not propose when the cause is data, disk, a key, a "
                            "config file, a policy, the stop switch or a memory limit: a restart does not fix those."),
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "enum": targets, "description": "what to act on"},
                    "reason": {"type": "string", "maxLength": 500, "description": "one sentence: why this fixes the alert"},
                    "evidence": {"type": "string", "maxLength": 1000,
                                 "description": "the tool results that show it (tool names and what they returned)"},
                },
                "required": ["target", "reason", "evidence"],
                "additionalProperties": False,
            },
        })
    return tools


def tool_request(cat: dict[str, Any], tool_name: Any, args: Any) -> dict[str, str]:
    """A propose_* call checked against the same rules as its schema. PolicyError when it does not fit."""
    name = str(tool_name or "")
    if not name.startswith(TOOL_PREFIX):
        raise PolicyError(f"{name} is not a proposal tool")
    action = name[len(TOOL_PREFIX):]
    if not isinstance(args, dict) or set(args) - {"target", "reason", "evidence"} or "target" not in args:
        raise PolicyError("expected exactly target, reason and evidence")
    action, target = validate(cat, action, args.get("target"))
    if not target_spec(cat, action, target).get("alerts"):
        raise PolicyError(f"{action} on {target} can only be proposed by the owner")
    reason = clean_text(args.get("reason"), 500)
    if not reason:
        raise PolicyError("a reason is required")
    return {"action": action, "target": target, "reason": reason, "evidence": clean_text(args.get("evidence"), 1000)}


# ── the signed proposal ──────────────────────────────────────────────────────────────────────────────────────────────
def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def sign(key: bytes, p: dict[str, Any]) -> str:
    return hmac.new(key, DOMAIN + canonical({k: p.get(k) for k in FIELDS}), hashlib.sha256).hexdigest()


def verify(key: bytes, p: dict[str, Any]) -> bool:
    sig = str(p.get("sig") or "")
    return bool(key) and bool(SIG_RE.match(sig)) and ID_RE.match(str(p.get("id") or "")) is not None \
        and hmac.compare_digest(sign(key, p), sig)


def stamp(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s: Any) -> dt.datetime:
    text = str(s or "")
    m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.\d+)?(Z|[+-]\d{2}:\d{2})$", text)
    if not m:
        raise ValueError("timestamp")
    tz = "+00:00" if m.group(2) == "Z" else m.group(2)
    return dt.datetime.fromisoformat(m.group(1) + tz).astimezone(dt.timezone.utc)


def expired(p: dict[str, Any], now: dt.datetime) -> bool:
    try:
        return now >= parse_ts(p["expires_at"])
    except (KeyError, ValueError):
        return True


def new_proposal(key: bytes, cat: dict[str, Any], action: str, target: str, reason: str, trigger: dict[str, Any],
                 now: dt.datetime) -> dict[str, Any]:
    if not key:
        raise PolicyError("the actuator has no signing key")
    if trigger.get("kind") not in TRIGGERS:
        raise PolicyError("trigger must be an alert or the owner")
    p = {"id": "act-" + secrets.token_hex(8), "action": action, "target": target,
         "level": target_spec(cat, action, target).get("level"), "reason": clean_text(reason, 500) or "(no reason given)",
         "trigger": trigger, "created_at": stamp(now),
         "expires_at": stamp(now + dt.timedelta(minutes=PROPOSAL_TTL_MINUTES))}
    if p["level"] not in ACTION_LEVELS:
        raise PolicyError("refusing a level the code does not allow")
    p["sig"] = sign(key, p)
    return p


def describe(p: dict[str, Any]) -> str:
    a, t = p.get("action"), p.get("target")
    return {"restart_container": f"restart container `{CONTAINERS.get(str(t), t)}`",
            "restart_pod": f"restart pod `{t}`",
            "restart_observer": "restart the SRE observer (launchd dev.deftfolk.sre-observer)",
            "configure": "run `deftfolk configure` (re-apply the pinned crew pack to Hermes)",
            "pause_cron": f"pause the Hermes job `{t}`",
            "resume_cron": f"resume the Hermes job `{t}`",
            "cancel_workflow": f"cancel the Temporal workflow `{t}`",
            "rerun_ghaw": f"re-run the gh-aw run `{t}`",
            "converge_sre": "re-converge the SRE agent from the pinned release (sre.yml)"}.get(str(a), f"{a} {t}")
