"""Simulate one nonproduction cross-region recovery exercise using local JSON only."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from recovery.rollback import Budget, Outcome, rollback
from verify.steady_state import SLUG, fields, integer, load_json, scope

STEPS = {"preflight", "failover", "verify_recovery", "rollback", "verify_rollback"}


def slug(value: object) -> str:
    if not isinstance(value, str) or SLUG.fullmatch(value) is None:
        raise ValueError("Identifiers and region aliases must be canonical slugs.")
    return value


@dataclass(frozen=True)
class Plan:
    drill_id: str
    service: str
    environment: str
    targets: tuple[str, ...]
    source_region: str
    recovery_region: str
    duration_seconds: int
    recovery_timeout_seconds: int
    rollback_timeout_seconds: int
    rollback_reference: str

    @classmethod
    def parse(cls, value: object) -> Plan:
        row = fields(
            value,
            {
                "drill_id",
                "service",
                "environment",
                "targets",
                "source_region",
                "recovery_region",
                "duration_seconds",
                "recovery_timeout_seconds",
                "rollback_timeout_seconds",
                "rollback_reference",
                "mode",
                "execution_enabled",
            },
        )
        if row["execution_enabled"] is not False or row["mode"] != "simulation_only":
            raise ValueError(
                "Recovery plans must explicitly disable execution and use simulation_only."
            )
        service, environment = scope(row["service"], row["environment"])
        # Scope parsing trims text elsewhere; recovery inputs require canonical source values.
        if (service, environment) != (row["service"], row["environment"]):
            raise ValueError("Recovery scope must be canonical without surrounding whitespace.")
        targets_source = row["targets"]
        if not isinstance(targets_source, list) or not 1 <= len(targets_source) <= 3:
            raise ValueError("Recovery requires one to three explicit target aliases.")
        targets = tuple(slug(target) for target in targets_source)
        if len(set(targets)) != len(targets):
            raise ValueError("Recovery target aliases must be unique.")
        source_region, recovery_region = slug(row["source_region"]), slug(row["recovery_region"])
        if source_region == recovery_region:
            raise ValueError("Source and recovery region aliases must differ.")
        duration = integer(row["duration_seconds"], 1, 300)
        recovery_timeout = integer(row["recovery_timeout_seconds"], 1, duration)
        return cls(
            slug(row["drill_id"]),
            service,
            environment,
            targets,
            source_region,
            recovery_region,
            duration,
            recovery_timeout,
            integer(row["rollback_timeout_seconds"], 1, 300),
            slug(row["rollback_reference"]),
        )


def simulate(plan_source: object, scenario_source: object) -> dict[str, object]:
    """Replay a synthetic scenario; returning success never authorizes an operation."""
    plan = Plan.parse(plan_source)
    if not isinstance(scenario_source, dict) or not scenario_source.keys() <= STEPS:
        raise ValueError("Scenario must be an object containing only known checkpoints.")
    # Parse even unused outcomes: malformed evidence must not disappear behind a branch.
    outcomes = {step: Outcome.parse(value) for step, value in scenario_source.items()}
    budget = Budget(plan.recovery_timeout_seconds)
    trace = [budget.checkpoint("preflight", outcomes.get("preflight"))]
    attempted = trace[-1]["status"] == "success"
    recovered = False
    restored: bool | None = None
    if attempted:
        trace.append(budget.checkpoint("failover", outcomes.get("failover")))
        if trace[-1]["status"] == "success":
            trace.append(budget.checkpoint("verify_recovery", outcomes.get("verify_recovery")))
            recovered = trace[-1]["status"] == "success"
        # A possible partial failover requires rollback even on failure, stop, timeout or silence.
        restored, cleanup = rollback(outcomes, plan.rollback_timeout_seconds)
        trace.extend(cleanup)
        if not restored:
            status = "rollback_unverified"
        else:
            status = "recovered_and_restored" if recovered else "aborted_and_restored"
    else:
        status = "blocked"
    used = {str(event["step"]) for event in trace}
    return {
        "drill_id": plan.drill_id,
        "service": plan.service,
        "environment": plan.environment,
        "targets": sorted(plan.targets),
        "source_region": plan.source_region,
        "recovery_region": plan.recovery_region,
        "rollback_reference": plan.rollback_reference,
        "status": status,
        "mode": "simulation_only",
        "execution_enabled": False,
        "serial_only": True,
        "modeled_failover_attempted": attempted,
        "modeled_recovery_verified": recovered,
        "modeled_rollback_verified": restored,
        "manual_review_required": status != "recovered_and_restored",
        "trace": trace,
        "unused_scenario_steps": sorted(outcomes.keys() - used),
        "recovery_timeout_seconds": plan.recovery_timeout_seconds,
        "rollback_timeout_seconds": plan.rollback_timeout_seconds,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--scenario", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        result = simulate(load_json(args.plan), load_json(args.scenario))
    except (OSError, ValueError, ArithmeticError, RecursionError) as exc:
        print(f"Cannot simulate recovery: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return 0 if result["status"] == "recovered_and_restored" else 1


if __name__ == "__main__":
    raise SystemExit(main())
