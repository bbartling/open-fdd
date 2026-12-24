---
name: security-checks
description: Run the Open-FDD core security checks (pip-audit, gitleaks, SQL and SPARQL safety).
---
# Security checks

CI workflow: `.github/workflows/security.yml` (every push and PR, weekly).

1. **Dependencies**: `pip-audit` on every extra. An accepted advisory is listed in `security.yml` with its reason.
2. **gitleaks**: `gitleaks detect` (allowlist in `.gitleaks.toml`). Never commit passwords, tokens or certificates.
3. **SQL text**: a name that reaches SQL goes through an identifier check (`_checked` in `open_fdd/rdf_bindings/history_sql.py`); values are parameters.
4. **SPARQL** stays read-only: no UPDATE and no remote SERVICE. SHACL and ontology loading stay offline.
5. Vulnerabilities are reported privately (`SECURITY.md`), never in public issues.

Core opens no port and writes to no field device. Keep it that way. A user interface is scanned in its own repository.
