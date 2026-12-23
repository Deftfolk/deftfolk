PRODUCT ?= examples/altoguarda/product.json
.PHONY: check plan site assign
check: skills-check
	CREW_DIR= python3 -m unittest discover -s tests -v  # test this tree's crew pack, never a pinned release (D-119)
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
EVAL_SUITES ?= pm reviewer chief-of-staff engineer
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
