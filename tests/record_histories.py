"""Record workflow histories from a crew release, for the replay test (D-129).

    python3 tests/record_histories.py <release checkout>/crew tests/histories/<release>

Runs one office scenario on the time-skipping server with that release's `crew/process` (a delivery waiting for the
owner's merge, a spec announced, a request ledger and a proposed draft) and saves each workflow's history, mid-flight.
From D-160 on it also records `poked/<delivery id>.json` (D-161: a delivery poked while it waits). From D-147 on it also records `ordering-delivery.json`: a spec with `## Touches` beside another issue's open pull request
on the same file (code from D-147 on holds it and notes the hold on its tracking card). Run it with the previous release before changing workflow code; `make check` then replays every history under
tests/histories/ against the new code (the D-129 set at the top, later releases in their own folders, e.g. d132/).
"""
import re
import sys
import unittest
from pathlib import Path

CREW, OUT = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
RELEASE = [str(CREW / sub) for sub in ("process", "scripts/chief-of-staff", "scripts/common")]
sys.path[:0] = RELEASE
import activities, delivery, draft_path, posts, rules  # noqa: E402,F401  the release's code, cached before the tests' own
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_process as tp  # noqa: E402
sys.path[:0] = RELEASE  # the workflow sandbox re-imports `delivery` from the path: the release's again


class Record(tp.Process):
    async def test_record(self):
        self.world.open_pr()
        self.world.specs = [{"number": 3, "title": "A spec", "html_url": f"https://github.com/{tp.REPO}/issues/3",
                             "labels": [{"name": "triage:done"}]}]
        self.board.tasks = {"r1": {"title": "Request: x", "assignee": "chief-of-staff", "status": "ready", "result": ""},
                            "c1": {"title": "Research: y", "assignee": "researcher", "status": "running", "parents": ["r1"], "result": ""}}
        await self.office()
        await self.polls(2)
        self.board.done_cards["c9"] = {"title": "Research: Pricing", "assignee": "researcher", "result": tp.BRIEF}
        await self.polls(until=lambda: self.world.draft_runs and len(self.chat.posts) >= 2 and self.board.notes)
        await self.polls(3)
        OUT.mkdir(parents=True, exist_ok=True)
        for wid in ("office", delivery.delivery_id(tp.REPO, tp.N), "request-r1", "draft-c9"):
            history = await self.env.client.get_workflow_handle(wid).fetch_history()
            # the worker identity names the recording machine; replay does not need it
            (OUT / f"{wid}.json").write_text(re.sub(r'"identity": "[^"]*"', '"identity": "recorder"', history.to_json()))


    async def test_record_ordering(self):
        """D-147: a delivery whose spec declares `## Touches` while another issue's open pull request changes the
        same file. Code from before D-147 dispatches it; the replay test checks the new code replays that history."""
        self.world.issue["body"] = "## Problem\nx\n\n## Touches\n- `src/greet.py`\n"
        with self.world.lock:
            self.world.prs.append({"number": 12, "title": "[agent] Add greet", "body": "Closes #28", "state": "open",
                                   "merged_at": None, "user": {"login": tp.ds.ENGINEER}, "files": ["src/greet.py"],
                                   "html_url": f"https://github.com/{tp.REPO}/pull/12", "head": tp.HEAD,
                                   "head_date": "2026-12-11T00:00:00Z", "conflict": False, "test": "success"})
            self.world.others[28] = "open"
        await self.deliver()
        # before D-147 it dispatches; from D-147 on it holds and notes the hold on the tracking card (D-151 records that)
        await self.polls(until=lambda: self.world.dispatches or self.board.notes)
        await self.polls(2)
        OUT.mkdir(parents=True, exist_ok=True)
        history = await self.env.client.get_workflow_handle(delivery.delivery_id(tp.REPO, tp.N)).fetch_history()
        (OUT / "ordering-delivery.json").write_text(re.sub(r'"identity": "[^"]*"', '"identity": "recorder"', history.to_json()))


    async def test_record_poke(self):
        """D-161: a delivery poked (its `poke` signal, which every release since D-124 has) while it waits: twice with
        nothing new, then after its pull request opened. Code from D-161 on settles after a poke, behind its gate."""
        await self.deliver()
        await self.polls(until=lambda: self.world.dispatches)
        handle = self.env.client.get_workflow_handle(delivery.delivery_id(tp.REPO, tp.N))
        for _ in range(2):
            await handle.signal("poke")
            await self.polls(1)
        self.world.finish_runs()
        self.world.open_pr()
        await handle.signal("poke")
        await self.polls(until=lambda: self.chat.posts)
        await self.polls(2)
        (OUT / "poked").mkdir(parents=True, exist_ok=True)  # named by its workflow id, which replay needs
        history = await handle.fetch_history()
        (OUT / "poked" / f"{handle.id}.json").write_text(re.sub(r'"identity": "[^"]*"', '"identity": "recorder"', history.to_json()))


if __name__ == "__main__":
    # D-161: the poked delivery is recorded from D-160 on (tests/histories/d160/ and later)
    unittest.main(argv=[sys.argv[0], "Record.test_record", "Record.test_record_ordering", "Record.test_record_poke"])
