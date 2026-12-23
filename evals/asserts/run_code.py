"""Extract the first Python code block from the output and run the case's tests against it."""
import re


def get_assert(output, context):
    blocks = re.findall(r"```(?:python)?\n(.*?)```", output, re.S)
    if not blocks:
        return {"pass": False, "score": 0, "reason": "no Python code block"}
    scope = {}
    try:
        exec(blocks[0], scope)
        exec(context["vars"]["tests"], scope)
    except Exception as exc:  # any failure is a fail
        return {"pass": False, "score": 0, "reason": f"{type(exc).__name__}: {exc}"}
    return {"pass": True, "score": 1, "reason": "tests passed"}
