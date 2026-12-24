"""docs/install.md is the owner-facing install guide (goal 2). These tests keep it truthful.

Every command in the guide must be real: a macOS built-in, a tool the guide's ## Prerequisites section
names or an earlier step installs, or a subcommand that deploy/bin/deftfolk actually dispatches — that
subcommand set is derived from the script's own case dispatch, never copied here. Repository files the
guide references must exist in the tree, so a stale guide fails here with the offending command named.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs/install.md"

# Commands that ship with macOS itself (many via Xcode Command Line Tools). git is deliberately absent:
# ## Prerequisites must own it (Xcode CLT or brew install git), so a guide using git without saying so fails.
BUILTINS = frozenset("""
    . [ [[ alias bash bg break case cd command caffeinate codesign comm continue coproc curl date defaults
    cp cpio df diff dig ditto do done diskutil dscl du echo elif else env eval exec exit export fdesetup fi fgrep
    file find for function getopts grep gunzip gzip head help hdiutil hostname id if ifconfig in ioreg
    jobs kill killall launchctl ln local log ls lsof mdfind mkdir mktemp mv nc netstat nice nohup open
    openssl osascript paste pbcopy pbpaste pgrep ping pkgutil plutil pmset popd printf ps pushd pwd read
    readlink realpath return route scp security sed select set sftp sleep softwareupdate sort source spctl
    ssh stat switch sw_vers sysctl system_profiler tail tar tee test then time tmutil top touch tr true
    type ulimit umask uname uniq until unzip wait wc wget which while whoami xargs xcode-select zip zsh
""".split())

# Commands that only run another command: the wrapped one is what gets checked.
WRAPPERS = frozenset({"sudo", "env", "exec", "command", "time", "nice", "nohup"})
SHELL = frozenset({"sh", "bash", "shell", "zsh", "console"})

TOPDIRS = sorted((d.name for d in ROOT.iterdir() if d.is_dir() and d.name not in (".git", ".local")),
                 key=len, reverse=True)
REPO_PATH = re.compile(r"(?<![\w.-])(" + "|".join(map(re.escape, TOPDIRS)) + r")/[\w.@+-]+(?:/[\w@.+-]+)*")
DEFTFOLK_USE = re.compile(r"\bdeploy/bin/deftfolk\s+([a-z][a-z0-9-]*)")


def blocks(text):
    """Every fenced code block as (language, body), in document order."""
    return re.findall(r"^```([a-z]*)[^\n]*\n(.*?)^```", text, re.M | re.S)


def sections(text):
    parts = re.split(r"^## ", text, flags=re.M)
    return {p.splitlines()[0].strip(): "\n".join(p.splitlines()[1:]) for p in parts[1:]}


def masked(line):
    """Blank quoted strings and $(...) bodies so separators inside them cannot split a command."""
    out, i, n = [], 0, len(line)
    while i < n:
        c = line[i]
        if c in "'\"":
            j = line.find(c, i + 1)
            j = n - 1 if j < 0 else j
            out.append(" " * (j + 1 - i)); i = j + 1
        elif line[i:i + 2] == "$(":
            depth, j = 1, i + 1
            while j < n - 1 and depth:
                j += 1
                depth += (line[j] == "(") - (line[j] == ")")
            out.append(" " * (j + 1 - i)); i = j + 1
        elif c == "`":
            j = line.find("`", i + 1)
            j = n - 1 if j < 0 else j
            out.append(" " * (j + 1 - i)); i = j + 1
        else:
            out.append(c); i += 1
    return "".join(out)


def commands(snippet):
    """(first word, arguments) of every simple command, including the ones inside $(...)."""
    for m in re.finditer(r"\$\(([^()]*)\)", snippet):  # nested substitutions are not used in this guide
        yield from commands(m.group(1))
    for line in re.sub(r"\\\n", " ", snippet).splitlines():
        flat = re.sub(r"\s+#.*$", "", masked(line))
        for fragment in re.split(r"\|\||&&|[|;]", flat):
            tokens = fragment.split()
            while tokens and (tokens[0] in WRAPPERS or tokens[0].startswith("-") or "=" in tokens[0]):
                tokens.pop(0)
            if tokens:
                yield tokens[0], tokens[1:]


def deftfolk_subcommands():
    """What deploy/bin/deftfolk dispatches, read from its own case statements — never a copied list."""
    script = (ROOT / "deploy/bin/deftfolk").read_text()
    subs = {s for m in re.finditer(r"([A-Za-z0-9_-]+(?:\|[A-Za-z0-9_-]+)*)\)\s+(?:cmd_\w+|delegate)\b", script)
            for s in m.group(1).split("|")}
    default = re.search(r'case "\$\{1:-(\w+)\}"', script)
    if default and re.search(r"\*\)\s*cmd_help", script):
        subs.add(default.group(1))  # the case's default answer
    return subs


def prerequisite_tools(text):
    """External tools the ## Prerequisites section names in code spans or blocks (its closed list)."""
    tools = set()
    for span in re.findall(r"`([^`\n]+)`", sections(text).get("Prerequisites", "")):
        for word in span.split():
            if re.fullmatch(r"[a-z][a-z0-9-]*", word) and word != "install":  # install is brew's subcommand
                tools.add(word)
    for lang, block in blocks(sections(text).get("Prerequisites", "")):
        if lang in SHELL:
            for word, _ in commands(block):
                tools.add(word)
    return tools


class InstallGuide(unittest.TestCase):
    def guide(self):
        self.assertTrue(GUIDE.exists(), "docs/install.md is missing — an install guide must live in the repo")
        return GUIDE.read_text()

    def test_fixed_outline(self):
        text = self.guide()
        self.assertEqual(re.findall(r"^# (.+)$", text, re.M), ["Install Deftfolk on a Mac"])
        self.assertEqual(re.findall(r"^## (.+)$", text, re.M), [
            "Prerequisites",
            "1. Check your Mac",
            "2. Install the tools",
            "3. Create the instance directory and configure",
            "4. Add your credentials",
            "5. Pin a release and bring up the stack",
            "6. Sign in and reach Deftfolk from anywhere",
            "7. Keep it running and backed up",
            "8. Connect a repository",
            "9. Stop, resume and verify",
            "10. First useful outcome",
            "Troubleshooting",
        ])

    def test_prerequisites_name_exactly_the_closed_tool_list(self):
        # The spec closes the list: Homebrew, Podman, git (via Xcode CLT or brew), GitHub CLI, Tailscale.
        # A new external tool here needs the owner's sign-off first, so an addition must fail loudly.
        self.assertEqual(prerequisite_tools(self.guide()),
                         {"brew", "podman", "git", "xcode-select", "gh", "tailscale"})

    def test_no_placeholder_text_remains(self):
        # The finished guide must read whole: a placeholder line is an unfinished step that a reader
        # following the guide would walk into. The shipped placeholders said "Filled in part 2/3.".
        text = self.guide()
        hits = [line.strip() for line in text.splitlines()
                if re.search(r"\b(TODO|TBD|FIXME|PLACEHOLDER|placeholder|Filled in part|coming soon)\b", line)]
        self.assertEqual(hits, [], "docs/install.md still contains placeholder text:\n" + "\n".join(hits))

    def test_readme_links_the_guide(self):
        started = (ROOT / "README.md").read_text().split("## Get started", 1)[-1].split("\n## ", 1)[0]
        self.assertRegex(started, r"\]\(docs/install\.md\)")

    def test_every_command_and_reference_is_real(self):
        text = self.guide()
        subs, available, errors = deftfolk_subcommands(), prerequisite_tools(text), []

        for m in DEFTFOLK_USE.finditer(text):  # fenced or prose: every deftfolk usage must be a real command
            if m.group(1) not in subs:
                errors.append(f"'deploy/bin/deftfolk {m.group(1)}' — the script dispatches no such command")
        for path in {m.group(0).rstrip(".,;:!?)\"'") for m in REPO_PATH.finditer(text)}:
            if not (ROOT / path).exists():
                errors.append(f"'{path}' — no such file in the repository")
        for lang, block in blocks(text):  # installs make their tools available from here on
            if lang not in SHELL:
                continue
            for word, args in commands(block):
                if word == "deftfolk" or word.endswith("/deftfolk"):
                    if args and args[0] not in subs:
                        errors.append(f"'deftfolk {args[0]}' — the script dispatches no such command")
                elif "/" in word:
                    top = word.split("/", 1)[0]
                    if top in TOPDIRS:
                        if not (ROOT / word).exists():
                            errors.append(f"'{word}' — no such file in the repository")
                    elif "$" not in word and not word.startswith(("./", "/")):
                        errors.append(f"unknown command '{word}'")
                elif word not in BUILTINS and word not in available:
                    errors.append(f"unknown command '{word}' — not a macOS built-in, not in ## Prerequisites,"
                                  " and not installed earlier in the guide")
                if word == "brew" and "install" in args:
                    available |= {a for a in args[args.index("install") + 1:] if not a.startswith("-")}
        self.assertEqual(errors, [], "the install guide references what does not exist:\n" + "\n".join(errors))

    def test_scheduled_jobs_install_with_their_placeholders_filled(self):
        # The guide copies each launchd job with one sed. HOME is both a placeholder and a plist key, so a naive
        # replacement breaks the file: the sed must fill every placeholder, keep the keys and leave valid plists.
        import plistlib
        text = self.guide()
        jobs = sorted(p.name for p in (ROOT / "deploy/launchd").glob("*.plist"))
        installed = set(re.findall(r"deploy/launchd/(dev\.deftfolk\.[a-z]+\.plist) > ~/Library/LaunchAgents/\1", text))
        self.assertEqual(sorted(installed), jobs, "every scheduled job is installed by the guide, with the sed")
        self.assertNotRegex(text, r"\bcp deploy/launchd/", "a plain copy leaves the REPO and HOME placeholders in")
        sed = 'sed -e "s|REPO/|$PWD/|g" -e "s|<string>HOME|<string>$HOME|g" -e "s|$HOME/.deftfolk|${DEFTFOLK_DIR:-$HOME/.deftfolk}|g"'
        self.assertEqual(text.count(sed), len(jobs))
        repo, home, inst = "/Users/o/deftfolk", "/Users/o", "/Users/o/df"
        for job in jobs:
            body = (ROOT / "deploy/launchd" / job).read_text()
            body = body.replace("REPO/", repo + "/").replace("<string>HOME", "<string>" + home)
            body = body.replace(home + "/.deftfolk", inst)
            plist = plistlib.loads(body.encode())
            env = plist["EnvironmentVariables"]
            self.assertEqual((env["HOME"], env["DEFTFOLK_DIR"]), (home, inst), job)
            args = " ".join(plist["ProgramArguments"])
            self.assertIn(repo + "/deploy/bin/deftfolk", args, job)
            self.assertNotRegex(args, r"(?<![\w/])REPO/", job)

    def test_guide_and_errors_point_to_the_preflight(self):
        text, cli = self.guide(), (ROOT / "deploy/bin/deftfolk").read_text()
        self.assertIn("doctor", deftfolk_subcommands())
        self.assertIn("deploy/bin/deftfolk doctor", sections(text)["2. Install the tools"])
        self.assertIn("deploy/bin/deftfolk doctor", sections(text)["4. Add your credentials"])
        self.assertIn("deftfolk doctor", cli.split("load() {", 1)[1].split("\n}", 1)[0], "a missing config names doctor")

    def test_host_python_runs_on_macos_python_39(self):
        # `deftfolk upgrade` runs `make check` with whatever python3 is on PATH, on a fresh Mac the Command Line
        # Tools' 3.9. An `X | None` annotation evaluated at import fails there, so it needs the __future__ import.
        import ast
        files = [*ROOT.glob("tests/*.py"), *ROOT.glob("deploy/bin/*.py"), *ROOT.glob("office/*.py")]
        bad = []
        for path in files:
            tree = ast.parse(path.read_text())
            if any(isinstance(n, ast.ImportFrom) and n.module == "__future__" and
                   any(a.name == "annotations" for a in n.names) for n in tree.body):
                continue
            notes = []
            for n in ast.walk(tree):
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    a = n.args
                    notes += [x.annotation for x in a.args + a.kwonlyargs + a.posonlyargs if x.annotation] + [n.returns]
                elif isinstance(n, ast.AnnAssign):
                    notes.append(n.annotation)
            if any(isinstance(x, ast.BinOp) and isinstance(x.op, ast.BitOr) for note in notes if note
                   for x in ast.walk(note)):
                bad.append(str(path.relative_to(ROOT)))
        self.assertEqual(bad, [], "add `from __future__ import annotations` (Python 3.9 compatibility)")


if __name__ == "__main__":
    unittest.main()
