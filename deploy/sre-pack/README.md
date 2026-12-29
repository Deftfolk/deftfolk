# deploy/sre-pack — Deftfolk's SRE product pack

Journey: Deftfolk/skills `journeys/incident.md` (alert → investigation → finding and the exact owner command →
the owner acts). On Podman sre-core investigates and recommends; it runs no fix (sre-core 3.3). Deftfolk's SRE agent runs on [sre-core](https://github.com/Deftfolk/sre-core), the shared SRE core of
the Deftfolk ecosystem, pinned in `sre-core.json`. This directory holds only what is Deftfolk's:

| File | What |
|---|---|
| `pack.json` | Deftfolk's facts: pods, labels, metric and tool prefix (`deftfolk`), Mattermost team and channel, ports, budgets, people |
| `plugins.py` | Deftfolk's own read-only state for the observer (`/v1/deftfolk`) and the stop-switch and crew-release gauges |
| `toolsets/deftfolk.yaml` | the `deftfolk_state` tool |
| `skills/`, `rules/`, `evals/cases/` | Deftfolk's product runbooks, alert rules and frozen incidents (generic ones come from sre-core) |
| `model_list.yaml` | the model, named in the local `model.env` (`SRE_MODEL`, never git: D-109) |

Check against the pinned release: `PYTHONPATH=<sre-core checkout at the pinned commit> python -m sre_core.conformance deploy/sre-pack/pack.json`.
Install through the collection `deftfolk.sre_core` (image and collection from `sre-core.json`). Every part runs in
Podman containers; the observer reads `DEFTFOLK_DIR` through a read-only mount for `plugins.py`.
This pack is the only SRE code in Deftfolk (D-164): `deftfolk sre` verifies, extracts and runs the pinned release ([docs/SRE.md](../../docs/SRE.md)).
