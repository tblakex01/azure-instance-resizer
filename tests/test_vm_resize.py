from __future__ import annotations

from dataclasses import dataclass, field
from io import StringIO

import pytest
from rich.console import Console

import azure_instance_resizer.vm_resize as vm_resize
from azure_instance_resizer.quality_gate import (
    CheckCommand,
    _build_command_env,
    build_quality_commands,
    run_quality_checks,
)
from azure_instance_resizer.vm_resize import (
    ResizePlan,
    ResizeResult,
    ResizeValidationError,
    _print_error,
    _print_output,
    plan_resize,
    resize_vm,
)


@dataclass
class FakeStatus:
    code: str
    display_status: str


@dataclass
class FakeInstanceView:
    statuses: list[FakeStatus]


@dataclass
class FakeHardwareProfile:
    vm_size: str


@dataclass
class FakeVm:
    location: str
    hardware_profile: FakeHardwareProfile
    instance_view: FakeInstanceView | None = None


@dataclass
class FakeSize:
    name: str


@dataclass
class FakeSku:
    name: str
    family: str
    resource_type: str = "virtualMachines"
    locations: list[str] = field(default_factory=list)


class FakePoller:
    def result(self) -> None:
        return None


class FakeVmOperations:
    def __init__(self, vm: FakeVm, available_sizes: list[str]) -> None:
        self._vm = vm
        self._available_sizes = [FakeSize(name=size) for size in available_sizes]
        self.calls: list[tuple[str, str]] = []

    def get(self, resource_group_name: str, vm_name: str, **kwargs: object) -> FakeVm:
        self.calls.append(("get", vm_name))
        return self._vm

    def list_available_sizes(self, resource_group_name: str, vm_name: str) -> list[FakeSize]:
        self.calls.append(("list_available_sizes", vm_name))
        return self._available_sizes

    def begin_deallocate(self, resource_group_name: str, vm_name: str) -> FakePoller:
        self.calls.append(("begin_deallocate", vm_name))
        return FakePoller()

    def begin_create_or_update(
        self,
        resource_group_name: str,
        vm_name: str,
        parameters: FakeVm,
    ) -> FakePoller:
        self.calls.append(("begin_create_or_update", parameters.hardware_profile.vm_size))
        return FakePoller()

    def begin_start(self, resource_group_name: str, vm_name: str) -> FakePoller:
        self.calls.append(("begin_start", vm_name))
        return FakePoller()


class FakeResourceSkus:
    def __init__(self, skus: list[FakeSku]) -> None:
        self._skus = skus

    def list(self, **kwargs: object) -> list[FakeSku]:
        return self._skus


class FakeComputeClient:
    def __init__(self, vm: FakeVm, available_sizes: list[str], skus: list[FakeSku]) -> None:
        self.virtual_machines = FakeVmOperations(vm, available_sizes)
        self.resource_skus = FakeResourceSkus(skus)


@dataclass
class CapturedError:
    message: str
    as_json: bool


def _build_client(
    *,
    current_size: str = "Standard_D2s_v5",
    available_sizes: list[str] | None = None,
    skus: list[FakeSku] | None = None,
    power_state: str = "VM running",
) -> FakeComputeClient:
    vm = FakeVm(
        location="eastus",
        hardware_profile=FakeHardwareProfile(vm_size=current_size),
        instance_view=FakeInstanceView(
            statuses=[FakeStatus(code="PowerState/running", display_status=power_state)]
        ),
    )
    return FakeComputeClient(
        vm=vm,
        available_sizes=available_sizes or ["Standard_D2s_v5", "Standard_D4s_v5"],
        skus=skus
        or [
            FakeSku(name="Standard_D2s_v5", family="standardDSv5Family", locations=["eastus"]),
            FakeSku(name="Standard_D4s_v5", family="standardDSv5Family", locations=["eastus"]),
            FakeSku(name="Standard_E4s_v5", family="standardESv5Family", locations=["eastus"]),
        ],
    )


def _build_console() -> tuple[Console, StringIO]:
    stream = StringIO()
    console = Console(file=stream, force_terminal=False, color_system=None, width=120)
    return console, stream


def _sample_plan() -> ResizePlan:
    return ResizePlan(
        subscription_id="sub-id",
        resource_group="rg-app",
        vm_name="vm-app-01",
        location="eastus",
        current_size="Standard_D2s_v5",
        target_size="Standard_E4s_v5",
        current_family="standardDSv5Family",
        target_family="standardESv5Family",
        same_family=False,
        available_on_current_host=False,
        requires_deallocate=True,
        current_power_state="VM running",
        is_deallocated=False,
        warnings=("Resize crosses VM families.",),
        checks=("Current VM size is 'Standard_D2s_v5'.",),
    )


def _sample_result() -> ResizeResult:
    return ResizeResult(
        changed=True,
        deallocated=True,
        started=True,
        target_size="Standard_E4s_v5",
        message="VM 'vm-app-01' updated from 'Standard_D2s_v5' to 'Standard_E4s_v5'.",
    )


def test_plan_resize_same_family_without_deallocation() -> None:
    client = _build_client()

    plan = plan_resize(
        client,
        subscription_id="sub-id",
        resource_group="rg-app",
        vm_name="vm-app-01",
        target_size="Standard_D4s_v5",
    )

    assert plan.same_family is True
    assert plan.available_on_current_host is True
    assert plan.requires_deallocate is False
    assert plan.warnings == ()


def test_plan_resize_cross_family_requires_deallocation() -> None:
    client = _build_client(available_sizes=["Standard_D2s_v5"])

    plan = plan_resize(
        client,
        subscription_id="sub-id",
        resource_group="rg-app",
        vm_name="vm-app-01",
        target_size="Standard_E4s_v5",
    )

    assert plan.same_family is False
    assert plan.available_on_current_host is False
    assert plan.requires_deallocate is True
    assert any("crosses VM families" in warning for warning in plan.warnings)


def test_resize_vm_rejects_cross_family_without_explicit_override() -> None:
    client = _build_client(available_sizes=["Standard_D2s_v5"])
    plan = plan_resize(
        client,
        subscription_id="sub-id",
        resource_group="rg-app",
        vm_name="vm-app-01",
        target_size="Standard_E4s_v5",
    )

    with pytest.raises(ResizeValidationError, match="allow_family_change"):
        resize_vm(client, plan, deallocate=True)


def test_resize_vm_deallocates_updates_and_restarts_when_requested() -> None:
    client = _build_client(available_sizes=["Standard_D2s_v5"])
    plan = plan_resize(
        client,
        subscription_id="sub-id",
        resource_group="rg-app",
        vm_name="vm-app-01",
        target_size="Standard_E4s_v5",
    )

    result = resize_vm(
        client,
        plan,
        allow_family_change=True,
        deallocate=True,
        start_after=True,
    )

    assert result.changed is True
    assert result.deallocated is True
    assert result.started is True
    assert client.virtual_machines.calls[-3:] == [
        ("begin_deallocate", "vm-app-01"),
        ("begin_create_or_update", "Standard_E4s_v5"),
        ("begin_start", "vm-app-01"),
    ]


def test_resize_vm_noops_when_target_matches_current_size() -> None:
    client = _build_client()
    plan = plan_resize(
        client,
        subscription_id="sub-id",
        resource_group="rg-app",
        vm_name="vm-app-01",
        target_size="Standard_D2s_v5",
    )

    result = resize_vm(client, plan)

    assert result.changed is False
    assert result.message == "VM is already using the requested size."


def test_print_output_renders_rich_plan_layout() -> None:
    console, stream = _build_console()

    _print_output(_sample_plan(), as_json=False, console=console)

    output = stream.getvalue()
    assert "Azure VM Resize Plan" in output
    assert "Requested Change" in output
    assert "Warnings" in output
    assert "Deallocate required" in output


def test_print_output_renders_rich_result_layout() -> None:
    console, stream = _build_console()

    _print_output(_sample_result(), as_json=False, console=console)

    output = stream.getvalue()
    assert "Azure VM Resize Result" in output
    assert "Execution Details" in output
    assert "Standard_E4s_v5" in output


def test_print_error_emits_machine_readable_json() -> None:
    console, stream = _build_console()

    _print_error("Resize failed", as_json=True, console=console)

    assert '"error": "Resize failed"' in stream.getvalue()


def test_main_plan_invokes_print_output(monkeypatch: pytest.MonkeyPatch) -> None:
    client = object()
    plan = _sample_plan()
    captured: list[tuple[object, bool]] = []

    monkeypatch.setattr(vm_resize, "build_compute_client", lambda subscription_id: client)
    monkeypatch.setattr(
        vm_resize,
        "plan_resize",
        lambda compute_client, subscription_id, resource_group, vm_name, target_size: plan,
    )
    monkeypatch.setattr(
        vm_resize,
        "_print_output",
        lambda payload, *, as_json, console=None: captured.append((payload, as_json)),
    )

    exit_code = vm_resize.main(
        [
            "plan",
            "--subscription-id",
            "sub-id",
            "--resource-group",
            "rg-app",
            "--vm-name",
            "vm-app-01",
            "--target-size",
            "Standard_E4s_v5",
            "--json",
        ]
    )

    assert exit_code == 0
    assert captured == [(plan, True)]


def test_main_apply_invokes_resize_with_expected_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    client = object()
    plan = _sample_plan()
    result = _sample_result()
    resize_calls: list[tuple[ResizePlan, bool, bool, bool]] = []

    monkeypatch.setattr(vm_resize, "build_compute_client", lambda subscription_id: client)
    monkeypatch.setattr(
        vm_resize,
        "plan_resize",
        lambda compute_client, subscription_id, resource_group, vm_name, target_size: plan,
    )

    def fake_resize(
        compute_client: object,
        received_plan: ResizePlan,
        *,
        allow_family_change: bool,
        deallocate: bool,
        start_after: bool,
    ) -> ResizeResult:
        resize_calls.append((received_plan, allow_family_change, deallocate, start_after))
        return result

    captured: list[tuple[object, bool]] = []
    monkeypatch.setattr(vm_resize, "resize_vm", fake_resize)
    monkeypatch.setattr(
        vm_resize,
        "_print_output",
        lambda payload, *, as_json, console=None: captured.append((payload, as_json)),
    )

    exit_code = vm_resize.main(
        [
            "apply",
            "--subscription-id",
            "sub-id",
            "--resource-group",
            "rg-app",
            "--vm-name",
            "vm-app-01",
            "--target-size",
            "Standard_E4s_v5",
            "--allow-family-change",
            "--deallocate",
            "--no-start-after",
        ]
    )

    assert exit_code == 0
    assert resize_calls == [(plan, True, True, False)]
    assert captured == [(result, False)]


def test_main_returns_two_on_validation_error(monkeypatch: pytest.MonkeyPatch) -> None:
    client = object()
    plan = _sample_plan()
    captured_errors: list[CapturedError] = []

    monkeypatch.setattr(vm_resize, "build_compute_client", lambda subscription_id: client)
    monkeypatch.setattr(
        vm_resize,
        "plan_resize",
        lambda compute_client, subscription_id, resource_group, vm_name, target_size: plan,
    )
    monkeypatch.setattr(
        vm_resize,
        "resize_vm",
        lambda *args, **kwargs: (_ for _ in ()).throw(ResizeValidationError("unsafe resize")),
    )
    monkeypatch.setattr(
        vm_resize,
        "_print_error",
        lambda message, *, as_json, console=None: captured_errors.append(
            CapturedError(message=message, as_json=as_json)
        ),
    )

    exit_code = vm_resize.main(
        [
            "apply",
            "--subscription-id",
            "sub-id",
            "--resource-group",
            "rg-app",
            "--vm-name",
            "vm-app-01",
            "--target-size",
            "Standard_E4s_v5",
            "--json",
        ]
    )

    assert exit_code == 2
    assert captured_errors == [CapturedError(message="unsafe resize", as_json=True)]


def test_build_quality_commands_uses_expected_tools() -> None:
    commands = build_quality_commands(python_executable="python")

    assert commands == (
        CheckCommand("unit tests", ("python", "-m", "pytest", "-q")),
        CheckCommand("type checking", ("python", "-m", "mypy", "src", "tests")),
        CheckCommand("linting", ("python", "-m", "ruff", "check", ".")),
        CheckCommand("formatting", ("python", "-m", "black", "--check", ".")),
    )


def test_run_quality_checks_stops_on_first_failure() -> None:
    commands = (
        CheckCommand("unit tests", ("python", "-m", "pytest", "-q")),
        CheckCommand("type checking", ("python", "-m", "mypy", "src", "tests")),
        CheckCommand("linting", ("python", "-m", "ruff", "check", ".")),
    )
    seen: list[str] = []

    def fake_runner(command: CheckCommand) -> int:
        seen.append(command.name)
        return 1 if command.name == "type checking" else 0

    exit_code = run_quality_checks(commands=commands, runner=fake_runner)

    assert exit_code == 1
    assert seen == ["unit tests", "type checking"]


def test_build_command_env_includes_repo_src_path() -> None:
    env = _build_command_env()

    assert "PYTHONPATH" in env
    assert "src" in env["PYTHONPATH"]
