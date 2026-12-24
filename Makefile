PRODUCT ?= examples/altoguarda/product.json
.PHONY: check plan site assign
# D-119: `make check` tests this tree's own crew pack and ignores an inherited CREW_DIR. Only an explicit
# `make check CHECK_RELEASE=<checkout>` (as `deftfolk upgrade` runs it) tests a candidate's crew/ and deploy/ with
# this tree's tests; the candidate's own Makefile and tests never run.
check: skills-check
ifeq ($(origin CHECK_RELEASE),command line)
	python3 tests/release_check.py "$(CHECK_RELEASE)"
else
	CREW_DIR= python3 -m unittest discover -s tests -v
endif
plan:
	@python3 -m office.product "$(PRODUCT)"
site:
	@python3 -m office.deploy "$(PRODUCT)"
assign:
	@python3 -m office.assign "$(PRODUCT)"

.PHONY: skills-check skills-build challenges
skills-check:
	python3 -m office.skills check
	@python3 -m office.evaluate > /dev/null
skills-build:
	python3 -m office.skills build
challenges:
	@python3 -m office.evaluate

# Persona evaluations (T18). Needs Podman and .local/secrets/endpoint.env; runs promptfoo in a pinned Node 22 container.
EVAL_SUITES ?= pm design-discovery reviewer chief-of-staff engineer
.PHONY: evals evals-summary
# Model IDs and the endpoint stay out of git: suites use {{model_prefix}}, filled from the local models.json.
evals:
	@mkdir -p evals/out/run && cp -R evals/prompts evals/out/run/ 2>/dev/null || true
	@prefix=$$(python3 -c "import json;print(json.load(open('.local/config/models.json'))['builder_model'].rsplit('/',1)[0]+'/')"); \
	for f in evals/*.yaml; do sed "s#{{model_prefix}}#$$prefix#g" "$$f" > "evals/out/run/$$(basename $$f)"; done
	@set -a; . .local/secrets/endpoint.env; set +a; \
	for s in $(EVAL_SUITES); do \
	  podman run --rm --memory 3g -v "$(CURDIR)":/work -w /work/evals/out/run \
	    -e OPENAI_BASE_URL="$$DEFTFOLK_MODEL_BASE_URL" -e OPENAI_API_KEY="$$DEFTFOLK_MODEL_API_KEY" \
	    -e PROMPTFOO_DISABLE_TELEMETRY=1 -e PROMPTFOO_DISABLE_UPDATE=1 docker.io/library/node:22-bookworm \
	    npx -y promptfoo@0.128.0 eval -c $$s.yaml -o ../$$s.json --no-cache --max-concurrency 4 --no-progress-bar >/dev/null 2>&1 || true; \
	done
	@python3 evals/summarize.py
evals-summary:
	@python3 evals/summarize.py

# SRE agent (docs/SRE.md). sre-lint checks the rendered Prometheus, Alertmanager and blackbox config with the pinned images
# (needs Podman, no network, changes nothing). sre-eval replays the frozen incidents against HolmesGPT (needs the local
# instance's endpoint.env and models.json; spends model calls).
.PHONY: sre-lint sre-eval
sre-lint:
	python3 deploy/sre/lint.py
sre-eval:
	python3 deploy/sre/evals/run_evals.py
