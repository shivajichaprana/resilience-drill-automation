# Validation strategy

Run the full suite with `python -m pytest -q --strict-config --strict-markers`.
Use the pinned tools in `requirements-dev.txt` and Terraform 1.5.7. All inputs are
synthetic and all Terraform plans use disposable directories without providers,
resources, a remote backend, refresh, or apply.

| Area | Test type | Coverage target and example |
| --- | --- | --- |
| Catalog guardrails | Terraform integration | Scope, population, count, duration and serial requests; an unrequested recovery proposal cannot bypass the catalog's 25% cap |
| Fault stop decisions | Terraform integration | Missing/stale telemetry, operator stop and inclusive trip thresholds; supported metric windows cannot clear a snapshot stop |
| Hypothesis evidence | Python unit and CLI | Every absolute/increase limit, baseline qualification and coverage; tighter sample counts yield inconclusive evidence rather than a successful hypothesis |
| Recovery model | Python unit and CLI | Admission, failover, verification, mandatory cleanup and independent budgets; failed recovery plus missing cleanup remains unresolved |
| Public interfaces | Contract tests | Every Terraform recovery definition retains catalog scope/targets/reference and parses as a simulator input; defaults contain no recovery proposals |

The existing suites cover individual rejection and boundary cases. Contract and
limit tests add interactions across those boundaries and cover malformed nested
limits. Reports must preserve their authority: an accepted declaration, supported
hypothesis, or synthetic recovery success never enables execution. No suite
claims that a real fault, failover, backup restoration, monitor, or rollback works.
CI additionally runs the documented local CLI and Terraform examples on synthetic
inputs, with `ci-complete` requiring both the test matrix and example job.
