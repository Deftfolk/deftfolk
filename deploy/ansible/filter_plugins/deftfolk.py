"""Ansible filters for Deftfolk's SRE and OpenShell playbooks (deploy/ansible). They wrap deploy/sre/render.py, the one
renderer that make sre-lint and the evals also use, so the deployed config can never drift from the linted one.
No filesystem writes, no subprocesses; pure except sre_fill_tokens (new random values for the missing generated
secrets, kept by the playbook in one fact). A refused input raises with names only, never a value."""
from __future__ import annotations

import importlib.util
import json
import secrets
from pathlib import Path

try:  # the unit tests import this file without Ansible installed
    from ansible.errors import AnsibleFilterError
except ImportError:  # pragma: no cover
    AnsibleFilterError = ValueError

_spec = importlib.util.spec_from_file_location("deftfolk_sre_render", Path(__file__).resolve().parents[2] / "sre" / "render.py")
render = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(render)


def _guard(fn):
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except render.RenderError as exc:
            raise AnsibleFilterError(f"deftfolk: {exc}") from None
    wrapped.__name__ = fn.__name__
    return wrapped


def env_parse(text):
    return render.env_parse(text or "")


def env_text(values):
    return render.env_text(dict(values or {}))


@_guard
def sre_values(cfg, sec, endpoint, holmes_sandboxed=False, gateway_port="19710"):
    v = render.values(dict(cfg or {}), dict(sec or {}), dict(endpoint or {}), bool(holmes_sandboxed), str(gateway_port))
    render.check_values(v)
    return v


def sre_model(models):
    model, ctx = render.model_settings(models if isinstance(models, dict) else {})
    return {"model": model, "context_length": ctx}


@_guard
def sre_config_files(v, model, ctx):
    return render.config_files(dict(v), str(model), str(ctx))


def sre_tree_sha(_=None):
    return render.tree_sha()


def sre_eval_gate(model, last_text):
    try:
        last = json.loads(last_text) if last_text else None
    except ValueError:
        last = None
    ok, why = render.eval_ok(str(model), last)
    return {"ok": ok, "why": why}


@_guard
def deftfolk_fill(text, values, where="template"):
    return render.fill(str(text), dict(values), str(where))


def deftfolk_strip_block(text, name):
    return render.strip_block(str(text), str(name))


def sre_fill_tokens(sec):
    """secrets/sre.env's values with every missing generated value filled (64 hex characters each)."""
    out = dict(sec or {})
    for k in render.GENERATED:
        if not out.get(k):
            out[k] = secrets.token_hex(32)
    return out


def sre_fill_actuator(sec):
    """secrets/sre-actuator.env's values with the actuator's signing key filled once (64 hex characters)."""
    out = dict(sec or {})
    for k in render.ACTUATOR_GENERATED:
        if not out.get(k):
            out[k] = secrets.token_hex(32)
    return out


def sre_images(_=None):
    return dict(render.IMAGES)


def sre_defaults(_=None):
    return dict(render.DEFAULTS)


def sre_generated(_=None):
    return list(render.GENERATED)


class FilterModule:
    def filters(self):
        return {f.__name__: f for f in (env_parse, env_text, sre_values, sre_model, sre_config_files, sre_tree_sha, sre_eval_gate,
                                         deftfolk_fill, deftfolk_strip_block, sre_fill_tokens, sre_fill_actuator, sre_images, sre_defaults, sre_generated)}
