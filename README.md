# Azure Instance Resizer Collection

[![CI](https://github.com/tblakex01/azure-instance-resizer/actions/workflows/ci.yml/badge.svg)](https://github.com/tblakex01/azure-instance-resizer/actions/workflows/ci.yml)
[![License](https://img.shields.io/github/license/tblakex01/azure-instance-resizer)](https://github.com/tblakex01/azure-instance-resizer/blob/main/LICENSE)
[![Python](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)

`azure_automations.instance_resizer` is an Ansible collection for safe, self-service Azure VM resizing. It keeps the existing planning and guardrail model, but exposes it as a collection module that works naturally with Ansible check mode and automation pipelines.

## What Changed

- The previous Python CLI has been replaced by the collection module `azure_automations.instance_resizer.vm_resize`.
- Resize planning now maps to Ansible check mode.
- The Azure resize engine lives in `plugins/module_utils` so the collection stays testable and reusable.
- The repo still includes a small Python helper package for local quality checks.

## Features

- Plans a resize before making infrastructure changes.
- Detects same-family versus cross-family VM size transitions.
- Identifies whether the requested target size is available on the current host.
- Requires explicit acknowledgement before cross-family changes or deallocation.
- Applies the resize with optional restart behavior.
- Returns machine-readable `plan` and `result` payloads for downstream automation.

## Requirements

- Python 3.12+
- Ansible Core 2.16+
- Azure credentials available through `DefaultAzureCredential`
- RBAC allowing VM read/update operations, typically `Virtual Machine Contributor` on the target scope

Python requirements used by the module:

- `azure-identity`
- `azure-mgmt-compute`

## Development Setup

```powershell
python -m pip install -e .[dev]
```

## Build And Install The Collection

Build the collection artifact:

```powershell
ansible-galaxy collection build --force --output-path dist
```

Install the built artifact locally:

```powershell
ansible-galaxy collection install .\dist\azure_automations-instance_resizer-1.0.0.tar.gz --force
```

## Usage

Plan a same-family resize with Ansible check mode:

```yaml
- name: Plan Azure VM resize
  hosts: localhost
  gather_facts: false
  tasks:
    - name: Preview the resize
      azure_automations.instance_resizer.vm_resize:
        subscription_id: "{{ subscription_id }}"
        resource_group: rg-app
        vm_name: vm-app-01
        target_size: Standard_D4s_v5
      check_mode: true
      register: resize_plan

    - name: Show the computed plan
      ansible.builtin.debug:
        var: resize_plan.plan
```

Apply a same-family resize:

```yaml
- name: Resize an Azure VM
  hosts: localhost
  gather_facts: false
  tasks:
    - name: Apply the resize
      azure_automations.instance_resizer.vm_resize:
        subscription_id: "{{ subscription_id }}"
        resource_group: rg-app
        vm_name: vm-app-01
        target_size: Standard_D4s_v5
```

Apply a cross-family resize that requires deallocation:

```yaml
- name: Cross-family Azure VM resize
  hosts: localhost
  gather_facts: false
  tasks:
    - name: Apply the guarded resize
      azure_automations.instance_resizer.vm_resize:
        subscription_id: "{{ subscription_id }}"
        resource_group: rg-app
        vm_name: vm-app-01
        target_size: Standard_E4s_v5
        allow_family_change: true
        deallocate: true
        start_after: false
```

## Validation

Run the full local quality gate:

```powershell
azure-instance-resizer-check
```

Equivalent commands:

```powershell
pytest -q
mypy plugins src tests
ruff check .
black --check .
```

Optional packaging validation:

```powershell
ansible-galaxy collection build --force --output-path dist
```

## CI

- GitHub Actions runs the local quality gate.
- CI also builds the collection artifact to catch packaging regressions.

## Project Structure

```text
plugins/
  module_utils/
    vm_resize.py
    vm_resize_runner.py
  modules/
    vm_resize.py
meta/
  runtime.yml
src/azure_instance_resizer/
  quality_gate.py
tests/
pyproject.toml
galaxy.yml
README.md
```

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE).
