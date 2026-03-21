from __future__ import annotations

from dataclasses import dataclass, field

import pytest

import azure_instance_resizer.vm_resize as vm_resize
from azure_instance_resizer.vm_resize import build_compute_client, plan_resize, resize_vm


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


def _build_sdk_like_client(
    *,
    current_size: str = "Standard_D2s_v5",
    available_sizes: list[str] | None = None,
    power_state: str = "VM running",
) -> RecordingComputeClient:
    vm = FakeVm(
        location="eastus",
        hardware_profile=FakeHardwareProfile(vm_size=current_size),
        instance_view=FakeInstanceView(
            statuses=[FakeStatus(code="PowerState/running", display_status=power_state)]
        ),
    )
    skus = [
        FakeSku(name="Standard_D2s_v5", family="standardDSv5Family", locations=["eastus"]),
        FakeSku(name="Standard_D4s_v5", family="standardDSv5Family", locations=["eastus"]),
        FakeSku(name="Standard_E4s_v5", family="standardESv5Family", locations=["eastus"]),
    ]
    return RecordingComputeClient(
        vm=vm,
        available_sizes=available_sizes or ["Standard_D2s_v5", "Standard_D4s_v5"],
        skus=skus,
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


def test_plan_resize_queries_instance_view_and_region_filtered_skus() -> None:
    client = _build_sdk_like_client()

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


def test_resize_vm_updates_sdk_vm_model_without_deallocating_for_same_family_resize() -> None:
    client = _build_sdk_like_client()
    plan = plan_resize(
        client,
        subscription_id="sub-id",
        resource_group="rg-app",
        vm_name="vm-app-01",
        target_size="Standard_D4s_v5",
    )

    result = resize_vm(client, plan, deallocate=False, start_after=False)

    assert result.changed is True
    assert client.virtual_machines.update_sizes == ["Standard_D4s_v5"]
    assert client.virtual_machines.deallocate_calls == []
    assert client.virtual_machines.start_calls == []
