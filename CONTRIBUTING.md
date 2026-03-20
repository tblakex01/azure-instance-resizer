# Contributing

Thanks for contributing to Azure Instance Resizer.

## Development Setup

1. Clone the repository.
2. Create and activate a Python 3.12 virtual environment.
3. Install the project with development dependencies:

```powershell
python -m pip install -e .[dev]
```

## Development Workflow

1. Create a focused branch from `main`.
2. Make small, reviewable changes.
3. Add or update tests for any behavior change.
4. Run the full quality gate before opening a pull request:

```powershell
azure-instance-resizer-check
```

Equivalent individual commands:

```powershell
pytest -q
mypy src tests
ruff check .
black --check .
```

## Coding Standards

- Target Python 3.12.
- Follow PEP 8 with formatting enforced by `black`.
- Keep code `ruff`-clean and `mypy`-clean.
- Prefer explicit types for public functions and non-trivial helpers.
- Keep tests deterministic and isolated from live Azure dependencies.
- Do not commit secrets, tokens, tenant IDs paired with credentials, or sanitized output that still exposes sensitive metadata.

## Pull Requests

- Describe the operator-facing impact.
- Call out any Azure behavior assumptions or RBAC expectations.
- Include validation results in the pull request body.
- Update `README.md` when usage, flags, or setup changes.

## Issue Reporting

Use the GitHub issue templates for bug reports and feature requests so reproduction details and environment information are captured consistently.
