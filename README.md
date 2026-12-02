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
non-surrounding-whitespace characters and at most 512 characters total.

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
python -m mypy --strict tests
```

Tests plan in disposable local directories. They check the empty default,
synthetic definitions, production and cross-scope rejection, independent count/
percentage/duration limits, fixed ceilings, serial requests, and resource-free
output. CI runs Python 3.10 and 3.13, with a final
`ci-complete` check requiring the validation matrix to succeed. No cloud account
or Terraform apply is needed.

## Licence

[MIT](LICENSE).
