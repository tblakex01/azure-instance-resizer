## Summary

- Describe the change at a high level.
- Include the operator or user-facing impact.

## Validation

- [ ] `pytest -q`
- [ ] `mypy plugins src tests`
- [ ] `ruff check .`
- [ ] `black --check .`
- [ ] `ansible-galaxy collection build --force --output-path dist` (recommended)

## Checklist

- [ ] Tests were added or updated for the change.
- [ ] No secrets or sensitive values were introduced.
- [ ] Documentation was updated if behavior or usage changed.
