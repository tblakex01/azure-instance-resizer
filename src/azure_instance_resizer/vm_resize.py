"""Plan and execute Azure VM size changes with explicit safety checks."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from typing import Any, Iterable, Protocol

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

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
            "Azure SDK packages are not installed. Run 'python -m pip install -e .[dev]' first."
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
            "Target size changes VM families. Re-run with allow_family_change=True to proceed."
        )

    if plan.requires_deallocate and not deallocate:
        raise ResizeValidationError(
            "Resize requires deallocation. Re-run with deallocate=True to proceed safely."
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


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Plan and apply Azure VM instance size changes.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    for command_name in ("plan", "apply"):
        subparser = subparsers.add_parser(command_name)
        subparser.add_argument("--subscription-id", required=True)
        subparser.add_argument("--resource-group", required=True)
        subparser.add_argument("--vm-name", required=True)
        subparser.add_argument("--target-size", required=True)
        subparser.add_argument(
            "--json",
            action="store_true",
            help="Emit machine-readable JSON output.",
        )

    apply_parser = subparsers.choices["apply"]
    apply_parser.add_argument(
        "--allow-family-change",
        action="store_true",
        help="Acknowledge and allow cross-family resizes.",
    )
    apply_parser.add_argument(
        "--deallocate",
        action="store_true",
        help="Allow the tool to deallocate the VM when required for the resize.",
    )
    apply_parser.add_argument(
        "--no-start-after",
        action="store_true",
        help="Leave the VM deallocated after the resize operation.",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for planning and applying Azure VM resizes."""

    parser = _build_parser()
    args = parser.parse_args(argv)
    output_json = args.json

    try:
        client = build_compute_client(args.subscription_id)
        plan = plan_resize(
            client,
            args.subscription_id,
            args.resource_group,
            args.vm_name,
            args.target_size,
        )

        if args.command == "plan":
            _print_output(plan, as_json=output_json)
            return 0

        result = resize_vm(
            client,
            plan,
            allow_family_change=args.allow_family_change,
            deallocate=args.deallocate,
            start_after=not args.no_start_after,
        )
        _print_output(result, as_json=output_json)
        return 0
    except ResizeValidationError as exc:
        _print_error(str(exc), as_json=output_json)
        return 2
    except Exception as exc:  # pragma: no cover - depends on runtime Azure failures.
        _print_error(f"{type(exc).__name__}: {exc}", as_json=output_json)
        return 1


def _print_output(
    payload: ResizePlan | ResizeResult,
    *,
    as_json: bool,
    console: Console | None = None,
) -> None:
    """Emit CLI output in either JSON or rich human-readable format."""

    console = console or Console()
    if as_json:
        console.print_json(data=asdict(payload))
        return

    if isinstance(payload, ResizePlan):
        _print_plan(payload, console)
        return

    _print_result(payload, console)


def _print_plan(plan: ResizePlan, console: Console) -> None:
    """Render a resize plan using rich tables and panels."""

    console.print(
        Panel.fit(
            _plan_summary(plan),
            title="Azure VM Resize Plan",
            subtitle=f"{plan.resource_group} / {plan.vm_name}",
            border_style=_plan_border_style(plan),
        )
    )
    console.print(_build_plan_table(plan))
    console.print(_build_list_panel("Checks", plan.checks, label="CHECK", style="cyan"))
    if plan.warnings:
        console.print(_build_list_panel("Warnings", plan.warnings, label="WARN", style="yellow"))


def _print_result(result: ResizeResult, console: Console) -> None:
    """Render a resize result using rich tables and panels."""

    console.print(
        Panel.fit(
            f"[bold green]{result.message}[/bold green]",
            title="Azure VM Resize Result",
            border_style="green" if result.changed else "blue",
        )
    )

    table = Table(title="Execution Details", box=None, show_header=False, pad_edge=False)
    table.add_column(style="bold cyan", no_wrap=True)
    table.add_column()
    table.add_row("Changed", _bool_text(result.changed))
    table.add_row("Deallocated", _bool_text(result.deallocated))
    table.add_row("Started", _bool_text(result.started))
    table.add_row("Target size", result.target_size)
    console.print(table)


def _print_error(message: str, *, as_json: bool, console: Console | None = None) -> None:
    """Emit CLI errors as JSON or a rich error panel."""

    console = console or Console(stderr=True)
    if as_json:
        console.print_json(data={"error": message})
        return

    console.print(Panel.fit(message, title="Azure VM Resize Error", border_style="red"))


def _build_plan_table(plan: ResizePlan) -> Table:
    """Build the plan details table."""

    table = Table(title="Requested Change", box=None, show_header=False, pad_edge=False)
    table.add_column(style="bold cyan", no_wrap=True)
    table.add_column()
    table.add_row("Subscription", plan.subscription_id)
    table.add_row("Resource group", plan.resource_group)
    table.add_row("VM name", plan.vm_name)
    table.add_row("Location", plan.location)
    table.add_row("Current size", plan.current_size)
    table.add_row("Target size", plan.target_size)
    table.add_row("Current family", plan.current_family or "Unknown")
    table.add_row("Target family", plan.target_family or "Unknown")
    table.add_row("Current power state", plan.current_power_state or "Unknown")
    table.add_row("Family change", _family_change_text(plan.same_family))
    table.add_row("Available on current host", _bool_text(plan.available_on_current_host))
    table.add_row("Deallocate required", _bool_text(plan.requires_deallocate, invert=True))
    return table


def _build_list_panel(title: str, items: tuple[str, ...], *, label: str, style: str) -> Panel:
    """Build a labeled list panel for checks and warnings."""

    table = Table(box=None, show_header=False, pad_edge=False)
    table.add_column(style=f"bold {style}", no_wrap=True)
    table.add_column()

    for item in items:
        table.add_row(label, item)

    return Panel(table, title=title, border_style=style)


def _plan_summary(plan: ResizePlan) -> str:
    """Create a short summary line for the plan header."""

    if plan.target_size == plan.current_size:
        return "[bold blue]No resize is required.[/bold blue]"
    if plan.requires_deallocate and not plan.same_family:
        return "[bold yellow]Cross-family resize; deallocation is required.[/bold yellow]"
    if plan.requires_deallocate:
        return "[bold yellow]Resize is possible but requires deallocation.[/bold yellow]"
    if plan.same_family:
        return "[bold green]Same-family resize is available on the current host.[/bold green]"
    return "[bold yellow]Resize is available with additional operator review.[/bold yellow]"


def _plan_border_style(plan: ResizePlan) -> str:
    """Pick a border style for the plan summary panel."""

    if plan.target_size == plan.current_size:
        return "blue"
    if plan.requires_deallocate or not plan.same_family:
        return "yellow"
    return "green"


def _bool_text(value: bool, *, invert: bool = False) -> str:
    """Format a boolean as a styled yes or no string."""

    truthy = not value if invert else value
    if truthy:
        return "[green]Yes[/green]"
    return "[red]No[/red]"


def _family_change_text(same_family: bool) -> str:
    """Format whether a resize changes VM families."""

    if same_family:
        return "[green]No[/green]"
    return "[yellow]Yes[/yellow]"


if __name__ == "__main__":
    raise SystemExit(main())
