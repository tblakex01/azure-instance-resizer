"""Plain-Python execution helpers for the vm_resize Ansible module."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Mapping, TypedDict

from plugins.module_utils.vm_resize import (
    ResizeValidationError,
    _ComputeClient,
    build_compute_client,
    plan_resize,
    resize_vm,
    serialize_plan,
    serialize_result,
)


@dataclass(frozen=True)
class VmResizeModuleParams:
    """Normalized module parameters for a VM resize request."""

    subscription_id: str
    resource_group: str
    vm_name: str
    target_size: str
    allow_family_change: bool = False
    deallocate: bool = False
    start_after: bool = True

    @classmethod
    def from_mapping(cls, raw_params: Mapping[str, object]) -> "VmResizeModuleParams":
        """Normalize Ansible module params into a typed dataclass."""

        return cls(
            subscription_id=_require_str(raw_params, "subscription_id"),
            resource_group=_require_str(raw_params, "resource_group"),
            vm_name=_require_str(raw_params, "vm_name"),
            target_size=_require_str(raw_params, "target_size"),
            allow_family_change=_bool_value(raw_params.get("allow_family_change"), default=False),
            deallocate=_bool_value(raw_params.get("deallocate"), default=False),
            start_after=_bool_value(raw_params.get("start_after"), default=True),
        )


@dataclass(frozen=True)
class ModuleExecutionError(Exception):
    """Raised when module execution should fail with a structured message."""

    message: str
    plan: dict[str, object] | None = None

    def __str__(self) -> str:
        return self.message


class ModuleResult(TypedDict):
    """Structured result emitted by the vm_resize module runner."""

    changed: bool
    msg: str
    plan: dict[str, object]
    result: dict[str, object] | None


def build_argument_spec() -> dict[str, dict[str, object]]:
    """Return the Ansible argument spec for the vm_resize module."""

    return {
        "subscription_id": {"type": "str", "required": True},
        "resource_group": {"type": "str", "required": True},
        "vm_name": {"type": "str", "required": True},
        "target_size": {"type": "str", "required": True},
        "allow_family_change": {"type": "bool", "default": False},
        "deallocate": {"type": "bool", "default": False},
        "start_after": {"type": "bool", "default": True},
    }


def execute(
    params: VmResizeModuleParams,
    *,
    check_mode: bool,
    client_factory: Callable[[str], _ComputeClient] = build_compute_client,
) -> ModuleResult:
    """Execute the vm_resize module logic and return an Ansible result payload."""

    client = client_factory(params.subscription_id)
    plan = plan_resize(
        client,
        subscription_id=params.subscription_id,
        resource_group=params.resource_group,
        vm_name=params.vm_name,
        target_size=params.target_size,
    )
    serialized_plan = serialize_plan(plan)

    if check_mode:
        return {
            "changed": plan.target_size != plan.current_size,
            "msg": "Resize plan generated.",
            "plan": serialized_plan,
            "result": None,
        }

    try:
        result = resize_vm(
            client,
            plan,
            allow_family_change=params.allow_family_change,
            deallocate=params.deallocate,
            start_after=params.start_after,
        )
    except ResizeValidationError as exc:
        raise ModuleExecutionError(str(exc), plan=serialized_plan) from exc

    return {
        "changed": result.changed,
        "msg": result.message,
        "plan": serialized_plan,
        "result": serialize_result(result),
    }


def _require_str(raw_params: Mapping[str, object], name: str) -> str:
    """Return a required string value from a raw module params mapping."""

    value = raw_params.get(name)
    if not isinstance(value, str) or not value:
        raise ValueError(f"Parameter '{name}' must be a non-empty string.")
    return value


def _bool_value(value: object, *, default: bool) -> bool:
    """Normalize an optional bool-like value to a concrete bool."""

    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise ValueError("Boolean module parameters must be true or false.")
