# Resilience drill automation

A local Terraform catalog for reviewing resilience drill declarations before
building an execution system. The default catalog is empty and explicitly reports
`execution_enabled = false`. There are no resources, providers, or remote backend.

## Validate the scaffold

Use Terraform 1.5.x; CI pins 1.5.7. From the repository root:

```sh
terraform init -backend=false -input=false
terraform validate
terraform plan -refresh=false
```

Planning evaluates local declarations only. Nothing in this repository injects
faults or changes infrastructure. Saved plan files and Terraform state are ignored.
No external provider dependencies require a Terraform lockfile.

## Development

Use Python 3.10 or newer for the test harness. The tools are pinned in
`requirements-dev.txt`.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
terraform fmt -check -recursive
python -m pytest -q --strict-config --strict-markers
python -m ruff check .
python -m ruff format --check .
python -m mypy --strict tests
```

Tests plan in disposable local directories and assert that the default catalog
contains no resource changes. CI runs Python 3.10 and 3.13, with a final
`ci-complete` check requiring the validation matrix to succeed. No cloud account
or Terraform apply is needed.

## Licence

[MIT](LICENSE).
