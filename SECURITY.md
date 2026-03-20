# Security Policy

## Supported Versions

This project currently supports the latest `main` branch.

## Reporting a Vulnerability

Please do not open a public GitHub issue for security vulnerabilities.

Instead:

1. Report the issue privately through GitHub Security Advisories if available for the repository.
2. If that is not available, contact the maintainer directly and include:
   - A concise summary of the issue
   - Impact and affected workflows
   - Reproduction steps or proof of concept
   - Any suggested mitigation

You can expect an initial acknowledgement within a reasonable best-effort window, followed by triage and remediation planning based on severity.

## Security Expectations For Contributions

- Never commit secrets, access tokens, credentials, or private key material.
- Sanitize logs and examples before sharing them in issues or pull requests.
- Preserve least-privilege assumptions in Azure RBAC guidance.
- Keep input validation, failure modes, and operator confirmations explicit for infrastructure-changing actions.
