"""Verify a declared hypothesis against complete local baseline and experiment windows."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from verify.steady_state import (
    METRICS,
    Window,
    decimal_text,
    fields,
    integer,
    load_json,
    number,
    samples,
    scope,
    summarize,
    text,
)


@dataclass(frozen=True)
class Policy:
    id: str
    service: str
    environment: str
    baseline: Window
    experiment: Window
    min_samples: int
    max_gap: Decimal
    limits: dict[str, Decimal]
    increases: dict[str, Decimal]

    @classmethod
    def parse(cls, value: object) -> Policy:
        row = fields(
            value,
            {
                "id",
                "service",
                "environment",
                "baseline",
                "experiment",
                "min_samples",
                "max_gap_seconds",
                "limits",
            },
        )
        limits = fields(
            row["limits"],
            {
                "max_error_rate_percent",
                "max_p95_latency_ms",
                "max_unavailable_targets",
                "max_error_rate_increase_points",
                "max_latency_increase_ms",
            },
        )
        service, environment = scope(row["service"], row["environment"])
        baseline, experiment = Window.parse(row["baseline"]), Window.parse(row["experiment"])
        gap = number(row["max_gap_seconds"], 86400)
        if baseline.end > experiment.start:
            raise ValueError("Baseline must finish before the experiment window begins.")
        if gap <= 0:
            raise ValueError("Maximum observation gap must be positive.")
        return cls(
            text(row["id"]),
            service,
            environment,
            baseline,
            experiment,
            integer(row["min_samples"], 2),
            gap,
            {
                "error_rate_percent": number(limits["max_error_rate_percent"], 100),
                "p95_latency_ms": number(limits["max_p95_latency_ms"]),
                "unavailable_targets": Decimal(integer(limits["max_unavailable_targets"])),
            },
            {
                "error_rate_percent": number(limits["max_error_rate_increase_points"], 100),
                "p95_latency_ms": number(limits["max_latency_increase_ms"]),
            },
        )


def verify(policy_source: object, sample_source: object) -> dict[str, object]:
    policy = Policy.parse(policy_source)
    rows, duplicates = samples(sample_source)
    matching = [
        sample
        for sample in rows
        if (sample.service, sample.environment) == (policy.service, policy.environment)
    ]
    baseline = summarize(matching, policy.baseline, policy.min_samples, policy.max_gap)
    experiment = summarize(matching, policy.experiment, policy.min_samples, policy.max_gap)
    baseline_breaches = [
        metric
        for metric in METRICS
        if metric in baseline.worst and baseline.worst[metric] > policy.limits[metric]
    ]
    reasons = ["baseline_" + issue for issue in baseline.issues]
    reasons.extend("experiment_" + issue for issue in experiment.issues)
    if baseline_breaches:
        reasons.append("baseline_limits_breached")
    checks = []
    for metric in METRICS:
        observed = experiment.worst.get(metric)
        checks.append(
            {
                "metric": metric,
                "kind": "absolute",
                "limit": decimal_text(policy.limits[metric]),
                "observed": None if observed is None else decimal_text(observed),
                "passed": None if observed is None else observed <= policy.limits[metric],
                "sample_ids_over_limit": [
                    sample.id
                    for sample in experiment.rows
                    if sample.metrics[METRICS.index(metric)] > policy.limits[metric]
                ],
            }
        )
    for metric, limit in policy.increases.items():
        increase = (
            experiment.worst[metric] - baseline.worst[metric]
            if metric in experiment.worst and metric in baseline.worst
            else None
        )
        checks.append(
            {
                "metric": metric,
                "kind": "peak_increase",
                "limit": decimal_text(limit),
                "observed": None if increase is None else decimal_text(increase),
                "passed": None if increase is None else increase <= limit,
            }
        )
    if reasons:
        status = "inconclusive"
    elif all(check["passed"] is True for check in checks):
        status = "supported"
    else:
        status = "contradicted"
        reasons.append("hypothesis_limits_breached")
    return {
        "hypothesis_id": policy.id,
        "service": policy.service,
        "environment": policy.environment,
        "status": status,
        "reasons": reasons,
        "checks": checks,
        "baseline_breached_metrics": baseline_breaches,
        "baseline": baseline.report(policy.baseline),
        "experiment": experiment.report(policy.experiment),
        "min_samples": policy.min_samples,
        "max_gap_seconds": decimal_text(policy.max_gap),
        "input_count": len(rows) + duplicates,
        "duplicates_removed": duplicates,
        "other_scope_count": len(rows) - len(matching),
        "outside_windows_count": len(matching) - len(baseline.rows) - len(experiment.rows),
        "execution_enabled": False,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", required=True, type=Path)
    parser.add_argument("--samples", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        result = verify(load_json(args.policy), load_json(args.samples))
    except (OSError, ValueError, ArithmeticError, RecursionError) as exc:
        print(f"Cannot verify hypothesis: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return 0 if result["status"] == "supported" else 1


if __name__ == "__main__":
    raise SystemExit(main())
