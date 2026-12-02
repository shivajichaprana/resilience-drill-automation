"""The default scaffold is a local declaration and creates no resources."""

import json
import subprocess
from collections.abc import Callable
from pathlib import Path

Plan = Callable[[dict[str, object]], subprocess.CompletedProcess[str]]


def test_empty_catalog_is_explicitly_non_executing(run_plan: Plan, terraform_project: Path) -> None:
    result = run_plan({})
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
    assert document["planned_values"]["outputs"]["catalog_metadata"]["value"] == {
        "version": 1,
        "mode": "declaration_only",
        "execution_enabled": False,
    }
