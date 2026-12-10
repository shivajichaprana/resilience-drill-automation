# Safety model and exercise runbook

Use this runbook for local design reviews, fixture validation, and synthetic
recovery exercises. No cloud account or credentials are needed. Prerequisites are
Python 3.10+, Terraform 1.5.x (CI: 1.5.7), and a local checkout. Development checks
also use the pinned packages in `requirements-dev.txt`.

## Authority boundaries

| Result | What it establishes | What remains unknown |
| --- | --- | --- |
| Accepted Terraform plan | Supplied declarations satisfy scope, count, percentage, duration, parameter and policy constraints | Live inventory, executable procedures, admission and monitor wiring |
| `stop_required = false` | One supplied snapshot has no configured stop reason at its explicit evaluation time | Continuous health, persisted stop state, future telemetry and enforcement |
| `supported` hypothesis | Qualified baseline and complete, healthy experiment evidence satisfy inclusive maxima/increase limits | Causality, a service-wide p95, actual injection, recovery and authorization |
| `recovered_and_restored` | Supplied synthetic checkpoint outcomes model verified recovery and restoration within separate budgets | Any real failover, backup validity, data integrity or live rollback |

All four retain `execution_enabled = false`. No result promotes another result to
an execution permit. In particular, a hypothesis maximum is inclusive, while a
snapshot stop trips at its threshold: a 500ms hypothesis maximum may pass at
500ms while a 500ms stop policy requires stopping. The models deliberately keep
these contracts separate.

## Exercise procedure

### 1. Review inputs and boundaries

Start with [the included catalog](drill-catalog.md#included-exercises). Review the
original source files as well as plan output. Terraform object conversion may
coerce compatible types or discard extra fields; Python schemas instead reject
missing/extra fields and duplicate JSON keys. Treat malformed evidence as invalid,
including records outside the selected scope or windows.

Confirm same-service sandbox/staging inventory membership, explicit targets,
blast-radius limits, a meaningful hypothesis, and abort/rollback references.
The population denominator includes only the drill's declared service/environment.
Validate every definition, even if unrequested. Serial selection is a declaration
constraint, not a concurrency lock.

### 2. Plan the declarations

From the repository root:

```sh
terraform init -backend=false -input=false
terraform validate
terraform plan -input=false -refresh=false -lock=false \
  -var-file=drills/nonproduction.tfvars.json \
  -var-file=drills/recovery.tfvars.json
```

Require exit 0 before consuming outputs. Inspect `catalog_metadata`,
`drill_catalog`, `experiment_templates`, and `recovery_schedule`. Confirm disabled
execution, exact scope/targets, budgets, distinct region aliases, and the intended
requested ID. The default synthetic catalog has no telemetry and therefore stops.
A stop decision is an output value: a valid Terraform plan may exit 0 while
`stop_required = true`.

Saved plan files are local artifacts, not authorizations. Generated plans/state
are ignored by Git; this catalog has no provider dependencies requiring a lockfile.

### 3. Inspect stop behavior using a synthetic snapshot

```sh
terraform plan -input=false -refresh=false -lock=false \
  -var-file=drills/nonproduction.tfvars.json \
  -var-file=drills/healthy-observations.tfvars.json \
  -var-file=drills/recovery.tfvars.json
```

This historical fixture uses an explicit evaluation time and does not fetch live
telemetry. Review every `stop_evaluation.reasons` entry. Missing time/snapshots,
wrong scope, unhealthy monitoring, operator stop, stale/future telemetry,
start-order errors, reached duration, or reached metric thresholds require stopping.
Freshness allows equality at its age limit; duration stops at its deadline.
A healthy snapshot cannot clear an earlier stop: there is no durable latch here.

### 4. Evaluate metric evidence independently

```sh
python3 -m verify.hypothesis \
  --policy drills/hypothesis-policy.json \
  --samples drills/hypothesis-samples.json
```

Inspect status, reasons, baseline qualification, distinct observation counts,
coverage gaps (including edges), failed checks, and source IDs. Windows are
start-inclusive/end-exclusive; same-instant records cannot inflate coverage.
The verifier compares sample maxima; it does not average percentile measurements.
Decimal quantities are strings in reports to preserve precision.

Exit 0 means supported evidence. Exit 1 emits a valid contradicted or inconclusive
report: retain its observed breaches and investigate the relevant limit or missing
coverage. Exit 2 means invalid/unreadable input and produces no report on stdout.
Do not treat any nonzero exit or missing report as success.

### 5. Model recovery and cleanup

```sh
python3 -m recovery.orchestrate \
  --plan drills/recovery-plan.json \
  --scenario drills/recovery-scenario.json
```

Review the fixed order: preflight, failover, recovery verification, rollback,
rollback verification. A failed/missing preflight blocks before failover. After
any possible failover attempt, rollback is mandatory even for a successful
exercise. Recovery failure, stop, timeout or missing outcome skips later recovery
steps and goes to cleanup. Recovery and rollback have independent cumulative
budgets; reaching either deadline exactly times out. No time actually elapses.

Inspect every trace status, modeled verification flag, and unused scenario step.
Missing results become unknown. Supplied outcomes in unused branches are still
validated, and unused later successes cannot erase earlier failures. The Python
plan checks its own schema but does not revalidate live inventory, population
percentage, fault parameters or stop policies. Compare its definition to a
successfully generated full Terraform plan before interpreting it.

### 6. Record the review outcome

| Modeled status | Review response |
| --- | --- |
| `recovered_and_restored` (exit 0) | Record a completed synthetic exercise; execution is still disabled |
| `aborted_and_restored` (exit 1) | Investigate recovery failure; cleanup success does not establish recovery |
| `rollback_unverified` (exit 1) | Treat restoration as unresolved; require explicit review of missing/failed cleanup |
| `blocked` (exit 1) | Resolve admission assumptions before modeling a new exercise |
| Invalid input (exit 2) | Correct the source and rerun; do not use stale output as a new result |

The report's `manual_review_required` is a model result, not an alert integration.
A review should retain source revisions, selected scope, explicit timestamps,
policies, command exit codes, complete reports, and interpretation outside this
repository. Use synthetic fixtures when sharing examples. The tools print to
stdout and do not store reports automatically.

## Rollback and escalation limits

`rollback_reference` names a procedure for review; it is not an executable command.
The recovery model only consumes synthetic outcomes. There is no live cleanup,
persistent run ID, restart reconciliation, automatic retry, or idempotent executor.
Rerunning the model recalculates a report; it cannot resume or certify a real
operation. A failed restoration remains unresolved even if metric evidence passes.

If these tools are being considered for real operations, the service owner and
exercise reviewer must first establish separate authorization, live scope,
telemetry freshness, serial admission, durable stop state, enforced deadlines,
reviewed restoration/data-integrity checks, and a human escalation path. No such
live operational workflow is implemented or authorized by this repository.
