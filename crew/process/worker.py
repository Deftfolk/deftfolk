"""The Deftfolk Temporal worker (D-124): runs the delivery, office and draft workflows against the pod's Temporal server
(PostgreSQL since D-164; the SQLite dev server before).

Runs in the pod's `worker` container from the pinned crew release (D-119). It reads the Chief of staff profile's .env
(read-only GitHub token, Mattermost bot token, connected repositories, owner) and the Chief of staff App's key and ids.
While the stop marker exists, every dispatch, label change and post is refused and retried later (D-108 item 10).
"""
import asyncio
import concurrent.futures
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/common"))
from datetime import timedelta  # noqa: E402

from temporalio.api.namespace.v1 import NamespaceConfig  # noqa: E402
from temporalio.api.workflowservice.v1 import DescribeNamespaceRequest, UpdateNamespaceRequest  # noqa: E402
from temporalio.client import Client  # noqa: E402
from temporalio.common import WorkflowIDReusePolicy  # noqa: E402
from temporalio.exceptions import WorkflowAlreadyStartedError  # noqa: E402
from temporalio.worker import Worker  # noqa: E402

import activities as acts  # noqa: E402
from delivery import TASK_QUEUE, WORKFLOWS, OfficeWorkflow  # noqa: E402

HOME = os.environ.get("HERMES_HOME", "/opt/data") + "/profiles/chief-of-staff"
RETENTION = timedelta(days=30)  # D-129: history is for debugging; GitHub and the board are the record


async def connect(address, attempts=90, wait=2.0):
    """D-164: the server starts only once its schema job has run, and the schema job registers the default namespace
    after that, so the worker waits for both (about three minutes) instead of crash-looping with the pod. Then it fails
    as before, and the pod restarts it."""
    for attempt in range(attempts):
        try:
            client = await Client.connect(address)
            await client.workflow_service.describe_namespace(DescribeNamespaceRequest(namespace="default"))
            return client
        except Exception:  # noqa: BLE001  not up yet: connection refused, or the namespace is not registered
            if attempt == attempts - 1:
                raise
            await asyncio.sleep(wait)


async def ensure_retention(client, namespace="default"):
    """Keep closed workflows 30 days (the dev server's default was 24 hours; the schema job registers 30 days, D-164).
    Idempotent: updates only when different."""
    service = client.workflow_service
    config = (await service.describe_namespace(DescribeNamespaceRequest(namespace=namespace))).config
    if config.workflow_execution_retention_ttl.ToTimedelta() != RETENTION:
        update = NamespaceConfig()
        update.workflow_execution_retention_ttl.FromTimedelta(RETENTION)
        await service.update_namespace(UpdateNamespaceRequest(namespace=namespace, config=update))
        return True
    return False


async def main():
    env = acts.profile_env(HOME)
    os.environ["HERMES_HOME"] = HOME  # delivery_state reads the read-only token from here (D-87)
    repos, owner = env.get("DEFTFOLK_REPOS", "").split(), env.get("DEFTFOLK_OWNER", "")
    app = json.loads(Path(os.environ.get("DEFTFOLK_APP_IDS", "/run/deftfolk-apps"), "chief-of-staff.json").read_text())
    github = acts.LiveGitHub(app["client_id"], app["installation_id"], "/run/deftfolk/chief-of-staff.pem", repos)
    channels = acts.chat_channels(env)  # D-159: #decisions, the #activity feed and #team
    chat = acts.Mattermost("http://127.0.0.1:8065", env.get("MATTERMOST_TOKEN", ""),
                           {"decisions": channels["decisions"], "activity": channels["activity"]})
    profiles = set(json.loads((Path(__file__).resolve().parents[1] / "hermes/profiles.json").read_text())["profiles"])
    cases = {"enabled": env.get("DEFTFOLK_CASES") == "1",  # D-154: off unless the owner turns it on
             "channel": env.get("DEFTFOLK_CASE_CHANNEL", ""), "owner": env.get("MATTERMOST_ALLOWED_USERS", "").split(",")[0],
             "available": profiles, "doubles": set()}  # live: only real profiles answer; doubles exist only in tests
    activities = acts.Activities(github, acts.HermesBoard(), chat,
                                 acts.stop_file(os.environ.get("DEFTFOLK_STOP_FILE", "/run/deftfolk-switch/stopped")), owner,
                                 lambda: acts.profile_env(HOME).get("DEFTFOLK_REPOS", "").split(), cases=cases,
                                 # D-158: delivery notices in the owner's request thread, in #team (and #cases when
                                 # on); D-159: also in a hand-off thread the Chief of staff opened from a direct message
                                 threads={"owner": cases["owner"], "channels": [c for c in (
                                     channels["team"], cases["channel"] if cases["enabled"] else "") if c],
                                          "crew": set(env.get("DEFTFOLK_CREW_BOTS", "").split())},
                                 cutover=acts.cutover_time(os.environ.get("DEFTFOLK_TEMPORAL_CUTOVER")))
    client = await connect(os.environ.get("TEMPORAL_ADDRESS", "127.0.0.1:7233"))
    await ensure_retention(client)
    if repos and owner:
        try:  # the one starter; it outlives worker restarts, so starting it again is a no-op
            await client.start_workflow(OfficeWorkflow.run, args=[[], owner], id="office", task_queue=TASK_QUEUE,
                                        id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE)
        except WorkflowAlreadyStartedError:
            pass
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        await Worker(client, task_queue=TASK_QUEUE, workflows=WORKFLOWS, activities=activities.all(),
                     activity_executor=pool).run()


if __name__ == "__main__":
    asyncio.run(main())
