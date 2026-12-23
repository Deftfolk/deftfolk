"""Evidence identity for one assignment. A valid record does not authorize a side effect."""
import hashlib
import json
import re
from datetime import datetime, timezone

FIELDS = ("product", "work_id", "workflow", "step", "revision", "sources", "summary")


def digest(event):
    body = {key: event[key] for key in FIELDS}
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def parse_time(value):
    if not isinstance(value, str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value) is None:
        raise ValueError("Invalid evidence time")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
