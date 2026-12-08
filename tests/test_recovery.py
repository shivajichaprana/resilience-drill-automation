"""Recovery simulations retain failed paths and never mistake cleanup for recovery."""

import copy
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

from recovery.orchestrate import simulate

ROOT = Path(__file__).resolve().parents[1]
Data = dict[str, Any]
TerraformPlan = Callable[[dict[str, object]], subprocess.CompletedProcess[str]]


@pytest.fixture
def recovery_plan() -> Data:
    return cast(Data, json.loads((ROOT / "drills/recovery-plan.json").read_text()))


@pytest.fixture
def scenario() -> Data:
    return cast(Data, json.loads((ROOT / "drills/recovery-scenario.json").read_text()))


def replay(plan: Data, scenario: Data) -> Data:
    return cast(Data, simulate(plan, scenario))


def test_success_requires_recovery_then_restoration_without_mutating_inputs(
    recovery_plan: Data, scenario: Data
) -> None:
    before = copy.deepcopy((recovery_plan, scenario))
    report = replay(recovery_plan, scenario)
    assert report["status"] == "recovered_and_restored"
    assert [item["step"] for item in report["trace"]] == [
        "preflight",
        "failover",
        "verify_recovery",
        "rollback",
        "verify_rollback",
    ]
    assert [item["elapsed_seconds"] for item in report["trace"]] == [5, 10, 15, 5, 10]
    assert report["modeled_recovery_verified"] is True
    assert report["modeled_rollback_verified"] is True
    assert report["execution_enabled"] is False
    assert report["mode"] == "simulation_only" and report["serial_only"] is True
    assert report["manual_review_required"] is False
    assert report == replay(recovery_plan, scenario)
    assert (recovery_plan, scenario) == before


@pytest.mark.parametrize("kind", ["missing", "failed", "stopped", "timeout"])
def test_failed_admission_prevents_failover_and_cleanup(
    recovery_plan: Data, scenario: Data, kind: str
) -> None:
    if kind == "missing":
        del scenario["preflight"]
    elif kind == "failed":
        scenario["preflight"]["outcome"] = "failure"
    elif kind == "stopped":
        scenario["preflight"]["operator_stop"] = True
    else:
        scenario["preflight"]["duration_seconds"] = 60
    report = replay(recovery_plan, scenario)
    assert report["status"] == "blocked"
    assert len(report["trace"]) == 1
    assert report["modeled_failover_attempted"] is False
    assert report["modeled_rollback_verified"] is None
    assert report["manual_review_required"] is True


@pytest.mark.parametrize("step", ["failover", "verify_recovery"])
@pytest.mark.parametrize("kind", ["missing", "failed", "stopped", "timeout"])
def test_failed_recovery_always_rolls_back_and_remains_an_aborted_exercise(
    recovery_plan: Data, scenario: Data, step: str, kind: str
) -> None:
    if kind == "missing":
        del scenario[step]
    elif kind == "failed":
        scenario[step]["outcome"] = "failure"
    elif kind == "stopped":
        scenario[step]["operator_stop"] = True
    else:
        scenario[step]["duration_seconds"] = 3600
    report = replay(recovery_plan, scenario)
    assert report["status"] == "aborted_and_restored"
    assert report["modeled_failover_attempted"] is True
    assert report["modeled_recovery_verified"] is False
    assert report["modeled_rollback_verified"] is True
    assert report["manual_review_required"] is True
    assert [item["step"] for item in report["trace"]][-2:] == ["rollback", "verify_rollback"]
    assert all(item["elapsed_seconds"] <= 60 for item in report["trace"])
    if step == "failover":
        assert report["unused_scenario_steps"] == ["verify_recovery"]


@pytest.mark.parametrize("step", ["rollback", "verify_rollback"])
@pytest.mark.parametrize("kind", ["missing", "failed", "stopped", "timeout"])
def test_recovery_success_cannot_hide_incomplete_restoration(
    recovery_plan: Data, scenario: Data, step: str, kind: str
) -> None:
    if kind == "missing":
        del scenario[step]
    elif kind == "failed":
        scenario[step]["outcome"] = "failure"
    elif kind == "stopped":
        scenario[step]["operator_stop"] = True
    else:
        scenario[step]["duration_seconds"] = 30
    report = replay(recovery_plan, scenario)
    assert report["status"] == "rollback_unverified"
    assert report["modeled_recovery_verified"] is True
    assert report["modeled_rollback_verified"] is False
    assert report["manual_review_required"] is True
    if step == "rollback":
        assert report["unused_scenario_steps"] == ["verify_rollback"]


def test_cleanup_has_its_own_cumulative_deadline(recovery_plan: Data, scenario: Data) -> None:
    scenario["failover"]["duration_seconds"] = 55  # 5 + 55 reaches recovery deadline.
    scenario["rollback"]["duration_seconds"] = 20
    scenario["verify_rollback"]["duration_seconds"] = 10
    report = replay(recovery_plan, scenario)
    assert report["status"] == "rollback_unverified"
    assert report["trace"][1]["status"] == "timeout"
    assert report["trace"][-1] == {
        "step": "verify_rollback",
        "status": "timeout",
        "elapsed_seconds": 30,
    }
    scenario["verify_rollback"]["duration_seconds"] = 9
    assert replay(recovery_plan, scenario)["status"] == "aborted_and_restored"


def test_recovery_deadline_is_cumulative_and_exclusive(recovery_plan: Data, scenario: Data) -> None:
    scenario["verify_recovery"]["duration_seconds"] = 50
    assert replay(recovery_plan, scenario)["status"] == "aborted_and_restored"
    scenario["verify_recovery"]["duration_seconds"] = 49
    assert replay(recovery_plan, scenario)["status"] == "recovered_and_restored"


@pytest.mark.parametrize(
    "field,value",
    [
        ("execution_enabled", True),
        ("execution_enabled", 0),
        ("mode", "execute"),
        ("drill_id", "bad id"),
        ("service", " example-api"),
        ("environment", "production"),
        ("targets", []),
        ("targets", ["a", "a"]),
        ("targets", ["a", "b", "c", "d"]),
        ("targets", ["*"]),
        ("targets", "all"),
        ("source_region", "secondary"),
        ("recovery_region", "*"),
        ("duration_seconds", 301),
        ("duration_seconds", True),
        ("recovery_timeout_seconds", 61),
        ("recovery_timeout_seconds", 0),
        ("rollback_timeout_seconds", 301),
        ("rollback_timeout_seconds", 1.5),
        ("rollback_reference", ""),
        ("extra", "ignored?"),
    ],
)
def test_malformed_or_execution_capable_plans_are_rejected(
    recovery_plan: Data, scenario: Data, field: str, value: object
) -> None:
    recovery_plan[field] = value
    with pytest.raises(ValueError):
        simulate(recovery_plan, scenario)


@pytest.mark.parametrize(
    "field,value",
    [
        ("outcome", "unknown"),
        ("duration_seconds", -1),
        ("duration_seconds", True),
        ("duration_seconds", "1"),
        ("duration_seconds", 3601),
        ("operator_stop", 0),
        ("operator_stop", "false"),
        ("extra", "ignored?"),
    ],
)
def test_unused_bad_scenarios_are_still_rejected(
    recovery_plan: Data, scenario: Data, field: str, value: object
) -> None:
    scenario["preflight"]["outcome"] = "failure"
    scenario["rollback"][field] = value
    with pytest.raises(ValueError):
        simulate(recovery_plan, scenario)


@pytest.mark.parametrize("source", [[], None, {"execute": {}}, {"preflight": {}}])
def test_invalid_scenario_shapes_fail(recovery_plan: Data, source: object) -> None:
    with pytest.raises(ValueError):
        simulate(recovery_plan, source)


def test_empty_scenario_is_blocked(recovery_plan: Data) -> None:
    assert simulate(recovery_plan, {})["status"] == "blocked"


@pytest.mark.parametrize("case,expected", [("success", 0), ("missing", 1), ("invalid", 2)])
def test_cli_exit_status_and_output_contract(
    recovery_plan: Data, scenario: Data, tmp_path: Path, case: str, expected: int
) -> None:
    if case == "missing":
        del scenario["rollback"]
    plan_path, scenario_path = tmp_path / "plan.json", tmp_path / "scenario.json"
    plan_path.write_text(json.dumps(recovery_plan))
    scenario_path.write_text(json.dumps(scenario))
    if case == "invalid":
        scenario_path.write_text('{"preflight":{},"preflight":{}}')
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "recovery.orchestrate",
            "--plan",
            str(plan_path),
            "--scenario",
            str(scenario_path),
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == expected
    if expected == 2:
        assert not result.stdout and "Duplicate JSON" in result.stderr
    else:
        assert not result.stderr and json.loads(result.stdout)["execution_enabled"] is False


@pytest.fixture
def scheduled() -> Data:
    data: Data = json.loads((ROOT / "drills/nonproduction.tfvars.json").read_text())
    data.update(json.loads((ROOT / "drills/recovery.tfvars.json").read_text()))
    return data


def test_terraform_schedule_binds_catalog_and_round_trips_into_simulator(
    scheduled: Data,
    run_plan: TerraformPlan,
    terraform_project: Path,
    recovery_plan: Data,
    scenario: Data,
) -> None:
    result = run_plan(scheduled)
    assert result.returncode == 0, result.stderr
    document = json.loads(
        subprocess.check_output(
            ["terraform", "show", "-json", "proposal.tfplan"],
            cwd=terraform_project,
            text=True,
        )
    )
    assert not document.get("resource_changes")
    assert not document["configuration"].get("provider_config")
    schedule = document["planned_values"]["outputs"]["recovery_schedule"]["value"]
    assert schedule["execution_enabled"] is False and schedule["serial_only"] is True
    assert schedule["requested_drill_ids"] == ["sandbox-latency"]
    assert schedule["definitions"]["sandbox-latency"] == recovery_plan
    assert simulate(schedule["definitions"]["sandbox-latency"], scenario)["status"] == (
        "recovered_and_restored"
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("source_region", "secondary"),
        ("source_region", "*"),
        ("recovery_timeout_seconds", 61),
        ("recovery_timeout_seconds", 0),
        ("rollback_timeout_seconds", 301),
        ("rollback_timeout_seconds", 1.5),
    ],
)
def test_invalid_schedules_fail_even_when_not_requested(
    scheduled: Data,
    run_plan: TerraformPlan,
    field: str,
    value: object,
) -> None:
    scheduled["requested_drill_ids"] = []
    scheduled["recovery_schedules"]["sandbox-latency"][field] = value
    result = run_plan(scheduled)
    assert result.returncode != 0
    diagnostic = " ".join(result.stderr.split())
    assert "Recovery proposals require" in diagnostic or "fit its declared duration" in diagnostic


def test_unknown_schedule_drill_is_rejected(scheduled: Data, run_plan: TerraformPlan) -> None:
    scheduled["recovery_schedules"]["unknown"] = scheduled["recovery_schedules"].pop(
        "sandbox-latency"
    )
    result = run_plan(scheduled)
    assert result.returncode != 0 and "bind an existing drill" in result.stderr
