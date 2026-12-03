"""Fault bounds and fail-closed snapshot stopping are verified without an executor."""

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
Plan = Callable[[dict[str, object]], subprocess.CompletedProcess[str]]
Catalog = dict[str, Any]


@pytest.fixture
def experiment() -> Catalog:
    data: Catalog = json.loads((ROOT / "drills/nonproduction.tfvars.json").read_text())
    data.update(json.loads((ROOT / "drills/healthy-observations.tfvars.json").read_text()))
    return data


def templates(run_plan: Plan, terraform_project: Path, values: Catalog) -> dict[str, Catalog]:
    result = run_plan(values)
    assert result.returncode == 0, result.stderr
    shown = subprocess.run(
        ["terraform", "show", "-json", "proposal.tfplan"],
        cwd=terraform_project,
        capture_output=True,
        text=True,
        check=True,
    )
    document = json.loads(shown.stdout)
    assert not document.get("resource_changes")
    assert not document["configuration"].get("provider_config")
    rows = document["planned_values"]["outputs"]["experiment_templates"]["value"]
    assert all(
        row["execution_enabled"] is False and row["mode"] == "declaration_only" for row in rows
    )
    return {row["id"]: row for row in rows}


def decision(run_plan: Plan, terraform_project: Path, values: Catalog) -> Catalog:
    result: Catalog = templates(run_plan, terraform_project, values)["sandbox-latency"][
        "stop_evaluation"
    ]
    return result


def test_templates_preserve_bounded_targets_parameters_and_stop_contract(
    run_plan: Plan,
    terraform_project: Path,
    experiment: Catalog,
) -> None:
    result = templates(run_plan, terraform_project, experiment)
    latency, dependency = result["sandbox-latency"], result["staging-dependency"]
    assert latency["targets"] == ["sandbox-api-1"] and latency["duration_seconds"] == 60
    assert latency["parameters"] == {"latency_ms": 100, "failure_percentage": None}
    assert dependency["parameters"] == {"latency_ms": None, "failure_percentage": 5}
    assert latency["requested"] is True and dependency["requested"] is False
    assert latency["stop_logic"] == "any_condition"
    assert latency["stop_policy_id"] == "example-latency-stop"
    assert latency["rollback_reference"] == "example-restore-latency"
    assert all(row["stop_evaluation"]["stop_required"] is False for row in result.values())
    assert all(row["stop_evaluation"]["reasons"] == [] for row in result.values())


def test_missing_snapshot_and_evaluation_time_default_to_stop(
    run_plan: Plan,
    terraform_project: Path,
    experiment: Catalog,
) -> None:
    del experiment["observations"]
    del experiment["evaluation_time"]
    result = templates(run_plan, terraform_project, experiment)
    assert all(row["stop_evaluation"]["stop_required"] is True for row in result.values())
    assert all(
        row["stop_evaluation"]["reasons"] == ["evaluation_time_missing", "observation_missing"]
        for row in result.values()
    )


@pytest.mark.parametrize("missing", ["observations", "evaluation_time"])
def test_each_missing_input_stops_even_when_other_data_is_healthy(
    run_plan: Plan,
    terraform_project: Path,
    experiment: Catalog,
    missing: str,
) -> None:
    del experiment[missing]
    report = decision(run_plan, terraform_project, experiment)
    assert report["stop_required"] is True
    expected = "observation_missing" if missing == "observations" else "evaluation_time_missing"
    assert report["reasons"] == [expected]


@pytest.mark.parametrize(
    "field,value,reason",
    [
        ("error_rate_percent", 1, "error_rate_limit"),
        ("p95_latency_ms", 500, "latency_limit"),
        ("unavailable_targets", 2, "unavailability_limit"),
        ("operator_stop", True, "operator_stop"),
        ("monitor_healthy", False, "monitor_unhealthy"),
        ("service", "other-api", "observation_scope_mismatch"),
        ("environment", "staging", "observation_scope_mismatch"),
    ],
)
def test_any_single_threshold_or_stop_signal_requires_stop(
    run_plan: Plan,
    terraform_project: Path,
    experiment: Catalog,
    field: str,
    value: object,
    reason: str,
) -> None:
    experiment["observations"]["sandbox-latency"][field] = value
    result = templates(run_plan, terraform_project, experiment)
    report = result["sandbox-latency"]["stop_evaluation"]
    assert report["stop_required"] is True and report["reasons"] == [reason]
    assert result["staging-dependency"]["stop_evaluation"]["stop_required"] is False


def test_below_thresholds_remain_healthy_without_enabling_execution(
    run_plan: Plan,
    terraform_project: Path,
    experiment: Catalog,
) -> None:
    experiment["observations"]["sandbox-latency"].update(
        error_rate_percent=0.999,
        p95_latency_ms=499.999,
        unavailable_targets=1,
    )
    report = decision(run_plan, terraform_project, experiment)
    assert report["stop_required"] is False and report["reasons"] == []


@pytest.mark.parametrize(
    "observed,expected",
    [
        ("2026-01-02T09:59:50Z", []),
        ("2026-01-02T09:59:49.999999Z", ["observation_stale"]),
        ("2026-01-02T10:00:20.000001Z", ["observation_future"]),
    ],
)
def test_freshness_is_inclusive_and_future_telemetry_stops(
    run_plan: Plan,
    terraform_project: Path,
    experiment: Catalog,
    observed: str,
    expected: list[str],
) -> None:
    experiment["observations"]["sandbox-latency"].update(
        observed_at=observed,
        started_at="2026-01-02T09:59:45Z",
    )
    report = decision(run_plan, terraform_project, experiment)
    assert report["stop_required"] == bool(expected) and report["reasons"] == expected


@pytest.mark.parametrize(
    "instant,expected",
    [
        ("2026-01-02T10:00:59.999999Z", []),
        ("2026-01-02T10:01:00Z", ["duration_limit"]),
        ("2026-01-02T15:31:00+05:30", ["duration_limit"]),
    ],
)
def test_duration_stops_at_deadline_after_utc_normalization(
    run_plan: Plan,
    terraform_project: Path,
    experiment: Catalog,
    instant: str,
    expected: list[str],
) -> None:
    experiment["evaluation_time"] = instant
    experiment["observations"]["sandbox-latency"]["observed_at"] = instant
    report = decision(run_plan, terraform_project, experiment)
    assert report["stop_required"] == bool(expected) and report["reasons"] == expected


def test_observation_before_start_and_future_start_cannot_look_healthy(
    run_plan: Plan,
    terraform_project: Path,
    experiment: Catalog,
) -> None:
    experiment["observations"]["sandbox-latency"]["started_at"] = "2026-01-02T10:00:21Z"
    report = decision(run_plan, terraform_project, experiment)
    assert report["stop_required"] is True
    assert report["reasons"] == ["observation_before_start", "start_time_future"]


def test_all_independent_stop_reasons_are_retained_in_stable_order(
    run_plan: Plan,
    terraform_project: Path,
    experiment: Catalog,
) -> None:
    experiment["observations"]["sandbox-latency"].update(
        operator_stop=True,
        monitor_healthy=False,
        error_rate_percent=2,
        p95_latency_ms=501,
        unavailable_targets=3,
    )
    report = decision(run_plan, terraform_project, experiment)
    assert report["reasons"] == [
        "error_rate_limit",
        "latency_limit",
        "monitor_unhealthy",
        "operator_stop",
        "unavailability_limit",
    ]


@pytest.mark.parametrize(
    "drill,parameters",
    [
        ("sandbox-latency", {"latency_ms": 1}),
        ("sandbox-latency", {"latency_ms": 500}),
        ("staging-dependency", {"failure_percentage": 1}),
        ("staging-dependency", {"failure_percentage": 10}),
    ],
)
def test_exact_parameter_bounds_are_accepted(
    run_plan: Plan,
    terraform_project: Path,
    experiment: Catalog,
    drill: str,
    parameters: dict[str, int],
) -> None:
    experiment["fault_parameters"][drill] = parameters
    assert templates(run_plan, terraform_project, experiment)[drill]["execution_enabled"] is False


@pytest.mark.parametrize(
    "drill,parameters",
    [
        ("sandbox-latency", {"latency_ms": 0}),
        ("sandbox-latency", {"latency_ms": 501}),
        ("sandbox-latency", {"latency_ms": 1.5}),
        ("staging-dependency", {"failure_percentage": 0}),
        ("staging-dependency", {"failure_percentage": 11}),
        ("staging-dependency", {"failure_percentage": 1.5}),
    ],
)
def test_out_of_range_or_fractional_parameters_are_rejected(
    run_plan: Plan,
    experiment: Catalog,
    drill: str,
    parameters: dict[str, float],
) -> None:
    experiment["fault_parameters"][drill] = parameters
    result = run_plan(experiment)
    assert result.returncode != 0 and "Fault parameters require" in result.stderr


@pytest.mark.parametrize("problem", ["missing", "extra", "wrong-kind", "unrequested"])
def test_parameter_bindings_are_complete_and_kind_specific(
    run_plan: Plan,
    experiment: Catalog,
    problem: str,
) -> None:
    if problem == "missing":
        del experiment["fault_parameters"]["sandbox-latency"]
    elif problem == "extra":
        experiment["fault_parameters"]["unused"] = {"latency_ms": 100}
    elif problem == "wrong-kind":
        experiment["fault_parameters"]["sandbox-latency"] = {"failure_percentage": 5}
    else:
        experiment["fault_parameters"]["staging-dependency"] = {}
    result = run_plan(experiment)
    assert result.returncode != 0 and "matching fault parameter entry" in result.stderr


def test_instance_template_uses_explicit_targets_without_extra_parameters(
    run_plan: Plan,
    terraform_project: Path,
    experiment: Catalog,
) -> None:
    experiment["drills"]["sandbox-latency"]["kind"] = "instance_unavailable"
    experiment["fault_parameters"]["sandbox-latency"] = {}
    row = templates(run_plan, terraform_project, experiment)["sandbox-latency"]
    assert row["kind"] == "instance_unavailable" and row["targets"] == ["sandbox-api-1"]
    assert row["parameters"] == {"latency_ms": None, "failure_percentage": None}


@pytest.mark.parametrize(
    "field,value",
    [
        ("max_error_rate_percent", 0),
        ("max_error_rate_percent", 5.1),
        ("max_p95_latency_ms", 0),
        ("max_p95_latency_ms", 2001),
        ("max_p95_latency_ms", 1.5),
        ("max_unavailable_targets", 0),
        ("max_unavailable_targets", 4),
        ("max_unavailable_targets", 1.5),
        ("max_observation_age_seconds", 0),
        ("max_observation_age_seconds", 61),
        ("max_observation_age_seconds", 1.5),
    ],
)
def test_stop_policy_limits_cannot_be_disabled_or_relaxed_beyond_ceiling(
    run_plan: Plan,
    experiment: Catalog,
    field: str,
    value: object,
) -> None:
    experiment["stop_conditions"]["example-latency-stop"][field] = value
    result = run_plan(experiment)
    assert result.returncode != 0 and "Stop policies require" in result.stderr


@pytest.mark.parametrize("problem", ["missing", "service", "environment", "unrequested"])
def test_all_abort_references_resolve_to_the_correct_scope(
    run_plan: Plan, experiment: Catalog, problem: str
) -> None:
    if problem == "missing":
        del experiment["stop_conditions"]["example-latency-stop"]
    elif problem == "service":
        experiment["stop_conditions"]["example-latency-stop"]["service"] = "other-api"
    elif problem == "environment":
        experiment["stop_conditions"]["example-latency-stop"]["environment"] = "staging"
    else:
        del experiment["stop_conditions"]["example-error-rate-stop"]
    result = run_plan(experiment)
    assert result.returncode != 0 and "abort_reference must resolve" in result.stderr


@pytest.mark.parametrize(
    "field,value",
    [
        ("observed_at", "invalid"),
        ("started_at", "invalid"),
        ("error_rate_percent", -1),
        ("error_rate_percent", 101),
        ("p95_latency_ms", -1),
        ("unavailable_targets", -1),
        ("unavailable_targets", 1.5),
        ("monitor_healthy", None),
        ("operator_stop", None),
    ],
)
def test_malformed_snapshot_rejects_the_plan(
    run_plan: Plan, experiment: Catalog, field: str, value: object
) -> None:
    experiment["observations"]["sandbox-latency"][field] = value
    result = run_plan(experiment)
    assert result.returncode != 0 and "Observations require" in result.stderr


def test_unknown_observation_does_not_silently_disappear(
    run_plan: Plan, experiment: Catalog
) -> None:
    experiment["observations"]["unknown-drill"] = experiment["observations"]["sandbox-latency"]
    result = run_plan(experiment)
    assert result.returncode != 0 and "observation must identify" in result.stderr


def test_invalid_evaluation_time_rejects_the_plan(run_plan: Plan, experiment: Catalog) -> None:
    experiment["evaluation_time"] = "not-a-time"
    result = run_plan(experiment)
    assert result.returncode != 0 and "Evaluation time must" in result.stderr


@pytest.mark.parametrize("field", ["evaluation_time", "observed_at", "started_at"])
def test_unknown_timestamp_offset_cannot_be_treated_as_fresh_utc(
    run_plan: Plan,
    experiment: Catalog,
    field: str,
) -> None:
    if field == "evaluation_time":
        experiment[field] = "2026-01-02T10:00:20-00:00"
    else:
        experiment["observations"]["sandbox-latency"][field] = "2026-01-02T10:00:15-00:00"
    assert run_plan(experiment).returncode != 0


def test_exact_stop_policy_ceilings_are_accepted(
    run_plan: Plan,
    terraform_project: Path,
    experiment: Catalog,
) -> None:
    policy = experiment["stop_conditions"]["example-latency-stop"]
    policy.update(
        max_error_rate_percent=5,
        max_p95_latency_ms=2000,
        max_unavailable_targets=3,
        max_observation_age_seconds=60,
    )
    result = templates(run_plan, terraform_project, experiment)["sandbox-latency"]
    assert result["stop_policy"] == policy
    assert result["stop_evaluation"]["stop_required"] is False
