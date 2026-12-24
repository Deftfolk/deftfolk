# Isolation probe, run inside a sandbox by the openshell role (`python -c <this> <targets json>`). Each target is
# (url, method, want): want 200 means the request must succeed; anything else means it must be refused.
import json, sys, urllib.request, urllib.error
def get(url, method="GET", headers=None):
    req = urllib.request.Request(url, method=method, headers=headers or {}, data=b"" if method != "GET" else None)
    try:
        with urllib.request.urlopen(req, timeout=8) as r: return r.status
    except urllib.error.HTTPError as e: return e.code
    except Exception as e: return type(e).__name__
out = {}
for name, (url, method, want) in json.loads(sys.argv[1]).items():
    got = get(url, method)
    out[name] = "ok" if (got == want if want == 200 else got != 200) else f"FAIL({got})"
print(" ".join(f"{k}={v}" for k, v in out.items()))
