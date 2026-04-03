"""Run the local Python quality gate for the repository."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence


@dataclass(frozen=True)
class CheckCommand:
    """A single quality check command."""

    name: str
    command: tuple[str, ...]


def build_quality_commands(python_executable: str | None = None) -> tuple[CheckCommand, ...]:
    """Return the ordered list of quality checks for the project."""

    python = python_executable or sys.executable
    return (
        CheckCommand("unit tests", (python, "-m", "pytest", "-q")),
        CheckCommand("type checking", (python, "-m", "mypy", "plugins", "src", "tests")),
        CheckCommand("linting", (python, "-m", "ruff", "check", ".")),
        CheckCommand("formatting", (python, "-m", "black", "--check", ".")),
    )


def run_quality_checks(
    commands: Sequence[CheckCommand] | None = None,
    runner: Callable[[CheckCommand], int] | None = None,
) -> int:
    """Run the configured quality checks and stop on first failure."""

    selected_commands = tuple(commands) if commands is not None else build_quality_commands()
    command_runner = runner or _run_command

    for command in selected_commands:
        exit_code = command_runner(command)
        if exit_code != 0:
            return exit_code

    return 0


def main() -> int:
    """Console entry point for the quality gate."""

    return run_quality_checks()


def _build_command_env() -> dict[str, str]:
    """Build an environment that can import the repo packages directly."""

    env = dict(os.environ)
    repo_root = Path(__file__).resolve().parents[2]
    existing_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        str(repo_root)
        if not existing_pythonpath
        else f"{repo_root}{os.pathsep}{existing_pythonpath}"
    )
    return env


def _run_command(command: CheckCommand) -> int:
    """Execute a single quality check command."""

    print(f"[{command.name}] {' '.join(command.command)}")
    completed = subprocess.run(command.command, check=False, env=_build_command_env())
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
