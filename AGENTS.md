# Project Instructions

## Python Standards

- Target Python 3.12.
- Follow PEP 8, with formatting enforced by `black`.
- Use a maximum line length of 100 characters.
- Keep imports sorted and lint-clean under `ruff`.
- Add type hints for public functions, CLI entry points, and non-trivial helpers.
- Keep the codebase `mypy`-clean. Avoid `Any` unless it is required at an external boundary.
- Prefer small, reviewable changes and deterministic tests.

## Testing And Validation

Run the full quality gate before considering work complete:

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

## Testing Expectations

- Add or update unit tests for every behavior change.
- Cover success paths, validation failures, and CLI-facing behavior.
- Keep tests isolated from Azure by using fakes or monkeypatching.
- Preserve `--json` behavior for automation-safe output.

## Tooling Expectations

- Use `black` for formatting.
- Use `ruff` for linting and import order.
- Use `mypy` for type checking.
- Use `pytest` for unit tests.
- Keep configuration centralized in `pyproject.toml` when practical.

