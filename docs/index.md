---
title: Home
nav_order: 1
nav_exclude: true
permalink: /
---

# Open-FDD

Open-FDD is open-source fault detection for HVAC: portable SQL fault rules and analytics in SI units, each with a pandas twin.
It is vendor neutral. Bring your own database, map your points to roles, and run the SQL on PostgreSQL, TimescaleDB, DuckDB or
DataFusion. Start with the [SQL-only quickstart](rules/sql-only-quickstart.html). To run it as an app with a UI, use the
[Normal Framework](normal-framework.html) plugin.

| Section | What is in it |
|---|---|
| [Data model](modeling.html) | 223P roles, the Haystack overlay, SI units, RDF and SPARQL |
| [DuckDB vs Timescale](editions.html) | The two storage backends, charts, the [UI guide](ui-guide.html) and CSV export |
| [Normal Framework](normal-framework.html) | Install, upgrade, security and the API, linking to the NF docs |
| [PyPI agent tools](pypi-agent-tools.html) | Every Python tool on PyPI: rules, NF and SPARQL clients, analytics, anomaly, ML, reports, ECM / ROI |
| [CMMS / work-order triage](cmms.html) | Suggested work-order workflow from confirmed faults |
| [Rules](rules/) | SQL and pandas cookbooks, parity notebooks, borrowing SQL, parity and testing |
| [Testing and parity](testing-parity.html) | FDD three-way engines and workflows; RDF closure, Shifty and the rdflib / Node SPARQL check |
| [Legacy](legacy.html) | Unsupported earlier deployments |

Source and release history: [GitHub](https://github.com/bbartling/open-fdd) and
[releases](https://github.com/bbartling/open-fdd/releases).
