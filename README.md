# Azure Instance Resizer

[![CI](https://github.com/tblakex01/azure-instance-resizer/actions/workflows/ci.yml/badge.svg)](https://github.com/tblakex01/azure-instance-resizer/actions/workflows/ci.yml)
[![License](https://img.shields.io/github/license/tblakex01/azure-instance-resizer)](https://github.com/tblakex01/azure-instance-resizer/blob/main/LICENSE)
[![Python](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)

Azure Instance Resizer is a Python CLI for safe, self-service Azure VM resizing. It helps operators plan and apply VM size changes with explicit guardrails for same-family and cross-family moves, structured output for human operators, and JSON output for automation workflows.

## Overview

This project is designed for operators and platform teams that need a predictable way to resize Azure virtual machines without turning routine changes into ad hoc portal work. It separates planning from execution, makes risky transitions explicit, and keeps both human-readable and automation-safe output paths available.

## Features

- Plan a resize before making any infrastructure change.
- Detect same-family versus cross-family VM size transitions.
- Identify whether the requested target size is available on the current host.
- Require explicit acknowledgement before cross-family changes or deallocation.
- Apply the resize with optional restart behavior.
- Emit operator-friendly terminal output with `rich` and machine-readable output with `--json`.
- Provide a repeatable local quality gate for tests, linting, typing, and formatting.

## Tech Stack

- Python 3.12
- Azure SDK for Python: `azure-identity`, `azure-mgmt-compute`
- CLI UX: `rich`
- Test framework: `pytest`
- Linting: `ruff`
- Formatting: `black`
- Type checking: `mypy`

## Requirements

- Python 3.12+
- Azure credentials available through `DefaultAzureCredential`
- RBAC allowing VM read/update operations, typically `Virtual Machine Contributor` on the target scope

## Installation

```powershell
python -m pip install -e .[dev]
```

## Usage

Plan a same-family resize:

```powershell
azure-instance-resizer plan `
  --subscription-id <subscription-id> `
  --resource-group <resource-group> `
  --vm-name <vm-name> `
  --target-size Standard_D4s_v5
```

Apply a same-family resize:

```powershell
azure-instance-resizer apply `
  --subscription-id <subscription-id> `
  --resource-group <resource-group> `
  --vm-name <vm-name> `
  --target-size Standard_D4s_v5
```

Apply a cross-family resize that requires deallocation:

```powershell
azure-instance-resizer apply `
  --subscription-id <subscription-id> `
  --resource-group <resource-group> `
  --vm-name <vm-name> `
  --target-size Standard_E4s_v5 `
  --allow-family-change `
  --deallocate
```

Preserve machine-readable output for automation:

```powershell
azure-instance-resizer plan `
  --subscription-id <subscription-id> `
  --resource-group <resource-group> `
  --vm-name <vm-name> `
  --target-size Standard_D4s_v5 `
  --json
```

## Quality Gate

Run the full local validation suite:

```powershell
azure-instance-resizer-check
```

Equivalent individual commands:

```powershell
pytest -q
mypy src tests
ruff check .
black --check .
python -m azure_instance_resizer.vm_resize --help
```

## GitHub Workflow

- GitHub Actions CI runs the full quality gate on pushes to `main` and on pull requests.
- Issue templates are provided for bug reports and feature requests.
- A pull request template is included to keep validation and change notes consistent.
- Dependabot is configured to keep Python dependencies and GitHub Actions versions current.

## Project Governance

- Contribution guidance is documented in [CONTRIBUTING.md](CONTRIBUTING.md).
- Security reporting expectations are documented in [SECURITY.md](SECURITY.md).

## Project Structure

```text
src/azure_instance_resizer/
  quality_gate.py
  vm_resize.py
tests/
pyproject.toml
AGENTS.md
CONTRIBUTING.md
SECURITY.md
README.md
```

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE).
