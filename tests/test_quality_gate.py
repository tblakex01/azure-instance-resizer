from __future__ import annotations

from azure_instance_resizer.quality_gate import (
    CheckCommand,
    _build_command_env,
    build_quality_commands,
    run_quality_checks,
)


def test_build_quality_commands_uses_expected_tools() -> None:
    commands = build_quality_commands(python_executable="python")

    assert commands == (
        CheckCommand("unit tests", ("python", "-m", "pytest", "-q")),
        CheckCommand("type checking", ("python", "-m", "mypy", "plugins", "src", "tests")),
        CheckCommand("linting", ("python", "-m", "ruff", "check", ".")),
        CheckCommand("formatting", ("python", "-m", "black", "--check", ".")),
    )


def test_run_quality_checks_stops_on_first_failure() -> None:
    commands = (
        CheckCommand("unit tests", ("python", "-m", "pytest", "-q")),
        CheckCommand("type checking", ("python", "-m", "mypy", "plugins", "src", "tests")),
        CheckCommand("linting", ("python", "-m", "ruff", "check", ".")),
    )
    seen: list[str] = []

    def fake_runner(command: CheckCommand) -> int:
        seen.append(command.name)
        return 1 if command.name == "type checking" else 0

    exit_code = run_quality_checks(commands=commands, runner=fake_runner)

    assert exit_code == 1
    assert seen == ["unit tests", "type checking"]


def test_build_command_env_includes_repo_root() -> None:
    env = _build_command_env()

    assert "PYTHONPATH" in env
    repo_root = env["PYTHONPATH"].split(";")[0]
    assert repo_root.endswith("azure-automations")
