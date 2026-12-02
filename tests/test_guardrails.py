"""Guardrail rejection and boundary tests plan only local synthetic declarations."""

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
def catalog() -> Catalog:
    data: Catalog = json.loads((ROOT / "drills/nonproduction.tfvars.json").read_text())
    return data


def shown_plan(directory: Path) -> Catalog:
    result = subprocess.run(
        ["terraform", "show", "-json", "proposal.tfplan"],
        cwd=directory,
        capture_output=True,
        text=True,
        check=True,
    )
    document: Catalog = json.loads(result.stdout)
    return document


def test_synthetic_catalog_is_bounded_and_non_executing(
    run_plan: Plan,
    terraform_project: Path,
    catalog: Catalog,
) -> None:
    result = run_plan(catalog)
    assert result.returncode == 0, result.stderr
    document = shown_plan(terraform_project)
    assert not document.get("resource_changes")
    output = document["planned_values"]["outputs"]["drill_catalog"]["value"]
    assert output["execution_enabled"] is False and output["serial_only"] is True
    assert output["requested_drill_ids"] == ["sandbox-latency"]
    assert [row["id"] for row in output["definitions"]] == ["sandbox-latency", "staging-dependency"]
    assert all(
        row["target_count"] == 1 and row["population_count"] == 4 and row["target_percentage"] == 25
        for row in output["definitions"]
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("environment", "production"),
        ("service", "*"),
        ("kind", "run-command"),
        ("targets", []),
        ("targets", ["*"]),
        ("targets", ["sandbox-api-1", "sandbox-api-1"]),
        ("duration_seconds", 0),
        ("duration_seconds", 1.5),
        ("duration_seconds", 301),
        ("hypothesis", ""),
        ("abort_reference", ""),
        ("rollback_reference", ""),
    ],
)
def test_invalid_definition_shape_is_rejected(
    run_plan: Plan,
    catalog: Catalog,
    field: str,
    value: object,
) -> None:
    catalog["drills"]["sandbox-latency"][field] = value
    result = run_plan(catalog)
    assert result.returncode != 0
    assert "Invalid value for variable" in result.stderr


@pytest.mark.parametrize("target", ["missing-target", "staging-api-1", "other-api"])
def test_unknown_cross_environment_and_cross_service_targets_fail(
    run_plan: Plan,
    catalog: Catalog,
    target: str,
) -> None:
    catalog["inventory"]["other-api"] = {"service": "other-service", "environment": "sandbox"}
    catalog["drills"]["sandbox-latency"]["targets"] = [target]
    result = run_plan(catalog)
    assert result.returncode != 0
    assert "Selected targets must exist" in result.stderr


@pytest.mark.parametrize(
    "field,value",
    [
        ("max_targets", 0),
        ("max_targets", 4),
        ("max_targets", 1.5),
        ("max_percentage", 0),
        ("max_percentage", 26),
        ("max_percentage", 1.5),
        ("max_duration_seconds", 0),
        ("max_duration_seconds", 301),
        ("max_duration_seconds", 1.5),
    ],
)
def test_fixed_ceilings_cannot_be_disabled_or_relaxed_past_hard_limits(
    run_plan: Plan,
    catalog: Catalog,
    field: str,
    value: object,
) -> None:
    catalog["guardrails"] = {
        "max_targets": 1,
        "max_percentage": 25,
        "max_duration_seconds": 120,
        field: value,
    }
    result = run_plan(catalog)
    assert result.returncode != 0
    assert "Guardrail ceilings" in result.stderr


def test_population_denominator_is_same_service_and_environment(
    run_plan: Plan, catalog: Catalog
) -> None:
    del catalog["inventory"]["sandbox-api-4"]
    # Other services and environments must not inflate the relevant population.
    for number in range(10):
        catalog["inventory"][f"unrelated-{number}"] = {
            "service": "other-service",
            "environment": "sandbox",
        }
    result = run_plan(catalog)
    assert result.returncode != 0
    assert "exceeds its configured" in result.stderr


@pytest.mark.parametrize("violation", ["target_count", "percentage", "duration"])
def test_catalog_honors_each_configured_limit_independently(
    run_plan: Plan,
    catalog: Catalog,
    violation: str,
) -> None:
    drill = catalog["drills"]["sandbox-latency"]
    if violation == "duration":
        drill["duration_seconds"] = 121
    else:
        drill["targets"] = ["sandbox-api-1", "sandbox-api-2"]
        if violation == "target_count":
            # Two of eight targets is within 25%, but exceeds the one-target cap.
            for number in range(5, 9):
                catalog["inventory"][f"sandbox-api-{number}"] = {
                    "service": "example-api",
                    "environment": "sandbox",
                }
        else:
            # Two targets is within this count cap, but two of four exceeds 25%.
            catalog["guardrails"] = {
                "max_targets": 3,
                "max_percentage": 25,
                "max_duration_seconds": 120,
            }
    result = run_plan(catalog)
    assert result.returncode != 0
    assert "exceeds its configured" in result.stderr


def test_exact_hard_boundaries_pass_with_sufficient_population(
    run_plan: Plan,
    terraform_project: Path,
    catalog: Catalog,
) -> None:
    catalog["guardrails"] = {"max_targets": 3, "max_percentage": 25, "max_duration_seconds": 300}
    for number in range(5, 13):
        catalog["inventory"][f"sandbox-api-{number}"] = {
            "service": "example-api",
            "environment": "sandbox",
        }
    drill = catalog["drills"]["sandbox-latency"]
    drill["targets"] = ["sandbox-api-3", "sandbox-api-1", "sandbox-api-2"]
    drill["duration_seconds"] = 300
    result = run_plan(catalog)
    assert result.returncode == 0, result.stderr
    definition = shown_plan(terraform_project)["planned_values"]["outputs"]["drill_catalog"][
        "value"
    ]["definitions"][0]
    assert definition["target_count"] == 3 and definition["population_count"] == 12
    assert definition["target_percentage"] == 25 and definition["duration_seconds"] == 300
    assert definition["targets"] == ["sandbox-api-1", "sandbox-api-2", "sandbox-api-3"]


@pytest.mark.parametrize(
    "requested",
    [
        ["missing-drill"],
        ["sandbox-latency", "staging-dependency"],
        ["sandbox-latency", "sandbox-latency"],
    ],
)
def test_unknown_or_concurrent_requests_fail(
    run_plan: Plan, catalog: Catalog, requested: list[str]
) -> None:
    catalog["requested_drill_ids"] = requested
    assert run_plan(catalog).returncode != 0


def test_invalid_unrequested_definition_is_not_silently_ignored(
    run_plan: Plan, catalog: Catalog
) -> None:
    catalog["drills"]["staging-dependency"]["targets"] = ["missing-target"]
    result = run_plan(catalog)
    assert result.returncode != 0
    assert "Selected targets must exist" in result.stderr


def test_production_inventory_is_rejected_even_when_unselected(
    run_plan: Plan, catalog: Catalog
) -> None:
    catalog["inventory"]["production-target"] = {
        "service": "example-api",
        "environment": "production",
    }
    result = run_plan(catalog)
    assert result.returncode != 0
    assert "Inventory aliases/services" in result.stderr
