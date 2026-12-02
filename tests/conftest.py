"""Terraform checks use disposable local directories without providers or resources."""

import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
Plan = Callable[[dict[str, object]], subprocess.CompletedProcess[str]]


@pytest.fixture
def terraform_project(tmp_path: Path) -> Path:
    for source in ROOT.glob("*.tf"):
        shutil.copyfile(source, tmp_path / source.name)
    subprocess.run(
        ["terraform", "init", "-backend=false", "-input=false", "-no-color"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    return tmp_path


@pytest.fixture
def run_plan(terraform_project: Path) -> Plan:
    def invoke(values: dict[str, object]) -> subprocess.CompletedProcess[str]:
        (terraform_project / "inputs.tfvars.json").write_text(json.dumps(values))
        return subprocess.run(
            [
                "terraform",
                "plan",
                "-input=false",
                "-no-color",
                "-refresh=false",
                "-lock=false",
                "-var-file=inputs.tfvars.json",
                "-out=proposal.tfplan",
            ],
            cwd=terraform_project,
            capture_output=True,
            text=True,
            check=False,
        )

    return invoke
