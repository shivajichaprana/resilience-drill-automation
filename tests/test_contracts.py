"""Check that the catalog, evidence verifier and recovery model keep separate authority."""

import copy
import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

from recovery.orchestrate import simulate
from verify.hypothesis import verify

ROOT = Path(__file__).resolve().parents[1]
Data = dict[str, Any]
Plan = Callable[[dict[str, object]], subprocess.CompletedProcess[str]]


def example(name: str) -> Data:
    return cast(Data, json.loads((ROOT / "drills" / name).read_text()))


def planned_outputs(run_plan: Plan, directory: Path, values: Data) -> Data:
    result = run_plan(values)
    assert result.returncode == 0, result.stderr
    document = json.loads(
        subprocess.check_output(
            ["terraform", "show", "-json", "proposal.tfplan"],
            cwd=directory,
            text=True,
        )
    )
    assert not document.get("resource_changes")
    assert not document["configuration"].get("provider_config")
    outputs = {
        name: output["value"] for name, output in document["planned_values"]["outputs"].items()
    }
    assert all(
        output["execution_enabled"] is False
        for output in outputs.values()
        if isinstance(output, dict) and "execution_enabled" in output
    )
    return outputs


def test_default_recovery_output_has_no_proposals_or_requests(
    run_plan: Plan, terraform_project: Path
) -> None:
    result = planned_outputs(run_plan, terraform_project, {})["recovery_schedule"]
    assert result == {
        "mode": "simulation_only",
        "execution_enabled": False,
        "serial_only": True,
        "requested_drill_ids": [],
        "definitions": {},
    }


def test_recovery_proposals_preserve_scope_for_each_catalog_definition(
    run_plan: Plan,
    terraform_project: Path,
) -> None:
    catalog = example("nonproduction.tfvars.json")
    template = example("recovery.tfvars.json")["recovery_schedules"]["sandbox-latency"]
    catalog["recovery_schedules"] = {
        drill_id: copy.deepcopy(template) for drill_id in catalog["drills"]
    }
    catalog["requested_drill_ids"] = ["staging-dependency"]
    outputs = planned_outputs(run_plan, terraform_project, catalog)
    schedules = outputs["recovery_schedule"]
    assert schedules["requested_drill_ids"] == ["staging-dependency"]
    for drill_id, definition in schedules["definitions"].items():
        declared = catalog["drills"][drill_id]
        for field in (
            "service",
            "environment",
            "targets",
            "rollback_reference",
            "duration_seconds",
        ):
            assert definition[field] == declared[field]
        report = simulate(definition, example("recovery-scenario.json"))
        assert report["status"] == "recovered_and_restored"
        assert report["execution_enabled"] is False


@pytest.mark.parametrize("violation", ["cross-scope", "percentage", "duration"])
def test_unrequested_recovery_proposal_cannot_bypass_catalog_guardrails(
    run_plan: Plan,
    violation: str,
) -> None:
    catalog = example("nonproduction.tfvars.json")
    catalog.update(example("recovery.tfvars.json"))
    catalog["requested_drill_ids"] = []
    drill = catalog["drills"]["sandbox-latency"]
    if violation == "cross-scope":
        drill["targets"] = ["staging-api-1"]
    elif violation == "percentage":
        drill["targets"] = ["sandbox-api-1", "sandbox-api-2"]
        catalog["guardrails"] = {
            "max_targets": 3,
            "max_percentage": 25,
            "max_duration_seconds": 120,
        }
    else:
        drill["duration_seconds"] = 121
    result = run_plan(catalog)
    assert result.returncode != 0
    assert (
        "Selected targets must exist" in result.stderr or "exceeds its configured" in result.stderr
    )


@pytest.mark.parametrize("stop", ["metric-threshold", "operator", "monitor", "stale"])
def test_supported_hypothesis_does_not_clear_a_snapshot_stop(
    run_plan: Plan,
    terraform_project: Path,
    stop: str,
) -> None:
    policy = example("hypothesis-policy.json")
    rows = json.loads((ROOT / "drills/hypothesis-samples.json").read_text())
    # The hypothesis accepts its inclusive 500ms maximum; a stop policy trips at 500ms.
    for row in rows:
        row["p95_latency_ms"] = 500
    hypothesis = verify(policy, rows)
    assert hypothesis["status"] == "supported"
    catalog = example("nonproduction.tfvars.json")
    catalog.update(example("healthy-observations.tfvars.json"))
    observation = catalog["observations"]["sandbox-latency"]
    reason = {
        "metric-threshold": "latency_limit",
        "operator": "operator_stop",
        "monitor": "monitor_unhealthy",
        "stale": "observation_stale",
    }[stop]
    if stop == "metric-threshold":
        observation["p95_latency_ms"] = 500
    elif stop == "operator":
        observation["operator_stop"] = True
    elif stop == "monitor":
        observation["monitor_healthy"] = False
    else:
        catalog["evaluation_time"] = "2026-01-02T10:00:46Z"
    outputs = planned_outputs(run_plan, terraform_project, catalog)
    template = next(
        row for row in outputs["experiment_templates"] if row["id"] == "sandbox-latency"
    )
    assert template["stop_evaluation"]["stop_required"] is True
    assert template["stop_evaluation"]["reasons"] == [reason]
    assert template["execution_enabled"] is hypothesis["execution_enabled"] is False


@pytest.mark.parametrize("missing", ["failover", "verify_recovery", "rollback", "verify_rollback"])
def test_hypothesis_support_is_independent_of_recovery_and_cleanup(missing: str) -> None:
    hypothesis = verify(
        example("hypothesis-policy.json"),
        json.loads((ROOT / "drills/hypothesis-samples.json").read_text()),
    )
    scenario = example("recovery-scenario.json")
    del scenario[missing]
    report = simulate(example("recovery-plan.json"), scenario)
    assert hypothesis["status"] == "supported"
    assert report["status"] != "recovered_and_restored"
    assert report["manual_review_required"] is True
    assert report["execution_enabled"] is hypothesis["execution_enabled"] is False


@pytest.mark.parametrize("recovery_failure", ["failure", "stop", "timeout", "missing"])
@pytest.mark.parametrize("cleanup_failure", ["rollback", "verify_rollback"])
def test_failed_recovery_stays_unresolved_when_cleanup_evidence_is_missing(
    recovery_failure: str,
    cleanup_failure: str,
) -> None:
    scenario = example("recovery-scenario.json")
    if recovery_failure == "missing":
        del scenario["failover"]
    elif recovery_failure == "failure":
        scenario["failover"]["outcome"] = "failure"
    elif recovery_failure == "stop":
        scenario["failover"]["operator_stop"] = True
    else:
        scenario["failover"]["duration_seconds"] = 60
    del scenario[cleanup_failure]
    report = simulate(example("recovery-plan.json"), scenario)
    assert report["status"] == "rollback_unverified"
    assert report["modeled_recovery_verified"] is False
    assert report["modeled_rollback_verified"] is False
    assert report["manual_review_required"] is True
