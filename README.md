# Resilience drill automation

Review bounded nonproduction drill declarations, evaluate supplied metric windows,
and model a cross-region recovery/rollback exercise locally. Terraform has no
resources, providers, or remote backend. Python uses only the standard library.
Every declaration and report retains `execution_enabled = false`.

## Quick start

Use Python 3.10 or newer and Terraform 1.5.x (CI pins 1.5.7). From the repository root:

```sh
terraform init -backend=false -input=false
terraform validate
terraform plan -input=false -refresh=false -lock=false \
  -var-file=drills/nonproduction.tfvars.json \
  -var-file=drills/recovery.tfvars.json

python3 -m verify.hypothesis \
  --policy drills/hypothesis-policy.json \
  --samples drills/hypothesis-samples.json

python3 -m recovery.orchestrate \
  --plan drills/recovery-plan.json \
  --scenario drills/recovery-scenario.json
```

The Terraform plan declares two drills and one recovery proposal. With no
observations or evaluation time, its snapshot stop decisions require stopping.
The two Python examples independently return `supported` and
`recovered_and_restored` with exit 0 using synthetic evidence/outcomes. Those
results do not clear Terraform stop decisions or prove any infrastructure changed.
With no variable files, Terraform declares an empty catalog and requests nothing.

## Local command shortcuts

With Make installed, these [Makefile](Makefile) targets use the same fixed
synthetic fixtures as the commands above. Run from the repository root:

```sh
make                 # Show help; does not run an exercise
make plan-drill      # Plan declarations; missing telemetry requires stop
make plan-healthy    # Plan using the explicit synthetic healthy snapshot
make run-drill       # Model recovery and rollback only
make verify          # Evaluate supplied metric windows only
make check           # Validate, test, lint, check format/types, and run both Python examples
```

`run-drill` runs the local recovery model, with no connected executor. `verify`
and `run-drill` print JSON to stdout and preserve CLI failure via Make's nonzero
exit status; Make may translate a CLI failure to its own exit code 2. Use the
Python CLIs directly when distinguishing report exit 1 from invalid-input exit 2.
No target installs dependencies, applies Terraform, publishes, or removes files.
Terraform targets may initialize local metadata but do not save plan/state files.

Use `PYTHON` or `TERRAFORM` to select an executable path, including a virtual
environment interpreter; do not put extra command-line options in these values:

```sh
make check PYTHON="$(pwd)/.venv/bin/python"
```

Activate/install the development environment below before `make check`.
Standalone Python examples require no third-party packages. For custom input
files, use the documented Python/Terraform commands explicitly.

## Find the right guide

- [Catalog and evidence reference](docs/drill-catalog.md): included drills,
  variable/output contracts, guardrails, stop thresholds, strict Python schemas,
  report fields, and exit statuses.
- [Safety model and exercise runbook](docs/safety-model.md): review inputs, plan
  declarations, inspect stops, evaluate evidence, and handle an unresolved model.
- [Example declaration notes](drills/README.md): scope of the supplied fixtures.
- [Validation strategy](tests/README.md): critical cases and contract coverage.

## Components

| Component | Responsibility |
| --- | --- |
| Root Terraform files | Validate scope, blast radius, fault parameters, and snapshot stop conditions; emit disabled declarations |
| `schedule.tf` | Bind local recovery proposals to catalog definitions and distinct region aliases |
| `verify/hypothesis.py` | Compare supplied baseline/experiment windows with exact numerical limits and coverage checks |
| `recovery/orchestrate.py`, `recovery/rollback.py` | Model serial checkpoints and mandatory restoration with independent time budgets |
| `drills/` | Synthetic declaration, observation, metric, and recovery fixtures |

There is no connected executor, monitor, cloud API, scheduler, or persistent
recovery journal. An accepted proposal, a supported hypothesis, and a complete
synthetic recovery are separate results. Before building a live system, review
[the authority boundaries](docs/safety-model.md#authority-boundaries).

## Development

Use Python 3.10 or newer for the test harness. The tools are pinned in
`requirements-dev.txt`.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
terraform fmt -check -recursive
python -m pytest -q --strict-config --strict-markers
python -m ruff check .
python -m ruff format --check .
python -m mypy --strict verify recovery tests
```

Tests plan in disposable local directories. They check the empty default,
synthetic definitions, production and cross-scope rejection, independent count/
percentage/duration limits, fixed ceilings, serial requests, fault parameter
bounds, policy binding, missing/unhealthy/stale telemetry, exact stop thresholds
and deadlines, timezone handling, hypothesis evidence coverage, decimal limits,
CLI outcomes, recovery and rollback deadlines, mandatory cleanup, missing outcomes,
and resource-free output. CI runs Python 3.10 and 3.13, with a final
`ci-complete` check requiring both the validation matrix and independent offline
examples job to succeed. See the [test strategy](tests/README.md). No cloud account
or Terraform apply is needed.

## Licence

[MIT](LICENSE).
