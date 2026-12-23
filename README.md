# Open-FDD

Open-source fault detection and diagnostics (FDD) for HVAC. One set of portable SQL fault rules and analytics, with a
pandas twin of every rule. CI checks that the two give the same results.

<p>
  <a href="https://bbartling.github.io/open-fdd/rules/"><img src="https://img.shields.io/badge/FDD%20Rule%20Cookbook-92%20SQL%20%2B%2086%20Pandas%20%C2%B7%20SI-DC2626" alt="FDD Rule Cookbook — 92 SQL + 86 pandas, SI units"></a>
  <a href="https://pypi.org/project/open-fdd/"><img src="https://img.shields.io/pypi/v/open-fdd?label=PyPI&color=3775A9" alt="Open-FDD on PyPI"></a>
  <a href="https://bbartling.github.io/open-fdd/"><img src="https://img.shields.io/badge/docs-online-2563EB" alt="Online docs"></a>
  <a href="#agents"><img src="https://img.shields.io/badge/Grok%20bot-skills-000000?logo=x&logoColor=white" alt="Open-FDD Grok bot skills"></a>
</p>

- **Rules:** air handlers, VAVs, plant, boilers, heat pumps, meters and sensors, in plain SQL. The same SQL runs on
  DuckDB, PostgreSQL, TimescaleDB and DataFusion.
- **SI only:** the math is in SI units. Imperial data is converted before the rules run.
- **No site-specific code:** inputs are bound by role (ASHRAE 223P names, Haystack tags).
- **Vendor neutral:** use the SQL in your own application or warehouse. No platform or permanent tables required. RDF is optional.
- **Want a ready-made UI?** Run the [Open-FDD plugin for Normal Framework](https://github.com/normalframework/nf-open-fdd).

## Where to look

| | |
|---|---|
| Rules | [SQL cookbook](https://bbartling.github.io/open-fdd/rules/sql-cookbook.html) · [pandas cookbook](https://bbartling.github.io/open-fdd/rules/pandas-cookbook.html) · [`sql/fdd/`](https://github.com/bbartling/open-fdd/blob/master/sql/fdd/README.md) |
| SQL == pandas | [Parity notebooks](https://github.com/bbartling/open-fdd/tree/master/examples/notebooks) (committed per release; executed in CI) · [parity report](https://bbartling.github.io/open-fdd/rules/parity.html) · [how it is tested](https://github.com/bbartling/open-fdd/blob/master/docs/testing-parity.md) |
| Your own database | [SQL-only quickstart](https://bbartling.github.io/open-fdd/rules/sql-only-quickstart.html): PostgreSQL or DuckDB, no platform needed |
| Python package | [PyPI tools and examples](https://bbartling.github.io/open-fdd/pypi-agent-tools.html) |
| NF plugin | [normalframework/nf-open-fdd](https://github.com/normalframework/nf-open-fdd) · [install guide](https://bbartling.github.io/open-fdd/install.html) |

### Example notebooks

| Computation | Kind | Notebook |
|---|---|---|
| ECON-1 | Fault | [economizer stuck closed](https://github.com/bbartling/open-fdd/blob/master/examples/notebooks/fault_detection/economizers/ECON-1.ipynb) |
| VAV-1 | Fault | [zone comfort band](https://github.com/bbartling/open-fdd/blob/master/examples/notebooks/fault_detection/vav/VAV-1.ipynb) |
| SV-SPIKE | Fault | [sensor spike](https://github.com/bbartling/open-fdd/blob/master/examples/notebooks/fault_detection/sensor_validation/SV-SPIKE.ipynb) |
| CHW-1 | Fault | [chilled-water no-load](https://github.com/bbartling/open-fdd/blob/master/examples/notebooks/fault_detection/central_plant/CHW-1.ipynb) |
| economizer_metrics | Analytics | [free-cooling fit](https://github.com/bbartling/open-fdd/blob/master/examples/notebooks/analytics/economizer_performance/economizer_metrics.ipynb) |
| zone_comfort | Analytics | [comfort band share](https://github.com/bbartling/open-fdd/blob/master/examples/notebooks/analytics/zone_comfort/zone_comfort.ipynb) |

## Quick start

```bash
pip install open-fdd
pip install "open-fdd[duckdb]"
```

The bare install is ECM and ROI calculators (stdlib). Combine extras in one command, for example
`pip install "open-fdd[oracle,duckdb,nf]"`.

| Extra | Adds |
|---|---|
| `open-fdd[oracle]` | pandas FDD rules and parity reference |
| `open-fdd[duckdb]` | DuckDB for offline SQL rules |
| `open-fdd[nf]` | read a Normal Framework box (pandas rules included) |
| `open-fdd[rdf]` | Turtle parse and SPARQL on exports |
| `open-fdd[reporting]` | DOCX and XLSX engineering findings |
| `open-fdd[analytics]` | motor hours, OAT bins, and M&V helpers |
| `open-fdd[anomaly]` | z-score, MAD, STL, and Isolation Forest screening |
| `open-fdd[ml]` | ML detectors and the LBNL AHU benchmark |
| `open-fdd[ml-copod]` | COPOD detector (pyod) |
| `open-fdd[notebook]` | parity notebook API and plots |
| `open-fdd[postgres]` | standalone PostgreSQL parity driver |
| `open-fdd[ecm-web]` | optional FastAPI ECM demo UI |
| `open-fdd[ontology]` | ontology coverage audit and model doctor |
| `open-fdd[ontology-shacl]` | SHACL validation (pySHACL) |
| `open-fdd[ontology-align]` | 223P closure (OntoEnv) and Shifty |

Contributor-only extras (`test`, `dev`, `release`) are listed on
[PyPI agent tools](https://bbartling.github.io/open-fdd/pypi-agent-tools.html).

```bash
python3 -m pytest tests -q
```

That run includes the pandas == SQL parity tests.

Python 3.11 to 3.14. The PyPI package (4.x) is versioned separately from the rules and app releases (5.x).

## Repository

| Path | Contents |
|---|---|
| `sql/fdd/` | Fault rules, registry, tuning catalog; generated packs in `sql/fdd/generated/` |
| `sql/analytics/` | Read-only analytics SQL; pandas twins in `open_fdd/analytics/` |
| `open_fdd/` | PyPI package: pandas rules, parity harness, analytics, ML and anomaly tools |
| `tests/parity/` | pandas == SQL parity and stress tests |
| `roles/` | Point-role contract (223P names, Haystack binding) |
| `open_fdd/notebook/` | The notebook API (`pip install "open-fdd[notebook]"`) behind the parity notebooks; `scripts/gen_parity_notebooks.py` builds them |
| `nf-app/` | Frozen copy of the NF plugin; development continues in nf-open-fdd |

## Agents

Coding agents start at [AGENTS.md](https://github.com/bbartling/open-fdd/blob/master/AGENTS.md). Grok users can use the shared [Open-FDD Grok Bot](https://x.ai/bot/COWOKNgQRUjlFqo6m0DY7).

| Area | Skills |
|---|---|
| Rules | [add or tune a rule](https://github.com/bbartling/open-fdd/blob/master/openfdd_agent_spec/skills/add-or-tune-fdd-rule.md) · [ML FDD](https://github.com/bbartling/open-fdd/blob/master/openfdd_agent_spec/skills/ml-fdd.md) · [ontology audit](https://github.com/bbartling/open-fdd/blob/master/openfdd_agent_spec/skills/audit-ontology-coverage.md) |
| Python | [NF agent tools](https://github.com/bbartling/open-fdd/blob/master/openfdd_agent_spec/skills/pypi-nf-agent.md) · [security checks](https://github.com/bbartling/open-fdd/blob/master/openfdd_agent_spec/skills/security-checks.md) · [TypeScript](https://github.com/bbartling/open-fdd/blob/master/openfdd_agent_spec/skills/typescript.md) |
| NF plugin | [RCx chart](https://github.com/bbartling/open-fdd/blob/master/openfdd_agent_spec/skills/add-rcx-chart.md) · [model a site](https://github.com/bbartling/open-fdd/blob/master/openfdd_agent_spec/skills/model-a-site-in-nf.md) · [deploy](https://github.com/bbartling/open-fdd/blob/master/openfdd_agent_spec/skills/deploy-to-nf-box.md) · [install and upgrade](https://github.com/bbartling/open-fdd/blob/master/openfdd_agent_spec/skills/install-upgrade-troubleshoot.md) · [BACnet check](https://github.com/bbartling/open-fdd/blob/master/openfdd_agent_spec/skills/bacnet-validate.md) · [NF gotchas](https://github.com/bbartling/open-fdd/blob/master/openfdd_agent_spec/skills/nf-gotchas.md) |

## Support

Questions: [Discord](https://discord.gg/qjT3w9y3pu). Donations fund development and independent security testing:
[PayPal](https://paypal.me/benbartling20).

MIT license. See [LICENSE](https://github.com/bbartling/open-fdd/blob/master/LICENSE) and [CHANGELOG.md](https://github.com/bbartling/open-fdd/blob/master/CHANGELOG.md).
