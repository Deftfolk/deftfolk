"""Ansible filters for Deftfolk's OpenShell playbooks (deploy/ansible). Pure: no filesystem writes, no subprocesses.
A refused input raises with names only, never a value."""
from __future__ import annotations

import re

try:  # the unit tests import this file without Ansible installed
    from ansible.errors import AnsibleFilterError
except ImportError:  # pragma: no cover
    AnsibleFilterError = ValueError

# The crew's host ports the OpenShell role needs; `deftfolk` exports the owner's values from config.env.
PORT_DEFAULTS = {"MM_HOST_PORT": "8065", "TEMPORAL_UI_PORT": "8233", "HERMES_DASHBOARD_HOST_PORT": "9119"}


def env_parse(text):
    out = {}
    for line in (text or "").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def deftfolk_fill(text, values, where="template"):
    """${NAME} placeholders filled from values; every one must be set."""
    text, values = str(text), dict(values)
    missing = sorted({m for m in re.findall(r"\$\{([A-Z_]+)\}", text) if m not in values})
    if missing:
        raise AnsibleFilterError(f"deftfolk: unset values in {where}: {', '.join(missing)}")
    return re.sub(r"\$\{([A-Z_]+)\}", lambda m: str(values[m.group(1)]), text)


def deftfolk_port_defaults(_=None):
    return dict(PORT_DEFAULTS)


class FilterModule:
    def filters(self):
        return {f.__name__: f for f in (env_parse, deftfolk_fill, deftfolk_port_defaults)}
