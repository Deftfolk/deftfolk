"""Spend meter and hard budget caps (D-128, F7, F14).

Prices and caps are the owner's, set locally: `config/models.json` holds `prices_usd_per_mtok` per model (input, cached,
output, in USD per million tokens) and `config/spend.json` holds day and month caps in USD per persona, a per-run cap
for the gh-aw workers, and `warn_ratio`. A model without a price makes a figure `unavailable`, never zero.

Usage comes from two places, read-only:
- gh-aw workers (Engineer, Reviewer, Release): each run's `usage` artifact (`agent_usage.json`,
  `detection/token_usage.jsonl`). `deftfolk spend` on the Mac reads them and writes a ledger (`spend/github.json`).
- Hermes personas: the `sessions` table of `/opt/data/profiles/<persona>/state.db` (tokens only; Hermes's own USD
  figures are unknown for our models).

Windows are the owner's day and month in the Mac's timezone (`DEFTFOLK_TIMEZONE`, which configure writes for the
profiles). A Hermes session counts in the window it started in; a gh-aw run in the window it was created in.

Interface for the process layer (D-124; `crew/process/activities.py` `check_budget` wraps it):

    budget = check_budget(persona, now)   # Budget(persona, state, day, month, reason, resets_at)
    if not allowed(budget): do not dispatch; report budget.state and budget.reason

`allowed` is true only for `ok` and `warn`: `over` and `unavailable` both refuse (hard caps fail closed). Paths come
from the environment: DEFTFOLK_CONFIG_DIR (default /run/deftfolk-config), DEFTFOLK_HERMES_PROFILES (default the
profiles folder above HERMES_HOME, else /opt/data/profiles) and DEFTFOLK_SPEND_LEDGER (default
/run/deftfolk-spend/github.json). A ledger older than LEDGER_MAX_AGE is unavailable.

Pure apart from the readers at the bottom: the meter itself has no I/O and no clock.
"""
import io
import json
import os
import sqlite3
import zipfile
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import NamedTuple, Optional
from urllib.parse import quote

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover - Python < 3.9
    ZoneInfo, ZoneInfoNotFoundError = None, Exception

PERSONAS = ("engineer", "reviewer", "release", "chief-of-staff", "pm", "researcher", "marketing")
HERMES_PERSONAS = ("chief-of-staff", "pm", "researcher", "marketing")
WORKFLOWS = {"engineer": "engineer.lock.yml", "reviewer": "reviewer.lock.yml", "release": "release-growth.lock.yml"}
PERSONA_OF_WORKFLOW = {w: p for p, w in WORKFLOWS.items()}
WINDOWS = ("day", "month")
TOKEN_KINDS = ("input", "cached", "output")
LEDGER_MAX_AGE = 2 * 3600  # seconds; `deftfolk spend` runs every 15 minutes
USD_PER_AIC = Decimal("0.01")  # gh-aw: 1 AI Credit == 0.01 USD
OPTIONS = ("raise-cap", "wait-reset", "stop")  # what the owner can do about an over-cap persona
MTOK = Decimal(1_000_000)


class Figure(NamedTuple):
    usd: Optional[Decimal]  # None: unavailable
    cap: Optional[Decimal]  # None: no cap set


class Budget(NamedTuple):
    persona: str
    state: str  # ok | warn | over | unavailable
    day: Figure
    month: Figure
    reason: str
    resets_at: Optional[datetime]  # when an over-cap persona comes back under, if nothing else changes


# --- time windows ------------------------------------------------------------------------------------------------

def local_tz(name=None):
    """The owner's timezone: DEFTFOLK_TIMEZONE, else the system's."""
    name = name or os.environ.get("DEFTFOLK_TIMEZONE")
    if name and ZoneInfo:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return datetime.now().astimezone().tzinfo or timezone.utc


def window_bounds(window, now, tz):
    """[start, end) of the day or month that holds `now`, in `tz`."""
    local = now.astimezone(tz)
    if window == "day":
        start_date = local.date()
        end_date = start_date + timedelta(days=1)
    elif window == "month":
        start_date = local.date().replace(day=1)
        end_date = (start_date + timedelta(days=32)).replace(day=1)
    else:
        raise ValueError(f"unknown window {window!r}")
    start = datetime(start_date.year, start_date.month, start_date.day, tzinfo=tz)
    end = datetime(end_date.year, end_date.month, end_date.day, tzinfo=tz)
    return start, end


# --- prices and the meter ----------------------------------------------------------------------------------------

def _canonical(model):
    m = (model or "").strip().lower()
    return m[len("openai/"):] if m.startswith("openai/") else m


FALLBACK = "*"  # prices_usd_per_mtok["*"]: the owner's price for any model not listed by name


def price_for(model, prices):
    """The owner's price for a model ({input, cached, output} as Decimals per million tokens), or None. A model
    without its own entry takes the `*` entry when there is one; with neither it has no price (never zero)."""
    if not model:
        return None
    entry = prices.get(model)
    if entry is None:
        want = _canonical(model)
        named = {k: v for k, v in prices.items() if k != FALLBACK and not k.startswith("_")}
        matches = [v for k, v in named.items() if _canonical(k) == want]
        if not matches:  # the usage may name the model without its vendor prefix
            tail = want.rsplit("/", 1)[-1]
            matches = [v for k, v in named.items() if _canonical(k).rsplit("/", 1)[-1] == tail]
        entry = matches[0] if len(matches) == 1 else prices.get(FALLBACK)
    return _parse_price(entry)


def _parse_price(entry):
    if not isinstance(entry, dict):
        return None
    try:
        parsed = {k: Decimal(str(entry[k])) for k in TOKEN_KINDS}
    except (KeyError, InvalidOperation, TypeError):
        return None  # a price missing any part is no price: never read as zero
    return parsed if all(v >= 0 and v.is_finite() for v in parsed.values()) else None


def record_cost(record, prices):
    """USD for one usage record, or None when its model has no price."""
    if not any(record.get(k) for k in TOKEN_KINDS):
        return Decimal(0)
    price = price_for(record.get("model"), prices)
    if price is None:
        return None
    return sum(Decimal(int(record.get(k) or 0)) * price[k] for k in TOKEN_KINDS) / MTOK


def spend(persona, window, usage_records, prices, now, tz):
    """What `persona` spent in the window holding `now`: {usd (Decimal or None), unpriced, records, tokens}."""
    start, end = window_bounds(window, now, tz)
    lo, hi = start.timestamp(), end.timestamp()
    mine = [r for r in usage_records if r.get("persona") == persona and lo <= float(r.get("at", 0)) < hi]
    tokens = {k: sum(int(r.get(k) or 0) for r in mine) for k in TOKEN_KINDS}
    costs = [(r, record_cost(r, prices)) for r in mine]
    unpriced = sorted({str(r.get("model") or "unknown model") for r, c in costs if c is None})
    usd = None if unpriced else sum((c for _, c in costs), Decimal(0))
    return {"persona": persona, "window": window, "start": start, "end": end, "usd": usd, "unpriced": unpriced,
            "records": len(mine), "tokens": tokens}


def evaluate(persona, usage_records, prices, caps, warn_ratio, now, tz, problem=""):
    """The persona's budget state from its usage. `problem` (a failed read) makes unknown figures unavailable."""
    cap = caps.get(persona) if isinstance(caps, dict) else None
    figures, reasons, over_ends = {}, [], []
    for window in WINDOWS:
        limit = _decimal((cap or {}).get(window))
        if problem:
            figures[window] = Figure(None, limit)
            continue
        s = spend(persona, window, usage_records, prices, now, tz)
        figures[window] = Figure(s["usd"], limit)
        if s["unpriced"]:
            reasons.append("no price for " + ", ".join(s["unpriced"]))
        if limit is None:
            reasons.append(f"no {window} cap")
        elif s["usd"] is not None and s["usd"] >= limit:
            over_ends.append((window, s["end"]))
    if problem:
        reasons.insert(0, problem)
    reasons = list(dict.fromkeys(reasons))
    if over_ends:
        window, _ = over_ends[-1]  # the month outlasts the day
        resets = max(end for _, end in over_ends)
        return Budget(persona, "over", figures["day"], figures["month"], f"over its {window} cap", resets)
    if reasons:
        return Budget(persona, "unavailable", figures["day"], figures["month"], "; ".join(reasons), None)
    ratio = _decimal(warn_ratio) or Decimal("0.8")
    near = [w for w in WINDOWS if figures[w].cap and figures[w].usd >= figures[w].cap * ratio]
    if near:
        return Budget(persona, "warn", figures["day"], figures["month"], f"past {ratio:.0%} of its {near[-1]} cap", None)
    return Budget(persona, "ok", figures["day"], figures["month"], "", None)


def allowed(budget):
    return budget.state in ("ok", "warn")


def _decimal(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        return None
    return d if d.is_finite() and d >= 0 else None


# --- presentation (fixed text only: persona names and numbers, never usage content) ------------------------------

def money(value):
    return "unavailable" if value is None else f"{value:.2f}"


def figure_text(f):
    return f"{money(f.usd)}/{'no-cap' if f.cap is None else money(f.cap)}"


def brief_lines(budgets, now, tz):
    """The brief's SPEND section: one line per persona, then the over-cap decisions with options."""
    day_start, _ = window_bounds("day", now, tz)
    month_start, _ = window_bounds("month", now, tz)
    out = [f"SPEND usd today-since={day_start:%Y-%m-%d} month-since={month_start:%Y-%m-%d} tz={getattr(tz, 'key', tz)}"]
    for b in budgets:
        reason = f" reason={json.dumps(b.reason)}" if b.reason and b.state != "ok" else ""
        out.append(f"  spend persona={b.persona} today={figure_text(b.day)} month={figure_text(b.month)} "
                   f"state={b.state}{reason}")
    for b in budgets:
        if b.state == "over":
            window = "month" if b.month.usd is not None and b.month.cap is not None and b.month.usd >= b.month.cap else "day"
            f = b.month if window == "month" else b.day
            out.append(f"  spend-over persona={b.persona} window={window} spent={money(f.usd)} cap={money(f.cap)} "
                       f"resets={b.resets_at.astimezone(tz):%Y-%m-%d %H:%M} options={','.join(OPTIONS)}")
    return out


def gate_line(budget):
    """For a Hermes job's pre-run script: the wake gate when the persona may not spend, else a one-line status.
    The Hermes scheduler skips the agent when the last non-empty stdout line is JSON {"wakeAgent": false}."""
    if allowed(budget):
        return f"SPEND {budget.persona} {budget.state}: today {figure_text(budget.day)}, month {figure_text(budget.month)} USD"
    return json.dumps({"wakeAgent": False})


def hold_line(budget):
    """For a monitor script: a stable line while the persona is held, so the monitor sees a change when it lifts."""
    return "" if allowed(budget) else f"SPEND HOLD {budget.persona} {budget.state}"


def alert_text(budget, tz):
    """One plain sentence for #decisions when a persona crosses into warn, over or unavailable."""
    if budget.state == "over":
        return (f"Spend: {budget.persona} is {budget.reason} (today {figure_text(budget.day)}, month "
                f"{figure_text(budget.month)} USD) and is held until {budget.resets_at.astimezone(tz):%Y-%m-%d %H:%M}. "
                "Options: raise the cap in config/spend.json, wait for the reset, or stop the office.")
    if budget.state == "unavailable":
        return (f"Spend: {budget.persona} is held because its spend is unavailable ({budget.reason}). "
                "Fix the price or cap in config/models.json or config/spend.json, or stop the office.")
    if budget.state == "warn":
        return (f"Spend: {budget.persona} is {budget.reason} (today {figure_text(budget.day)}, month "
                f"{figure_text(budget.month)} USD).")
    return f"Spend: {budget.persona} is back under its caps."


# --- gh-aw templates (D-128 item 3d) -----------------------------------------------------------------------------

def max_ai_credits(persona, spend_cfg):
    """The per-run gh-aw cap in AI Credits (1 AIC = 0.01 USD) from the persona's `run` cap, never above its day cap."""
    cap = (spend_cfg.get("caps_usd") or {}).get(persona) or {}
    run, day = _decimal(cap.get("run")), _decimal(cap.get("day"))
    if run is None:
        raise ValueError(f"config/spend.json lacks caps_usd.{persona}.run")
    if day is not None:
        run = min(run, day)
    return max(1, int(run / USD_PER_AIC))


def ghaw_model_costs(prices, models=()):
    """gh-aw `models.providers.openai.models` as inline JSON: USD per token (AWF multiplies by one million;
    provider-pricing-overlays.js in AWF v0.29.23). Each model is listed bare and with pi's `openai/` prefix; the
    configured `models` without their own entry get the `*` price by name."""
    out = {}
    for model in sorted(set(k for k in prices if k != FALLBACK and not k.startswith("_")) | set(models)):
        price = price_for(model, prices)
        if price is None:
            continue
        cost = {"input": _per_token(price["input"]), "output": _per_token(price["output"]),
                "cache_read": _per_token(price["cached"])}
        for key in (model, "openai/" + model) if not model.startswith("openai/") else (model,):
            out[key] = {"cost": cost}
    return json.dumps(out, sort_keys=True)


def _per_token(per_mtok):
    return format((per_mtok / MTOK).normalize(), "f")  # a plain decimal string: gh-aw accepts numeric strings


def template_values(models, spend_cfg):
    """The `{{ }}` values for the crew workflows: config/models.json plus the spend settings."""
    values = {k: v for k, v in models.items() if not isinstance(v, (dict, list))}
    for persona in WORKFLOWS:
        values[f"max_ai_credits_{persona}"] = max_ai_credits(persona, spend_cfg)
    used = sorted({v for k, v in models.items() if k.endswith("_model") and isinstance(v, str)})
    values["ghaw_model_costs"] = ghaw_model_costs(models.get("prices_usd_per_mtok") or {}, used)
    return values


# --- readers (read-only; errors raise RuntimeError, which callers report as unavailable, D-122) ----------------------

def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise RuntimeError(f"{os.path.basename(path)} is missing") from None
    except (OSError, ValueError) as e:
        raise RuntimeError(f"{os.path.basename(path)} is unreadable ({type(e).__name__})") from None


def load_config(config_dir):
    """(caps, warn_ratio, prices) from config/spend.json and config/models.json."""
    cfg = read_json(os.path.join(config_dir, "spend.json"))
    models = read_json(os.path.join(config_dir, "models.json"))
    caps, prices = cfg.get("caps_usd"), models.get("prices_usd_per_mtok") or {}
    if not isinstance(caps, dict) or not isinstance(prices, dict):
        raise RuntimeError("spend.json or models.json has the wrong shape")
    return caps, cfg.get("warn_ratio", 0.8), prices


def read_hermes(profiles_dir, persona, since):
    """Usage records from a Hermes profile's state.db, sessions started at or after `since` (epoch seconds).
    No state.db means the profile never ran a session: nothing spent."""
    path = os.path.join(profiles_dir, persona, "state.db")
    if not os.path.exists(path):
        return []
    try:
        con = sqlite3.connect(f"file:{quote(os.path.abspath(path))}?mode=ro", uri=True, timeout=5)
        try:
            rows = con.execute("SELECT model, started_at, input_tokens, output_tokens, cache_read_tokens FROM sessions "
                               "WHERE started_at >= ?", (float(since),)).fetchall()
        finally:
            con.close()
    except sqlite3.Error as e:
        raise RuntimeError(f"{persona} state.db unreadable ({type(e).__name__})") from None
    return [{"persona": persona, "at": float(at or 0), "model": model, "input": int(i or 0), "output": int(o or 0),
             "cached": int(c or 0)} for model, at, i, o, c in rows]


def read_ledger(path, now):
    """The gh-aw ledger written by `deftfolk spend`: (records, unavailable {persona: reason}, unmetered {persona: n})."""
    ledger = read_json(path)
    age = now.timestamp() - float(ledger.get("generated_at", 0))
    if age > LEDGER_MAX_AGE:
        raise RuntimeError(f"the gh-aw usage ledger is {int(age // 60)} minutes old (is the spend job running?)")
    records = ledger.get("records")
    if not isinstance(records, list):
        raise RuntimeError("the gh-aw usage ledger has no records list")
    return records, ledger.get("unavailable") or {}, ledger.get("unmetered") or {}


def usage_from_artifact(zip_bytes, persona, at):
    """Usage records from one run's `usage` artifact (a zip): agent_usage.json and detection/token_usage.jsonl."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile:
        raise RuntimeError("usage artifact is not a zip") from None
    names = {n.split("/", 1)[-1] if n.startswith("usage/") else n: n for n in archive.namelist()}
    records = []

    def lines(name):
        for line in archive.read(names[name]).decode("utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                records.append(_usage_record(row, persona, at, row.get("model") or row.get("primary_model")))
    try:
        if "agent_usage.json" in names:  # the run's agent total
            agent = json.loads(archive.read(names["agent_usage.json"]))
            records.append(_usage_record(agent, persona, at, agent.get("primary_model") or agent.get("model")))
        elif "agent/token_usage.jsonl" in names:  # no total written: sum the agent's requests
            lines("agent/token_usage.jsonl")
        # Neither: the agent never started (a refused or failed activation), so it spent nothing; detection still counts.
        if "detection/token_usage.jsonl" in names:
            lines("detection/token_usage.jsonl")
    except (ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError) as e:
        raise RuntimeError(f"usage artifact is malformed ({type(e).__name__})") from None
    return records


def _usage_record(row, persona, at, model):
    if not isinstance(row, dict):
        raise TypeError("usage row is not an object")
    return {"persona": persona, "at": float(at), "model": model, "input": int(row.get("input_tokens") or 0),
            "output": int(row.get("output_tokens") or 0), "cached": int(row.get("cache_read_tokens") or 0)}


def default_paths():
    """(config dir, Hermes profiles dir, gh-aw ledger) from the environment, with the container's defaults."""
    home = os.environ.get("HERMES_HOME", "").rstrip("/")
    if os.path.basename(os.path.dirname(home)) == "profiles":  # a profile's script: HERMES_HOME is its own folder
        profiles = os.path.dirname(home)
    else:
        profiles = os.path.join(home, "profiles") if home else "/opt/data/profiles"
    return (os.environ.get("DEFTFOLK_CONFIG_DIR") or "/run/deftfolk-config",
            os.environ.get("DEFTFOLK_HERMES_PROFILES") or profiles,
            os.environ.get("DEFTFOLK_SPEND_LEDGER") or "/run/deftfolk-spend/github.json")


def usage_for(persona, now, tz, profiles_dir, ledger_path):
    """(records, problem) for one persona over the current month."""
    month_start, _ = window_bounds("month", now, tz)
    try:
        if persona in HERMES_PERSONAS:
            return read_hermes(profiles_dir, persona, month_start.timestamp()), ""
        records, unavailable, _ = read_ledger(ledger_path, now)
        if unavailable.get(persona):
            return [], str(unavailable[persona])
        return records, ""
    except RuntimeError as e:
        return [], str(e)


def check_budget(persona, now=None, *, config_dir=None, profiles_dir=None, ledger_path=None, tz=None):
    """The persona's budget right now. Never raises for a read failure: that is state `unavailable`."""
    if persona not in PERSONAS:
        raise ValueError(f"unknown persona {persona!r}")
    now = now or datetime.now(timezone.utc)
    tz = tz or local_tz()
    d_config, d_profiles, d_ledger = default_paths()
    try:
        caps, warn_ratio, prices = load_config(config_dir or d_config)
    except RuntimeError as e:
        return Budget(persona, "unavailable", Figure(None, None), Figure(None, None), str(e), None)
    records, problem = usage_for(persona, now, tz, profiles_dir or d_profiles, ledger_path or d_ledger)
    return evaluate(persona, records, prices, caps, warn_ratio, now, tz, problem)


def check_all(now=None, **paths):
    return [check_budget(p, now, **paths) for p in PERSONAS]


def section(now=None, tz=None, **paths):
    """The brief's SPEND lines. A missing or broken config is one `SPEND unavailable` line, not seven."""
    now = now or datetime.now(timezone.utc)
    tz = tz or local_tz()
    config_dir = paths.get("config_dir") or default_paths()[0]
    try:
        load_config(config_dir)
    except RuntimeError as e:
        return [f"SPEND unavailable: {e}; every persona is held until it is fixed"]
    return brief_lines(check_all(now, tz=tz, **paths), now, tz)


# --- entry points for the job scripts ----------------------------------------------------------------------------

def print_gate(persona, quiet_when_allowed=False):
    """A Hermes pre-run script's last line: the wake gate when the persona is held (D-128, item 3c)."""
    budget = check_budget(persona)
    if not allowed(budget):
        print(f"SPEND {persona} held: {budget.state} ({budget.reason})")
        print(gate_line(budget))
    elif not quiet_when_allowed:
        print(gate_line(budget))  # non-empty: an empty pre-run output would skip the agent anyway


def print_hold(persona):
    """For a monitor script: one stable line while held, so the monitor wakes the job again when the hold lifts."""
    line = hold_line(check_budget(persona))
    if line:
        print(line)


if __name__ == "__main__":  # a manual read-out: `python3 spend.py` inside the Hermes container
    for _line in section():
        print(_line)
