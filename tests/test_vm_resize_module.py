from __future__ import annotations

from dataclasses import dataclass, field
from typing import cast

import plugins.module_utils.vm_resize as vm_resize
import pytest
from plugins.module_utils.vm_resize import (
    ResizePlan,
    ResizeResult,
    ResizeValidationError,
    build_compute_client,
    plan_resize,
    resize_vm,
    serialize_plan,
    serialize_result,
)
from plugins.module_utils.vm_resize_runner import (
    VmResizeModuleParams,
    build_argument_spec,
    execute,
)


class FakeCredential:
    pass


class FakeComputeManagementClient:
    def __init__(self, credential: object, subscription_id: str) -> None:
        self.credential = credential
        self.subscription_id = subscription_id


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


class RecordingVmOperations:
    def __init__(self, vm: FakeVm, available_sizes: list[str]) -> None:
        self._vm = vm
        self._available_sizes = [FakeSize(name=size) for size in available_sizes]
        self.get_calls: list[tuple[str, str, dict[str, object]]] = []
        self.available_size_calls: list[tuple[str, str]] = []
        self.update_sizes: list[str] = []
        self.deallocate_calls: list[tuple[str, str]] = []
        self.start_calls: list[tuple[str, str]] = []

    def get(self, resource_group_name: str, vm_name: str, **kwargs: object) -> FakeVm:
        self.get_calls.append((resource_group_name, vm_name, kwargs))
        return self._vm

    def list_available_sizes(self, resource_group_name: str, vm_name: str) -> list[FakeSize]:
        self.available_size_calls.append((resource_group_name, vm_name))
        return self._available_sizes

    def begin_deallocate(self, resource_group_name: str, vm_name: str) -> FakePoller:
        self.deallocate_calls.append((resource_group_name, vm_name))
        return FakePoller()

    def begin_create_or_update(
        self,
        resource_group_name: str,
        vm_name: str,
        parameters: object,
    ) -> FakePoller:
        vm = parameters
        assert isinstance(vm, FakeVm)
        self.update_sizes.append(vm.hardware_profile.vm_size)
        return FakePoller()

    def begin_start(self, resource_group_name: str, vm_name: str) -> FakePoller:
        self.start_calls.append((resource_group_name, vm_name))
        return FakePoller()


class RecordingResourceSkus:
    def __init__(self, skus: list[FakeSku]) -> None:
        self._skus = skus
        self.filters: list[str] = []

    def list(self, **kwargs: object) -> list[FakeSku]:
        requested_filter = kwargs.get("filter")
        if isinstance(requested_filter, str):
            self.filters.append(requested_filter)
        return self._skus


class RecordingComputeClient:
    def __init__(self, vm: FakeVm, available_sizes: list[str], skus: list[FakeSku]) -> None:
        self.virtual_machines = RecordingVmOperations(vm, available_sizes)
        self.resource_skus = RecordingResourceSkus(skus)


def _build_client(
    *,
    current_size: str = "Standard_D2s_v5",
    available_sizes: list[str] | None = None,
    skus: list[FakeSku] | None = None,
    power_state: str = "VM running",
) -> RecordingComputeClient:
    vm = FakeVm(
        location="eastus",
        hardware_profile=FakeHardwareProfile(vm_size=current_size),
        instance_view=FakeInstanceView(
            statuses=[FakeStatus(code="PowerState/running", display_status=power_state)]
        ),
    )
    return RecordingComputeClient(
        vm=vm,
        available_sizes=available_sizes or ["Standard_D2s_v5", "Standard_D4s_v5"],
        skus=skus
        or [
            FakeSku(name="Standard_D2s_v5", family="standardDSv5Family", locations=["eastus"]),
            FakeSku(name="Standard_D4s_v5", family="standardDSv5Family", locations=["eastus"]),
            FakeSku(name="Standard_E4s_v5", family="standardESv5Family", locations=["eastus"]),
        ],
    )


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


def test_build_compute_client_constructs_sdk_client_with_default_credential(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(vm_resize, "default_azure_credential_cls", FakeCredential)
    monkeypatch.setattr(vm_resize, "compute_management_client_cls", FakeComputeManagementClient)

    client = build_compute_client("sub-id")

    assert isinstance(client, FakeComputeManagementClient)
    assert isinstance(client.credential, FakeCredential)
    assert client.subscription_id == "sub-id"


def test_build_compute_client_raises_when_azure_sdk_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(vm_resize, "default_azure_credential_cls", None)
    monkeypatch.setattr(vm_resize, "compute_management_client_cls", None)

    with pytest.raises(RuntimeError, match="Azure SDK packages are not installed"):
        build_compute_client("sub-id")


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


def test_plan_resize_rejects_unknown_target_size() -> None:
    client = _build_client()

    with pytest.raises(ResizeValidationError, match="Target size 'Standard_F4s_v2'"):
        plan_resize(
            client,
            subscription_id="sub-id",
            resource_group="rg-app",
            vm_name="vm-app-01",
            target_size="Standard_F4s_v2",
        )


def test_plan_resize_queries_instance_view_and_region_filtered_skus() -> None:
    client = _build_client()

    plan = plan_resize(
        client,
        subscription_id="sub-id",
        resource_group="rg-app",
        vm_name="vm-app-01",
        target_size="Standard_D4s_v5",
    )

    assert plan.same_family is True
    assert client.virtual_machines.get_calls[0] == (
        "rg-app",
        "vm-app-01",
        {"expand": "instanceView"},
    )
    assert client.virtual_machines.available_size_calls == [("rg-app", "vm-app-01")]
    assert client.resource_skus.filters == ["location eq 'eastus'"]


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
    assert client.virtual_machines.update_sizes == ["Standard_E4s_v5"]
    assert client.virtual_machines.deallocate_calls == [("rg-app", "vm-app-01")]
    assert client.virtual_machines.start_calls == [("rg-app", "vm-app-01")]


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


def test_serialize_plan_returns_machine_readable_shape() -> None:
    serialized = serialize_plan(_sample_plan())

    assert serialized["vm_name"] == "vm-app-01"
    assert serialized["requires_deallocate"] is True
    assert serialized["warnings"] == ["Resize crosses VM families."]


def test_serialize_result_returns_machine_readable_shape() -> None:
    serialized = serialize_result(_sample_result())

    assert serialized["changed"] is True
    assert serialized["started"] is True
    assert serialized["target_size"] == "Standard_E4s_v5"


def test_module_argument_spec_exposes_collection_inputs() -> None:
    spec = build_argument_spec()

    assert spec["subscription_id"]["required"] is True
    assert spec["allow_family_change"]["type"] == "bool"
    assert spec["start_after"]["default"] is True


def test_module_params_from_mapping_normalizes_inputs() -> None:
    params = VmResizeModuleParams.from_mapping(
        {
            "subscription_id": "sub-id",
            "resource_group": "rg-app",
            "vm_name": "vm-app-01",
            "target_size": "Standard_D4s_v5",
            "allow_family_change": True,
            "deallocate": False,
            "start_after": False,
        }
    )

    assert params.subscription_id == "sub-id"
    assert params.allow_family_change is True
    assert params.start_after is False


def test_execute_returns_plan_only_in_check_mode() -> None:
    params = VmResizeModuleParams(
        subscription_id="sub-id",
        resource_group="rg-app",
        vm_name="vm-app-01",
        target_size="Standard_D4s_v5",
    )

    result = execute(
        params,
        check_mode=True,
        client_factory=lambda subscription_id: _build_client(),
    )
    plan = cast(dict[str, object], result["plan"])

    assert result["changed"] is True
    assert result["msg"] == "Resize plan generated."
    assert plan["target_size"] == "Standard_D4s_v5"
    assert result["result"] is None


def test_execute_applies_resize_when_not_in_check_mode() -> None:
    client = _build_client(available_sizes=["Standard_D2s_v5"])
    params = VmResizeModuleParams(
        subscription_id="sub-id",
        resource_group="rg-app",
        vm_name="vm-app-01",
        target_size="Standard_E4s_v5",
        allow_family_change=True,
        deallocate=True,
        start_after=False,
    )

    result = execute(params, check_mode=False, client_factory=lambda subscription_id: client)
    details = cast(dict[str, object], result["result"])

    assert result["changed"] is True
    assert details["deallocated"] is True
    assert details["started"] is False
    assert client.virtual_machines.start_calls == []


def test_execute_reports_no_change_when_target_matches_current_size() -> None:
    params = VmResizeModuleParams(
        subscription_id="sub-id",
        resource_group="rg-app",
        vm_name="vm-app-01",
        target_size="Standard_D2s_v5",
    )

    result = execute(
        params,
        check_mode=True,
        client_factory=lambda subscription_id: _build_client(),
    )
    plan = cast(dict[str, object], result["plan"])

    assert result["changed"] is False
    assert plan["current_size"] == "Standard_D2s_v5"
