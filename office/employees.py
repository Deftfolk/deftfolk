"""Shared employee types. A product assignment does not add a new kind of employee."""

CONVERSATIONAL = {"harness": "hermes", "tools": ["skills_list", "skill_view"], "writes": False}

PROFILES = {
    "chief-of-staff": CONVERSATIONAL,
    "cto": CONVERSATIONAL,
    "product": CONVERSATIONAL,
    "growth": CONVERSATIONAL,
    "operations": CONVERSATIONAL,
    "engineer": {"harness": "opencode", "tools": ["edit", "test"], "writes": True},
    "reviewer": {"harness": "opencode", "tools": ["read", "test"], "writes": False},
    "platform": {"harness": "readonly-http", "tools": ["telemetry.read"], "writes": False},
}


def kind_of(qualified):
    return qualified.split("--", 1)[1] if qualified != "owner" else "owner"


def profile(qualified):
    kind = kind_of(qualified)
    if kind == "owner":
        return {"harness": "human", "tools": [], "writes": False}
    if kind in PROFILES:
        return PROFILES[kind]
    return {"harness": "product-provider", "tools": ["evidence.read"], "writes": False}
