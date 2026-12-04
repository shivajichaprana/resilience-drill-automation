"""Coverage, baseline qualification, exact limits, evidence integrity and CLI outcomes."""

import copy
import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import pytest

from verify.hypothesis import verify

ROOT = Path(__file__).resolve().parents[1]
Data = dict[str, Any]


def evaluate(policy: object, rows: object) -> Data:
    return cast(Data, verify(policy, rows))


@pytest.fixture
def policy() -> Data:
    result: Data = json.loads((ROOT / "drills/hypothesis-policy.json").read_text())
    return result


@pytest.fixture
def rows() -> list[Data]:
    result: list[Data] = json.loads((ROOT / "drills/hypothesis-samples.json").read_text())
    return result


def test_complete_healthy_windows_support_the_declared_hypothesis(
    policy: Data, rows: list[Data]
) -> None:
    report = evaluate(policy, rows)
    assert report["status"] == "supported" and report["reasons"] == []
    assert report["execution_enabled"] is False
    assert report["baseline"]["distinct_instants"] == report["experiment"]["distinct_instants"] == 6
    assert report["baseline"]["max_gap_seconds"] == "10"
    assert report["input_count"] == 12
    assert all(check["passed"] is True for check in report["checks"])


def test_peak_breach_cannot_be_hidden_by_an_average(policy: Data, rows: list[Data]) -> None:
    rows[8]["p95_latency_ms"] = 501
    report = evaluate(policy, rows)
    assert report["status"] == "contradicted"
    assert report["experiment"]["worst"]["p95_latency_ms"] == "501"
    check = next(
        item
        for item in report["checks"]
        if item["kind"] == "absolute" and item["metric"] == "p95_latency_ms"
    )
    assert check["sample_ids_over_limit"] == ["experiment-2"]


def test_unqualified_baseline_is_inconclusive_and_retains_observed_breaches(
    policy: Data, rows: list[Data]
) -> None:
    rows[0]["error_rate_percent"] = 2
    rows[6]["p95_latency_ms"] = 501
    report = evaluate(policy, rows)
    assert report["status"] == "inconclusive"
    assert "baseline_limits_breached" in report["reasons"]
    assert report["baseline_breached_metrics"] == ["error_rate_percent"]
    assert any(check["passed"] is False for check in report["checks"])


@pytest.mark.parametrize("phase,index", [("baseline", 0), ("experiment", 6)])
def test_unhealthy_monitor_cannot_support_a_hypothesis(
    policy: Data, rows: list[Data], phase: str, index: int
) -> None:
    rows[index]["monitor_healthy"] = False
    report = evaluate(policy, rows)
    assert report["status"] == "inconclusive"
    assert phase + "_monitor_unhealthy" in report["reasons"]
    assert report[phase]["unhealthy_sample_ids"] == [rows[index]["id"]]


def test_missing_phase_is_inconclusive(policy: Data, rows: list[Data]) -> None:
    report = evaluate(policy, rows[6:])
    assert report["status"] == "inconclusive"
    assert "baseline_no_samples" in report["reasons"]
    assert all(
        check["passed"] is None for check in report["checks"] if check["kind"] == "peak_increase"
    )


def test_different_ids_at_one_instant_do_not_inflate_coverage(
    policy: Data, rows: list[Data]
) -> None:
    report = evaluate(
        policy, [*rows[:6], rows[6], {**rows[6], "id": "copy-a"}, {**rows[6], "id": "copy-b"}]
    )
    assert report["status"] == "inconclusive"
    assert report["experiment"]["sample_count"] == 3
    assert report["experiment"]["distinct_instants"] == 1
    assert report["experiment"]["coincident_samples"] == 2


def test_normalized_replays_are_deduplicated_without_mutating_inputs(
    policy: Data, rows: list[Data]
) -> None:
    original = copy.deepcopy(rows)
    replay = {
        **rows[0],
        "observed_at": "2026-01-02T15:30:00+05:30",
        "service": " example-api ",
        "error_rate_percent": Decimal("0.1000000"),
    }
    report = evaluate(policy, [*rows, replay])
    assert report["status"] == "supported" and report["duplicates_removed"] == 1
    assert report["input_count"] == 13
    assert rows == original
    assert evaluate(policy, [*rows, replay]) == evaluate(policy, [replay, *reversed(rows)])


def test_conflicting_id_outside_scope_rejects_all_evidence(policy: Data, rows: list[Data]) -> None:
    with pytest.raises(ValueError, match="Conflicting samples"):
        evaluate(policy, [*rows, {**rows[0], "service": "other-api"}])


def test_conflicting_same_instant_rejects_evidence_even_outside_windows(
    policy: Data, rows: list[Data]
) -> None:
    outside = {**rows[0], "id": "outside-a", "observed_at": "2026-01-01T00:00:00Z"}
    with pytest.raises(ValueError, match="scope and timestamp"):
        evaluate(policy, [*rows, outside, {**outside, "id": "outside-b", "p95_latency_ms": 200}])


@pytest.mark.parametrize(
    "observed,status,increase", [(0.4, "supported", "0.1"), (0.400001, "contradicted", "0.100001")]
)
def test_decimal_peak_increase_has_no_binary_float_boundary_error(
    policy: Data,
    rows: list[Data],
    observed: float,
    status: str,
    increase: str,
) -> None:
    for row in rows[:6]:
        row["error_rate_percent"] = 0.3
    for row in rows[6:]:
        row["error_rate_percent"] = observed
    policy["limits"]["max_error_rate_increase_points"] = 0.1
    report = evaluate(policy, rows)
    assert report["status"] == status
    check = next(
        item
        for item in report["checks"]
        if item["kind"] == "peak_increase" and item["metric"] == "error_rate_percent"
    )
    assert check["observed"] == increase


def test_zero_baseline_uses_absolute_increase_instead_of_division(
    policy: Data, rows: list[Data]
) -> None:
    for row in rows[:6]:
        row["error_rate_percent"] = 0
    for row in rows[6:]:
        row["error_rate_percent"] = 0.000001
    policy["limits"]["max_error_rate_increase_points"] = 0
    assert evaluate(policy, rows)["status"] == "contradicted"


def test_declared_maxima_are_inclusive(policy: Data, rows: list[Data]) -> None:
    for row in rows:
        row.update(error_rate_percent=1, p95_latency_ms=500)
    policy["limits"].update(max_error_rate_increase_points=0, max_latency_increase_ms=0)
    assert evaluate(policy, rows)["status"] == "supported"


@pytest.mark.parametrize("phase,offset", [("baseline", 0), ("experiment", 6)])
@pytest.mark.parametrize("indices", [[0, 1], [2], [5]])
def test_leading_internal_and_trailing_gaps_are_all_checked(
    policy: Data,
    rows: list[Data],
    phase: str,
    offset: int,
    indices: list[int],
) -> None:
    remove = {offset + index for index in indices}
    report = evaluate(policy, [row for index, row in enumerate(rows) if index not in remove])
    assert report["status"] == "inconclusive" and phase + "_gap_limit" in report["reasons"]


def test_exact_edge_gap_passes_but_one_microsecond_over_does_not(
    policy: Data, rows: list[Data]
) -> None:
    assert evaluate(policy, rows[1:])["status"] == "supported"
    rows[1]["observed_at"] = "2026-01-02T10:00:10.000001Z"
    assert evaluate(policy, rows)["status"] == "inconclusive"


def test_half_open_windows_and_accounting_preserve_every_unique_input(
    policy: Data, rows: list[Data]
) -> None:
    extras = [
        {**rows[0], "id": "before", "observed_at": "2026-01-02T09:59:59.999999Z"},
        {**rows[0], "id": "at-start"},
        {**rows[6], "id": "at-join"},
        {**rows[-1], "id": "at-end", "observed_at": "2026-01-02T10:02:00Z"},
        {**rows[0], "id": "other-env", "environment": "staging"},
    ]
    report = evaluate(policy, [*rows, *extras])
    assert report["status"] == "supported"
    assert report["outside_windows_count"] == 2 and report["other_scope_count"] == 1
    assert "at-join" not in report["baseline"]["sample_ids"]
    assert "at-join" in report["experiment"]["sample_ids"]
    assert report["baseline"]["sample_count"] == report["experiment"]["sample_count"] == 7
    assert report["input_count"] == (
        report["duplicates_removed"]
        + report["other_scope_count"]
        + report["outside_windows_count"]
        + report["baseline"]["sample_count"]
        + report["experiment"]["sample_count"]
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("min_samples", 1),
        ("min_samples", True),
        ("min_samples", 3.0),
        ("max_gap_seconds", 0),
        ("max_gap_seconds", -1),
        ("max_gap_seconds", "10"),
        ("environment", "production"),
        ("extra", "field"),
        ("baseline", {"start": "2026-01-02T10:00:00Z", "end": "2026-01-02T10:01:01Z"}),
        ("baseline", {"start": "2026-01-02T10:00:00Z", "end": "2026-01-02T10:00:00Z"}),
        ("baseline", {"start": "2025-12-31T10:00:00Z", "end": "2026-01-02T10:00:00Z"}),
    ],
)
def test_invalid_policy_is_rejected(
    policy: Data, rows: list[Data], field: str, value: object
) -> None:
    policy[field] = value
    with pytest.raises(ValueError):
        evaluate(policy, rows)


@pytest.mark.parametrize(
    "field,value",
    [
        ("id", ""),
        ("service", "*"),
        ("environment", "production"),
        ("extra", 1),
        ("error_rate_percent", True),
        ("error_rate_percent", float("nan")),
        ("error_rate_percent", float("inf")),
        ("error_rate_percent", "0.1"),
        ("error_rate_percent", 101),
        ("error_rate_percent", -1),
        ("error_rate_percent", 0.0000001),
        ("p95_latency_ms", 10**400),
        ("unavailable_targets", 2.0),
        ("unavailable_targets", True),
        ("monitor_healthy", 1),
        ("observed_at", "2026-01-02T10:00:00"),
        ("observed_at", "2026-01-02T10:00:00-00:00"),
        ("observed_at", "0001-01-01T00:00:00+01:00"),
    ],
)
def test_malformed_samples_are_rejected(
    policy: Data, rows: list[Data], field: str, value: object
) -> None:
    rows[0][field] = value
    with pytest.raises(ValueError):
        evaluate(policy, rows)


def test_cli_separates_valid_failure_inconclusive_and_invalid_input(
    tmp_path: Path,
    policy: Data,
    rows: list[Data],
) -> None:
    policy_path, samples_path = tmp_path / "policy.json", tmp_path / "samples.json"
    policy_path.write_text(json.dumps(policy))
    samples_path.write_text(json.dumps(rows))
    command = [
        sys.executable,
        "-m",
        "verify.hypothesis",
        "--policy",
        str(policy_path),
        "--samples",
        str(samples_path),
    ]
    good = subprocess.run(command, capture_output=True, text=True, check=True)
    assert json.loads(good.stdout) == evaluate(policy, rows)
    rows[6]["p95_latency_ms"] = 501
    samples_path.write_text(json.dumps(rows))
    failed = subprocess.run(command, capture_output=True, text=True, check=False)
    assert failed.returncode == 1 and json.loads(failed.stdout)["status"] == "contradicted"
    samples_path.write_text("[]")
    missing = subprocess.run(command, capture_output=True, text=True, check=False)
    assert missing.returncode == 1 and json.loads(missing.stdout)["status"] == "inconclusive"
    for malformed in ('[{"id":"one","id":"two"}]', "[NaN]", "{bad"):
        samples_path.write_text(malformed)
        invalid = subprocess.run(command, capture_output=True, text=True, check=False)
        assert invalid.returncode == 2 and invalid.stdout == ""
        assert "Cannot verify hypothesis" in invalid.stderr
