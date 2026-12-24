---
title: Integrations
nav_order: 3
---

# Integrations

Open-FDD core is not tied to a platform. A host brings three things: a database, a mapping from its points to
[roles](modeling.html), and samples in SI units. The [integration contract](integration-contract.html) and the
[SQL-only quickstart](rules/sql-only-quickstart.html) cover the steps.

| Host | Where it lives |
|---|---|
| Your own application, historian or warehouse | [SQL-only quickstart](rules/sql-only-quickstart.html), [borrowing the SQL](rules/borrowing-sql.html) |
| Python notebooks and scripts | [PyPI agent tools](pypi-agent-tools.html) |
| Normal Framework | [normalframework/nf-open-fdd](https://github.com/normalframework/nf-open-fdd): a ready-made app with a dashboard, schedules and an installer |

A host pins one core release and copies its files unchanged. Host code, its user interface and its tests stay in the
host's own repository.

## Normal Framework plugin

Install, upgrade, user interface, API, front door and troubleshooting notes are in the
[plugin repository](https://github.com/normalframework/nf-open-fdd/tree/main/docs). The plugin runs the same SQL pack as every other host.
