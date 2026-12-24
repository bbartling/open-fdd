# Security policy

## Reporting a vulnerability

Do **not** report security vulnerabilities through public GitHub issues, discussions, Discord, or social-media messages.

Please use GitHub Private Vulnerability Reporting:

https://github.com/bbartling/open-fdd/security/advisories/new

A useful report should include:

- a description of the vulnerability;
- the affected component (a rule, a Python module, a script) and the Open-FDD version;
- complete reproduction steps;
- proof of impact;
- screenshots or logs with credentials, tokens, private hostnames, and OT details removed;
- a suggested correction, if available.

Private reports are visible only to repository members with the appropriate security permissions and the reporter. Follow-up discussion, evidence, remediation coordination, and an eventual advisory/CVE can stay in the private GitHub security workflow.

If the private reporting form is unavailable to you, contact the maintainer through an existing project contact channel only to request a private reporting path. Do not include vulnerability details or secrets in that initial public message.

## Deployment scope

Open-FDD core is a library: SQL, Python and data. It opens no port, stores no credentials and writes to no field device. Authentication,
network exposure and database roles belong to the application that runs it. Give the rules a database role that can read samples and
write only the `fdd` schema.

Report a problem in the Normal Framework plugin to
[its repository](https://github.com/normalframework/nf-open-fdd/security). CI here runs `pip-audit` and gitleaks. Never commit passwords, API keys, tokens or certificates.
