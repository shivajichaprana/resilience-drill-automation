"""Tightened evidence requirements must not convert an unsupported result into a pass."""

import copy
import json
from pathlib import Path
from typing import Any, cast

import pytest

from verify.hypothesis import verify

ROOT = Path(__file__).resolve().parents[1]
Data = dict[str, Any]


@pytest.fixture
def evidence() -> tuple[Data, list[Data]]:
    return (
        json.loads((ROOT / "drills/hypothesis-policy.json").read_text()),
        json.loads((ROOT / "drills/hypothesis-samples.json").read_text()),
    )


@pytest.mark.parametrize(
    "limit,tighter,metric,kind",
    [
        ("max_error_rate_percent", 0.15, "error_rate_percent", "absolute"),
        ("max_p95_latency_ms", 125, "p95_latency_ms", "absolute"),
        ("max_unavailable_targets", 0, "unavailable_targets", "absolute"),
        ("max_error_rate_increase_points", 0.05, "error_rate_percent", "peak_increase"),
        ("max_latency_increase_ms", 25, "p95_latency_ms", "peak_increase"),
    ],
)
def test_tightening_each_limit_preserves_evidence_and_exposes_its_breach(
    evidence: tuple[Data, list[Data]],
    limit: str,
    tighter: float,
    metric: str,
    kind: str,
) -> None:
    policy, rows = evidence
    policy["limits"]["max_unavailable_targets"] = 1
    for row in rows[6:]:
        row["unavailable_targets"] = 1
    assert verify(policy, rows)["status"] == "supported"
    before = copy.deepcopy(rows)
    policy["limits"][limit] = tighter
    report = cast(Data, verify(policy, rows))
    assert report["status"] == "contradicted"
    check = next(
        item for item in report["checks"] if item["metric"] == metric and item["kind"] == kind
    )
    assert check["passed"] is False
    assert report["baseline_breached_metrics"] == []
    assert rows == before and report["input_count"] == 12


@pytest.mark.parametrize("field,value", [("min_samples", 7), ("max_gap_seconds", 9)])
def test_tighter_coverage_requires_more_evidence_not_a_negative_hypothesis(
    evidence: tuple[Data, list[Data]],
    field: str,
    value: int,
) -> None:
    policy, rows = evidence
    assert verify(policy, rows)["status"] == "supported"
    policy[field] = value
    report = cast(Data, verify(policy, rows))
    assert report["status"] == "inconclusive"
    assert all(item["passed"] is True for item in report["checks"])
    assert report["reasons"]


@pytest.mark.parametrize(
    "limit,value",
    [
        ("max_error_rate_percent", float("nan")),
        ("max_error_rate_percent", float("inf")),
        ("max_error_rate_percent", True),
        ("max_error_rate_percent", "1"),
        ("max_p95_latency_ms", -1),
        ("max_p95_latency_ms", 1_000_001),
        ("max_unavailable_targets", 0.5),
        ("max_unavailable_targets", True),
        ("max_error_rate_increase_points", 0.0000001),
        ("max_latency_increase_ms", 10**400),
    ],
)
def test_bad_nested_limits_are_rejected_before_producing_a_report(
    evidence: tuple[Data, list[Data]],
    limit: str,
    value: object,
) -> None:
    policy, rows = evidence
    policy["limits"][limit] = value
    with pytest.raises(ValueError):
        verify(policy, rows)


def test_bad_samples_in_another_scope_are_still_invalid(evidence: tuple[Data, list[Data]]) -> None:
    policy, rows = evidence
    rows.append(
        {**rows[0], "id": "other-invalid", "service": "other-api", "monitor_healthy": "true"}
    )
    with pytest.raises(ValueError, match="explicit boolean"):
        verify(policy, rows)
