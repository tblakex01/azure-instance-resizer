"""Core Azure VM resize planning and execution helpers for the collection."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Iterable, Protocol

default_azure_credential_cls: Any | None
compute_management_client_cls: Any | None

try:
    from azure.identity import DefaultAzureCredential as _DefaultAzureCredential
    from azure.mgmt.compute import ComputeManagementClient as _ComputeManagementClient
except ImportError:  # pragma: no cover - exercised only when Azure SDK is absent.
    default_azure_credential_cls = None
    compute_management_client_cls = None
else:
    default_azure_credential_cls = _DefaultAzureCredential
    compute_management_client_cls = _ComputeManagementClient


class ResizeValidationError(ValueError):
    """Raised when the requested resize is unsafe or unsupported."""


class _Poller(Protocol):
    def result(self) -> Any:
        """Wait for completion and return the Azure operation result."""


class _VmOperations(Protocol):
    def get(self, resource_group_name: str, vm_name: str, **kwargs: Any) -> Any:
        """Return a virtual machine resource."""

    def list_available_sizes(
        self,
        resource_group_name: str,
        vm_name: str,
    ) -> Iterable[Any]:
        """Return VM sizes supported on the current host."""

    def begin_deallocate(self, resource_group_name: str, vm_name: str) -> _Poller:
        """Deallocate the VM."""

    def begin_create_or_update(
        self,
        resource_group_name: str,
        vm_name: str,
        parameters: Any,
    ) -> _Poller:
        """Update the VM model."""

    def begin_start(self, resource_group_name: str, vm_name: str) -> _Poller:
        """Start the VM."""


class _ResourceSkuOperations(Protocol):
    def list(self, **kwargs: Any) -> Iterable[Any]:
        """Return resource SKU entries."""


class _ComputeClient(Protocol):
    @property
    def virtual_machines(self) -> _VmOperations:
        """Return virtual machine operations."""

    @property
    def resource_skus(self) -> _ResourceSkuOperations:
        """Return resource SKU operations."""


@dataclass(frozen=True)
class ResizePlan:
    """Computed plan for an Azure VM resize request."""

    subscription_id: str
    resource_group: str
    vm_name: str
    location: str
    current_size: str
    target_size: str
    current_family: str | None
    target_family: str | None
    same_family: bool
    available_on_current_host: bool
    requires_deallocate: bool
    current_power_state: str | None
    is_deallocated: bool
    warnings: tuple[str, ...]
    checks: tuple[str, ...]


@dataclass(frozen=True)
class ResizeResult:
    """Outcome of an Azure VM resize attempt."""

    changed: bool
    deallocated: bool
    started: bool
    target_size: str
    message: str


def build_compute_client(subscription_id: str) -> Any:
    """Create a ComputeManagementClient using DefaultAzureCredential."""

    if default_azure_credential_cls is None or compute_management_client_cls is None:
        raise RuntimeError(
            "Azure SDK packages are not installed. "
            "Install the collection Python requirements first."
        )

    credential = default_azure_credential_cls()
    return compute_management_client_cls(credential, subscription_id)


def plan_resize(
    compute_client: _ComputeClient,
    subscription_id: str,
    resource_group: str,
    vm_name: str,
    target_size: str,
) -> ResizePlan:
    """Inspect a VM and return a resize plan with safety checks."""

    vm = compute_client.virtual_machines.get(resource_group, vm_name, expand="instanceView")
    current_size = vm.hardware_profile.vm_size
    location = vm.location
    power_state = _extract_power_state(vm)
    is_deallocated = power_state == "VM deallocated"

    available_sizes = {
        size.name
        for size in compute_client.virtual_machines.list_available_sizes(
            resource_group,
            vm_name,
        )
    }
    sku_families = _build_sku_family_map(compute_client, location)

    if target_size != current_size and target_size not in sku_families:
        raise ResizeValidationError(
            f"Target size '{target_size}' is not available for Azure VMs in region '{location}'."
        )

    current_family = sku_families.get(current_size)
    target_family = sku_families.get(
        target_size,
        current_family if target_size == current_size else None,
    )
    same_family = current_family is not None and current_family == target_family
    available_on_current_host = target_size == current_size or target_size in available_sizes
    requires_deallocate = (
        target_size != current_size
        and not is_deallocated
        and (not same_family or not available_on_current_host)
    )

    warnings: list[str] = []
    checks = [
        f"Current VM size is '{current_size}'.",
        f"Target VM size is '{target_size}'.",
    ]

    if target_size == current_size:
        warnings.append("Target size matches the current size. No resize is required.")

    if current_family is None:
        warnings.append(
            f"Could not resolve the Azure SKU family for the current size '{current_size}'."
        )
    if target_family is None and target_size != current_size:
        warnings.append(f"Could not resolve the Azure SKU family for target size '{target_size}'.")
    if target_family and current_family and target_family != current_family:
        warnings.append(f"Resize crosses VM families from '{current_family}' to '{target_family}'.")
    if requires_deallocate:
        warnings.append("The requested resize requires the VM to be deallocated before the update.")
    if not available_on_current_host and target_size != current_size:
        warnings.append(
            "Target size is not available on the current host. "
            "Deallocation or redeployment is required."
        )

    return ResizePlan(
        subscription_id=subscription_id,
        resource_group=resource_group,
        vm_name=vm_name,
        location=location,
        current_size=current_size,
        target_size=target_size,
        current_family=current_family,
        target_family=target_family,
        same_family=same_family,
        available_on_current_host=available_on_current_host,
        requires_deallocate=requires_deallocate,
        current_power_state=power_state,
        is_deallocated=is_deallocated,
        warnings=tuple(warnings),
        checks=tuple(checks),
    )


def resize_vm(
    compute_client: _ComputeClient,
    plan: ResizePlan,
    *,
    allow_family_change: bool = False,
    deallocate: bool = False,
    start_after: bool = True,
) -> ResizeResult:
    """Apply a resize plan after validating explicit operator intent."""

    if plan.target_size == plan.current_size:
        return ResizeResult(
            changed=False,
            deallocated=False,
            started=False,
            target_size=plan.target_size,
            message="VM is already using the requested size.",
        )

    if (
        not plan.same_family
        and plan.current_family
        and plan.target_family
        and not allow_family_change
    ):
        raise ResizeValidationError(
            "Target size changes VM families. Set allow_family_change=true to proceed."
        )

    if plan.requires_deallocate and not deallocate:
        raise ResizeValidationError(
            "Resize requires deallocation. Set deallocate=true to proceed safely."
        )

    vm = compute_client.virtual_machines.get(plan.resource_group, plan.vm_name)

    did_deallocate = False
    if plan.requires_deallocate and not plan.is_deallocated:
        compute_client.virtual_machines.begin_deallocate(plan.resource_group, plan.vm_name).result()
        did_deallocate = True

    vm.hardware_profile.vm_size = plan.target_size
    compute_client.virtual_machines.begin_create_or_update(
        plan.resource_group,
        plan.vm_name,
        vm,
    ).result()

    started = False
    if start_after and (did_deallocate or plan.is_deallocated):
        compute_client.virtual_machines.begin_start(plan.resource_group, plan.vm_name).result()
        started = True

    return ResizeResult(
        changed=True,
        deallocated=did_deallocate,
        started=started,
        target_size=plan.target_size,
        message=f"VM '{plan.vm_name}' updated from '{plan.current_size}' to '{plan.target_size}'.",
    )


def serialize_plan(plan: ResizePlan) -> dict[str, object]:
    """Return an automation-safe dictionary for an Ansible module result."""

    payload = asdict(plan)
    payload["warnings"] = list(plan.warnings)
    payload["checks"] = list(plan.checks)
    return payload


def serialize_result(result: ResizeResult) -> dict[str, object]:
    """Return an automation-safe dictionary for an Ansible module result."""

    return asdict(result)


def _build_sku_family_map(compute_client: _ComputeClient, location: str) -> dict[str, str]:
    """Map VM size names to Azure SKU families for a region."""

    family_map: dict[str, str] = {}
    for sku in compute_client.resource_skus.list(filter=f"location eq '{location}'"):
        resource_type = getattr(sku, "resource_type", "")
        if resource_type.lower() != "virtualmachines":
            continue

        locations = [entry.lower() for entry in getattr(sku, "locations", [])]
        if locations and location.lower() not in locations:
            continue

        name = getattr(sku, "name", None)
        family = getattr(sku, "family", None)
        if name and family:
            family_map[name] = family

    return family_map


def _extract_power_state(vm: Any) -> str | None:
    """Extract the VM power state from the instance view payload."""

    instance_view = getattr(vm, "instance_view", None)
    statuses = getattr(instance_view, "statuses", None) or []

    for status in statuses:
        code = getattr(status, "code", "")
        if code.startswith("PowerState/"):
            display = getattr(status, "display_status", None)
            return display or code.split("/", maxsplit=1)[1]

    return None
