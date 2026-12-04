# Resilience drill automation

A local Terraform catalog for reviewing resilience drill declarations before
building an execution system. The default catalog is empty and explicitly reports
`execution_enabled = false`. There are no resources, providers, or remote backend.

## Review the synthetic catalog

Use Terraform 1.5.x; CI pins 1.5.7. From the repository root:

```sh
terraform init -backend=false -input=false
terraform validate
terraform plan -refresh=false -var-file=drills/nonproduction.tfvars.json
```

The example contains two definitions, eight inventory aliases, and a single
requested drill. Each definition selects one of four same-service targets in its
environment (25%). One defines bounded latency; the other describes a dependency
outage. Their hypotheses and abort/rollback references are review inputs, with no
connected monitor or executor.

Planning evaluates local declarations only. Nothing in this repository injects
faults or changes infrastructure. Saved plan files and Terraform state are ignored.
No external provider dependencies require a Terraform lockfile. With no variable
file, the catalog is empty and makes no request.

## Declaration contract

[The example](drills/nonproduction.tfvars.json) supplies these root variables:

| Variable | Meaning |
| --- | --- |
| `inventory` | Map of target aliases to `service` and `environment` |
| `drills` | Map of stable IDs to drill definitions |
| `requested_drill_ids` | Empty or a one-element list of existing drill IDs |
| `guardrails` | Optional positive integer limits, within fixed ceilings |

IDs, service names, target aliases, and abort/rollback references must be canonical
lowercase slugs: a letter followed by up to 47 letters, digits, or hyphens.
Each drill has `service`, `environment`, `kind`, `targets`, `duration_seconds`,
`hypothesis`, `abort_reference`, and `rollback_reference`. Targets are a nonempty,
unique list of explicit inventory aliases. Hypotheses contain at least ten
characters after trimming surrounding whitespace and at most 512 characters total.

Supported kinds are `latency`, `dependency_unavailable`, and
`instance_unavailable`. Both inventory and drill environments are restricted to
`sandbox` and `staging`. Every selected target must match the definition's service
and environment. An invalid definition fails the whole catalog even when it is
not requested. Unknown or concurrent requests are rejected.

Terraform uses ordinary typed object conversion: compatible values may be coerced
and unexpected attributes may be discarded. Review original declarations as well
as plan output; the input type is not a strict JSON schema. See
[drill notes](drills/README.md) for the synthetic example's scope.

## Blast-radius limits

[Guardrails](guardrails.tf) validate every drill against the chosen limits:

| Limit | Default | Fixed ceiling |
| --- | --- | --- |
| Target count | 1 | 3 |
| Population percentage | 25% | 25% |
| Duration | 120 seconds | 300 seconds |

Limits must be positive integers and may be tightened. Duration values must also
be positive integer seconds. The relevant population contains only declared
inventory entries with the same service and environment as the drill. Unrelated
services or environments cannot enlarge that denominator. Percentage checks use
integer cross-multiplication, so a fractional percentage above the cap is rejected
without rounding it down. A one-target drill needs at least four relevant targets
under the default percentage limit.

`drill_catalog` outputs deterministically ordered definitions, selected aliases,
population and target counts, percentage, duration, hypotheses, and references.
It retains the requested ID list and chosen guardrails, with `serial_only = true`
and `execution_enabled = false`. The limits apply per definition; selecting at
most one drill is a declaration constraint, not a live concurrency lock.

The catalog trusts declared inventory membership. Before any future executor
could use it, an operational system would need to reconcile live scope, enforce
serial admission and stopping conditions, validate rollback readiness, and obtain
its own execution authorization. An accepted plan neither authorizes nor performs
a drill, and it does not prove that a hypothesis, abort condition, or recovery
procedure works. This repository currently provides no such execution system.

## Fault templates and snapshot stop decisions

[Experiment templates](experiments.tf) bind each drill to exactly one
`fault_parameters` entry. Latency definitions require integer `latency_ms` from 1
to 500, dependency-unavailable definitions require integer `failure_percentage`
from 1 to 10, and instance-unavailable definitions use an empty parameter object.
Unused optional fields must be null. Unknown parameter entries, missing entries,
and parameters for the wrong kind reject the plan. Scope, target aliases, and
duration are inherited from the validated catalog.

Every `abort_reference` must resolve to a same-service, same-environment policy
in `stop_conditions`. Policies contain `service`, `environment`, and these limits:

| Policy field | Required range | Stop decision |
| --- | --- | --- |
| `max_error_rate_percent` | Greater than 0, at most 5 | Error rate at or above the limit |
| `max_p95_latency_ms` | Integer 1–2000 | p95 latency at or above the limit |
| `max_unavailable_targets` | Integer 1–3 | Unavailable count at or above the limit |
| `max_observation_age_seconds` | Integer 1–60 | Observation older than the limit |

The nonproduction example omits telemetry and evaluation time deliberately, so
its templates default to `stop_required = true`. To evaluate a synthetic healthy
snapshot as well:

```sh
terraform plan -refresh=false \
  -var-file=drills/nonproduction.tfvars.json \
  -var-file=drills/healthy-observations.tfvars.json
```

`observations` is a map keyed by drill ID. Each snapshot contains `service`,
`environment`, `observed_at`, `started_at`, `error_rate_percent`, `p95_latency_ms`,
`unavailable_targets`, `monitor_healthy`, and `operator_stop`. Metrics are
nonnegative, error rate is at most 100, and unavailable count is an integer.
Monitor and operator states must be explicit booleans. Times require RFC3339
with a known explicit offset; unknown `-00:00` offsets are rejected. Set
`evaluation_time` explicitly for reproducible decisions.

`experiment_templates` retains the fault parameters, explicit targets, duration,
rollback reference, policy, and snapshot used for each decision. Its
`stop_evaluation` reports every active reason in sorted order. Any reason requires
stopping: missing time or observation, wrong observation scope, unhealthy monitor,
operator stop, future or stale observation, a future start, an observation before
the start, a reached metric limit, or a reached duration deadline. Freshness
includes the oldest allowed instant; stopping begins at the duration deadline.
Invalid policies or malformed snapshots reject the plan rather than yielding a
healthy result. Consume only a successfully generated plan.

These are stateless local evaluations. A healthy snapshot does not enable
execution, authorize a fault, prove monitor wiring, or clear a previously latched
stop. A future executor would need to sample continuously, persist stop state,
enforce deadlines, stop injection, and coordinate a reviewed recovery procedure.
This repository currently evaluates supplied snapshots and emits declarations;
it does not implement a live safety loop or invoke the rollback reference.

## Verify a hypothesis from local metric windows

Use Python 3.10 or newer; the verifier uses only the standard library:

```sh
python3 -m verify.hypothesis \
  --policy drills/hypothesis-policy.json \
  --samples drills/hypothesis-samples.json
```

The synthetic example compares a one-minute baseline with a following one-minute
experiment window and prints a `supported` result. It does not run a drill, fetch
metrics, or enable execution. A report evaluates supplied evidence against a
declared numerical envelope; it does not prove causality, statistical stationarity,
a service-wide percentile, or the correctness of a live monitor.

The policy is an object containing exactly these fields:

| Field | Meaning |
| --- | --- |
| `id`, `service`, `environment` | Hypothesis identifier and nonproduction scope |
| `baseline`, `experiment` | Objects with `start` and `end` timestamps |
| `min_samples` | Required distinct observation instants per window; integer 2–10000 |
| `max_gap_seconds` | Positive largest permitted coverage gap, at most 86400 seconds |
| `limits` | The five numerical maxima below |

Each window includes its start and excludes its end, lasts at most 24 hours,
and has positive duration. The baseline must end at or before the experiment
starts. Coverage checks include gaps from the window start to the first sample,
between distinct sample times, and from the last sample to the window end.
A gap exactly at the permitted maximum passes. Different IDs at one instant do
not increase the distinct sample count.

`limits` contains exactly `max_error_rate_percent` (0–100), `max_p95_latency_ms`
(0–1000000), `max_unavailable_targets` (integer 0–10000),
`max_error_rate_increase_points` (0–100 percentage points), and
`max_latency_increase_ms` (0–1000000). Each metric's window maximum must be at or
below its absolute limit. Error-rate and latency maxima in the experiment may
exceed their respective baseline maxima only by the allowed increase. Comparing
peak samples avoids averaging an observed breach away; it does not recompute an
overall p95 from per-sample percentile values.

Samples are an array of objects with exactly `id`, `service`, `environment`,
`observed_at`, `error_rate_percent`, `p95_latency_ms`, `unavailable_targets`, and
`monitor_healthy`. IDs are stable nonempty printable text; service uses the same
canonical slug format as the catalog, and environment is sandbox or staging.
Error rate is 0–100, latency is 0–1000000 ms, unavailable count is an integer
0–10000, and monitor health is an explicit boolean. These records differ from the
single-snapshot Terraform observation schema; adapt source exports explicitly.

Times require seconds, a known UTC offset, and at most six fractional digits.
Text is trimmed; output times use UTC. Numbers must be finite, nonnegative JSON
numbers, not booleans or numeric strings, and representable with at most six
decimal places. Counts require JSON integers. Decimal comparisons avoid binary
float rounding at declared boundaries. Decimal quantities in the report are
strings to retain exact values; counts and decisions remain JSON integers and
booleans.

Exact normalized ID replays collapse. Conflicting IDs, conflicting metrics at
the same service/environment/time, duplicate JSON object keys, unexpected fields,
invalid ranges, and nonfinite values reject the entire input, including records
outside the selected scope or windows. Equal same-time records with distinct IDs
retain their identities but cannot inflate coverage. Reports expose source IDs,
coincident samples, excluded-scope/window counts, peak values, unhealthy monitors,
and failed limits with the sample IDs over each absolute limit.

| Result | Required evidence | CLI exit |
| --- | --- | --- |
| `supported` | Observable healthy baseline within absolute limits; observable experiment satisfying all absolute and increase limits | 0 |
| `contradicted` | Qualified baseline and observable experiment, with a hypothesis limit breached | 1 |
| `inconclusive` | Missing coverage, unhealthy monitoring, or baseline outside its envelope | 1 |
| Invalid input | Malformed policy or evidence; error on stderr with no report on stdout | 2 |

A valid inconclusive report retains any observed breaches; it never turns missing
evidence into a pass. Hypothesis maxima are inclusive, while stop policies
independently trip at their thresholds. Verification does not override a stop,
authorize execution, establish that an injection happened, or judge recovery.
Review source completeness, clock accuracy, policy choice, and incident context
before interpreting a supported result.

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
python -m mypy --strict verify tests
```

Tests plan in disposable local directories. They check the empty default,
synthetic definitions, production and cross-scope rejection, independent count/
percentage/duration limits, fixed ceilings, serial requests, fault parameter
bounds, policy binding, missing/unhealthy/stale telemetry, exact stop thresholds
and deadlines, timezone handling, hypothesis evidence coverage, decimal limits,
CLI outcomes, and resource-free output. CI runs Python 3.10 and 3.13, with a final
`ci-complete` check requiring the validation matrix to succeed. No cloud account
or Terraform apply is needed.

## Licence

[MIT](LICENSE).
