SHELL := /bin/sh
.DEFAULT_GOAL := help

PYTHON ?= python3
TERRAFORM ?= terraform

.PHONY: help init validate plan-drill plan-healthy run-drill verify test lint format-check typecheck check

help:
	@printf '%s\n' \
	  'Local declaration and synthetic simulation commands:' \
	  '  make plan-drill    Plan bounded fixtures; missing telemetry still requires stop' \
	  '  make plan-healthy  Plan with the explicit synthetic healthy snapshot' \
	  '  make run-drill     Print a synthetic recovery/rollback report; no drill executes' \
	  '  make verify        Print a hypothesis report from synthetic metric windows' \
	  '  make check         Run validation, tests, lint, format, types and both Python examples' \
	  'No credentials, provider resources, deployment, or cloud operations are used.'

init:
	"$(TERRAFORM)" init -backend=false -input=false

validate: init
	"$(TERRAFORM)" fmt -check -recursive
	"$(TERRAFORM)" validate

plan-drill: init
	"$(TERRAFORM)" plan -input=false -refresh=false -lock=false \
	  -var-file=drills/nonproduction.tfvars.json \
	  -var-file=drills/recovery.tfvars.json

plan-healthy: init
	"$(TERRAFORM)" plan -input=false -refresh=false -lock=false \
	  -var-file=drills/nonproduction.tfvars.json \
	  -var-file=drills/healthy-observations.tfvars.json \
	  -var-file=drills/recovery.tfvars.json

run-drill:
	@"$(PYTHON)" -m recovery.orchestrate \
	  --plan drills/recovery-plan.json --scenario drills/recovery-scenario.json

verify:
	@"$(PYTHON)" -m verify.hypothesis \
	  --policy drills/hypothesis-policy.json --samples drills/hypothesis-samples.json

test:
	"$(PYTHON)" -m pytest -q --strict-config --strict-markers

lint:
	"$(PYTHON)" -m ruff check .

format-check:
	"$(PYTHON)" -m ruff format --check .

typecheck:
	"$(PYTHON)" -m mypy --strict verify recovery tests

check: validate test lint format-check typecheck verify run-drill
