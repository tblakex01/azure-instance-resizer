# Azure Instance Resizer

Azure Instance Resizer is a Python CLI for safe, self-service Azure VM resizing. It helps operators plan and apply VM size changes with explicit guardrails for same-family and cross-family moves, structured output for human operators, and JSON output for automation workflows.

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

## Project Structure

```text
src/azure_instance_resizer/
  quality_gate.py
  vm_resize.py
tests/
pyproject.toml
AGENTS.md
README.md
```
