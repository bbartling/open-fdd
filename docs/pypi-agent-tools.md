---
title: PyPI agent tools
nav_order: 4
---

# PyPI agent tools

[`open-fdd`](https://pypi.org/project/open-fdd/) on PyPI is the Python toolbox an AI agent (or an engineer) runs next
to the Open-FDD app. Everything is SI and read-only toward the building system. Package versions (4.x) are separate
from the app (5.x). Python 3.11 or newer (3.11-3.14 tested, 3.14 is the default).

```bash
pip install open-fdd
pip install "open-fdd[anomaly,ml]"
```

The bare install is ECM and ROI calculators (stdlib). Combine extras in one command when you need several.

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

From a repo checkout, contributors use `pip install -e ".[test]"` (pytest and parity deps),
`pip install -e ".[dev]"` (release and test tooling), or `pip install -e ".[release]"` (wheel upload only).
Those extras are not aimed at PyPI end users.

## Tools

| Tool | What it does | Extra | Example |
|---|---|---|---|
| Rules (`open_fdd.rules`) | pandas twins of the SQL fault rules, SI, same gates as the app | `oracle` | `from open_fdd.rules import run_all` |
| NF client (`open-fdd-nf`) | Read an NF box: model, roles, SI history, run the rules, summary report | `nf` | `open-fdd-nf rules --days 7` |
| NF device folder (`open-fdd-nf export-folder`) | One equipment's SI history + roles from the NF model as the `history_wide.csv` + `column_map.json` folder `open-fdd-anomaly` and `open-fdd-ml` read; stops on a unit it cannot convert (`--allow-skips` to keep the rest), lists unit-less and unmapped points | `nf` | `open-fdd-nf export-folder --equip AHU-1 --days 14 --out AHU_1` |
| SPARQL to DataFrame (`open-fdd-nf sparql`, `open_fdd.nf.sparql_data`) | SPARQL on the site model, matched points' history as SI DataFrames, then the rules | `nf` | `open-fdd-nf sparql "SELECT ..." --days 7 --rows` |
| NF analytics (`open-fdd-nf analyze`) | Weekly runtime, cooling OAT bins, economizer, fault timeline, run on the box | `nf` | `open-fdd-nf analyze weekly-runtime --days 28` |
| Analytics (`open_fdd.analytics`) | Motor hours, OAT bins, VAV health, metering and degree days, M&V change point, weather and psychrometrics | `analytics` | `from open_fdd.analytics import motor_run_hours_table` |
| Anomaly screen (`open-fdd-anomaly screen`) | Rolling z-score and MAD (pandas only), STL (statsmodels), opt-in Isolation Forest (scikit-learn) on a device folder, plots and scoreboard. The default `zscore,mad,stl` skips STL when statsmodels is missing | `anomaly` for STL / Isolation Forest; z-score and MAD run on the core install | `open-fdd-anomaly screen ./AHU_1 --out ./out` |
| SQL z-score (`--engine sql`, `open_fdd.analytics.sql_anomaly`) | The z-score as one portable SQL query over a point table (site, point key, equipment, role) and a sample table (site, point key, timestamp, SI value); `screen` builds both in-process from the device folder. Equals the pandas flags | `anomaly` (`duckdb`/`postgres` for those engines) | `open-fdd-anomaly screen ./AHU_1 --out ./out --methods zscore --engine sql` |
| RCx report (`open-fdd-anomaly report`) | Single-system or building FDD / RCx Typst report, PDF with `--compile` | `anomaly` | `open-fdd-anomaly report ./AHU_1 --out ./rpt --month 2026-06 --compile` |
| Engineering Findings (`open-fdd-report`) | Evidence-reviewed findings from a checklist, an NF box or a CSV: DOCX, XLSX, JSON | `reporting` | `open-fdd-report --csv export.csv --out ./findings --docx --xlsx` |
| ML detectors (`open-fdd-ml detect`) | PCA / SPE with contributions, gray-box residuals, mode-gated one-class SVM / COPOD, trained on known-good rows | `ml` (`ml-copod`) | `open-fdd-ml detect ./AHU_1 --method grey_box --train-until 2026-06-01 --out ./ml` |
| LBNL benchmark (`open-fdd-ml benchmark`) | Scores the rules and detectors on public LBNL AHU data: TPR, FPR, delay ([results](https://github.com/bbartling/open-fdd/blob/master/docs/ml/lbnl-ahu-benchmark.md)) | `ml` | `open-fdd-ml download && open-fdd-ml benchmark --out bench.md` |
| Device folder (`open-fdd-ml make-folder`) | Builds the `history_wide.csv` + `column_map.json` folder the anomaly and ML tools read, from any wide CSV (`--map ROLE=COLUMN`), an LBNL file or a synthetic example; `--list-roles` prints the 223P role names | `ml` | `open-fdd-ml make-folder trend.csv --time-col Time --map discharge_air_temperature=SAT --map supply_fan_operating_status=SF_S --out AHU_1` |
| Fault confidence (`open-fdd-ml confidence`) | Advisory screen of rule fault episodes from any SQL engine or pandas: `p_real` / `p_false_positive` / `p_tuning`, a label and a reason per episode, plus equipment and rule roll-ups ([guide](https://github.com/bbartling/open-fdd/blob/master/docs/ml/fault-confidence.md)) | `ml` | `open-fdd-ml confidence --flags flags.csv --history history.csv --out-dir out`; `open-fdd-ml confidence --evaluate --out-dir eval` |
| Method check (`open-fdd-ml methods`) | Roles each detector needs; with a folder, which can run and why not | `ml` | `open-fdd-ml methods ./AHU_1` |
| Ontology audit (`open-fdd-ontology-audit`) | Requirements sheet vs pinned Brick / 223P / Haystack snapshots (evidence-backed statuses); model doctor: standard vs Open-FDD vs site terms, identity, history links; SHACL with Shifty (`--engine shifty`, `--closure` for the vendored 223P imports) | `ontology` (`ontology-shacl`, `ontology-align`) | `open-fdd-ontology-audit req.xlsx --graph building.ttl --shacl --closure --out r` |
| Energy calcs (`open-fdd-ecm calc`) | Fan affinity, schedule reduction, OA sensible / total, economizer cap, CHW reset, kW/ton, boiler efficiency, condenser water | core | `open-fdd-ecm calc fan_affinity --json '{"design_kw":20,"hours":4000,"baseline_speed_fraction":1,"proposed_speed_fraction":0.8}'` |
| ROI (`open_fdd.ecm_engineering.finance`) | Simple payback and NPV with discount and escalation | core | `npv(50000, 12000, years=15, discount_rate=0.05)` |
| ECM workbooks (`open-fdd-ecm demo`, `stage2-workbook`) | Auditable Excel ECM workbooks with dual-rail inputs and assumptions | core | `open-fdd-ecm demo --out Demo_ECMs.xlsx` |
| EnergyPlus evidence (`open-fdd-ecm agent`) | Import EnergyPlus evidence; types `InputRail.ENERGYPLUS`, `SourceType.ENERGYPLUS_AUTOSIZED` / `_DERIVED`, provenance, honesty status (fitted vs ballpark) | core | `open-fdd-ecm agent import_energyplus_evidence evidence.json` |
| M&V (`ecm_engineering.changepoint`, `g14`) | IPMVP change-point baselines, ASHRAE Guideline 14 NMBE / CVRMSE | core | `from open_fdd.ecm_engineering import g14` |
| Parity (`open_fdd.parity`) | Seeded SI dataset and the pandas == SQL comparison | `oracle` | `python -c "from open_fdd.parity import generate, reference; print(len(reference(generate(seed=0, equips=2, days=1))))"` (the multi-engine stress run `tests/parity/stress.py` needs a repo checkout) |
| Version (`open-fdd-version`) | Package and app versions as JSON | core | `open-fdd-version --pretty` |

Which ML method first: the [LBNL benchmark](https://github.com/bbartling/open-fdd/blob/master/docs/ml/lbnl-ahu-benchmark.md)
scores each one on the same AHU data and is the reference. Start with the tuned rule pack. Among the detectors,
`grey_box` and `ocsvm` catch the most faults at a few percent false positives; `pca` and `copod` flag little either
way. The rolling `zscore` / `mad` screens need no training but flag many fault-free hours, so treat their flags as a
first look, not as faults. Each method needs certain roles: `open-fdd-ml methods ./AHU_1` lists them.

Agent skills for these tools: [`openfdd_agent_spec/skills/`](https://github.com/bbartling/open-fdd/tree/master/openfdd_agent_spec/skills).
More detail: [python-tools.md](https://github.com/bbartling/open-fdd/blob/master/docs/python-tools.md).
The 4.x ECM guide (engineering calcs, IPMVP, EnergyPlus purpose) was retired from the site in 5.0 and is kept in
[git history](https://github.com/bbartling/open-fdd/tree/aa8dcfa0b3970b2fed066242072e784972cd6ab8/docs/ecm).
