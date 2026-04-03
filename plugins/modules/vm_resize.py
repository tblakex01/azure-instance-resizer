#!/usr/bin/python
"""Ansible module entry point for Azure VM resize planning and execution."""

from __future__ import annotations

DOCUMENTATION = r"""
---
module: vm_resize
short_description: Plan or apply safe Azure VM size changes
description:
  - Plans and applies Azure virtual machine size changes with explicit guardrails for
    cross-family moves and deallocation requirements.
  - Use Ansible check mode to generate a plan without changing the VM.
version_added: 1.0.0
author:
  - Anthony / Codex
requirements:
  - azure-identity
  - azure-mgmt-compute
options:
  subscription_id:
    description:
      - Azure subscription ID containing the virtual machine.
    required: true
    type: str
  resource_group:
    description:
      - Resource group containing the virtual machine.
    required: true
    type: str
  vm_name:
    description:
      - Name of the virtual machine to inspect or resize.
    required: true
    type: str
  target_size:
    description:
      - Desired Azure VM SKU.
    required: true
    type: str
  allow_family_change:
    description:
      - Explicitly allow a resize that changes VM families.
    type: bool
    default: false
  deallocate:
    description:
      - Allow the module to deallocate the VM when Azure requires it for the resize.
    type: bool
    default: false
  start_after:
    description:
      - Start the VM again after a resize that leaves it deallocated.
    type: bool
    default: true
notes:
  - Run this module on the control node, for example with C(connection=local) or
    C(delegate_to: localhost).
  - Check mode returns the resize plan without applying changes.
"""

EXAMPLES = r"""
- name: Plan an Azure VM resize
  azure_automations.instance_resizer.vm_resize:
    subscription_id: "{{ subscription_id }}"
    resource_group: rg-app
    vm_name: vm-app-01
    target_size: Standard_D4s_v5
  check_mode: true
  delegate_to: localhost

- name: Apply a same-family resize
  azure_automations.instance_resizer.vm_resize:
    subscription_id: "{{ subscription_id }}"
    resource_group: rg-app
    vm_name: vm-app-01
    target_size: Standard_D4s_v5
  delegate_to: localhost

- name: Apply a cross-family resize that requires deallocation
  azure_automations.instance_resizer.vm_resize:
    subscription_id: "{{ subscription_id }}"
    resource_group: rg-app
    vm_name: vm-app-01
    target_size: Standard_E4s_v5
    allow_family_change: true
    deallocate: true
    start_after: false
  delegate_to: localhost
"""

RETURN = r"""
changed:
  description: Whether the module changed the VM or would change it in check mode.
  type: bool
  returned: always
msg:
  description: Summary of the plan or resize outcome.
  type: str
  returned: always
plan:
  description: Computed resize plan, including warnings and deallocation requirements.
  type: dict
  returned: always
result:
  description: Resize execution details when not in check mode.
  type: dict
  returned: when not check mode
"""


def main() -> None:
    """Run the module with the real Ansible runtime."""

    import importlib

    from ansible.module_utils.basic import AnsibleModule

    runner_module = importlib.import_module(
        "ansible_collections.azure_automations.instance_resizer."
        "plugins.module_utils.vm_resize_runner"
    )
    ModuleExecutionError = runner_module.ModuleExecutionError
    VmResizeModuleParams = runner_module.VmResizeModuleParams
    build_argument_spec = runner_module.build_argument_spec
    execute = runner_module.execute

    module = AnsibleModule(argument_spec=build_argument_spec(), supports_check_mode=True)

    try:
        params = VmResizeModuleParams.from_mapping(module.params)
        result = execute(params, check_mode=module.check_mode)
    except ModuleExecutionError as exc:
        failure: dict[str, object] = {"msg": str(exc)}
        if exc.plan is not None:
            failure["plan"] = exc.plan
        module.fail_json(**failure)
        return
    except Exception as exc:
        module.fail_json(msg=f"{type(exc).__name__}: {exc}")
        return

    module.exit_json(**result)


if __name__ == "__main__":
    main()
