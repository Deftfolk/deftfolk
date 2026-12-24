"""Run this tree's conformance tests against a candidate release (D-119, audit 3).

Usage: python3 tests/release_check.py <candidate checkout>   (through `make check CHECK_RELEASE=<dir>`)

The tests, the Makefile and everything else come from this trusted working copy; only the candidate's `crew/` and
`deploy/` (what a pin puts into service) are copied in. Nothing from the candidate outside those two folders runs, and
a symlink in them is refused, so a candidate cannot point the tests at files outside itself.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FROM_CANDIDATE = ("crew", "deploy")
SKIP = (".git/", ".local/", ".claude/worktrees/", ".claude/settings.local.json", "dist/", "evals/out/")


def trusted_files():
    out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout
    for name in filter(None, out.split("\0")):
        if name.split("/", 1)[0] in FROM_CANDIDATE or name.startswith(SKIP):
            continue
        if (ROOT / name).is_file() and not (ROOT / name).is_symlink():
            yield name


def build(candidate, dest):
    candidate, dest = Path(candidate).resolve(), Path(dest)
    for part in FROM_CANDIDATE:
        src = candidate / part
        if not src.is_dir() or src.is_symlink():
            raise SystemExit(f"release_check: the candidate has no {part}/ folder")
        links = [str(p.relative_to(candidate)) for p in src.rglob("*") if p.is_symlink()]
        if links:
            raise SystemExit(f"release_check: symlinks are not allowed in a release: {', '.join(sorted(links)[:5])}")
    for name in trusted_files():
        (dest / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, dest / name)
    for part in FROM_CANDIDATE:
        shutil.copytree(candidate / part, dest / part, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    # test_no_leaks reads `git ls-files`: stage everything so the candidate's files are checked too
    subprocess.run(["git", "init", "-q"], cwd=dest, check=True)
    subprocess.run(["git", "add", "-A"], cwd=dest, check=True)
    return dest


def main(argv):
    if len(argv) != 2:
        raise SystemExit(__doc__)
    with tempfile.TemporaryDirectory() as tmp:
        tree = build(argv[1], Path(tmp) / "tree")
        env = {**os.environ, "CREW_DIR": ""}
        return subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], cwd=tree, env=env).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv))
