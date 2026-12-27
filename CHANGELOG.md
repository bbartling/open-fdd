# Changelog

Two version lines: the SQL rules (`VERSION`, tags `vX.Y.Z`) and the PyPI package
`open-fdd` (`pyproject.toml`, tags `open-fdd-vX.Y.Z`, which publish to PyPI).

## 5.2.2 - unreleased (rules) / open-fdd 4.7.2 (PyPI)

A fix release. Sites whose points come from more than one device can see faults that 5.2.0 and 5.2.1 reported as healthy.

### Upgrade

1. **SQL consumers:** run the pack's new `history_align_sql` (`schema/align_history.sql` in the rules zip) once after you fill `history`, before
   any rule. Do not skip it: rules no longer carry a value over a gap themselves.
2. **SQL consumers:** fill `input_point` with every role you map, not only outdoor air. VAV-7 and ZONE-TEMP-SP read it to tell a silent setpoint
   from one that does not exist.
3. **Rule files:** 84 of the 92 files change (`rule_hash` too). Expect less covered time on equipment with silent points, and results where
   there were none on sites polled at different times or rates.
4. **Hosts:** bind `terminal_unit_discharge_air_temperature` for the sensor sweeps. The catalog lists it as an input now. The setting
   `MODE_HOLD_SECONDS` is gone.

### Fixes

- **False PASS when devices are polled at different instants (#2162).** Run proof from the feeding air handler, weather and points on a
  second device never shared a row with the equipment's own points. VAV-7, SV-FLATLINE, SCHED-247, SCHED-MOTOR-OFFHRS, OAT-METEO, ZONE-RH,
  ZONE-TEMP-SP and PID-HUNT-1 lost their faults or their result. One shared step now puts every role on the equipment's own clock:
  latest earlier value, at most one hour old, 25 minutes for weather (ADR-019). It also covers points polled at any other rate and samples that
  were lost.
- **An unknown input is no longer a pass, nor a fault.** A setpoint, sensor, command, run proof or fan status is known for an hour after its last
  sample. After that the rule counts no covered time and no fault. Rules reported a whole healthy day from a sensor that stopped after half an
  hour, and some, such as FC8, read a silent valve command as "closed" and reported faults. The time of the known hour still counts.
  This covers a setpoint that is mapped and sent nothing in the window. ADR-015 has the rule.
- **No rule passes a unit it never saw run (#2124).** A duct pressure sensor that stopped before the fan started gave FC1 a PASS, 0 h, from the
  hours the fan was off. FC1 to FC15, XS-MIX, VAV-4, VAV-6, COIL-PERF and FILTER-LOAD now give no result (NULL) without active hours, as the other
  gated rules did. The GL36 rules also give no result when the unit ran for less than 5 % of the window: they said 0 hours, whatever they found.
  COIL-PERF and FILTER-LOAD no longer count running time in which their valve, temperatures, filter pressure or airflow sent nothing.
- **VAV-7 measures its fixed-airflow hour in time.** It counted twelve rows, which is twelve minutes on points read every minute, and called healthy
  boxes stuck. One absurd airflow value no longer stops the rule on PostgreSQL.
- **SV-FLATLINE finds a stuck sensor that reports every 31 to 60 minutes.** It said PASS. A sensor that reports less often than hourly is not
  assessed. A flat line needs four equal readings where a sensor reports slower than every half hour; fewer can be chance.
- **CHW-NOLOAD-1 without a load input has no fault hours and no covered time.** It said PASS with a full day covered.
- **FCU-MODE-CYCLE no longer counts a missed cooling sample as a mode change,** and does not judge a unit whose heating or cooling command is silent.
- **VAV-7 reads a fixed airflow from real samples only.** The carried copies of the last sample looked like a fixed flow on a healthy box whose airflow reports every 45 minutes or slower, or stops. A fixed flow now needs three samples over 40 minutes.
- **A silent occupancy point is no longer "occupied"** in ZONE-TEMP-SP, ZONE-RH, ZONE-CO2-HI and VAV-1. It gave false faults at night. That time is not judged now.
- **SV-FLATLINE leaves healthy sensors with a coarse display alone.** A sensor that shows half degrees or whole percent stands still for hours. How long is "flat" now follows the smallest step between values the sensor holds: 1 hour as before for fine steps, 9 hours for half degrees, 12 at most. One odd or averaged reading does not count. A sensor that changes fewer than three times, or fewer than 2.5 times a day, is stuck: its few jumps do not lengthen the wait. Two changes about eight hours apart in a 24-hour window are not judged: that is a sensor with three changes a day as much as a stuck one that jumps twice. A run of fewer than four readings is not judged.
- **SV-FLATLINE joins samples of an hourly sensor that is one poll late** (65 minutes instead of 60).
- **ECON-3, ECON-6 and ECON-7 without web weather have no result.** The start-up check answered for the first sample.
- **VAV-1, SCHED-1 and the zone metrics hold a zone sample for one hour, not two.**
- **FCU-SENSOR-NULL counts time without a known reading.** A zone sensor that reports slowly but regularly is held for up to an hour, so it is
  no longer called missing. One that stops still is. SV-STALE reports slow sensors.
- **PID-HUNT-1 judges terminal boxes.** It asked for a supply-fan point, which a box does not have, so every box was not assessed. It
  uses the run proof of the feeding air handler now. With no proof at all it is still not assessed.
- **pandas CMD-1, VLV-1 and DMP-1 no longer read a missing command as off or closed.** The SQL never did.
- **Terminal-unit discharge temperature is swept again (#2163).** SV-RANGE, SV-FLATLINE, SV-SPIKE, SV-STALE and SV-RATE left out
  `terminal_unit_discharge_air_temperature`. It has the limits of `discharge_air_temperature`. A test now requires every measured
  temperature input to be swept or listed with a reason.
- **Binding:** a derived role is never bound from tags, and a role with custom markers needs all of them on the point. A hot-water
  pressure sensor could fill `hot_water_reset_request_count`.

## 5.2.1 - 2026-12-24 (rules) / open-fdd 4.7.1 (PyPI)

A fix release. The 92 rule files are unchanged and give the same fault hours as 5.2.0. The Python package had errors that could
change a result, so read the upgrade steps if you use it.

### Upgrade

1. **SQL consumers:** nothing to change. Every rule file and `rule_hash` is the same as 5.2.0. The rules zip has a new `README.md`, and
   `rules-manifest.json` has a new `run_proof` field.
2. **Python, points bound with `open_fdd.binding` or `open_fdd.nf`:** fault hours can change. Damper, valve and fan-speed points now take
   their scale from the declared unit. A point with no unit, or a unit that is not a percent or a fraction, is skipped with a
   reason: give it `%` or `ratio`.
3. **Python, rules run with your own settings:** fault hours can change for the rules listed below, to match the SQL. With default settings
   they stay the same on every parity dataset. These edge cases now follow the SQL: a negative outdoor-air estimate in FC6, a missing
   damper reading in VAV-5, ECON-2 and VAV-6 when the fan and the run proof disagree, FC1, FC2 and FC10 to FC15 when the data starts
   with the fan running (up to 10 minutes more), VAV-4 on unevenly spaced samples, and 13 rules on data with a
   step shorter than 5 minutes.
4. **Python, saved settings:** `pump_hi` (CHW-2, CHW-4), `flow_frac` (FILTER-LOAD) and `zone_sat_fraction` (SCHED-MOTOR-OFFHRS) are fractions
   from 0 to 1, and `reset_slope` (RESET-1) is a percent, as in the tuning catalog and the SQL. A saved fraction above 1, such as 50,
   now raises an error: divide it by 100. A negative or NaN value is refused too. `run_batch` stops at the first refused value, so
   correct saved settings before you upgrade a scheduled job.

### Percent scale

- **A valve at 1 % was read as fully open.** When the largest value in the window was 1.5 or less, the Python binding multiplied
  everything by 100 and ignored the unit, so the answer could also change with the window. Now `%` stays as it is, `ratio` and
  Bool are multiplied by 100, and anything else is skipped. The CSV reader made the same guess for a column without a unit.
- A Bool point is 0 or 100 %, also when its history stores 0 and 100.

### Which point fills a role

- A point that carries a role's own markers now wins over a point that only matches the role's alternative markers. Both counted
  the same before, so the name decided: another heating valve could take the place of the reheat valve and hide a fault.
- When the best point has a unit the role cannot use, the next matching point fills the role. The rule was skipped before.

### The pandas twins follow the settings

- **Settings the SQL obeyed and pandas did not:** ECON-1, ECON-3, ECON-4, ECON-5, ECON-7, VAV-1, VAV-5, VAV-7, FC1, FC6, PID-HUNT-1, RESET-1, XS-CLIP,
  XS-COPY, SV-FLATLINE (`actuator_move`) and SV-RATE (`sensor_span`, `steady_fault_per_hour`). FAULT-ELAPSED-HOURS and ZONE-COMFORT-PCT
  ignored them only in the notebook `compare()`.
- **FCU-MODE-CYCLE** is not assessed when no valve ever opens past `mode_valve_min`, as in the SQL. pandas reported a clean pass.
- **`require_run_proof` = 0:** pandas divided the fault hours by a smaller number of hours than the SQL, so `fault_pct` was too high. ECON-2
  and VAV-6 also kept a fan test that the SQL does not have.
- **FC1, FC2 and FC10 to FC15** counted the first sample of a window as a fan start and left out up to 10 minutes. The SQL does not.
- **On data with a step shorter than 5 minutes**, AHU-SIMUL, CHW-2, CHW-4, DMP-1, FC4, PID-HUNT-1, RESET-1, TRIM-1, VAV-3, VAV-4, VAV-5, VAV-7 and
  VLV-1 left out the first minutes after every start. The SQL does not.
- **VAV-4** counted samples for its 1.5 hours. It now adds up the time, as the SQL does.
- **ECON-2** gives no result when the equipment was never proven on. pandas reported a clean pass.
- **SV-RATE** in pandas does not judge a sensor whose samples are all more than one hour apart, as in the SQL.
- A test now moves every numeric setting to its minimum and maximum and compares pandas with SQL.

### Rules zip

- **`README.md`** with a worked FC1 example and its answer. It also says that everything must run in one session, and that a missing
  `operating_status` means not assessed, never healthy.
- **`schema/inputs.sql` said fraction commands are 0-1.** Dampers, valves and fan speed are 0 to 100: loading 0.95 for 95 % gave FC1 a false healthy
  answer. The file now lists the percent columns.

### Notebooks

- **The pandas code shown now gives the answer of the shipped function**, also when an input is missing. In 13 notebooks it lost an early
  `return` and crashed or ran on, in others it stopped before the result or showed another equation (COIL-PERF, SCHED-247). A test runs
  the shown code of every rule.
- **The SQL shown is now the rule.** Many notebooks showed a shared step, such as the streak counter, in place of the fault test, and a few showed
  SQL that is in no shipped file. The fault notebooks now show the step that decides the fault, cut from the shipped file, in at most 20 lines
  with the default settings named; a long occupancy test is written as `is_unoccupied()`. Analytics notebooks show the query without its
  shared steps. `mech_cooling_oat_bins` and `motor_weekly_runtime` stop before the final sum, which `nb.analytics(name).sql` has.
- **Easier to read.** Shown SQL and pandas stay within 120 columns (some lines had 315), the setup code of the 22 analytics notebooks is
  two lines, and each ends with how to read the result, most fault notebooks also with one setting to try. The analytics tables list 20 rows and count the
  rest; nine notebooks were 1.4 to 24 MB, too large for GitHub to show, and are now under 1 MB.
- `tests/test_notebook_quality.py` checks the layout, the sizes and the recorded results on every pull request, and again on the notebooks each master build executes.
- Each notebook says how DataFusion runs the query. 80 of the 92 rules run the same text; 12 have up to 5 lines respelled, never in the fault test.
- economizer_metrics shows SQL that PostgreSQL also accepts.
- `open_fdd.notebook` imports without matplotlib. Only `plot()` needs it, so `open-fdd[oracle,duckdb]` can run and compare rules.
  A table or a plot that needs jinja2 or IPython says how to install it.
- `nb.analytics(name).sql` has its fragments inlined, as the notebooks say.

### Removed

- `open_fdd.nf.read_turtle`, which read an export that no longer exists. `open_fdd.binding.turtle.read_turtle` stays.

## 5.2.0 - 2026-12-23 (rules) / open-fdd 4.7.0 (PyPI)

Core is vendor neutral: portable SQL rules you can run in your own database, with an optional RDF path to bind a building model.

### Upgrade

1. **SQL consumers:** take the new rules zip or `pack-postgres.json`. Tables, helpers, inputs, roles and tuning keys are the same as
   5.1.3. Twenty rules have faster SQL with the same results, so their `rule_hash` changes. No fault-hour change is expected.
2. **Python:** `open-fdd` 4.7.0. `open_fdd.parity.datafusion_sql.decorrelate_nested_weather_exists` and its SQL file are gone.
3. **Normal Framework:** install the plugin from [normalframework/nf-open-fdd](https://github.com/normalframework/nf-open-fdd/releases).
   Core no longer contains the app or attaches its zips.
4. **RDF bindings (pilot in 5.2.0 previews):** re-sync each site. Units on on/off and count points are now checked, and `model_hash` changes.

### Standalone SQL and optional RDF bindings ([#2119](https://github.com/bbartling/open-fdd/issues/2119), [#2016](https://github.com/bbartling/open-fdd/issues/2016))

- **5.1.3 merged in.** 5.2.0 now carries every 5.1.3 rule and parity fix.
- **PostgreSQL is tested, not only documented.** The release rules zip runs all 92 rules on an empty PostgreSQL database with
  no permanent tables, and the RDF bindings sync, upgrade and roll back on PostgreSQL as well as DuckDB. The sync used
  DuckDB-only statements before and could not run on PostgreSQL.
- **From bindings to rule inputs.** `open_fdd.rdf_bindings.history_sql` renders the SQL that joins the bindings to your
  historian. It applies the stored unit conversion, which nothing did before: a degF point was marked eligible and reached
  the rule unconverted. Run proof comes only from a bound point and is never assumed. Sensor rules also get the run proof and
  setpoints they read, and with a window SV-STALE reports a bound sensor that sent nothing.
- **SHACL shapes for all 92 fault rules**, generated from the rule catalog and the shipped SQL (`open_fdd.rdf_bindings.catalog_shapes`), so there
  is no second list of rule inputs to maintain. CI runs every rule through RDF, SHACL and the shared tables on PostgreSQL with
  mixed units and compares every result with the same data loaded directly. Not covered yet: weather points shared by a site,
  run proof taken from the equipment that feeds a box (both stay unassessed), and shapes for the 22 analytics.
- **One notebook per computation.** The nine large family notebooks (13 MB) are now short pages that link to the 114
  individual ones ([#2136](https://github.com/bbartling/open-fdd/issues/2136)). CI still builds and executes the family versions.
- **Unit coverage.** Every SI unit in the input contract converts from the common QUDT units (airflow, power, energy, current
  and humidity were always `UNIT_MISSING_OR_INVALID` before), using the factors in `unit_factors.json`. On/off and count
  points reject a physical or unknown unit; before, any unit passed.
- **Model defects are reported.** A required point with no historian series was `ELIGIBLE`; it is now `NOT_ASSESSED`. A
  missing sensor left no row; it now has one. Two sensors claiming one series broke the site sync; they are now
  `AMBIGUOUS_EXTERNAL_REF`, also when the sensors belong to different equipment or are two required inputs of one rule. `model_hash` now covers the model that was ingested, so an edited model changes it.
- **Unused SQL fragment removed.** `textbook_trim1_fan_tail` lost its only user in 5.1.3. Rendered rule SQL is
  byte-identical, and a test keeps new unused fragments out.

- **Slow checks fixed; results unchanged.** Twenty rules have new SQL text since 5.1.3, with identical results.
  - Sixteen rules decide whether weather can stand in for a missing outdoor sensor. They tested every weather row against
    every history row; they now read both once in time order. On DuckDB a week of data for four units took about two minutes
    and now takes about one second. DataFusion runs the new form without a rewrite.
  - SV-FLATLINE, SV-RANGE, SV-SPIKE and SV-RATE gave PostgreSQL a row estimate near zero, so it compared every sample with
    every other one. An equivalent filter (`stream_kind <> 0`) fixes the estimate.
- **Root cause ([#2032](https://github.com/bbartling/open-fdd/issues/2032)).** When an upstream fault started before the fault
  on nearer equipment it feeds, the upstream one now leads the chain (a pump that failed before the AHU, for every zone below).
  Later, simultaneous, inferred or likely-false faults earn no such credit, nor do data-quality rules or equipment with
  doubtful sensors, and every fault stays in the list. Equal scores rank by start time.
- **The notebooks show code that works.** Functions in the pandas cells had lost their `return` or were cut short, 13 analytics
  queries had a comma before `SELECT` that only DuckDB 2 accepts, and the help line of every analytics notebook named the wrong call.
- **`open-fdd-datafusion run`** runs all 92 rules by default, and `--compare-pandas` compares exactly the rules it ran.

### PyPI package version

- `open-fdd` is 4.7.0. 5.1.3 changed `open_fdd/` but kept `4.6.2`, which PyPI already serves with the 5.1.2 tree.
  `scripts/check_package_version.py` now fails a PR that changes the package under a released version.

### Continuous integration ([#2073](https://github.com/bbartling/open-fdd/issues/2073))

- **Normal Framework plugin checks moved out of core.** The plugin's UI, hook, install-zip, front-door and ZAP checks run in
  [normalframework/nf-open-fdd](https://github.com/normalframework/nf-open-fdd), which also releases the install zips. Core
  keeps `core-checks.yml`: generated artifacts, and pandas == SQL on TimescaleDB.
- **`pip-audit`** now checks the Python packages for known vulnerabilities on every PR.
- The rules zip release writes the release notes.

### Core is Python and SQL only ([#2073](https://github.com/bbartling/open-fdd/issues/2073))

- **The Normal Framework app left core.** `nf-app/`, `shared/`, `contract/`, `openapi/`, `deploy/`, the installer, its tests, its runbooks
  and every Node step are gone. They live in [normalframework/nf-open-fdd](https://github.com/normalframework/nf-open-fdd). The last core
  release that carries them is [v5.1.3](https://github.com/bbartling/open-fdd/tree/v5.1.3). `scripts/check_minimal_core_boundary.py` fails a
  PR that brings platform code or JavaScript back.
- **TimescaleDB is tested through core's own tables.** The parity test now stores raw samples in a plain hypertable, converts them
  through `fdd.point` and `fdd.input_sample`, runs the 92 rules and reads the answers back from `fdd.rule_result`, in SI and in
  imperial source units, weather included. Every stored column is overwritten and read back. Before, it ran the plugin's loader on
  the plugin's tables.
- **Two checks that were silently skipped run again.** The `core.sql` migration scenarios and the catalog comparison needed a JavaScript
  package nobody installed; they now run on PostgreSQL. `core.catalog.json` no longer lists the `NOT NULL` constraint rows only
  PostgreSQL 18 reports (each column still has `not_null`).
- **The synthetic datasets are pinned by hash**, recorded while they still matched the JavaScript original value for value.
- **Removed from the package:** `open_fdd.migration` (its removal gate has served its purpose). `host_artifact_contract.json` is 2.0.0 and
  describes any host. `open_fdd.nf` stays as an optional read-only client; no rule, engine or binding imports it.
  Its `sparql_data` module, `open-fdd-nf sparql`, and `--from-nf` of `open-fdd-ontology-audit` and `open-fdd-rca` are gone: they read
  hooks the Normal Framework plugin no longer has. Both tools take any Turtle file with `--graph`.
- **Engine names:** the parity tools call Python DuckDB `duckdb`; `duckdb-py` is gone.

## 5.1.3 - 2026-12-22 (app) / open-fdd 4.6.2 (PyPI)

Release line on `release/5.1.3` through `61dc02cf` ([#2128](https://github.com/bbartling/open-fdd/pull/2128) / [#2126](https://github.com/bbartling/open-fdd/issues/2126); merges [#2129](https://github.com/bbartling/open-fdd/pull/2129) through [#2150](https://github.com/bbartling/open-fdd/pull/2150)).

### Version plan (app vs PyPI)

| Line | 5.1.3 closeout ([#2128](https://github.com/bbartling/open-fdd/pull/2128)) |
| --- | --- |
| NF app | **`5.1.3`** in `VERSION` and `nf-app/package.json`; owner tag **`v5.1.3`** (nf-app release workflow). |
| PyPI `open-fdd` | **`4.6.2`** unchanged in `pyproject.toml`; tag **`open-fdd-v4.6.2`** is already published. **No** new wheel version or PyPI publish in this PR. A separate ship needs an unused `project.version` and matching `open-fdd-v*` tag before stamp validation. |
| Packaged SQL / Python data | Same bytes as `61dc02cf` on `release/5.1.3`; [#2128](https://github.com/bbartling/open-fdd/pull/2128) syncs notebook `.ipynb` stamps/outputs only. |

Host detail in [docs/migration/upgrade-5.1.3.md](docs/migration/upgrade-5.1.3.md);
obsolete footprint inventory in [docs/migration/obsolete-deps-inventory-5.1.3.md](https://github.com/bbartling/open-fdd/blob/v5.1.3/docs/migration/obsolete-deps-inventory-5.1.3.md). Ledger
[#2119](https://github.com/bbartling/open-fdd/issues/2119); contract Gate 0 [#2118](https://github.com/bbartling/open-fdd/issues/2118).

### Upgrade

1. `doctor nf-app/app.json`, `install nf-app/app.json`, verify `fdd` hook + Overview (same flow as 5.1.2; manifest required on `doctor`).
2. **Timescale:** after [#2129](https://github.com/bbartling/open-fdd/pull/2129), fault hours may shift versus 5.1.2 on sites with irregular sampling, jitter, COV histories, or async timestamps (raw source times replace `time_bucket` averages). Edge and inject parity profiles are 92/92 on the Timescale path in CI.
3. **Qualification:** compare full SQL row sets (equipment + per-sensor identity); missing or invented rows fail release tests ([#2123](https://github.com/bbartling/open-fdd/issues/2123) / [#2131](https://github.com/bbartling/open-fdd/pull/2131)).
4. **Missing-input semantics** ([#2124](https://github.com/bbartling/open-fdd/issues/2124), [#2132](https://github.com/bbartling/open-fdd/pull/2132)): utility/history sidecars are unassessed only when they stay omitted **after** optional `dataset` fallback in `reference_from_frames`; filled sidecars can produce assessed PASS/FAULT with measured hours. Omitted with no fill → not healthy zero — see migration doc.

### Behavior changes

- **Timescale raw timestamps ([#2122](https://github.com/bbartling/open-fdd/issues/2122), [#2129](https://github.com/bbartling/open-fdd/pull/2129)).** Shipped: `loadHistory` / `sensor_history` emit source sample times; DuckDB and Timescale scratch `history` / `sensor_history` cells align. Duplicate instant policy is explicit (`history_grain` / `max_per_column`); nf-open-fdd pin must follow.
- **Strict parity comparator ([#2123](https://github.com/bbartling/open-fdd/issues/2123), [#2131](https://github.com/bbartling/open-fdd/pull/2131)).** Shipped: release qualification uses `Policy.strict` (default) so `compare` rejects missing, invented, duplicate, or conflicting SQL row **identities** (extra equipment or sensor rows fail before hour comparison); `Verdict.to_dict()` carries `invented_rows`, `missing_rows`, and related diagnostics. Parity does not require every catalog `output_columns` field on every compared row — see migration doc.
- **Missing / unassessed metrics ([#2124](https://github.com/bbartling/open-fdd/issues/2124), [#2132](https://github.com/bbartling/open-fdd/pull/2132)).** Shipped: unassessed paths omit `fault_hours` in pandas twins (SQL `NULL`). `reference_from_frames` fills omitted sidecars from `dataset` when provided; utility status depends on history + utility together (`[]` on either sidecar → `NOT_ASSESSED_EMPTY` when the other is present). **`FAULT-ELAPSED-HOURS`** with zero forward hold is `NOT_ASSESSED` / SQL NULL (not a measured zero). See migration doc (output columns, `fault_pct` denominators, strict hour diagnostics).
- **Integrator docs ([#2126](https://github.com/bbartling/open-fdd/issues/2126)).** Migration guide documents mandatory `output_columns`, per-class `fault_pct` denominators, and `compare()` diagnostics (**column absent** vs **NULL** for `active_hours`).
- **Engineering notebook library ([#2137](https://github.com/bbartling/open-fdd/pull/2137), [#2146](https://github.com/bbartling/open-fdd/pull/2146), [#2127](https://github.com/bbartling/open-fdd/issues/2127)).** Shipped: `scripts/gen_engineering_notebooks.py`, **114** executed computation notebooks under `examples/notebooks/`, catalog READMEs, and `tests/test_engineering_notebooks.py`.
- **SCHED-MOTOR-OFFHRS unassessed vs measured zero ([#2124](https://github.com/bbartling/open-fdd/issues/2124), [#2150](https://github.com/bbartling/open-fdd/pull/2150)).** Shipped: when forward hold sums to zero, SQL returns **NULL** `fault_hours` / `fault_pct` (`covered_hours` 0); pandas reports `NOT_ASSESSED_NO_COVERED_TIME` with omitted hours. Measured motor-off intervals still report **`0.0` h** with positive covered time. Strict `compare` rejects non-NULL SQL `fault_hours` against pandas `SKIPPED_MISSING_ROLES` for **this rule only** (scoped guard; not a global CHW-NOLOAD change). Notebook outputs for this rule were refreshed on release ([#2150](https://github.com/bbartling/open-fdd/pull/2150)); no second full-library regen in [#2128](https://github.com/bbartling/open-fdd/pull/2128).
- **SQL renderer audit ([#2125](https://github.com/bbartling/open-fdd/issues/2125), [#2130](https://github.com/bbartling/open-fdd/pull/2130)).** Shipped: shared include scanner (comments/literals), nested includes, SV-SPIKE tuning bounds; **114/114** authored templates unchanged; shipped pack SQL equivalent on live rules.
- **UTIL-MONTHLY mixed-month parity ([#2124](https://github.com/bbartling/open-fdd/issues/2124), [#2144](https://github.com/bbartling/open-fdd/pull/2144)).** Shipped: directed synthetic coverage when one month has BAS overlap and another does not.
- **UTIL-MONTHLY zero and net-export bills ([#2124](https://github.com/bbartling/open-fdd/issues/2124), [#2147](https://github.com/bbartling/open-fdd/pull/2147)).** Shipped: consumption-only months assess overlapping zero or negative utility kWh (percent deviation with absolute floor) instead of `NOT_ASSESSED_NO_OVERLAP`; nonfinite BAS is filtered before SQL aggregation.
- **Fan-off assessment contract ([#2123](https://github.com/bbartling/open-fdd/issues/2123), [#2124](https://github.com/bbartling/open-fdd/issues/2124), [#2149](https://github.com/bbartling/open-fdd/pull/2149)).** Shipped: when supply fan proof is off, SQL returns NULL `fault_hours` / `fault_pct` and **0** `active_hours` for fan-gated rules (`AHU-SATDEV`, `PID-HUNT-1`, `TRIM-1`, …); strict `compare` rejects finite SQL hours or nonzero `active_hours` against pandas `SKIPPED_EQUIPMENT_OFF`. NF consumers map NULL to not-assessed.
- **AVG-ZONE-TEMP FP bands ([#2145](https://github.com/bbartling/open-fdd/pull/2145)).** Shipped: documented abs/rel tolerances for legitimate DataFusion float variation on zone °C metrics only; identity and row membership stay exact.
- **Textbook SQL changelog accuracy ([#2126](https://github.com/bbartling/open-fdd/issues/2126)).** Parity guarantees **numerical equivalence** (fault hours, analytics); expanded pack **text** may differ from pre–textbook-rollout renders while pilots stay pinned in `tests/test_textbook_sql_pilots.py` (see corrected 5.1.2 note below).
- **SV-RANGE / SV-SPIKE / SV-RATE hosts.** Tuning keys `range_scale_*` and `spike_scale_*` scale rendered bands; SV-RATE stays one row per sensor (`equipment_id`, `series_id`, `sensor_role`). See migration doc.
- **DuckDB loads or fails.** Node `@duckdb/node-api` 2.0.1-r.1 on supported platforms only; no engine substitution. PyPI notebooks need `duckdb>=2.0.1` via the `notebook` extra.

### Out of scope for 5.1.3

- **`nf-app/` removal ([#2073](https://github.com/bbartling/open-fdd/issues/2073))** stays milestone **5.2.0** (nf-open-fdd pin/sync; audit-only through 5.1.2).

## 5.1.2 - 2026-12-20 (app) / open-fdd 4.6.2 (PyPI)

### Upgrade

1. `python3 scripts/nf/hooks/nf_app_sync.py --env ~/.secrets/nf_console.env doctor`
2. `python3 scripts/nf/hooks/nf_app_sync.py --env ~/.secrets/nf_console.env install nf-app/app.json` (keeps your options).
3. Verify: `doctor`, one `fdd` hook run and the Overview. Reload with `?v=N`.

Fault hours to expect (summary; detail below):

- **`zone_satisfied_fraction` derivation (#2077):** SCHED-MOTOR-OFFHRS on parity and synthetic datasets uses
  `zone_satisfied_fraction_pandas` from zone temperatures, not a history column. Hours move on inject/basic/edge profiles;
  republish `parity_hashes.json` when you pin dataset hashes. `GENERATOR_VERSION` is **18** (was 17).
- **Binding precedence (#2076):** equipment-own points win over site-level points for the same role; weather sidecar is
  site-level weather only; single-zone AHUs derive zone fraction from their own zone sensor. Sites with duplicate bindings
  or shared weather sidecars may see hour changes on HW-OAT-1, MECH-OAT-1, economizer rules, and SCHED-MOTOR-OFFHRS.
- **SV-SPIKE tuning (#2078):** `spike_scale` and per-quantity `spike_scale_*` keys now scale the rendered SQL bands;
  tuning them changes fault hours (pandas == SQL).
- **5.1.1 behavior** (missing input unknown, fan-on gate, TRIM-1/RESET-1, ECON-4/OA-1 min-OA, shared OAT-METEO, and the
  rest) is unchanged from the 5.1.1 release notes; upgrade from 5.1.0 or earlier still follows that section first.

Parity notebooks (#2071): nine notebooks and the index live under `examples/notebooks/` on **`release/5.1.2`**. They show
authored rule SQL (10–20 line templates, #2075), DataFusion, and pandas side by side. **#2071 stays open** until this
release merges to `master` and drift CI runs on the default branch; the orphan `notebooks` branch purge waits on #2074
until after the `v5.1.2` tag.

Release line PRs into `release/5.1.2` include [#2082](https://github.com/bbartling/open-fdd/pull/2082)–[#2098](https://github.com/bbartling/open-fdd/pull/2098),
[#2106](https://github.com/bbartling/open-fdd/pull/2106)–[#2116](https://github.com/bbartling/open-fdd/pull/2116),
[#2120](https://github.com/bbartling/open-fdd/pull/2120), and [#2094](https://github.com/bbartling/open-fdd/pull/2094),
squash-merged before this version bump PR. Milestone **#2075** (textbook SQL) and directed issues **#2076**–**#2079** close
with owner verification on the release branch; **#2071** / **#2074** remain open per the checklist above.

### Behavior changes

- **Parity `zone_satisfied_fraction` (#2077).** The generator no longer emits `zone_satisfied_fraction` as a history
  point. The pandas oracle and SQL parity loaders derive it from each equipment's `zone_air_temperature` with
  `zone_satisfied_fraction_pandas` (hook default band, gap and `min_valid_share`, one zone per AHU). `GENERATOR_VERSION`
  17 → 18; `parity_hashes.json` republished. SCHED-MOTOR-OFFHRS fault hours on the synthetic datasets may move.
- **Generator 17 note.** That version renamed the weather sidecar columns to their 223P role names; adapters that still
  bound the old short names should map to `weather_service_air_temperature` and related roles.
- **Input contract binding precedence (#2076).** `sql/fdd/input_contract.json` documents own-before-site binding, weather
  sidecar scope, and zone-satisfied-fraction scope; `unit_tokens` lists QUDT local names and SI-scale wire spellings
  (no ingest-conversion aliases; long-form spellings match SQL sensor-sweep gates). Directed parity: `tests/parity/test_binding_precedence_parity.py` (node engines, SPARQL,
  Postgres lane in CI). Docs:
  [Using SQL rules outside Open-FDD](docs/rules/borrowing-sql.md#point-binding-precedence).
- **SV-SPIKE `spike_scale` wired (#2078).** Rendered SV-SPIKE SQL applies `{{SPIKE_SCALE}}` and per-quantity scales in
  `sql/fdd/render_rule.py`; `scripts/check_tuning_keys.py` reports 0 unused catalog keys for the rule. pandas == SQL.
- **Mechanical upstream fault linkage (#2032).** Portable post-step `open_fdd.upstream_cause` walks feeder topology
  (223P `connectedTo`, Brick `feeds` / `isFedBy`, Haystack plant/air refs) and attaches `upstream_cause` on overlapping
  downstream faults. Rule SQL and fault hours are unchanged. Topology and binding semantics follow #2076; ranked chains and
  slightly leading upstream faults remain open scope on #2032. NF plugin surfacing is tracked separately (#1834).

### Integration

- **Engine-neutral reference bundle (5.1.2 seed).** Generic synthetic package under `open_fdd/data/integration_reference/`
  (LF-stable `write_bytes` export, `.gitattributes`, wheel/on-disk hash tests);
  (bind layer + scratch dataset + directed pandas golden rows). Python helpers in `open_fdd.integration`, export script
  `scripts/nf/export_integration_reference.py`, gate `tests/test_integration_reference.py`, and published
  [Integration contract](docs/integration-contract.md).

### SQL and notebooks

- **Textbook SQL (#2075).** All **114** computations (92 FDD rules + 22 analytics) use **10–20** authored template lines;
  shared plumbing lives in `sql/fdd/postgres/fragments/` (and analytics paths). `sql/authored_sql_manifest.json` records
  **114/114** compliant. **Numerical equivalence:** pandas == SQL parity on fault hours and analytics was unchanged by the
  refactor; expanded SQL **text** after includes and templates can differ from pre-rollout renders while hours match.
  Pilot expanded lines are pinned in `tests/test_textbook_sql_pilots.py` (not a claim that every rule’s expanded text is
  byte-identical to pre–#2075 SQL). Rollout: [#2107](https://github.com/bbartling/open-fdd/pull/2107) through [#2116](https://github.com/bbartling/open-fdd/pull/2116) and [#2120](https://github.com/bbartling/open-fdd/pull/2120).
- **Parity notebooks on `examples/notebooks/` (#2071, [#2094](https://github.com/bbartling/open-fdd/pull/2094)).** Generator
  `scripts/gen_parity_notebooks.py`; drift and forbidden-link gates in `tests/test_notebooks.py`. Stamp is package + NF app
  version only (no build date). Primary SQL cells use authored templates, not one-line placeholders; extras
  `open-fdd[notebook,datafusion]`.

### Parity

- **SPARQL client CI bounds (#2079).** PR tier runs `tests/parity/test_sparql_parity.py` on 2×1 `basic` with
  `pytest.mark.timeout(120)`; larger cases move to `test_sparql_parity_slow.py` when `OPENFDD_SPARQL_PARITY_SLOW=1`
  (nightly `parity-stress.yml`).
- **Three-engine harness (#1835 D, [#2098](https://github.com/bbartling/open-fdd/pull/2098)).** CI inventory **92/92** FDD rules
  and **22/22** analytics on DuckDB, PostgreSQL/Timescale, and DataFusion (`open-fdd[datafusion]`) for PR and stress profiles;
  production CLI remains future work (#1835).
- **DataFusion binding-precedence cases (#1835 E).** `DataFusionAdapter.load` applies `zone_satisfied_fraction` like the DuckDB parity path; `tests/parity/test_binding_precedence_parity.py` includes the optional in-process DataFusion leg (MECH-OAT-1, HW-OAT-1, SCHED-MOTOR-OFFHRS, sidecar) when `open-fdd[datafusion]` is installed. Contract docs land with #2091 (#2076).

### Other changes

- **NF core footprint plan (#2073, [#2081](https://github.com/bbartling/open-fdd/pull/2081)).** `plans/nf-core-footprint.md`
  documents staged shrink of `nf-app/` into `normalframework/nf-open-fdd`; execution is milestone **5.2.0** (S1–S8). Audit
  only on 5.1.2.
- **README PyPI extras table** and agent-spec pointers ([#2106](https://github.com/bbartling/open-fdd/pull/2106)); authored-SQL
  CI ratchet for 10–20 line templates.
- **Shifty shape-map spike (#2016, [#2096](https://github.com/bbartling/open-fdd/pull/2096)).** FC1, FC3, VAV-1 exploration on
  the release branch; production SHACL scope stays on #2016 / 5.2.0.

## 5.1.1 - 2026-12-16 (app) / open-fdd 4.6.1 (PyPI)

### Upgrade

1. `python3 scripts/nf/hooks/nf_app_sync.py --env ~/.secrets/nf_console.env doctor`
2. `python3 scripts/nf/hooks/nf_app_sync.py --env ~/.secrets/nf_console.env install nf-app/app.json` (keeps your options).
3. Verify: `doctor`, one `fdd` hook run and the Overview. Reload with `?v=N`.

Fault hours to expect (summary; detail below):

- **Missing input is unknown (#1951):** NULL samples are not on, off, or occupied; hold lasts `MODE_HOLD_SECONDS` (3600 s). SCHED-1, VAV-1 and zone comfort rules change on sites with occupancy or sensor gaps.
- **Fan-on and required-role skips (#1916, #2008):** one `FAN_ON_MIN` (0.05); neither fan point bound is not assessed. Required roles missing on every row skip with `fault_hours` NULL (not a clean pass).
- **TRIM-1 / RESET-1:** healthy duct-static trim loop on parity basic 8×7 (#1989); constant SAT setpoint is not a RESET-1 fault (#1998). LBNL fault-free RESET-1: 3071 h/yr → 0 h.
- **ECON-4 / OA-1 min-OA mode (#1999):** low damper without a bound design OA fraction is intentional min-OA (not assessed). LBNL fault-free ECON-4/OA-1 drop sharply when the 10 % damper minimum sits under the gate.
- **XS-COPY, FC4/FC15, AHU actuators (#1997, #1907, #2002):** coil-off and recirculation guards; GL36 operating states; three AHU command vs feedback rules (15 % gap).
- **OAT-METEO shared sensor (#1949, #2054):** one physical outdoor-air point counted once in site rollups (`fault_hours_deduped`); each unit still gets a row with `shared_point=1`.
- **CHW-NOLOAD-1, startup holdoffs (#2060, #1910):** pandas twins aligned with SQL; CW-APR-1, CW-FAN-1, VAV-REHEAT gain 600 s startup holdoff in SQL.

Parity: `open_fdd.parity.dataset.GENERATOR_VERSION` is **17** (healthy AHU valves, duct-static trim, FC4 inject, AHU actuators, and more). Re-pin `parity_hashes.json` if you pin dataset hashes.

Milestone **#2019** (5.1.1 SQL fragments, docs, notebooks) closes with this release. **#1949** and **#2036** close via [#2054](https://github.com/bbartling/open-fdd/pull/2054) and [#2068](https://github.com/bbartling/open-fdd/pull/2068).

Release line PRs into `release/5.1.1` include [#2028](https://github.com/bbartling/open-fdd/pull/2028)–[#2067](https://github.com/bbartling/open-fdd/pull/2067) plus [#2054](https://github.com/bbartling/open-fdd/pull/2054) (#1949), [#2069](https://github.com/bbartling/open-fdd/pull/2069) (#2019 SQL hygiene), and [#2068](https://github.com/bbartling/open-fdd/pull/2068) (#2036 docs and parity notebooks), squash-merged before this release PR.

### Behavior changes

- **Healthy duct-static trim loop (#1989).** On the parity generators (`open_fdd.parity.dataset` and `nf-app/tests/fixtures/synthetic_dataset.js`), the healthy AHU discharge static setpoint follows the VAV reset request sum and measured static stays inside `duct_hi` when few boxes are requesting, so TRIM-1 no longer faults for 131 h on basic 8×7. `GENERATOR_VERSION` 15 → 16; `parity_hashes.json` republished; an inject window plants TRIM-1. Directed parity: `tests/parity/test_trim1_healthy_basic.py`.
- **Parity basic: mutually exclusive AHU valves (#1969).** Healthy occupied samples no longer drive heating and cooling valve commands from independent waves (~35% had both open). Release-style valve waves stay, with dominant-valve exclusivity when both would exceed 5 %; sick occupied hours still use signed load. Release modulated OA dampers and MAT mixing return; outdoor-air, cooling-valve and heating-valve feedback follow command. Removes the heating MAT override and load-gated 18 % minimum OA that regressed FC2, FC8, FC9 and FCU-MODE-CYCLE on healthy units (#2056). `GENERATOR_VERSION` 16 → 17; `parity_hashes.json` republished. Directed parity: `tests/parity/test_mutual_exclusive_ahu_valves.py`, `tests/parity/test_healthy_ahu_fault_guard.py` (NULL hours fail; release ceilings).
- **Synthetic VAV discharge from inlet + reheat gain (#2011).** Terminal-unit inlet is upstream duct air; discharge = inlet + reheat gain(valve) + sensor noise. Python and JS generators stay equivalent (`test_generator_equivalence.py`).
- **Missing input is unknown (#1951, ADR-015).** A NULL sample is never on, off, in-band, or occupied. SQL and pandas carry the last known value for `MODE_HOLD_SECONDS` (3600 s), then the sample is not assessable (`output_simple_cov`: no fault and no covered time on unknown samples). Unbound optional roles (column absent or all-NULL, #1946) are unchanged: **SCHED-1** keeps unoccupied + fan; bound zone partial gaps are not in-band. **VAV-1:** combined occupancy/zone hold-asof (`hold_asof_fragments.py`) + occupancy hold in pandas; `output_simple_cov` matches SCHED-1 covered-time policy. **ZONE-CO2-HI / ZONE-RH / ZONE-TEMP-SP** keep the prior occupied gate (NULL occupancy is not unoccupied). Directed parity: `tests/parity/test_sched1_null_zone.py`, `tests/parity/test_vav1_partial_occupancy.py`. LBNL SDAHU (`profile=rules`): no `zone_air_temperature`; SCHED-1 and VAV-1 are not exercised on those AHU annual CSVs.
- **Shared history de-duplication (#1904).** Parity harness and the DuckDB engine's table load path collapse duplicate `(equipment_id, timestamp_utc)` rows once with `MAX` per column before any rule runs, matching pandas `equip_frame` on exact copies and the production DuckDB/Timescale wide history grain (ADR-016). Per-rule dedupe CTEs come out of VAV-7, FC4 and PID-HUNT-1. **SV-RATE** known-difference fault hours on edge datasets move toward pandas (algorithm still diverges). Other pinned parity datasets: SQL == pandas for all rules with twins. No `GENERATOR_VERSION` change.
- **Economizer weather: one source row per sample (#1952).** ECON-3 and ECON-7 no longer take dry-bulb and dew point from independent `COALESCE(own, site as-of)` paths. When the equipment history row carries `weather_service_air_temperature`, every weather role on that sample comes from that row; otherwise every role comes from the same site weather timestamp (dry-bulb as-of within `WEB_ASOF_BOUND_SECONDS`, dew point at that timestamp). pandas `merge_weather` matches: weather roles are still those with `haystack.binding_scope == weather` in the roles contract (not a `weather_service_` name prefix). SQL fragments: `wx_econ_dew_points`, `wx_same_source_air_temperature`, `wx_same_source_air_dew_point_temperature`. ADR-017. Directed parity: `tests/parity/test_econ_weather_same_source.py`. Fault hours on the standard 4×3 datasets may move when a site bound only unit dry-bulb; republish `parity_hashes.json` when pins change.
- **OAT-METEO shared outdoor-air sensor (#1949).** Scratch table `input_point` carries role-binding uuids site-wide. The rule compares BAS OAT to web weather once per `subject_point_id`, sets `shared_point` when several units bind the same point, and attributes identical fault hours to each user. The FDD hook exposes `summary.fault_hours_deduped` so site rollups count `(rule, subject_point_id)` once. The NF pager merges duplicate point uuids with different `equipRef` values so every sharing AHU binds the same outdoor-air uuid. SQL == pandas. ADR: `docs/architecture/adr-018-oat-meteo-shared-point.md`. Tests: `tests/parity/test_oat_meteo_shared_point.py`, `nf-app/tests/oat-meteo-runfdd-shared.test.mjs`, `nf-app/timescale/test/oat-meteo-runfdd-shared.test.mjs`.
- **FC4 GL36 operating states (#1907).** SQL and pandas now classify the same five fan-on states (minimum outdoor air, economizer only, economizer + mechanical, mechanical only, heating) with tunable `econ_min_pos`, `clg_inactive_max` and `htg_on_min`; the SQL uses shared fragment `fc4_operating_state.sql`. Heating is no longer folded into minimum OA when cooling is inactive. `open_fdd.parity.dataset.GENERATOR_VERSION` 14 → 15: the inject window toggles heating with cooling off and the damper shut; `parity_hashes.json` republished. Directed parity: `tests/parity/test_fc4_heating_state.py`. LBNL SDAHU (`profile=rules`, cached annual CSVs): see `tests/parity/test_fc4_lbnl.py`.
- **AHU actuator command vs feedback (#2002).** `open_fdd.parity.dataset.GENERATOR_VERSION` 13 → 14 (inject windows for the three rules); `open_fdd/data/parity_hashes.json` republished. Three P1 rules compare bound command and feedback roles on the AHU only: `AHU-OA-DMP-POS` (outdoor-air damper), `AHU-CLG-VLV-POS` (cooling valve) and `AHU-HTG-VLV-POS` (heating valve). When the supply fan is on, both roles are present and `max(command, feedback)` is at least 15 %, a confirmed fault fires when `|command − feedback|` exceeds 15 percentage points (tunable). Either role all-NULL skips the equipment; a single bound role alone does not run the check. SQL uses the shared fan-on, confirm and required-role skip fragments; pandas uses the same fan gate as other AHU rules. LBNL SDAHU with the rules profile (actuator feedback mapped): `damper_stuck_075_annual.csv` credits `AHU-OA-DMP-POS`; `coi_stuck_050_annual.csv` credits `AHU-CLG-VLV-POS`; fault-free `AHU_annual.csv` stays near 0 h on both. Heating has no LBNL stuck column but matches the same math. Inject windows and `tests/parity/test_ahu_actuator_pos.py` hold SQL == pandas; `tests/parity/test_ahu_actuator_pos_lbnl.py` scores the cached annual files when present.
- **Required-role skip is the run-proof skip shape (#2008 Option A).** When any required role is NULL on every row of an equipment, SQL returns `fault_hours` NULL and `covered_hours` 0 and draws no clear timeline rows (same shape as no run proof). VAV-1 / ZONE-CO2-HI / ZONE-RH / ZONE-TEMP-SP with no occupancy source use that skip too (`NOT_ASSESSED_NO_OCCUPANCY` in pandas, `fault_hours` NULL instead of `0.0`). Per-sample NULLs stay as today (not a fault, still covered). Shared fragment `skip_required` plus the output wrappers from #2035; family rules VAV-1, FC14, FC15, TRIM-1, VAV-REHEAT-LEAK, the zone comfort family, and ECON-4 / OA-1 (`output_gated` for the low-OA rules). Roles come from the registry. pandas == SQL for those skips. For `outdoor_air_intake_temperature` the required value is the BAS role when any sample is bound, otherwise the weather series (the history weather column, else the weather table as-of within `WEB_ASOF_BOUND_SECONDS`), the same effective OA pandas injects from `oa_t_effective`. A site with no outdoor-air sensor but web weather is assessed; with neither source it is the skip. Timeline pin stays 80/9 (the skip CTE sits before `final`; the parser still finds those charts). SV-FLATLINE has no required roles, so this skip does not change it.
- **Fan-state required-role skip matches pandas (`status` OR `command`) (#1943 / #2008).** Fan-state rules that list `supply_fan_command` as required now skip only when both `supply_fan_operating_status` and `supply_fan_command` are unbound on every row (pandas `FAN_STATE_RULES`), not when the command column alone is all-NULL. Sites that bind only fan status are assessed instead of skipped.
- **AHU-DUCTHI required roles match pandas (no `supply_fan_command`) (#1943 / #2008).** The registry required list drops `supply_fan_command` so duct static pressure may stand in for the fan gate as pandas; SQL no longer required-role-skips a unit that has pressure but no fan command.
- **SV-FLATLINE in-control exemption (#2000):** a flat window on a mapped sensor (`discharge_air_temperature`, `zone_air_temperature`, `supply_chilled_water_temperature`) is not a fault when its setpoint is bound and `|sensor − sp| ≤ track_tol` (K, default 0.5) for the whole flatline window, and at least one mapped actuator is bound and moves by at least `actuator_move` (PERCENT, default 2) on the wide history timeline. Actuator movement is measured with a rolling MIN/MAX over `flatline_hours` on history, then carried as-of to each sensor sample (same edge handling as the run-proof as-of). Unbound setpoint or actuators never exempt (conservative). Roles outside the map keep the span-only test; `flat_tol` remains the orthogonal span / resolution band. Map: `open_fdd/data/sv_flatline_control_map.json`. SQL and pandas agree. Directed cases: healthy SAT at SP with a moving cooling valve → 0 h; SAT frozen away from SP, at SP with a still valve, or with no SP → still faults. Part of #2019.
- **CHW-NOLOAD-1 pandas equipment proof matches SQL (#2060).** The pandas twin now uses chiller or chilled-water pump status or command above 0.05 (same as `chw_noload_1.sql`), not `mechanical_proof_mask`. Load satisfaction uses `COALESCE(zone_load_satisfied_status, air_handling_unit_load_satisfied_status)` like SQL. The rule leaves `parity_known_differences.json`; basic parity pin moves to matched 85 / known-divergent 1 (scope `all` is only SV-RATE).
- **RESET-1: constant SAT setpoint is no reset, not a tracking fault (#1998).** The OA-curve math is unchanged (`|SAT SP − expected| > reset_err` with the same defaults). The rule now also requires an expanding SAT SP span (max−min over samples seen so far) greater than `reset_err` before it can confirm a fault. A fixed setpoint (no reset implemented) therefore accumulates 0 fault hours instead of alarming for most of the year; once the SP has moved by more than `reset_err`, a later stuck SP that leaves the curve still faults. Same gate in SQL (DuckDB and PostgreSQL/Timescale pack) and pandas. LBNL SDAHU fault-free year (`AHU_annual.csv`, constant SP 12.9 °C): RESET-1 3071 h/yr → 0 h, SQL == pandas. Parity datasets (4x3, schedule SP still varies by 2.8 K): basic 71.9167 → 69.6667 h, edge 63.2389 → 57.6905 h, inject 91.6667 → 83.25 h, SQL == pandas. New `tests/parity/test_reset1_constant_sp.py` (constant SP, stuck after tracking, tracking control; PostgreSQL when configured).

### Other changes

- **Analytics stress leg on edge datasets (#2066).** The parity stress run (`parity-stress.yml`, seed 0 `--analytics`) loads analytics through the same sorted, de-duplicated stamps as the FDD oracle (`equip_frame` ingest): wide frames, per-point series, and `to_core_rows` keep the last row per timestamp. Fixes economizer, BAS-vs-web, box-plot, reset-scatter and role-timeseries SQL == pandas mismatches on the edge profile only; no generator bump.
- **VAV-1 sparse occupancy parity (#2059).** Directed tests in `tests/parity/test_vav1_partial_occupancy.py` pin SQL == pandas when occupancy gaps are unknown (not a silent occupied default): sparse all-NULL stays `NOT_ASSESSED_NO_OCCUPANCY`; a hot zone timed only on NULL occupancy gaps stays at 0 fault hours.
- **Weekly SQL bench at 16×28 and 32×28 (#1892).** `sql-bench.yml` runs Python DuckDB, DuckDB over Parquet and PostgreSQL at those sizes (best of 2), downloads the last successful weekly artifact on `master`, and appends regression warnings to the report when a rule’s time ratio is ≥ 1.15 or its scaling Δ is ≥ 0.15 (warnings only, not a gate).
- **SQLite execution leg on the portability check (#1896).** After sqlglot transpiles a rule to SQLite, `scripts/check_sql_portability.py` runs that SQL on an in-memory database with empty scratch tables. Only `no such function` and `no such aggregate` errors fail the check; syntax and type errors are ignored. The deny-lists for `BOOL_OR`, `BOOL_AND`, `EVERY` and aggregate `FILTER` stay. The shipped pack still passes.
- **CI (#1985):** Jobs that install lxml build headers run on `ubuntu-latest` again. `scripts/ci/apt_lxml_build_deps.sh` repairs an empty `ubuntu.sources` on ubuntu-26.04 runners (actions/runner-images#15501) before `apt-get install libxml2-dev libxslt1-dev`.
- **CI cost (#1893):** topic PRs into `release/*` no longer re-run the full Python matrix, Security parity legs, NF app Timescale, ZAP, or RDF parity on merge (push `release/**` dropped from those workflows). `python-matrix.yml` runs 3.12 only and skips `tests/parity` on release PRs; `parity.yml` gates PostgreSQL and SPARQL-client on parity paths unless the base is `master`; `nf-app-ci.yml` gates Timescale the same way. `parity-stress.yml` nightly cron stresses `master` and the newest-updated `release/*` branch on origin.
- **#2003:** LBNL valve-leak study; ``mat_leak_delta`` ship default stays 1.11 K (tune toward 0.6 K only after a quiet fault-free year). Test: ``tests/parity/test_vlv1_cooling_leak_lbnl.py`` (skips without LBNL cache).
- Pages budget: `rules/sql-cookbook.md`, `rules/pandas-cookbook.md` and the site total for three AHU actuator cmd/fb rule entries (#2002).
- SQL shared fragments for remaining rule families (Part of #1943): move run-proof (`run_proof_rp_fan` / new `run_proof_rp_status`), confirm streak, final + output wrappers, required-role skip, and dry-bulb weather as-of onto `sql/fdd/postgres/fragments/`. Apply #2008 Option A skip to those families (directed parity per family). Rules with an empty required-roles list (COIL-PERF, FILTER-LOAD, PID-HUNT-1, SCHED-MOTOR-OFFHRS) omit `skip_required`. MECH-OAT-1 / VAV-6 keep custom output (weather as-of / ungated hours). Sensor sweeps, short-cycle, util, FCU-DEADBAND/MODE-CYCLE/SENSOR-NULL, SCHED-247, XS-CLIP/XS-COPY, HW-OAT-1, OAT-METEO, and VAV-4 stay custom. No PyPI version bump.
- Pages budget: the site total is 12526 after the required-role skip note on Writing SQL rules (#2008), including effective outdoor air, and the SV-FLATLINE and ECON-4/OA-1 notes (#2000, #1999).
- **ECON-4 and OA-1 min-OA mode (#1999):** when `outdoor_air_intake_minimum` is unbound and the OA damper command is below `min_oa_damper_pct` (PERCENT, default 15, range 0-100), the sample is intentional min-OA mode and is not assessed (damper stroke is not OA fraction). A bound design OA fraction still sets the threshold (minimum less `oa_min_margin_pct`) and always assesses, including at min damper. Unbound damper keeps the previous default thresholds (ECON-4 21 %, OA-1 15 %). Same in SQL and pandas. ECON-4 and OA-1 stay separate rule IDs (near-duplicates; merge with an alias stays a follow-up). LBNL fault-free year (`AHU_annual.csv`): ECON-4 2386 → ~0 h/yr and OA-1 2347 → ~0 h/yr (the 10 % damper minimum sits under the gate; economizer hours still assess and pass). Directed parity: low estimated OA with damper at 10 % and no bound minimum → 0 h; damper open with OA below the default → fault; bound minimum 10 % with damper at 10 % and OA at 3 % → fault. Synthetic 4x3 (SQL == pandas): basic ECON-4 4.92 → 0 h, OA-1 3.33 → 0 h; edge 6.25 → 0 and 5.04 → 0; inject 6.92 → 0.25 and 5.00 → 0.08 (only open-damper windows remain).
- SQL template pilot for `FCU-DAMPER-POS` and `FC1` (#1943): shared fragments for fan-on (`fan_on_else_0` / `fan_on_else_null`), run-proof skip (`run_proof_rp_fan`), restart holdoff (`mode_stable`), confirm streak (`confirm_streak`), and the two output wrappers (`final_confirmed` + `output_simple`; `final_confirmed_proof_active` + `output_gated_cov`). Authored rule SQL focuses on the fault algorithm; `load_rule_source` expands the includes into portable pack SQL. Behavior is unchanged (no fault-hour, covered-hours or timeline regressions). Prepares the shared output skip shape for #2008 Option A without landing that behavior here.
- **CW-APR-1, CW-FAN-1 and VAV-REHEAT get the 600 s startup holdoff pandas applies (#1910).** The six rules from #1942 already matched; these three still had the holdoff only in pandas (`RULE_GATES`). Each now has the same `started` / `startup_ok` window (`STARTUP_DELAY_MIN` 10, an internal constant): CW-APR-1 and CW-FAN-1 hold off on the hydronic proof (else the run proof), VAV-REHEAT on `fan_on`. Fault hours change only where a series starts, or the fan or pump starts, inside the fault condition (SQL no longer counts the first 10 minutes after each start). They leave `parity_known_differences.json`. Directed cases in `tests/parity/test_startup_holdoff.py` start the equipment while the fault holds: for each of the three rules, fan/pump start SQL = pandas = 2.6667 h and series start SQL = pandas = 3.6667 h (4 h window, confirm 15 min). Basic parity pin moves to matched 81 / known-divergent 2 (was 79/4 on 4x3 and 78/5 on 8x7).
- **Zone comfort SQL follow-ups (#2026):** all-NULL input on ZONE-TEMP-SP, ZONE-CO2-HI and ZONE-RH returns `fault_hours` NULL with `covered_hours` 0 (pandas `SKIPPED_MISSING_ROLES`), not `0.0`. Shared fragments `confirm_streak` and `require_occupied_off` join `elapsed_hold` under `sql/fdd/postgres/fragments/` for the three rules; ZONE-RH now uses the shared `elapsed_hold` and filters covered time with `assessed`. `has_occupancy` spans every row of the equipment (matching pandas `vav1_occupied_mask` column-wide `notna().any()`), documented in the rule headers. Directed parity helpers in `tests/parity/test_zone_comfort.py` are deduplicated. No change on the standard parity datasets.
- Pages budget: the site total 12370 to 12447 for the fault-correlation note on Using SQL rules outside Open-FDD (#2010).
- **Post-rule sensor-fault correlation (#2010).** Rules still run on the raw readings and keep their fault hours and timeline rows. `sql/fdd/fault_correlation.sql` (PostgreSQL, Timescale and DuckDB, and the Python twin `open_fdd.correlation`) links a downstream fault to an overlapping `SV-RANGE`, `SV-FLATLINE` or `SV-SPIKE` fault on a role that rule reads. The fault stays visible and is marked a secondary symptom. The link is `fddCorrelation` on the result point, `diagnostics.correlation` on `fdd.rule_result`, and optional `correlation` on the results API. The FDD list keeps every fault and sorts a secondary symptom after faults that are not symptoms. No equipment `feeds` walk, and no fault-hour change.
- Pages budget: `rules/sql-cookbook.md` 2850 to 2860 and the site total 12350 to 12370 for the RESET-1 constant-SP note (#1998).
- SQL shared fragment `elapsed_hold` (#1943, Part of #2019): 66 rules include `{{> elapsed_hold}}` from `sql/fdd/postgres/fragments/elapsed_hold.sql` through `load_rule_source`; 7 non-equivalent copies stay inline. The expander matches every `{{> ...}}` marker and rejects malformed names (path traversal, hyphens, spaces, empty), unknown fragments, nested includes and unclosed markers. Generated packs stay byte-identical; no fault-hour change.
- SQL authoring safety net: one loader (`render_rule.load_rule_source`) now reads every rule's source for the default render, the tuning templates and the release zip's `render_rule.py`. `sql/fdd/timeline_pin.json` pins the 80 rules that produce a chart timeline and gives the reason for the 9 that do not; `build_sql_pack.py --check` fails if a rule edit drops or adds a timeline. No rule, pack or fault-hour change: the generated pack is byte-identical to 5.1.0.
- Role binding honors parent equipment constraints in JS `bindRoles` and Python `bind_roles`: `vav` counts as `airTerminalUnit`, so a VAV discharge-air temperature binds only the terminal-unit role, and a VAV heating or reheat valve command binds only `terminal_unit_heating_valve_position_command`.
- **Timescale core migration no longer rescales a modern database.** `sql/fdd/schema/core.sql` used to insert `fdd.schema_meta.core_version` 4 whenever the row was missing, so applying it to a database already at `openfdd.config` `schema_version` 6 multiplied percent `si_scale` and saved tuning by 100 again. `fdd.core_migration_status()` is read-only and reports `schema_version`, `core_version` and whether `fdd.point` / `fdd.rule_config` rows look legacy, modern, mixed or empty. Only legacy rows are migrated. An unrenamed pre-v5 role is not modern evidence. A percent tuning value of 1 or below is not multiplied when `schema_version` is already 6 or a modern percent role is present. Mixed rows are refused. A second run is a no-op. The schema probe, `doctor` and the Timescale engine read that status; a current `schema_version` with no `core_version` still applies `core.sql`. A database whose `schema_version` is still behind runs `install.sql` even when `core_version` is already 5.

## 5.1.0 - 2026-12-11 (app) / open-fdd 4.6.0 (PyPI)

### Upgrade

1. `python3 scripts/nf/hooks/nf_app_sync.py --env ~/.secrets/nf_console.env doctor`
2. `python3 scripts/nf/hooks/nf_app_sync.py --env ~/.secrets/nf_console.env install nf-app/app.json` (DuckDB or Timescale site alike; it keeps your options).
3. Verify: `doctor` again, then one `fdd` hook run and the Overview. Reload the page with `?v=N` (NF caches js/css for 1 hour).

Fault hours to expect:

- Three new zone comfort rules (ZONE-CO2-HI, ZONE-RH, ZONE-TEMP-SP) and VAV-REHEAT-LEAK add faults on sites with the roles bound (85 to 89 SQL rules).
- Supply-fan rules use one fan-on test: a fan at a fraction (5 to 50 %) now counts as running, and an AHU with neither fan point bound is not assessed (30 rules) instead of being read as on.
- XS-COPY no longer faults on recirculation (outdoor-air damper closed) or on discharge pairs with the coils off; ECON-3 and FC6 change as listed below.
- ECON-4 and OA-1 can use the unit's own minimum outdoor-air fraction (`outdoor_air_intake_minimum`, PERCENT, bound only by an explicit `ofddRole` or SPARQL `?role`); unbound, they behave as before.
- DuckDB history keeps every row: some sites see more hours, as rows the old window dropped now count.
- pandas twins moved to the SQL behavior for AHU-DUCTHI and TRIM-1.

Parity: `open_fdd.parity.dataset.GENERATOR_VERSION` is 13 (the synthetic datasets changed, FC14 and FC15 test data among them). Anyone who pins parity dataset hashes must re-pin them.

### Behavior changes

Fault hours move on real sites for these 5.1.0 fixes (detail in the bullets below). On the 4x3 parity datasets (basic, edge, inject), SQL == pandas on all.

- **ZONE-TEMP-SP, ZONE-CO2-HI and ZONE-RH no longer hold a fault across a NULL input run:** the SQL dropped NULL rows, so a faulted sample ran on to the next real sample (an unknown stretch scored as fault time); a NULL sample now ends the hold at its own timestamp and is not covered time, as pandas (parity-stress edge seed 3 4x3: ZONE-TEMP-SP AHU-2 2.6686 h to 1.8211 h; CO2 and RH did not show on the parity datasets, 0 h before and after).
- **New zone comfort rules ZONE-CO2-HI, ZONE-RH and ZONE-TEMP-SP (#1991):** 85 to 88 SQL rules. VAV-1 is unchanged. Parity datasets, SQL == pandas: basic 0 h for all three; inject 1.8333 h each (the three injected windows); edge ZONE-TEMP-SP 7.0928 h (the planted 80 degC zone-sensor window on all four units; CO2 and RH 0 h). The healthy test data's zone CO2 now peaks near 850 ppm (it reached 1150), so FCU-CO2-DAMPER (1000 ppm, unchanged) no longer fires on healthy data: basic 5 h to 0, edge 8.5983 h to 0, SQL == pandas; the inject profile gains a window for it (1.8333 h) and the XS-CLIP sensor clip on AHU-4 is fed 300 ppm higher, so it still clips (inject XS-CLIP 25.1667 to 39.0833 h; the new window's fan-on hours add about 2 h to AHU-SATDEV, FC6, FCU-VALVE-PASS-CLG, RESET-1, SCHED-1, SV-RATE, VAV-5, VAV-7 and VLV-1 on inject only). No other rule moves on basic, edge or inject 4x3, SQL and pandas, all rules before and after.
- **XS-COPY: no MAT/RAT copy check on recirculation (#1997):** with the outdoor-air damper closed MAT equals RAT physically, so the mixed/return pair is now assessed only where the mixing is observable: `outdoor_air_intake_damper_position_command` above `oa_dmp_min` (PERCENT, default 5, as the DMP-1 closed limit) and |RAT - OAT| at least `rat_oat_min` (DEG_C, default 1.222222, as the OA-1 guard). An unbound damper or outdoor temperature is unknown, not assessed (#1951): with no other temperature pair bound the unit reads `no_pair` (NOT_ASSESSED). The other four pairs are unchanged; both keys are in SQL (`OA_DMP_MIN`, `RAT_OAT_MIN`) and pandas, with the notebook text. On the LBNL fault-free year XS-COPY went from 425.3 to 349.3 h/yr (48 to 23 episodes): the mixed/return pair is gone, the rest is the mixed/discharge and return/discharge pairs (discharge equals mixed with the coils off and no fan heat), which this change leaves open. Parity datasets (basic, edge, inject at 4x3, 85 rules, SQL and pandas): no fault hours move, and the inject window (return/discharge copy) still fires, 2.0833 h on AHU-3. `tests/test_cross_sensor.py` adds closed, at-minimum, open, RAT equals OAT, unbound damper and unbound OAT cases, SQL == pandas. **Behavior change:** a site that binds MAT and RAT but no damper command or OAT no longer gets a MAT/RAT copy verdict.
- **XS-COPY: no discharge-air copy check with the coils closed (#2015, #1997):** with both coil valves closed, discharge equals mixed (and on recirculation return) air, so the mixed/discharge and return/discharge pairs are assessed only when `heating_valve_position_command` or `cooling_valve_position_command` is above `coil_open_min` (PERCENT, default 5). Both valves unbound is unknown (#1951): with no other pair bound the unit reads `no_pair`. Other pairs unchanged. LBNL fault-free year: XS-COPY 349.3 to 0 h/yr. Parity datasets (4x3 basic, edge, inject): no fault hours move, the inject window still fires (2.0833 h). **Behavior change:** a site with MAT or RAT and DAT but no coil valve command no longer gets those pair verdicts.
- **DuckDB history keeps every row (#1976, #1982):** the window view reads Parquet with one `arg_max` per (kind, point, ts) instead of a window that dropped rows when the scan ran on several threads, and a row whose only batch id is NULL now counts (`COALESCE(batch_id, '')`). DuckDB sites that lost history rows under load may show slightly more fault hours and more covered time after the upgrade. Timescale sites are unchanged.
- **ECON-4 and OA-1 (AHU minimum OA, #1999):** new optional AHU role `outdoor_air_intake_minimum` (PERCENT 0-100, never written; explicit-only (`explicit_only` in the roles contract: no markers, never auto-bound; a `min outside air sp` point is usually a damper position or a flow, so it does not bind), bound only by the NF `ofddRole` attribute or a SPARQL `?role` column). Per sample the fault threshold is the bound minimum less the new tunable `oa_min_margin_pct` (percentage points, default 5, range 0-20), floored at 0; unbound, NULL or outside 0-100 it is the rule default (ECON-4 21 %, OA-1 15 %), and a bound 0 means no minimum, so nothing is assessed. Same in SQL and pandas. ECON-4 no longer requires `supply_fan_command` (status or command, as OA-1). Unbound sites behave as before; where a CO2 reset changes the minimum, bind the effective current minimum. The standard parity datasets leave the role unbound (GENERATOR_VERSION 13, hashes republished), so no rule moves on them. A bound minimum at or below the margin floors the threshold at 0, so the rule never faults. LBNL limit: the dataset's 10 % is a damper position (about 1.6 % estimated OA fraction), so the ECON-4 and OA-1 false alarms on the fault-free year remain; the fix is in 5.1.1 (#1999 stays open).
- **AHU-DUCTHI (fan gate):** the pandas twin gates on the shared fan test (status above `FAN_ON_MIN`, else command above it, per sample) as the SQL does; the duct static pressure now stands in only where neither fan point has a sample. It used to evaluate whenever the pressure was above `pressure_on_min`, so a fan proven off (status 0 with the command at 100 % and a frozen static, as in the LBNL off-schedule hours) still counted: LBNL coi_stuck_050 pandas 62.75 h, SQL 0 h; damper_stuck_075 123.5 h vs 0.92 h. Both now give 0 h and 0.92 h. SQL unchanged (#2001).
- **TRIM-1 (request_lo):** the pandas twin reads the reset request count as at or below `request_lo` (`<=`), as the SQL and TRIM-3 / TRIM-4 do; it read "below", so a count of exactly 1 (the default) faulted in SQL only. TRIM-1 leaves the known-difference list. The SQL also matches pandas on three directed cases: a NULL request count and a NULL measured static (no setpoint fallback) are not assessed (missing is unknown, as TRIM-3 / TRIM-4), and a fan proven stopped (status, else command) is not assessed. The command-only fan gate is 0.05 as pandas (it was 0.5, so a VFD at 30 % with no status point was off in SQL, on in pandas), and the request count is now a required role (an unbound count is not assessed in both engines); the unused optional `discharge_air_static_pressure_setpoint` role is dropped. SQL fault hours on the generated datasets are unchanged. pandas fault hours on the parity datasets (SQL unchanged, now equal): basic 8x7 23.3333 to 131.25 h, basic 4x3 4 to 22.6667 h, edge 8x7 20.3836 to 129.8972 h, edge 4x3 3.7561 to 22.8553 h, inject 4x3 25.4167 h and 8x7 134 h (SQL = pandas). Real sites move where the request count sits at the limit, a point is missing or the fan is stopped.
- **One fan-on test in SQL and pandas (#1916):**
  - **The rule:** the supply fan is on when its status is above `FAN_ON_MIN` (0.05, a fraction), else when its command is above it, else (neither point bound on that sample) UNKNOWN: not on, and a fan-gated rule does not assess the sample ("missing input is unknown, never on or off", #1951). 0.05 is also the run-proof threshold, so a rule's own fan test and the resolved run proof agree.
  - **Before:** status above 0.05 and command above 0.5 in the SQL rules, status above 0.5 and command above 0.01 in the pandas GL36 rules (`_fan`), 0.10 in the FCU rules and 0.01 in FILTER-LOAD, XS-MIX and XS-CLIP.
  - **One constant:** the threshold is `{{FAN_ON_MIN}}` in every SQL rule (`runtime_defaults.json`, 0.01 to 0.05) and `FAN_ON_MIN` in `cookbook_catalog.py`; `fan_on_min` stays a retired key, and pandas no longer reads a saved one.
  - **Real sites:** a 0/1 fan reads the same everywhere, so nothing moves on the parity datasets. A fan at a fraction moves: a status or command from 0.05 to 0.5 (a VFD at 5 to 50 %) now counts as running in the SQL rules (it was off for a command), and a status from 0.05 to 0.5 now counts as running in pandas (it was off). FC4, FC7 and FC14 SQL no longer need the command value itself above 0.5 on top of the fan test, so a fan with only a status bound is assessed as in pandas.
  - **Neither point bound, before:** SQL took the fan as on in most AHU rules (FC7 faulted 7.5 h, FC2 3.3 h, FC3 0.75 h, FC5 75.2 h, ECON-4 5.1 h, OA-1 3.5 h, HP-1 1.4 h on the basic 4x3 data with both fan columns NULL) and as off in AHU-SATDEV and FC6, while pandas skipped FC2, FC3, FC4, FC5, FC7, ECON-1, ECON-4, OA-1 and HP-1 (SKIPPED_MISSING_ROLES) and assessed AHU-SATDEV and FC6 as on.
  - **Neither point bound, now:** both engines read it as unknown for the 30 AHU rules that gate on the supply fan (FC1 to FC15, AHU-SATDEV, AHU-SIMUL, ECON-1, ECON-3 to ECON-7, DMP-1, VLV-1, OA-1, RESET-1, HP-1, COIL-PERF, PID-HUNT-1). The SQL fan-on `CASE` ends in `ELSE NULL`, the sample is not assessed and leaves the active-hours denominator, and an equipment with no fan status and no fan command at all returns `fault_hours` NULL and `covered_hours` 0 (the `no_run_proof` skip row). pandas returns SKIPPED_MISSING_ROLES (`FAN_STATE_RULES`) and a sample with neither is not on. A fan with only its status bound is now assessed in pandas as in SQL (FC2, FC3, FC4, FC5, ECON-1, ECON-4, OA-1 and HP-1 listed the command as required). The VAV box rules keep an unbound fan as on: a box has no fan of its own and is gated by the feeding unit's run proof or its airflow.
  - **Other readers of the fan:** `resolve_fan_running` (the pandas gate) and the SV-RATE state classifier now pick status, then command, per sample (they picked one column for the whole series, so a status column with gaps read every gap as off). CMD-1 compares the two on/off states with one threshold, FAN-RUNTIME-HOURS counts a command above 0.05 (it was 0.5), and the SCHED-247 and SCHED-MOTOR-OFFHRS supply-fan command proof uses 0.05 (the pump and tower-fan commands keep 0.5).
  - **Checked:** parity datasets (basic, edge 8x7 and 4x3, inject): no fault hours move for any rule from this change. `tests/parity/test_fan_on.py` holds a hand-built series with a fractional status and command and SQL == pandas (9 of its cases failed before), a status with no command, and a neither-point-bound case for each of the 51 SQL rules that carry the fan test (inject data, fan columns NULL): SQL == pandas, and the 30 fan-state rules are not assessed on both sides. All 85 rules x basic, edge and inject at 4x3, SQL and pandas: no fault hours, covered hours, active hours or pandas status move.
  - **ECON-2 and VAV-6:** no fan test of their own. SQL gates on the resolved run proof (`operating_status`), pandas on the operational gate (status, else command, above 0.05). They agree when the run proof is resolved from the same fan point, as in the parity datasets and the hand-built cases of `tests/parity/test_fan_on.py` (status only, command only, fractions, below the minimum). They are not fan-state rules, so with neither point bound the run proof from elsewhere still decides.
  - **OA-1 role:** OA-1 no longer lists a fan role as required in the registry or in pandas (the fan state is `FAN_STATE_RULES`, as FC2 to FC5): a command with no status is assessed in both engines (3.5 h each on the basic 4x3 data with the command at 0.3; pandas used to skip it as SKIPPED_MISSING_ROLES).
  - **FC6 role:** FC6 requires `supply_fan_command` in pandas as in the registry: with the command NULL on every row pandas skips it (a fan with only its status bound was 82.17 h in pandas and 0 in SQL).
  - **Behaviour change:** an AHU proven running only by its feeder (airRef / feeds) is no longer assessed by the 30 fan-state rules until it binds its own fan status or command; it is reported as not assessed, not as a pass.
- **FC14 (#1914): the SQL and pandas take the same GL36 test, and the test data has a healthy cooling coil.** The SQL tested only "cooling valve off"; both engines now fault a drop across the inactive cooling coil (entering above leaving) in the economizer state (damper above `econ_min_pos`) or with the heating valve above `htg_on_min` and the fan running, and in both with the cooling valve below `clg_inactive_max` (GL36 OS#1 has cooling off; an open cooling valve is an active coil, which both engines used to flag in the heating branch). The coil inlet and outlet air temperatures (`cooling_coil_inlet_air_temperature`, `cooling_coil_outlet_air_temperature`) are now required roles, as FC15's: with either one unbound FC14 is not assessed (SKIPPED) in both engines, instead of the SQL returning fault 0 with covered_hours equal to active_hours, a clean pass (the SQL also used to fall back to MAT and SAT, which pandas never did, and FC15 never did). Test data: with the cooling valve at or under 10 % the coil outlet is the inlet plus small noise (it sat 2.8 K below the inlet with the valve shut), `GENERATOR_VERSION` 10, hashes republished. Only FC14 moves on basic/edge/inject 4x3 (all 85 rules compared before and after, SQL and pandas): SQL 0 / 0 / 15.667 h to 0 / 0 / 0.833 h, pandas 62.5 / 50.796 / 66.167 h to 0 / 0 / 0.833 h, SQL == pandas on all three. The 0.833 h is the generator's inject window; the 48 h seen on an intermediate head of this branch was an open cooling valve in the heating branch (the generator runs both valves at once), not real coil drops. Real sites: a unit with both valves open, or with no coil sensors, no longer faults FC14.
- **FC14 and FC15 `mix_tol` (#1914):** a saved `mix_tol` now takes effect in the SQL: it sets the coil sensor errors (`eps_ccet`, `eps_cclt`, `eps_hcet`, `eps_hclt`) unless those are saved themselves, as pandas always did. It did nothing in the SQL before, so a site that saved it sees its FC14 and FC15 hours change. No parity-dataset change at the defaults.
- **FC15 (#1908, #1941, #1955):** a rise across an inactive hot-water coil, in the GL36 states; an unbound heating valve is not assessed. Parity datasets: basic 0 to 0, edge 0 to 0, inject 1.9167 to 2.75 h. (#1941 first showed 0 to 6.6667, 0 to 13.5792 and 1.9167 to 8.5833 h: the generator's coil sat 11 K above the inlet with both valves shut. #1955 fixed the data, so those hours were the data, not the rule.)
- **OAT-METEO (#1936):** each unit is compared with its own web OAT, else the site weather (it was another unit's). basic 19.25 h x4 (SQL) to 0, 19.25, 19.25, 19.25; pandas 0 x4 to the same.
- **VAV-7 (#1935, #1912):** no fan point means running only above the airflow proof (23.6 L/s), and a box below its minimum faults with no airflow floor. No parity-dataset change; real sites move.
- **CHW-2 and CHW-4 (#1906):** a pump between 0.5 and 0.87 is not "at maximum" (`pump_hi` is tunable). No parity-dataset change.
- **FC4 (#1907), PID-HUNT-1 (#1913), VAV-1 (#1911), FC13 (#1909):** heating counts as an FC4 state; PID-HUNT-1 scores each output alone; VAV-1 with no occupancy point is not assessed; FC13 counts a valve at the threshold. No parity-dataset change.
- **FC7, ECON-1, ECON-5, ECON-6, CHW-3, CW-OPT-1, ECON-3, FC6 (#1910, #1646):** the 600 s startup holdoff, one 5 min sample per start. No parity-dataset change.
- **WX-1 and VAV-7 (#1832):** WX-1 scales its spike limit by the sample gap; VAV-7 de-duplicates rows. Only data with gaps or duplicates moves (edge 8x7: WX-1 0.1992 h down, VAV-7 421.0931 to 420.9031 h).

### Other changes

- **Zone comfort family: ZONE-CO2-HI, ZONE-RH, ZONE-TEMP-SP (#1991).** Three occupied-hours checks, each in SQL (`sql/fdd/postgres/rules`) and pandas (`open_fdd/rules/cookbook_catalog.py`), equal in parity. Equipment: `vav`, `zone_other`, `heatpump`, `baseboard`; ZONE-RH also `ahu`. Occupancy is VAV-1's: a modeled `occupancy_status` or the saved calendar; with neither the equipment is `NOT_ASSESSED_NO_OCCUPANCY` (0 fault hours), `require_occupied` 0 scores every sample. A missing input is unknown, never a fault. Confirm 15 min. Not gated by run proof (zone sensors), except an air handler on ZONE-RH. Tuning keys and SI defaults: `co2_high_ppm` 1000 ppm (600 to 2000; about 600 ppm above a 400 ppm outdoor level, an indicator and not an ASHRAE 62.1 limit; tunable; FCU-CO2-DAMPER reads zone CO2 with the same 1000 ppm); `rh_lo` 30 and `rh_hi` 60 %RH (10 to 45 and 50 to 90; a commonly used band, tunable per site, ASHRAE 170 spaces such as healthcare differ; the roles contract scale is `PERCENT_RH`, 0 to 100, no conversion); `temp_tol` 2.7778 K (0.5556 to 5.5556; ASHRAE 55 comfort, a starter wider than one comfort-zone half width). ZONE-TEMP-SP (an implausible reading faults too; SV-RANGE flags the root cause) faults above the cooling setpoint plus `temp_tol` or below the heating setpoint minus `temp_tol`; a side without its own setpoint uses the single `zone_air_temperature_setpoint`, a side with neither is not judged. It scores the miss against the zone's own setpoints, VAV-1 the fixed absolute band, so a zone is not double-reported by one band. ZONE-RH judges a zone on `zone_air_relative_humidity`; with no zone sensor an air handler is judged on `return_air_relative_humidity` only while its supply fan is proven running (status above 0.05, else command above 0.05 in both engines; a sample with no fan state is not assessed and leaves the covered time, and an air handler with no fan point at all is not assessed: SQL `fault_hours` NULL and `covered_hours` 0, pandas SKIPPED_MISSING_ROLES; review 10 found the SQL tested command above 0.5, so a 0.3 command gave SQL 0 h against pandas 20.42 h on the directed frame, and an air handler with no fan point reported a full-coverage PASS). Not built, for lack of roles in `roles/openfdd-roles.json` (a P2 data-model change): an air-handler CO2 check (no return-air CO2 role) and an air-handler temperature check (no return-air temperature setpoint role). Test data: `inject` gains three windows on AHU-3 (the temperature window lowers both setpoints and keeps the zone inside VAV-1's band, so VAV-1 does not move); `GENERATOR_VERSION` 10 to 11 (the healthy CO2 profile, so basic, edge and inject rows change; the published hashes are republished because the hash includes the version). New `tests/parity/test_zone_comfort.py` (fault, healthy, unoccupied, no occupancy, missing input, air handler fan off, command 0.3 with no status, no fan point). The pages budget grows for the three entries (sql-cookbook 2850, pandas-cookbook 2650, site 12250 words).
- **New rule VAV-REHEAT-LEAK: a leaking VAV reheat valve (#1992).** The terminal-unit heating valve command is at or below `htg_inactive_max` (5 %), the box has airflow above `flow_on_min` (11.8 L/s) and the discharge air is more than `eps_rise` (1.67 K) warmer than the inlet air for the confirm time (15 min). Same shape as FC15 and FCU-VALVE-PASS-HTG: a shut command, run proof, SI tolerance, and an unknown valve, temperature or airflow is not assessed. SQL (`vav_reheat_leak.sql`) and pandas (`vav_reheat_leak`) agree to the sample, with no startup holdoff in either. The fan gate is the pandas one in both: the status above 0.05, else the command above 0.05 (the SQL had 0.5, so a command of 0.3 with no status gave 0 h in SQL against 20.42 h in pandas; the fan-on constant joins `{{FAN_ON_MIN}}` with #1984). Every VAV rule that reads `flow_on_min` now defaults to the tuning-catalog value 11.798675 L/s in pandas (six rules had 11.798689, the SQL and the sliders 11.798675); no fault hours move. The rules docs list every equipment type by coil (AHU FC15/FC14, FCU and unit ventilator FCU-VALVE-PASS-HTG/CLG, VAV reheat VAV-REHEAT-LEAK); a unit ventilator (`unitVent`) already has the kind `zone_other`, which both fan-coil rules list, now pinned by a test. Test data: with the reheat valve shut the box discharge sat up to 9 K above the inlet (a leak in every healthy box), so `open_fdd.parity.dataset` and `nf-app/tests/fixtures/synthetic_dataset.js` now generate the inlet temperature as the discharge less 0.5 K in those samples (the discharge is unchanged, so VAV-AHU-LEAVE and the sweeps do not move), `GENERATOR_VERSION` 10 (FC14) to 11, published hashes republished; the `inject` profile plants a 2 h leak window on AHU-1 (23 windows, 26 silent rules). Only VAV-REHEAT-LEAK moves on basic, edge and inject 4x3 (all 86 rules compared before and after, SQL and pandas): basic 0 to 0 h, edge 0 to 0 h, inject 0 to 1.8333 h. New `tests/parity/test_vav_reheat_leak.py`.
- **Notebook rule text: FC5, FC9, FC10, FC11, FC12 and FC13-SAT-HIGH use the tuning keys their SQL reads (#1987).** The equations now carry `eps_sat` (FC5), `eps_oat` and `eps_sat` (FC9, FC11), `eps_oat` (FC10) and `eps_mat` and `eps_sat` (FC12) instead of a fixed 0.639 K or a shared error, and the stale "SQL does not use it" notes are gone. FC13-SAT-HIGH shows the full-cooling test as `>=`, as the SQL and pandas run it. A generator self-check (`scripts/gen_parity_notebooks.py`) and a test fail when an `unused(...)` note names a key whose placeholder the rule's SQL template reads. Notebook text only; no rule, fault-hour or package change.
- **Economizer metrics: the median residual ranks ties by time (#1990).** `sql/analytics/economizer_metrics.sql` now orders `ROW_NUMBER()` by `resid, t`, so equal residuals rank the same on every run and thread count. The median is unchanged; the pandas twin takes a plain median and needs no change.
- **`open-fdd-ml scorecard`: one FDD performance scorecard for any platform's episodes (#1993).** New `open_fdd.ml.scorecard` (`score`, `score_by_rule`, `synthetic_inject_benchmark`, `lbnl_benchmark`) and CLI subcommand. Input is CSV or JSON of episodes plus optional work orders and a known-fault list, with no NF or engine dependency and configurable column names. Output is JSON and Markdown, one row per metric (FAR, precision, MDR, recall, F1, time to detection median and p90 in hours, diagnostic accuracy, labor actionability) with the target, value, Wilson 95 % interval (from `review_eval.wilson`), counts and a status; a metric without its input says `requires WO data` or `requires known-fault list`. Targets (FAR < 5 %, MDR < 10 %, accuracy > 80 %, TTD < 24 h, precision >= 85 %, recall >= 90 %, F1 >= 0.87, actionability > 75 %) are overridable defaults. The overlap, grace-before-onset, dedup and work order window are explicit parameters. Built-in benchmarks: the synthetic inject windows as a known-fault list (pandas rules, and the SQL pack on DuckDB, which has no episode timestamps so gives recall and MDR only) and the cached LBNL files (skipped with a message when absent). Docs: `docs/ml/lbnl-ahu-benchmark.md`. No rule, fault-hour or package version change.

- **`open-fdd-ml scorecard --benchmark lbnl`: fault-free control, expected-rule recall, onset at the first run (#1993).** The first run read 7/7 recall and 29.17 h time to detection in every file: matching was per equipment, and the unit is idle for the first 29 h of each file. Now every rule is scored on `AHU_annual.csv` (all its alarms are false), a faulted file is compared with it on the samples where both units run, and a fault is detected only by a rule expected for its type (`open_fdd.ml.lbnl.FAULT_RULES`, each with a reason) that alarms at least 24 h more than the control. Onset is the first running sample. New `open_fdd.ml.lbnl_control`, `lbnl_parity` (SQL on DuckDB against pandas on LBNL frames) and `to_roles(profile="rules")`: fan speed from `SF_CS` (it was the 0/1 schedule), coil inlet and outlet temperatures, actuator feedback, and declared role units (without them the pandas sensor sweeps assessed nothing). The default `basic` profile of the ML benchmark is unchanged.
- **Scorecard follow-ups (#2009).** `no action` work orders are their own class (`no_action_as`: `excluded` by default, `true`, `false`) with a count row; labeled coverage, duplicate share and clamped-TTD rows; FDR, precision, actionability and F1 read `limited` below a coverage (0.5) or n (20) floor; "FAR" is renamed False discovery rate (`far` stays an alias in targets and the JSON) and a time-based False alarm rate per 1000 run-hours is added; optional `observable_from` per fault; a fault-type to rule map (`fault_rules`, `--fault-rules`) is the match when given, with any-rule recall as a weak row. LBNL: a strong detection tier beside the 24 h floor, episode-weighted proxy precision, collateral rules (no credit), `running()` uses the 0.05 fan-on level, and the `rules` profile converts duct static with the units the dataset declares per file.

- **pandas weather merge: OAT-METEO reads its inputs from columns, not `DataFrame.attrs`, and the fill follows the weather roles (#1950, #1952).** `merge_weather` passed the unit's unfilled own web OAT and the site weather to OAT-METEO through `attrs`, which a copy, concat or merge drops; pandas then used the column already filled with the fixed 1500 s bound and ignored a tuned `web_cadence_seconds` or `web_asof_margin_seconds`. It now adds `web_oat_own`, `web_oat_site` and `web_oat_site_age_s` and the rule applies its tuned bound to the age. The unit's own web OAT is a role binding, never a name match (added to the OAT-METEO text). The gap fill used `col.startswith("weather_service_")`; it uses the roles whose `haystack.binding_scope` is `weather` in `roles/openfdd-roles.json`, so a non-weather column with that prefix is not filled and a weather role under any name is. Each variable is still filled on its own (own value, else the site as-of value), as the SQL `COALESCE`s each variable in the economizer rules and `oat_meteo_fault.sql`; filling dew point and wet bulb from the same source row as the temperature would differ from the SQL and is not done (see the issue). No fault-hour change on basic, edge and inject 4x3 (all 79 rules with a pandas twin, SQL and pandas, before and after). New `tests/test_weather_merge_roles.py`.
- **`anomaly_zscore` returns only the flagged samples when asked, so the stress leg no longer ships 1.5 M rows (#1962).** At 8x7 (1.5 M samples) the query took 5.4 s on DuckDB, 5x any other analytics query. The SQL was not the cost: it is one pass of running window aggregates and runs in about 1 s (`EXPLAIN ANALYZE`: no join, no nested loop, nothing the join-shape check could flag). The rest was returning every scored sample to Python and building a dict per row, for a result that has 7 238 flagged rows. `render_zscore_sql` and `run_zscore_sql` take `flagged_only=True`, which adds `WHERE is_anomaly = 1` after the `LAG` (so `is_event` is unchanged); `zscore_flags_sql`, `open-fdd-anomaly screen --engine sql` and the stress leg use it. The default (every sample) and the output columns are unchanged. Stress leg 8x7 on DuckDB: 5436 ms to 1054 ms, all 22 queries still match pandas. PostgreSQL was not timed (no test server on the machine). `tests/test_sql_anomaly_zscore.py` pins the new query, with and without the filter, to the old one (same rows, order and `is_event`; `z2` within 1e-9) on SQLite and DuckDB. Part of #1919.

- **`build_sql_pack.py` fails the build when a rule's SQLite check fails, and when `output_columns` is stale (#1972).** It used to skip the check and declare the catalog's columns, so a `CAST(... AS BIGINT)` slipped through and only two node tests caught it. Now the build exits non-zero and names the rule and the error. `registry.yaml` and `tuning_catalog.json` must equal each rule's SELECT list; 69 stale lists (for example PID-HUNT-1) are refreshed, with no change to rule SQL or pandas.
- **PID-HUNT-1 scores the same outputs in SQL and pandas and counts reversals across flat samples in both (#1954, #1940).** The control outputs are the analog (PERCENT-scale) command roles of the roles contract, picked by role: the OA damper command, cooling valve, heating valve, damper position, terminal-unit heating valve, damper position command and supply fan speed command. The SQL now binds the last three (unpivoted as in #1913, registry `optional_roles`); pandas dropped the boolean start/stop commands (supply and return fan, pump), the legacy `pump-cmd`, `hw-pump-cmd` and `control-output-pct` names, and the raw AO columns picked by name (`_looks_like_ao_column`), so `CONTROL_OUTPUT_ROLES` is the one list. A reversal is a move (a change of at least the deadband) whose direction differs from the last earlier move, so up, flat, down reverses; pandas already did this and the SQL (`LAG(sig_delta) = 0 THEN 0`) did not, so it now takes the latest earlier move with a running MAX window (no join). SQL moved on both counts and pandas moved on the outputs. No fault-hour change on basic, edge and inject 4x3 (0.0, 0.0 and 1.6667 h, SQL == pandas); a site with a hunting fan speed or valve behind flat plateaus now faults in SQL too. `tests/parity/test_pid_hunt_outputs_reversals.py` pins each case.
- **VAV-4: a gate break restarts the 1.5 h sustain window in pandas, as it already did in SQL (#1959).** The SQL counts continuous assessed time: the fan off, the operating mode off or unknown, or no run proof breaks the streak and the 1.5 h starts over. pandas' rolling damper minimum looked only at the damper, so a window carried across a break and pandas >= SQL after any gate break. pandas moved (the SQL streak is the documented intent: a fault must persist for 1.5 h of assessed operation): the runner hands VAV-4 the gate (`d.attrs["sustain_gate"]`: fan running, mode on and known, run proof) and the rule requires the full condition for the whole window. No fault-hour change on basic/edge/inject 4x3 (VAV-4 0/0/1.92 h, SQL == pandas); a site whose damper stays at full open across a short gate break now sees the fault start up to 1.5 h later, as the SQL always did.
- **Every tuning key now changes the SQL or is gone: FC14, FC15 `mix_tol`, AVG-ZONE-TEMP and VAV-7 `flow_on_min` (#1914, slice 2).** FC14's SQL ignored five keys pandas reads (`eps_ccet`, `eps_cclt`, `econ_min_pos`, `clg_inactive_max`, `htg_on_min`) because it tested only "cooling valve off" on the absolute entering-minus-leaving difference. It now takes pandas' GL36 test: the signed drop (entering above leaving) in the economizer state (damper above `econ_min_pos`, cooling below `clg_inactive_max`) or with the heating valve above `htg_on_min` and, in both states, the cooling valve below `clg_inactive_max`; the optional role `heating_valve_position_command` is now read and the MAT/SAT fallback is gone. SQL moved, to pandas' form; pandas moved only in the heating branch (cooling valve below the ceiling). `clg_on_min` was the one FC14 key that only the old SQL read; it is retired (a saved value is ignored and reported as a migration). FC15 `mix_tol` did nothing in SQL because the renderer's legacy fan-out set only `EPS_MAT`, `EPS_OAT`, `EPS_RAT` and `EPS_SAT`; it now also sets the four coil errors (`eps_ccet`, `eps_cclt`, `eps_hcet`, `eps_hclt`) unless that key was saved itself, in `render_rule.py` and in the JS twin (`shared/rule-tuning.js`), as pandas does. VAV-7 `flow_on_min` still means what pandas says: the fixed-flow and high-minimum branches need air moving (airflow above `flow_on_min`); the SQL ignored it there (#1912 removed the floor from the below-minimum branch only, which stays floorless in both). AVG-ZONE-TEMP `zone_t_lo` and `zone_t_hi` were "reference" keys on a plain min/mean/max statistic that no code reads, in SQL or pandas (there is no twin); they are removed and a saved value is ignored. `controls_pending` is empty. FC14 leaves the known-difference list: SQL and pandas now agree on basic, edge and inject. A saved FC14 or FC15 `mix_tol` now takes effect in the SQL (it sets the coil sensor errors unless those are saved themselves; it did nothing before). `tests/parity/test_tuning_keys.py` runs each of these keys at a non-default value: 8 of the 8 cases failed on the old SQL, none fail now. No fault-hour change at the defaults for FC15, AVG-ZONE-TEMP and VAV-7 on basic/edge/inject 4x3; the FC14 change is under Behavior changes.
- **FC15 follow-ups (#1955).** (1) Test data: with the heating valve shut, `open_fdd.parity.dataset` and `nf-app/tests/fixtures/synthetic_dataset.js` now generate the heating-coil outlet as the inlet plus 0.28 K of noise (an open valve still warms it 11.1 K); it sat 11.1 K above the inlet with both valves shut, so the healthy basic dataset carried a spurious FC15 fault. `GENERATOR_VERSION` 8 to 9, published hashes updated. Only FC15 moves on basic, edge and inject 4x3 (all 85 rules compared before and after, SQL and pandas): basic 6.6667 to 0.0 h, edge 13.5792 to 0.0 h, inject 8.5833 to 2.75 h (the injected window). (2) `heating_valve_position_command` is now a required FC15 role, and an unknown (NULL) heating valve is not assessed in SQL and pandas (it was treated as closed, so a coil that was in fact heating faulted). (3) FC14's tuning-catalog `clg_inactive_max` default is 10 %, as pandas (it was 1 %); the FC14 SQL does not read that key yet (#1914), so no fault-hour change. New `tests/parity/test_fc15_followups.py`: FC15 faults at cooling 9 % and not at 11 %, an unbound heating valve is not assessed, and the registry defaults of `clg_inactive_max`, `clg_on_min` and `econ_min_pos` equal pandas on FC14 and FC15.

- **The parity notebooks import the rules from the package, and a PR test catches a broken notebook (#1958).** New `open_fdd.notebook` API behind the extra `open-fdd[notebook]` (pandas, DuckDB, matplotlib, IPython): `nb.rule("FC15")` gives `.math` (equation, symbols, SI units, tuning defaults), `.sql` (as shipped, or rendered with `tuning=`), `.pandas` / `.pandas_source` and `.compare(nb.dataset(equips=2, days=7))` (SQL on DuckDB and pandas on the same data: verdict, fault hours, `.plot()` with the fault lane at the bottom); `nb.analytics(name)` does the same for the 22 SQL analytics, `nb.analytics_stress()` runs the stress leg and `nb.scoreboard(ids)` shows one table. Everything loads from package data (`open_fdd/data` now also ships `pack-postgres.json` and `tuning_catalog.json`; `sync_pypi_data.py` keeps them current), so a notebook needs no checkout and runs on Kaggle or Colab. The rule text moved to `open_fdd/notebook/rule_math*.py`, the plotting code to `open_fdd/notebook/`, the DuckDB adapter to `open_fdd/parity/duckdb_adapter.py` and the analytics stress leg to `open_fdd/parity/analytics_leg.py` (the tests import them from there); `examples/notebooks/nbhelpers.py` and `analytics_helpers.py` are gone. The generated notebooks are short: a `%pip install "open-fdd[notebook]"` cell, the import, then per rule the math, SQL, pandas, `r.compare(data)`, the plot and the verdict. `tests/test_notebooks.py` runs on every PR: it builds all notebooks without executing, validates them, compiles every code cell and package module with SyntaxWarning as an error, runs the generator self-checks and executes one tiny notebook; mutation tests prove it fails on a stale or wrong gating text (holdoff and mode-delay minutes, the operating-mode gate), on an invalid escape and on a LaTeX string that lost its `r` prefix. The package does not select a matplotlib backend or change the global style (`plot()` draws in `rc_context`; `apply_style()` is opt-in); a missing dependency raises an ImportError naming `pip install "open-fdd[notebook]"`; `nb.analytic` is an alias of `nb.analytics`. The notebook index counts error verdicts and the build exits 1 when a rule is not MATCH, NO FAULT, KNOWN DIFFERENCE or SQL ONLY; a pandas twin that raises shows its message. The in-repo DuckDB parity tests run the source pack, not the packaged copy. The full execute stays in `parity-notebooks.yml`. Fixes a packaging bug the fresh-install check found: `open_fdd.role_vocab` read `roles/openfdd-roles.json` from the checkout only, so every pandas rule failed in a pip-installed package. No rule or fault-hour change.
- README: shorter, and current. It describes the core repo (portable SQL rules and analytics, the pandas twin and parity), links the parity notebooks, and points to normalframework/nf-open-fdd for the NF plugin. The rule count is fixed (85, from 77).
- **A constant series has a sample variance and stddev of exactly 0 in the analytics SQL and pandas (#1961).** `sensor_stats` computed a two-pass variance, and the mean of 2016 equal values (75842.327) is not bit-equal to them, so SQL returned a stddev of 2.4e-9 and pandas 1.5e-11, outside the 1e-9 tolerance. `sensor_stats.sql`, `pid_hunting_proxy.sql` and `anomaly_series_coverage.sql` now return a variance of 0 when `MIN = MAX`, and the pandas twins (`point_stats._sample_var`) do the same; the runners already clamp a negative variance to 0 before `sqrt`, and `stddev_val` is computed from the clamped value in pandas too. Tolerances are unchanged. `tests/test_sql_point_stats.py` pins a large constant, a constant of two samples and a near-constant series. `anomaly_zscore.sql` and `diurnal_hourly.sql` take no stddev from a two-pass sum, so they are unchanged.
- **The nightly stress run compares every analytics query with its pandas twin at scale, with per-query timing (#1957).** `tests/parity/stress.py --analytics` (`open_fdd/parity/analytics_leg.py`) runs all 22 `sql/analytics/*.sql` queries through their renderers on the generated dataset (4x3, 8x7) on DuckDB and, in the PostgreSQL job, PostgreSQL, and compares each with its pandas twin within the unit-test tolerance. The report and the job summary give a verdict and wall time per query and the slowest five; a test fails when a query is neither in the leg nor listed with a reason. No analytics SQL or pandas changed.
- **The SQL reads every tuning key pandas reads for FC2, FC3, FC5 and FC8-FC13, and a check keeps it that way (#1914, slice 1).** Changing `eps_sat`, `eps_oat`, `eps_mat`, `supply_tol` or `econ_min_pos` on FC5, FC9, FC10, FC11, FC12 or FC13 changed pandas and not the SQL: the SQL used one `EPS_MAT` (or `MIX_TOL`, or `SQRT(2 * EPS_MAT^2)`) for every term, and FC13 read `oa_damper_econ_low`, a key pandas never read. The SQL moved, to pandas' form: FC5 `EPS_SAT` and `EPS_MAT`, FC9 and FC11 `EPS_OAT` and `EPS_SAT`, FC10 `SQRT(EPS_MAT^2 + EPS_OAT^2)`, FC12 `EPS_SAT` and `EPS_MAT`, FC13 `ECON_MIN_POS` (the `oa_damper_econ_low` key is gone; a saved value becomes `econ_min_pos`, in SQL and pandas). A second gap surfaced: FC2 and FC3 chose the RAT or OAT branch on the raw temperatures, so with `eps_rat` different from `eps_oat` they gave a different fault than pandas' `min` and `max` of the two shifted temperatures; they compare the shifted temperatures now. `scripts/check_tuning_keys.py` (CI `sql-portability.yml`) renders each rule with one key moved and fails when the SQL does not change and the key is not listed as pandas-only (`controls_without_sql_effect`) or pending an issue (`controls_pending`); FC14, FC15 `mix_tol`, AVG-ZONE-TEMP and VAV-7 `flow_on_min` are pending (#1914, slice 2). `tests/parity/test_tuning_keys.py` runs every wired key at a non-default value: 14 of 35 cases failed on the old SQL, none fail now. No fault-hour change at the defaults on basic/edge/inject 4x3.
- **A regression test pins the window as-of rewrites to the old nested-loop as-of (#1953).** `tests/parity/test_asof_window.py` runs the shipped SQL of ECON-3, ECON-6, ECON-7, HW-OAT-1, MECH-OAT-1 and OAT-METEO (rule and timeline) on DuckDB next to a copy with the as-of CTE put back to the correlated lookup, and `sql/analytics/zone_satisfied_fraction.sql` against its pandas twin, over no weather, hourly and 15-minute weather, a stale tail beyond `WEB_ASOF_BOUND_SECONDS`, duplicate timestamps with different values and exact weather/history ties. Test only; no rule or pandas change, no fault-hour change.
- **The parity notebooks build again.** The `Parity notebooks` workflow failed: LaTeX symbols in FC15 were non-raw Python strings (SyntaxWarning), and the generator's self-check found the gating text stale after the SQL changes of #1910, #1941 and nearby. Updated the notebook text for FC7, ECON-1, ECON-5, ECON-6, CHW-3 and CW-OPT-1 (600 s startup holdoff), FC15 (signed rise in the GL36 inactive states, no fan-command gate), FC4 (heating state), VAV-1 (no occupancy point is not assessed), VAV-7 (no airflow floor, airflow fan proof) and PID-HUNT-1 (each output scored and ORed). No rule SQL or pandas change.
- **VAV-7 with no fan point gates on airflow in SQL, as pandas does (#1935).** With neither a fan status nor a fan command bound, pandas' `resolve_fan_running` treats the box as running only above the 23.59735 L/s airflow proof, while the SQL `fan_on` ended in `ELSE 1`, so near-zero airflow with no fan point was "running and below minimum" (the `FLOW_ON_MIN` branch was dead). The SQL now uses the same airflow proof (and no airflow is not running); pandas is unchanged, as it is the documented run inference. Tested by a no-fan-point case in `tests/parity/test_vav7_floor.py` (2, 20 and 30 L/s). No fault-hour change on basic/edge/inject 4x3 (the datasets always bind the fan).
- **FC4, PID-HUNT-1 and VAV-4: the SQL reads `operating_mode_status` in the control-loop gate, as pandas does; a missing mode sample is unknown (#1922).** pandas gates these three rules on the fan running and the operating mode on (`operational_gate` kind `control_loop`), but only the PID-HUNT-1 SQL had a mode term (and it counted a missing sample as on), FC4 and VAV-4 had none, and pandas read a missing sample as off (PID-HUNT-1 twice: in the gate and inside the rule). Both engines now carry the last known mode forward for `MODE_HOLD_SECONDS` (new, 3600 s, equal to `MAX_GAP_HOURS`, the run-proof as-of bound; SQL as an as-of window, pandas `control_loop_mode_state`), then the sample is unknown: not a fault, not covered time (`held_seconds` 0 in SQL, out of the gate and the `fault_pct` denominator in pandas), and it breaks the confirm streak, like OAT-METEO's `assessable`. A mode column with no value is not bound and leaves the gate to the fan. VAV-4 with no fan point also stopped ending in `ELSE 1`: it gates on airflow above `VAV_AIRFLOW_PROOF_LPS` (23.59735 L/s, one runtime default now shared with VAV-7; pandas' constant is pinned to it). The pandas side changed too (the in-rule mode gate of PID-HUNT-1 is gone; unknown is not off). No fault-hour change on basic/edge/inject 4x3 (FC4 0/0/2.08 h, PID-HUNT-1 0/0/1.67 h, VAV-4 0/0/1.92 h, SQL == pandas). FC4's active-coverage floor (`cov_pct`) now counts the mode too. With `require_operational_gates=False` the pandas PID-HUNT-1 no longer reads the mode (as FC4 and VAV-4 already did), while the SQL always gates on it.
- **SCHED-1 treats a NULL zone temperature as unknown, not as outside the comfort band (#1924).** The unoccupied-runtime test (unoccupied and fan on) does not need the zone temperature; the comfort band only narrows it where a reading exists. The SQL already did this per sample (`zone_air_temperature IS NULL OR in band`), but the pandas twin cleared every NULL sample once any other sample in the series had a reading, which broke the confirm streak. Pandas moved to the SQL and the documented intent ("without zone_air_temperature, falls back to unoccupied + fan_on"); the SQL is unchanged. No fault-hour change on basic/edge/inject 4x3 (SCHED-1 5.583, 5.427 and 21.667 h before and after, SQL == pandas). `tests/parity/test_sched1_null_zone.py` pins a whole-series NULL, a partly NULL and an out-of-band zone.
- **The portability check fails a join that can only run as a nested loop (#1927).** `scripts/check_sql_portability.py` now fails a `JOIN ... ON` that contains `OR`, or an expression over columns of both sides (for example `EXTRACT(EPOCH FROM (h.ts - w.ts)) <= n`); plain comparisons, `=` and `IS NOT DISTINCT FROM` pass. It reads the rule pack and, for this check only, `sql/analytics/*.sql` with placeholders stubbed so each file parses. On the pack before #1929 it flags all 8 weather joins of the six rules, and the old zone satisfied fraction join; the shipped rules and analytics pass. No rule or fault-hour change.
- **VAV-1 with no occupancy point is not assessed in SQL, as in pandas (#1911).** The SQL scored a zone with no non-null `occupancy_status` as occupied (110.9 h on a probe without the point) while pandas `vav1_occupied_mask` reports NOT_ASSESSED (0 h). The SQL now returns no fault for an equipment with no occupancy value, while `require_occupied` is on (the default); pandas stays as the reference because a comfort band scored with no occupancy would flag night setback. The rule runner still synthesizes `occupancy_status` from the Overview calendar, so a scheduled site is unchanged. No fault-hour change on basic/edge/inject 4x3 (all bind occupancy); new test `tests/parity/test_vav1_no_occupancy.py`.
- **ECON-3, ECON-6 and ECON-7: pandas falls back to the site weather per sample (#1923).** When an equipment frame carried a web outdoor-temperature column that was only partly filled, the pandas twins used that column alone, so the samples where it was empty never saw the site weather; the SQL takes the equipment column, else the site weather as-of value, for each sample. `merge_weather` (`open_fdd/rules/runner.py`) now fills the gaps of every `weather_service_*` column from the as-of site weather, as the SQL `COALESCE` does. pandas moved, SQL is unchanged: the SQL is the documented intent (equipment column, else site weather within 25 min). New `tests/parity/test_econ_wx_fallback.py` (a gappy web column; it failed for all three rules before the fix: 0 h in pandas against about 2.9 h in SQL). No fault-hour change on basic/edge/inject 4x3: no generated equipment has a partly filled web column. OAT-METEO (a different weather-source difference) is unchanged and stays a known difference.
- **FC4 counts heating as an operating state in SQL, as pandas does (#1907).** The SQL had three counted states (mechanical, economizer, minimum OA) and folded a heating valve above 0 into minimum OA, so heating to minimum-OA toggles were never entries; the pandas twin counts heating as its own state. The SQL now adds state 4, heating (`heating_valve_position_command > 0` when cooling and economizer are not active), counts its entries per clock hour and flags the hour above `delta_os_max`; `heating_valve_position_command` is a new optional role. The SQL moved to match pandas, which follows Guideline 36 (heating is a listed state). The probe in `tests/parity/test_fc4_heating_state.py` (heating toggled every sample, cooling off, damper shut) was 0 h in SQL and 3 h in pandas, and is 3 h in both. No fault-hour change on basic/edge/inject 4x3 (0 / 0 / 2.083 h before and after, SQL == pandas).
- **VAV-7's below-minimum branch has no airflow floor in SQL, as in pandas (#1912).** The SQL tested `flow > FLOW_ON_MIN` (11.8 L/s) before `flow < minimum`, so a box held near zero airflow while the fan ran never faulted there, while pandas faulted it. The SQL now tests `flow < minimum` alone: a box starved below its minimum is what the rule is for, and the rule's documented intent (flow below the minimum when mapped) has no floor. SQL moved; pandas is unchanged, and the run proof (fan or motor status) still gates the rule. `tests/parity/test_vav7_floor.py` pins it (2 L/s against a 50 L/s minimum: 3.75 h in pandas, 0 h in the old SQL). No fault-hour change on basic, edge or inject 4x3.
- **PID-HUNT-1 scores each bound control output on its own and ORs them, as pandas does (#1913).** The SQL built one blended series per sample (the first present of the OA damper command, cooling valve, heating valve or damper position) and scored reversals on it, so a steady OA damper hid a hunting valve. It now unpivots those four roles into one series each, scores span, total variation, cycles and reversals per output with the same thresholds, and a sample faults when any output does. SQL moved to match pandas (the rule's intent and the pandas twin are per output). The `operating_mode_status` gate is unchanged here (#1922), and pandas also scores roles the SQL does not bind (fan, pump and other raw AO columns). `tests/parity/test_pid_hunt_or.py` covers a hunting cooling or heating valve behind steady outputs and two hunting outputs. No fault-hour change on basic, edge and inject 4x3 (0.0, 0.0 and 1.6667 h before and after).
- **FC7, ECON-1, ECON-5, ECON-6, CHW-3 and CW-OPT-1 get the 600 s startup holdoff pandas applies (#1910).** The pandas operational gate holds these six rules for 600 s after the fan (AHU rules) or the pump/chiller proof (CHW-3, CW-OPT-1) turns on, and counts the first samples of a series as a start; the SQL had no holdoff. Each now has the `started` window of ECON-3 and ECON-4 (`STARTUP_DELAY_MIN` 10, an internal constant, so no new control). The same change aligns two SQL conditions to pandas: ECON-1 reads the fan status first and the command second (SQL tested the command first), and CHW-3 also requires the pump command above 0.01. SQL moved, not pandas: the holdoff is the documented gate (`RULE_GATES`) and every other fan or pump rule already has it. CW-OPT-1 with no pump, chiller or flow proof takes the resolved run proof as the proof, as pandas does. Fault hours change only where a series starts, or the fan or pump starts, inside the fault condition (SQL no longer counts the first 5 min sample, one per start): no change on basic, edge or inject 4x3, where the faults begin after the start.
- **FC15 is a temperature rise across an inactive hot-water coil, in the Guideline 36 states, in SQL and pandas (#1908).** Three parts. (1) Direction: the SQL took the absolute inlet-outlet difference and pandas the signed drop (inlet minus outlet), so a coil that warmed the air was flagged by SQL and missed by pandas. GL36 FC15 is a rise (leaving minus entering, at least sqrt(eps_hcet^2 + eps_hclt^2) + delta_supply_fan); pandas was wrong against the spec and now tests the rise, and the SQL tests the signed rise with `EPS_HCET` and `EPS_HCLT` (it used `EPS_MAT`). (2) Inactive states: the SQL used its own test (heating and cooling valves at most 1 %); both now use the GL36 states, economizer (damper above `econ_min_pos`, cooling below `clg_inactive_max`), mechanical cooling (cooling above `clg_on_min`, damper at or below minimum) and economizer plus cooling (damper above `econ_full_open`), with an open heating valve (above `htg_on_min`) meaning an active coil. pandas gains that heating-valve test (a new `htg_on_min` parameter, default 0.01); without it the rise test would flag every heating hour with the damper above minimum. The SQL also drops its extra `supply_fan_command < 0.5` gate, so the fan proof is the status-first `fan_on` as in pandas. The tuning catalog `clg_inactive_max` default for FC15 moves from 1 % to 10 %, the pandas default (as FC8 and FC9). (3) Damper: pandas needed the OA damper above 5 %, the SQL ignored the damper; the SQL now takes it as above. Inject profile only: the FC15 window now injects a rise (inlet 10, outlet 25 degC; it was the reverse). Fault hours (4x3, SQL == pandas on all): basic 0.0 to 6.6667, edge 0.0 to 13.5792, inject 1.9167 to 8.5833; the generator's coil sits 11 K above the inlet air with both valves shut, which the old drop test never saw. FC14's listed known-difference reason now names its direction and state differences too.
- **OAT-METEO: one web OAT per sample in SQL and pandas (#1936).** The rule compares the BAS outdoor-air temperature with the equipment's own `weather_service_air_temperature`, else the site weather as-of value within 25 min. The SQL pooled every equipment's web column into one value per timestamp (`MAX` over all units), so a unit with no web column of its own was compared with another unit's; it now takes the unit's own column, else the site weather, per sample (`COALESCE`, as HW-OAT-1). pandas used the site weather alone whenever it had any, ignoring the equipment's own column; it now takes the own column, else the site weather (`merge_weather` fills the gaps of every `weather_service_*` column from the as-of site weather, the same change as the ECON-3, ECON-6 and ECON-7 fix in #1937). Both sides moved: the documented intent is the equipment column, else the site weather. The known-difference entry and its pinned hours are removed. Fault hours on 4x3 (per AHU-1 to AHU-4, before SQL / pandas, after both): basic 19.25 x4 / 0 x4, now 0, 19.25, 19.25, 19.25; edge 16.3353, 19.0717, 19.15, 19.2103 / 0 x4, now 0, 19.0717, 19.15, 19.2103; inject 22.9167, 19.25, 20.0833, 19.25 / 3.6667, 0, 0.8333, 0, now 3.6667, 19.25, 21.9167, 19.25 (SQL and pandas agree to 1e-6 h). New `tests/parity/test_oat_meteo_source.py` (failed before the fix: SQL faulted a unit with no web column from another unit's).
- **The zone satisfied fraction is a window as-of, not a nested loop (#1927).** `sql/analytics/zone_satisfied_fraction.sql` (the SCHED-MOTOR-OFFHRS site input) joined each grid time to a zone's sample with a range join that DuckDB plans as grid x every sample. It now unions the distinct grid times (tag 1) per zone with that zone's averaged samples (tag 0), takes a running `MAX` of the sample time ordered by (time, tag) for the latest sample at or before each grid time, and joins back on equality; the `{max_gap_ms}` bound is a `WHERE`, so a stale or missing zone is still not valid. Portable subset only. At 200 zones x 28 days of 5-minute samples on a 5-minute grid the query takes about 17 s and now 0.6 s (Python DuckDB, query only, about 28x). No fault-hour change: n_valid, n_satisfied and the fraction are identical before and after on basic, messy (gaps, duplicate samples, off-grid and duplicate grid times, stale zones; DuckDB and SQLite), late zone, empty and the 200 x 28 case.
- **The weather as-of join is a window, not a nested loop (#1927).** OAT-METEO, ECON-3, ECON-6, ECON-7, HW-OAT-1 and MECH-OAT-1 joined web weather to history with a range join that DuckDB plans as a nested loop (about 90% of each rule's time). Each now unions the weather times (tag 0) with the distinct history times (tag 1), takes a running `MAX` of the weather time ordered by (time, tag) to get the latest weather at or before each history time, and joins back on equality; the staleness bound (`WEB_ASOF_BOUND_SECONDS`) moved from the join into the projection, so a stale value is NULL as before. Portable subset only (window `MAX`, `UNION ALL`, equality joins). The six rules take 11.9 s at 16x28 basic (Python DuckDB, best of 2) and now 0.9 s, about 13x. No fault-hour change: every result column of the six rules is identical before and after on basic, edge and inject 4x3, edge 8x5, basic 4x3 with gaps, and 16x28 basic, and on 14 weather variants (none, late start, hourly, a stale tail, off-grid, single sample, duplicate timestamps) of basic and edge 4x3. `asof_kind` joins the portability check's never-NULL window keys.
- **CHW-2 and CHW-4 gate on the tunable `pump_hi`, default 0.87 (#1906).** The SQL tested `pump >= 0.5` as a literal while the pandas twin used `pump_hi` (0.87, fraction 0-1); the SQL now takes `{{PUMP_HI}}`, so a pump at 0.5 to 0.87 no longer faults ("pump at maximum"), and `pump_hi` is no longer a retired key for either rule. No fault-hour change on the basic and edge parity datasets (2x3 and 4x3 compared before and after; CHW-2 15.0833, 23.6667, 12.3228 and 19.4272 h, CHW-4 0.0 h; the pump there is only 0.0 or 1.0).
- **FC13 counts a cooling valve at the full-cooling threshold (#1909).** The SQL now tests `cooling_valve_position_command >= CLG_FULL_MIN`, as the pandas twin and Guideline 36 do (it was `>`). No fault-hour change on the basic and edge parity datasets (2x3 to 4x3 FC13 totals compared before and after; all 0.0 h).
- **Parity `inject` profile makes the 25 silent rules fire in both engines (#1854).** `generate(seed, 4, 2, "inject")` is `basic` plus one short window per rule that `basic` never trips (AHU-DUCTHI, CHW-3, CHW-4, CW-OPT-1, ECON-5, ECON-6, FC13-SAT-HIGH, FC15, FC4, FCU-CLG-COIL, FCU-DAMPER-POS, FCU-DEADBAND, FCU-SENSOR-NULL, FCU-VALVE-PASS-HTG, FILTER-LOAD, PID-HUNT-1, SCHED-247, SHORT-CYCLE, SV-SPIKE, SV-STALE, VAV-3, VAV-4, WX-1, XS-CLIP, XS-COPY), so pandas == SQL parity now proves something for them. The windows use values both engines read the same way; `basic` and `edge` and their hashes are unchanged. `tests/parity/test_inject_profile.py` checks SQL fault hours for every target in seconds; the pandas leg (all 85 rules) runs with `OPENFDD_PARITY_SLOW=1`.
- **VAV-7 de-duplicates (equipment, timestamp) rows, as pandas does (#1832).** The SQL rule collapses duplicate rows first (`GROUP BY equipment_id, timestamp_utc`, each input column `MAX`), so a re-delivered poll is scored once. The pandas reference keeps the last duplicate; the edge profile generates exact copies, so both agree. Fault hours change only where duplicates exist: on the edge 8x7 dataset VAV-7 SQL fault hours go from 421.0931 h to 420.9031 h (AHU-1 67.6994 h to 67.5956 h, AHU-6 69.4336 h to 69.3475 h); basic 2x3, 4x3, 8x7 and edge 2x3, 4x3 are unchanged. The VAV-7 known difference is removed from `parity_known_differences.json`.
- **WX-1 scales its spike limit by the sample gap, as pandas does (#1832).** The SQL limit is now `SPIKE_LIMIT x max(dt / POLL_SECONDS, 1)`, `dt` being the time since the previous row (a gap at or under the poll leaves the limit unchanged; the first row is never a spike). Fault hours change on data with gaps: on the edge 8x7 dataset WX-1 SQL fault hours go from 0.1992 h (AHU-1 0.1078 h, AHU-7 0.0914 h) to 0.0 h; basic 2x3, 4x3, 8x7 and edge 2x3, 4x3 stay 0.0 h. The WX-1 known difference is removed from `parity_known_differences.json`.
- **SV-STALE's declared-series path has pandas == SQL parity (#1891).** `generate(..., declared_series=True)` (opt-in; the published datasets and their hashes are unchanged) fills `sweep_series` for every bound series, with one series fetched but empty and one requested over a wider window than its data. The Python DuckDB and PostgreSQL adapters load it; the pandas twin reads it as `frame.attrs["sweep_series"]` (role to requested window) and now assesses a declared series that has no column, or a window wider than the data, from the rule's specification. `tests/parity/test_sweep_series_parity.py` compares both per series on `basic` and `edge`. No change when `sweep_series` is empty, so no fault-hour change on any published dataset.
- **Parity `compare()` no longer skips equipment that SQL dropped (#1890).** An equipment pandas assessed (FAULT or PASS) but for which SQL returned no row, or a row with NULL `fault_hours`, is now a proof mismatch (`pandas PASS, SQL returned no row`) and fails the verdict, as "SQL skipped, pandas assessed" already did. A pandas side that did not assess (NOT_ASSESSED, SKIPPED_NO_RUN_PROOF) stays skipped. No rule or fault-hour change; no current dataset hits it.
- **Parity: one definition of "pandas assessed".** `open_fdd.parity.policy.pandas_assessed()` classifies every pandas status (FAULT and PASS are assessed; NOT_ASSESSED*, SKIPPED*, INSUFFICIENT_DATA and ERROR are not) and raises on an unknown one; `compare()` uses it everywhere it asked "did pandas assess this equipment". No verdict change.
- **Fault lane equals fault hours (checked).** `tests/parity/test_timeline_matches_total.py` asserts that for every rule with a `timeline_sql`, the confirmed `held_seconds` add up to the rule's `fault_hours` per equipment (per sensor for the SV-* sweeps) on `basic` 2x7 and `edge` 2x3: all 76 lanes agree to float noise. The gap the parity notebooks showed for SV-RATE came from the notebook drawing every sensor of an equipment in one lane; it now draws the worst sensor, the one the equipment total reports. No rule or fault-hour change.
- **Parity notebooks are split by rule family and easier to read.** Eight fault notebooks (sensor validation, AHU air side, AHU economizer and outdoor air, VAV, fan coil, central plant, schedules and cycling, weather and utility) and one for the analytics replace the single 85-rule notebook. Each rule has a plain-English description, its fault condition as an equation with SI symbols and tuning defaults, the SQL and the pandas code in separate cells, and a trimmed result (one summary line, at most six episodes, the 7-day overview and the zoom). `scripts/gen_parity_notebooks.py --only <family>|analytics|all` builds them and fails on a rule that is in no family; `parity-notebooks.yml` publishes them with an index README to the `notebooks` branch. No rule or fault-hour change.
- **The role binding no longer depends on the NF client.** The Haystack/223P model, role binding, SI plan, unit table and Turtle reader moved from `open_fdd.nf` to `open_fdd.binding`, which imports nothing from `open_fdd.nf` (`tests/test_binding_no_nf.py`). `open_fdd.nf.model`, `open_fdd.nf.units` and `open_fdd.nf.export` re-export them, so existing imports keep working. No rule or fault-hour change.
- **Per-rule SQL benchmark.** `tests/parity/bench.py` times every rule of the pack on Python DuckDB, DuckDB over Parquet and PostgreSQL at several data sizes and reports the slowest rules and any rule whose time grows faster than its data (`sql-bench.yml`, weekly and on demand; a report, not a gate). The parity adapters record the time of each rule, and the Python DuckDB adapter loads a table in one typed `INSERT ... SELECT UNNEST(...)` instead of row by row: the same rows, about 25x faster (8 equipment x 7 days took 173 s to load before).
- **Edge datasets pin every known difference.** `edge/0/4/3` and `edge/0/8/7` now carry an expected delta (tolerance 0.01 h) for each of the 12 known differences, as the basic datasets already did, so the nightly edge stress run fails when a known difference widens or shrinks. No rule change.
- **ECON-3 and FC6 get the fan-start holdoff pandas applies (#1646).** ECON-3 now waits 600 s of continuous fan run (`STARTUP_DELAY_MIN` 10, an internal constant, as ECON-4), and the FC6 holdoff also counts the first samples of a series as a start. Both now equal their pandas twins on the edge datasets and leave the known-difference list. Fault hours change only where a series starts, or the fan starts, inside the fault band: SQL no longer counts the first 600 s.
- **SQL portability check.** `scripts/check_sql_portability.py` (CI `sql-portability.yml`, sqlglot 30.33.0) transpiles every rule of the pack from PostgreSQL to DuckDB, SQLite, Spark, Databricks, Snowflake, BigQuery, Trino, ClickHouse and SQL Server and fails on anything a target cannot express: all 85 rules pass for all 9. A target must define the two pack helpers `try_double()` (4 rules) and `mask_sweep_val()` (5 rules) first. A window ordered by a key that may be NULL fails, because NULL order differs between engines and sqlglot does not always say so.
- **Portability check knows what a target lacks (#1896).** A clean sqlglot transpile does not mean the engine has the function: `BOOL_OR` passed for SQLite, which has none (#1894). `scripts/check_sql_portability.py` now keeps per-target deny-lists (`DENY_TARGET` on the printed SQL, `DENY_SOURCE` on the rule as written, each entry with its reason) for `BOOL_OR`, `BOOL_AND`, `EVERY` and aggregate `FILTER`, matched on the sqlglot AST. The shipped pack still passes for all 9 targets.
- **Release notes come from the CHANGELOG.** The tag workflow writes the GitHub release body from the version's section here plus the zip checksums and the compare link (`scripts/release_notes.py`), and fails when the section is missing or empty. CI checks that `VERSION` has a section.
- **Sensor sweeps compute the unit mask once per (role, unit) pair.** SV-STALE, SV-RANGE, SV-SPIKE, SV-FLATLINE and SV-RATE called `fdd.mask_sweep_val` on every `sensor_history` row (about ten regex calls each); they now join a per-pair `sweep_mask` CTE. On DuckDB at 8 equipment x 7 days SV-STALE drops from about 1.8 s to 0.26 s and the five sweeps together from about 7.4 s to 3.5 s. No fault-hour change.

## 5.0.23

- **Known limitation: the DuckDB fdd run can hit NF's 5-minute hook limit.** On one NF dev box the hourly run is aborted ("timeout exceeded") even uncapped and with a 2-hour window, so the stall is not data volume; it shows no wrong output, only no new results. Profiling and the fix come with the plugin move (#1834).
- **DuckDB has no memory or thread cap by default.** The engine used to default to `memory_limit` 256MB and 2 threads, so a full fdd run could hit NF's 5-minute hook timeout on an ordinary host. Now DuckDB's own defaults apply; set the app options `duckdbMemoryLimit` (e.g. `96MB`) and `duckdbThreads` (e.g. `1`) only on a small host such as a 1 GB Raspberry Pi.

- **Analytics and SPARQL hook runs are found past page one.** When more than 10 newer runs of the same hook start meanwhile (the Overview fires many `sql_grid` calls at once), the client now fetches its own run by `page_offset` (pids are sequential, newest first) instead of failing after 120 s with "still running". The dev mock honours `page_offset`.
- **Freeze exceptions: fault hours change for these.** The 69 F comfort low (#1858) changes VAV-1 and SCHED-1 on every backend and CHW-NOLOAD-1 in pandas. The 58 h/week DuckDB occupancy default (#1856) changes schedule-gated fault hours on the DuckDB backend. No rule SQL changed.
- **Rule 85 needs at least half of a scope's zones to report (#1869).** `zone_satisfied_fraction` is unknown (NULL) when fewer than `ceil(share * zones served)` zones have a valid reading at a time step. New app option `zoneMinValidShare`, default 0.5; 0 restores the old any-valid-zone behaviour. SQL, the pandas twin and the JS renderer match; the hook logs dropped time steps. An AHU whose own zones report is judged even when the site series is below the share.
- **Parity coverage manifest (#1870).** `tests/parity/coverage.json` plus `scripts/check_parity_coverage.py` (CI) list one row per rule and per analytic with its pandas twin and tests; every analytic runs pandas == SQL on PostgreSQL in CI.
- **Borrowing and data-model pages corrected; their snippets run in a test (#1873, #1875).** The analytics quick start uses 223P role names (it returned no rows before), the borrowing-sql Parquet snippet unpacks the five FC1 output columns, and the counts and scales in modeling, sql-rules and python-tools match the roles file. `tests/test_docs_snippets.py` runs the published Python snippets; `tests/test_role_consumers.py` also scans the remaining analytics modules and `engines.js`.
- **Cookbook Role and QUDT columns; role consumers tested (#1871, #1872).** Each cookbook input shows its 223P role and QUDT unit, and `tests/test_role_consumers.py` checks that every role used by the analytics and the hooks resolves in the roles contract.
- **History plots: unique series names, Clear button, AHU mask (#1868).** Series names are unique, each series keeps its own unit, a Clear button empties the selection, and the AHU run mask uses the AHU's own fan.
- **Weekly run hours for every motor family, up to 52 weeks (#1857, #1862).** Motor families are defined once in `sql/analytics/motor_roles.json` (status over command, an ambiguous family is reported as skipped) with a pandas twin `open_fdd.analytics.motor_runtime` and SQL == pandas parity tests; the Overview `motor-weekly` view draws one line per equipment and family. The packaged motor data is copied by `sync_pypi_data.py` (#1859). Follow-ups of rule 85 (#1861): the pre-pass grid starts at the bucket at or before `from`, the as-of join is faster, and the fraction compare has a float guard.
- **Overview Equipment I/O panel and Charts daily min/mean/max chart removed (#1855).** Point data lists the same points.
- **Core pandas == SQL parity runs on Python DuckDB (#1850).** The harness defaults to `duckdb-py`, so no Node is needed; the Node engine stays as `duckdb`.
- **Catalog and pack generated into `sql/fdd/generated` (#1845, #1852); role bindings from the roles contract (#1848).** `build_rule_catalog.py` and `build_sql_pack.py` write `sql/fdd/generated/` and a byte-identical copy in `nf-app/` (`--check` verifies both). Role bindings come from `roles/openfdd-roles.json` and `sql/fdd/equipment_kinds.json`; `nf-app/rules/role_overrides.json` is gone. `supply_fan_operating_status` now forbids `chiller`, as the roles file does.
- **Faster page load, three cheap fixes.** The SQL analytics client memoizes `sql_grid` answers per client (per page, cleared on reload: after an app upgrade with the page open, reload to get the new answers; 32 entries, each caller gets its own copy, concurrent identical calls share one hook run, a failure is not cached) and polls the hook runs from 150 ms backing off to 1 s instead of a fixed 500 ms; the Backend server tab reads BACnet objects 8 at a time instead of all at once (`OfddPaging.mapPool`); `index.html` preloads the vendored ECharts module.
- **Overview history plots several points.** Click up to 8 points in the Points table to chart them together (chips with an x remove them). One y-axis per display unit (first left, second right, more offset on the right), on/off points share a 0-1 step axis, and the tooltip shows each value with its unit. One history read and the shared range drive all series; no new endpoint.
- **One app: the `lite/` install is removed.** Open-FDD is the single NF app `open-fdd` (`nf-app/`) with two storage backends. The DuckDB backend (what "Lite" meant) is recommended for a single building (edge box, Raspberry Pi, embedded); the Timescale backend for multi-site, campus or portfolio deployments. `engine: auto` picks Timescale only when the `timescale` option is set. `nf-app/app.json` now lists `open-fdd-duckdb` and `open-fdd-lite` under `replaces`. The app id path was `open-fdd-lite` to `open-fdd-duckdb` to `open-fdd`. Upgrade a DuckDB site in steps: `doctor`; `nf_app_sync.py install nf-app/app.json --remove-old` (no `--yes`: installs, verifies, carries the old app's options over, lists the old app); verify; optionally copy the old `openfdd-parquet` folder (NF keeps about 7 days of history, Parquet up to 90 days; the new app refills only from NF history); then `remove-old --yes`. Both apps run in between, so finish promptly. No memory caps by default (an ordinary edge device or VM); the optional app options `duckdbMemoryLimit` and `duckdbThreads` cap the DuckDB engine on a small host (96MB and 1 on a 1 GB Raspberry Pi 3). `build_app_dist.py` has no `--edition` option (`--engine duckdb|timescale`, zips named `open-fdd-<version>-<backend>.zip`; v5.0.22 and older releases keep their old zip names), the Caddy routes name only `open-fdd`, and the PyPI client keeps recognising the retired app ids on a box that has not upgraded. PyPI CLIs: `--app` takes an NF app id (default `open-fdd`) instead of `full` or `lite`.

- **Occupancy schedule and comfort band on both backends.** One default calendar everywhere: Mon-Fri 07:00-17:00 and Sat-Sun 09:00-13:00 (58 h/week; it replaces the 60 h/week Overview default and the 50 h/week hook fallback). New app option `schedule` holds the same `OCC-CALENDAR` JSON on DuckDB; precedence is the saved Timescale calendar, then `schedule`, then the NF schedule, then the default. The Overview editor is read only on DuckDB and prints the JSON to paste.
- **Comfort band 69-75 F (20.5556-23.8889 degC).** The site band default and the shipped thresholds of VAV-1 `zone_t_lo`, SCHED-1 `comfort_low` and CHW-NOLOAD-1 `comfort_low` (pandas) move from 70 F to 69 F. `aggregate_load_satisfaction` now defaults to SI and rejects a band above 80 F.
- **SCHED-MOTOR-OFFHRS (rule 85): a motor running unoccupied while its zones are already satisfied.** The `zone_satisfied_fraction` role (PERCENT 0-100) is computed by a pre-pass in the `fdd` hook from the VAV zone temperatures and the site zone band, per feeding AHU for AHUs and site-wide for chillers. Applies to `ahu` and `chiller` only, on the equipment's own run proof. DuckDB re-reads the full window for equipment that needs the fraction.
- **VAV box plots with a fan-running filter.** The VAV damper and reheat valve position timeseries are replaced by one box per VAV (views `vav_damper_box`, `vav_reheat_valve_box`; the reheat discharge temperature chart is a box plot too). The quartiles, Tukey whiskers and capped outliers are SQL (`box_plot_stats.sql`, `box_plot_outliers.sql`, new `sql_grid` kind `boxplot`, up to 4096 columns inside the 2 M cell budget); the browser only draws. A checkbox, on by default, keeps the samples taken while the feeding AHU's fan runs, and the card note says what was filtered or left unfiltered.
- **AHU box plots.** The AHU discharge, mixed and return air temperature and outdoor air damper charts (views `ahu_mats`, `ahu_rats`, `ahu_dampers` converted in place, plus the new `ahu_dats_box`) are one box per AHU through the same SQL box plot and "Only while the fan runs" checkbox as the VAV boxes; the run proof is the AHU's own fan. The `ahu_dats` timeseries (setpoint overlay, AHU-SATDEV lane) stays.
- **Overview zone band chart: SQL percentiles, legend outside the plot.** The 10th / 50th / 90th percentile of the zone air temperatures per time step is now `sql/analytics/zone_percentile_band.sql` (type-7 interpolation as the box plots, NULL under 5 zones, degC) with a pandas twin `open_fdd.analytics.sql_zone_band` and a pandas == DuckDB parity test, run by the analytics hook (`sql_grid` kind `zoneband`); the browser only draws. The in-plot legend is replaced by a searchable HTML legend beside the chart: hover or click a zone name to highlight its line, the search box narrows the drawn zones.

## 5.0.22

- **Occupied zone temperature range.** A dual-handle slider next to the weekly occupancy calendar on the Overview sets the site's occupied zone temperature band. Limits 65-80 F (18.333-26.667 C), default 70-75 F (21.111-23.889 C), minimum gap 2 F (`MIN_DEADBAND_K = 10/9` K). It is stored in degC with the calendar (`zone_band: {lo_c, hi_c}` inside the per-site `OCC-CALENDAR` document, so it is revisioned, rolled back and reset with it) and shown in the units the SI/imperial button selects (imperial is display only). The same band feeds the zone comfort analytics (`zone_comfort.sql` `{lo}`/`{hi}` and the comfort chart in `rcx-presets.js`) and the zone comfort FDD rules (VAV-1 `ZONE_T_LO`/`ZONE_T_HI`, SCHED-1 `comfort_low`/`comfort_high`) on both the DuckDB and Timescale engines; the run's `parameters.zone_band` records what was applied. Precedence: shipped default < site band < site rule tuning < equipment rule tuning (an explicit per-rule value always wins). A saved or posted band is rejected when missing, non-numeric, NaN or inverted, and clamped to the limits and the minimum gap; an unusable stored band reads as the 70-75 F default. New `shared/zone-band.js` (synced) and `open_fdd.analytics.zone_band` hold the one rule set. Also fixes the occupancy editor day controls throwing "Cannot set properties of undefined (setting 'disabled')".
- **DuckDB install id `open-fdd-duckdb` (retires `open-fdd-lite`).** NF display name *Open-FDD DuckDB*; the Timescale-capable install stays `open-fdd`. The DuckDB manifest lists `open-fdd-lite` under `replaces`; `nf_app_sync.py install lite/app.json --remove-old --yes` removes the legacy app and its hooks. Caddy `APP_ID=open-fdd-duckdb`; routes still allow the legacy id until the box is migrated.
- **Parity dataset generator version 6 (#1812).** Column names are the roles 1.1.0 names, so every dataset's content hash changed.
- **Rule inputs use the roles 1.1.0 names and QUDT units (#1812).** SQL, pandas and the NF catalog bind the canonical role names (`supply_fan_command`, `outdoor_air_intake_temperature`, `PERCENT`, `DEG_C`, and the rest of `roles/openfdd-roles.json` 1.1.0-draft.1). Damper, valve and fan-speed values are percent 0-100; start/stop commands are boolean. Saved point roles and fraction tuning still resolve: `legacy_keys` map the old names, and `fdd.schema_meta` core version 5 renames stored roles and multiplies saved fraction thresholds by 100 once. `supply_fan_speed_command` is required for FC1 and stays off the rule-input list until the next roles release. The MIT license text is the full standard notice.

## open-fdd 4.5.11 - 2026-11-16 (PyPI only; app stays 5.0.20)

PyPI package only. App unchanged (5.0.20).
Additive only: no module, CLI or doc was removed.

- **ML FDD tools, benchmarked on public data.** New optional extra `open-fdd[ml]` and command `open-fdd-ml`
  (`download`, `benchmark`, `detect`): PCA + SPE with per-role contributions, gray-box residuals (mixed-air balance,
  cooling coil delta-T, SAT error), mode-gated one-class SVM, COPOD (`open-fdd[ml-copod]`, pyod), and the existing z-score
  / MAD, scored with LBNL-style metrics (TPR, FPR, detection delay) against the pandas rule pack on the LBNL single-duct
  AHU data (CC BY 4.0, downloaded to a cache, never committed). Results and method: `docs/ml/lbnl-ahu-benchmark.md`
  (gray-box 43.3 % mean TPR at 3.2 % FPR vs tuned rules 36.4 % at 3.1 %; one-class SVM 59.9 % at 4.7 %; PCA, COPOD,
  z-score and MAD do worse than the rules).
- **SQL z-score (#1649).** `sql/analytics/anomaly_zscore.sql` ports the archived 4.x z-score to the v5 SI core
  (`fdd.point` + `fdd.input_sample`) as portable SQL (PostgreSQL / Timescale, DuckDB, SQLite), packaged as
  `open_fdd/data/anomaly_zscore.sql`, with `open_fdd.analytics.sql_anomaly`. Flags equal `rolling_zscore_flags` on the
  seeded parity dataset (basic and edge) on SQLite, DuckDB and PostgreSQL (the parity workflow's postgres job now runs it
  and fails on a skip). `open-fdd-anomaly screen --engine sql` uses it.
- **Ontology audit and model doctor (#1569, Python side).** New `open_fdd.ontology_audit` and
  `open-fdd-ontology-audit` (extras `ontology`, `ontology-shacl`), offline-first and read-only, no NF needed: a CSV /
  XLSX requirements sheet checked against pinned, sha256-verified Brick 1.5.0, ASHRAE 223P (open223 copy) and Haystack 4
  defs snapshots (`--refresh` downloads them; nothing is downloaded otherwise) with evidence-backed statuses
  (`VERIFIED_TERM`, `CANDIDATE_REVIEW`, `MAPPING_REVIEW`, `EXTENSION_REVIEW`, `SOURCE_UNAVAILABLE`) and Excel / CSV /
  JSON reports; a model doctor that classifies every class, predicate and tag of a graph as standard / Open-FDD /
  site-specific and defined / undefined / unchecked (Haystack IRIs normalized across versioned and unversioned forms),
  checks point identity, shared or missing history ids and dangling refs, lists explicit `ofddRole` bindings and runs
  competency SPARQL queries; optional pySHACL validation with shipped export shapes; optional `--from-nf` reader of the
  app's RDF export. Synthetic two-sensor AHU fixture generated by the real JS exporter, with a drift test.
  `tools/rdf-check/check_ttl.py` no longer reports a literal-valued `ruleRef` as a dangling reference.
- **Docs.** New published page *PyPI agent tools* (every command and module) linked from the README and the docs home;
  `docs/python-tools.md` gains anomaly / SQL / ML sections; agent skill `ml-fdd`.
- **Dependencies.** Floors raised to the latest stable releases (no upper bounds, as before). Where the latest release
  dropped Python 3.10 or 3.11, a marker keeps the newest release that supports it:

  | Package | Old floor | New floor |
  |---|---|---|
  | openpyxl (core) | 3.1.0 | 3.1.5 |
  | pandas | 2.0.0 | 3.1.1 (3.10: 2.3.3) |
  | numpy | 1.26.0 | 2.5.5 (3.11: 2.4.6, 3.10: 2.2.6) |
  | PyYAML | 6.0 | 6.0.3 |
  | scikit-learn | 1.3.0 | 1.9.1 (3.10: 1.7.2) |
  | SciPy | not declared | 1.18.1 (3.11: 1.17.1, 3.10: 1.15.3) |
  | statsmodels | 0.14.0 | 0.15.0 |
  | matplotlib | 3.8.0 / 3.9.0 | 3.11.2 (3.10: 3.10.9) |
  | plotly | 5.22.0 | 7.1.0 |
  | kaleido | 0.2.1 | 1.5.1 |
  | python-docx | 1.1.0 | 1.2.0 |
  | requests | not declared (used by Open-Meteo fetch) | 2.34.2 |
  | rdflib | 7.0 | 7.6.0 |
  | duckdb | 1.0.0 (test: Python < 3.14 only) | 2.0.0 (3.10: 1.5.6; test extra now on 3.11+) |
  | psycopg[binary] | 3.1 | 3.3.9 |
  | fastapi | 0.115 | 0.163.1 (3.10: 0.162.5) |
  | uvicorn | 0.34 | 0.54.0 |
  | pydantic | 2.4 (< 3) | 2.14.3 (< 3) |
  | pyod (new `ml-copod`) | - | 3.6.8 |
  | pyshacl (new `ontology-shacl`) | - | 0.40.2 |
  | pytest | 7.0 | 9.2.0 |
  | build | 1.2.0 | 1.6.1 |
  | twine | 6.0.0 | 7.0.0 |

## 5.0.20 - 2026-11-14 (app) / open-fdd 4.5.10 (PyPI)

- **Overview is the RCx dashboard.** The RCx and Points tabs are gone: Overview shows the site summary, the RCx panels for every modeled device at once (no device picker on the charts), and the Points section (live cards, I/O, every point, history) with the only device picker. A panel appears only when the model has its equipment (no chiller, hot-water plant, DX/compressor or zones = no such panel); empty cards and groups are hidden. Old `#rcx` and `#points` links open Overview. No "All devices" choice anywhere; devices sort alphabetically with natural numbers. The RCx math is unchanged.
- **Weekly occupancy calendar (Full).** Overview edits the site's weekly calendar (occupied, start and end per day, site timezone; default Mon-Fri 06:00-18:00 = 60 h/week). An end at or before the start wraps past midnight. It is saved per site through the `tuning` hook (`rule_id` `OCC-CALENDAR`, revisioned in `fdd.rule_config`, `expected_revision` checked). The weekly AHU and plant-motor runtime charts draw its bare-minimum occupied hours per week as the reference line, live while editing, and shade weeks below it. Until a calendar is saved, the line is the site's NF schedule, else the 4.x default (50 h/week), which the FDD hook's synthesized `occ_mode` also uses. The AHU chart is weekly; the daily AHU view stays registered for analytics only. The per-browser min-run override box is gone. `analyze_ahu_weekly_runtime` returns `bare_min_occ_hours_per_week` (one site) and `bare_min_occ_hours_per_week_by_site` next to the weekly rows, and reads saved calendars (SELECT only). JS and Python (`open_fdd.analytics.occupancy.occupied_hours_per_week`) share one arithmetic, checked by a test.
- **FDD tab layout.** A summary strip of Faults / Pass / Skipped / Insufficient chips with fault hours (click to filter), faults first by fault hours, Pass and Skipped behind "show all", a plain skip reason, one rule open at a time with its plot, SI thresholds, inputs and tuner values, and tuning, feedback and Save in a side drawer. Plots shade confirmed fault spans red and equipment-off spans grey, and label lines directly. Equipment, open rule and filter live in the URL. Rule math is unchanged.
- **Run proof (#1608).** One explicit `require_run_proof` setting (legacy alias `require_operational_gate`) gates the applicable equipment rules and all five sweeps. Proof resolves from the same site: own status, then own command, then one modeled feeder (`airRef` / `chilledWaterRef` / `hotWaterRef`, `isFedBy`, `feeds`); an ambiguous feeder name binds nothing. The effective tuning decides the gate. A skip is stored as SKIPPED / `no_run_proof` with null hours on the summary and per-sensor rows. OFF is assessed, never treated as missing. SQL, pandas and the hook agree, with gated and ungated parity tests.
- **SPARQL client (#1623, #1618).** Every `sparql-data` / `rdf` page receipt is validated, and incomplete, regressing or inconsistent pages are rejected. The three-way parity reads sweep membership from fetched metadata, covers the Timescale-selected source, and uses epoch-aligned buckets.
- **Inline tuners (#1611, #1613, #1622).** One atomic Save / Reset across rule parameters and SV-LIMITS; the save message survives a reload; a stale equipment read is cancelled; an unknown outcome reconciles.
- **History "All" (#1612).** Full starts at the oldest sample across NF and Timescale.
- **Timescale (#1624, #1625).** Retention policy keys in `openfdd.config` are installer-only (row trigger, schema v5). The documented manual install applies core, adapter and install with `ON_ERROR_STOP`.
- **Parity tiers (#1617).** Every PR runs the unit-level parity tests and the 2x3 three-way check (SI pandas == SQL == SPARQL client, basic and edge) as required checks. The 4x3 and 8x7 basic and edge tiers (three-way and standalone PostgreSQL) run nightly on master and by `workflow_dispatch` before each release (`parity-stress.yml`). Harness windows start at each device's actual first row (`Dataset.first_row_ms`, `Dataset.history_window_ms`): edge jitter can put it before the nominal t0. See docs/rules/parity-harness.md.
- **UI acceptance.** `scripts/nf/ui_acceptance.mjs` drives the Full and Lite pages headless against a local mock NF built from a synthetic model.
- **Parquet through DuckDB.** The engine matrix also runs the pack over Parquet files read in place by DuckDB (`stress.py --engines ...,duckdb-parquet`); the standalone PostgreSQL lane now fails unless its PostgreSQL test actually ran and passed.
- **Review fixes.** An occupancy shift that wraps into the next day's shift is rejected (no double-counted hours); the calendar answer pairs the calendar with its own revision; an unsaved default starts in the site's zone; a failed calendar Save keeps the draft and can be retried; an older calendar read never overwrites a newer one. FDD: a shared link to a passing or skipped rule opens it; the Weather selection draws only the weather checks; charts under "More" resize when it opens. The calendar editor stays visible when no RCx chart draws. A point picked on another device is cleared from Points history. Tuners: a failed reload after a lost write reports the revision as unknown, and a cancelled rollback does not report success on another tuner. `sparql-data`: a `windowHours`-only bucketed request gets the aligned default window, and the Python client rejects a page that omits a point's series. An explicit empty sweep population sweeps no column. History "All" fetches a short Timescale-only interval when Timescale set the start.

## 5.0.19 ? 2026-11-14 (app) / open-fdd 4.5.9 (PyPI)

- **SPARQL data hook (#1618):** Full gets an on-request `sparql-data` hook: a read-only SPARQL SELECT / ASK over the site model returns the matched points' trend data (NF `point/data` raw or resampled, or Timescale), with unit, kind, class, tags, equipment and an explicit `ofddRole` per point. It pages over points (at most 200 a page) and time (`next_from`, 190 000 UTF-8 bytes an answer), pins every page to one model `snapshot`, runs Oxigraph in a worker with a wall-clock timeout and row / triple caps, and errors rather than returning a silent partial series. Both editions get an `rdf` hook (the model Turtle in byte-capped pages); Lite clients run the query locally with rdflib.
- **Python SPARQL client (open-fdd 4.5.9):** `open_fdd.nf.sparql_data` (`fetch`, `fetch_local`, `fetch_auto`, `frames`, `weather_frame`, `run_rules`, `run_example`) and `open-fdd-nf sparql` with `examples/sparql_data/ahu_points.rq`. Frames are built by the same code as `equipment_frames` (`frames_from_samples`, SI plan) and the rules are the package's pandas rules. `NFClient.start_hook` sends NF's flat string map, run polls ask for `include_logs=true`, and `call_hook` returns a hook's JSON answer.
- **Model export:** a point's NF attr `ofddRole` is exported as `local:ofddRole`.
- **Three-way parity:** a new `pandas == SQL == SPARQL-client` job in the parity workflow serves the synthetic datasets as a synthetic NF, runs the shipped hooks over it, and requires the client frames to equal the oracle's input frames, the client's rule results to equal the pandas oracle, and the same verdict as the oracle against PGlite, SQLite and DuckDB (`stress.py --sparql`).
- **Full UI history over 200 points (#1619):** charts and the joined export batch Timescale history requests to 200 uuids a call and merge the answers instead of sending them all in one call.

## 5.0.18 — 2026-11-13 (app only; open-fdd stays 4.5.8 on PyPI)

- **Full UI hook answers (#1610):** long-range Timescale history now starts the `history` hook with a flat StartHook args map (the `{args: ...}` wrapper got HTTP 500) and reads the hook's JSON event line, so charts and the joined CSV export backfill older ranges from Timescale. Hook run polls (history, tuning, Run FDD now) ask for `include_logs=true`, so the inline FDD tuners load live values instead of falling back to read-only defaults.
- **CI:** the pandas oracle parity lane budget is 75 minutes (pytest plus the three-engine SI stress matrix ran past 45).

## 5.0.17 — 2026-11-13 (app) / open-fdd 4.5.8 (PyPI)

- **Overview single-equipment landing & full I/O inventory:** Overview defaults to one modeled equipment selected from fresh, model-bound OAT (`<12 °C` boiler/heating-water, `12–24 °C` RTU, `>=24 °C` chiller/CHW; local BAS OAT preferred over weather), saves manual selections per exact site ID, and displays all modeled I/O including current-only, `Bool`, `Enum`, and `String` points.
- **Inline FDD Tuners (Tuning tab removed):** Rule tuning for per-rule parameters and `SV-LIMITS` sensor sweeps moves inline into the **FDD** tab (`#tuning` redirects to `#fdd`), preserving sibling overrides, supporting reversible display-unit conversion and optimistic concurrency, and isolating revision numbers across sites in `hooks/fdd.js`.
- **Single-equipment joined CSV export & Full Timescale history:** Export downloads one joined UTF-8 CSV for the selected equipment (raw timestamps with 10,000-sample subdivision, aligned-bucket fallback preserving empty gaps, Full Timescale long-range backfill, preserved `0`/`false`/`String`/`Enum`, formula-injection escaping, 200k-cell / 20 MiB guard). Full charts also route pre-retention history through the scoped `hooks/history` Timescale path.
- **Per-sensor sweep isolation, 5-engine parity & docs (#1601, #1606):** Isolated per-sensor sweeps and verified five-engine SI parity (`pglite`, `sqlite`, `duckdb`, `postgres`, `timescale`), documented `SV-RATE` qualification, DuckDB + Parquet replay, published SI fixture sizes, `#1606` schema ownership/data flow, and added an optional TLS/auth-protected read-only `pgweb` sidecar in `deploy/nf-caddy`.

## 5.0.16 — 2026-11-12 (app) / open-fdd 4.5.7 (PyPI)
One small shared core schema, the 5.0.16 UI pass, optional weather and pluggable outputs, NF-native install bundles, and
parity hardening. Parity at the 8 equipment x 7 days stress size: compared=71 matched=47 known-divergent=24 unexpected=0, every
known difference inside its pinned delta band; 4 x 3 gives 50/21 (TRIM-4 now matches there); both pinned in
`tests/parity/baseline.json`. FDD outputs change in two places, called out below (#1587 site time zone, #1588 TRIM-3/TRIM-4).

- **FDD outputs change for sites that set the `timezone` app option (#1587).** The `fdd` hook's occupancy schedule (the VAV-1 `occ_mode` synthesis) and the `analytics` hook's weekly runtime now resolve the site time zone in the dashboard's order: model site `tz`/`timezone`, then the `timezone` app option, then NF Sites, then the host zone, then UTC. Before, the hook used the model `tz` or the host zone, which is UTC on real NF, so a site that had only set the option (or NF Sites) was evaluated in UTC and its occupied hours were shifted by the UTC offset. After upgrading, such a site's VAV-1 fault timeline and `fddOccSource` results move to site-local 07:00-17:00 (and shift an hour across DST); sites with a model `tz` are unchanged. The run summary reports `timezones: {site: {zone, source, fallback}}` and the log names the source.
- **UI and docs pass (#1598, #1599, #1597).** RCx tab: OAT-binned mechanical cooling run hours per equipment and the weekly AHU runtime + average OAT chart with a min-run-hours line (#1598); FDD and RCx tabs share one shell and equipment picker. The docs site is trimmed to five sections (Rules, Data model, Lite vs Full, Normal Framework, Legacy) with `scripts/check_pages.py` enforcing sections and word budgets (#1599), and `docs/rules/borrowing-sql.md` shows how to run the SQL rules outside Open-FDD with pandas parity and no Timescale (#1597).
- **Weather is optional, and outputs are pluggable (#1552).** App option `weather: false` (alias `weatherEnabled`) switches the weather hook off: no outbound request and no NF call, the hook returns `{skipped: true, reason: "weather disabled"}`, and `doctor` reports "weather disabled" instead of a failure. With it off (or when no weather point is bound) the `fdd` hook feeds the equipment's own outside-air sensor to the rules that read `web_oa_t` ("web first, else local", as RCx already did); a rule with no outside-air temperature skips with a reason, and OAT-METEO is skipped. Stale weather points are ignored while it is off (FDD, RCx, degree days). The BACnet mirror is now one exporter of a list (`exporters` option, interface in `docs/install.md`): hook variables are always written, and `bacnet-av` runs by default only when NF's BACnet server answers `GET /api/v1/bacnet/configuration`. **Behaviour change:** a site with no BACnet server no longer gets a failed weather run; the exporter is skipped and the summary says why.
- **NF-native install bundles (#1567).** `scripts/nf/build_app_dist.py` builds, per edition, the tree NF's own git-URL install reads (`app.json` as the CreateApplication request, `hooks-update/*.json`, hooks, static, `package.json`) from the same manifest `nf_app_sync.py` pushes; CI attaches `open-fdd-<version>.zip` and `open-fdd-duckdb-<version>.zip` (+ `SHA256SUMS`) to each release. The four install methods, the non-SSH / IT path and what still needs a live NF site are in the Normal Framework docs page; AGENTS.md now states that SSH is optional.

- **Breaking (schema):** Timescale schema version 4. `sql/fdd/schema/core.sql` defines `fdd.point`, `fdd.rule_result` and `fdd.rule_config`; the NF app installs it and downstream applications vendor it byte for byte (`open_fdd/data/core.sql` in the wheel, `core.catalog.json`, `scripts/nf/build_core_schema.py --check`). `openfdd.fdd_results` and `openfdd.retention_log` are copied (row-count guarded) and dropped on upgrade; see `docs/upgrade-5x.md` for rollback.
- The `fdd` hook mirrors the bound points into `fdd.point` and loads history from the view `fdd.input_sample` (SI by `si_scale` / `si_offset`; was a per-query affine in JS). Results are upserted into `fdd.rule_result` on a primary key that now includes the window and a rule hash. The schema probe reports `core_ok`.
- Input contract version 3: `sources` declares the `fdd.input_sample` signature every application exposes. `sql/fdd/tuning_storage.sql` is a pointer.
- Parity: `Dataset.to_core_rows()`, `to_imperial(ds)`, `TimescaleAdapter`, `stress.py --engines ...,timescale`, `tests/parity/baseline.json`.

- **TRIM-3 / TRIM-4 aligned with the SQL contract (#1588).** pandas reads the contract roles `hot-water-reset-request-sum` / `chilled-water-reset-request-sum` and faults at request sum <= `request_lo` like SQL. **Behaviour change (SQL):** an absent request sum is no longer treated as zero, so equipment with no request-sum point gets no TRIM-3/TRIM-4 result instead of a fault. The remaining stress difference is the pandas 600 s hydronic-proof startup holdoff (TRIM-4 scope `all` -> `stress_only`).
- **Pinned known-difference deltas (#1590).** Every stress known difference carries its expected fault-hour delta and tolerance per canonical dataset (`expected` in `open_fdd/data/parity_known_differences.json`, table in `docs/rules/parity.md`); `stress.py` fails when a delta leaves its band. The policy rejects ERROR status and non-finite fault hours; adapter conformance requires a finite `fault_hours`.
- **One unit table.** `open_fdd/data/unit_factors.json` (the NF ingest factors, e.g. 249.0889 Pa/inH2O, 0.4719474 L/s per cfm) feeds `open_fdd.units.convert`, `open_fdd.nf.units`, the imperial parity helper and the JS `units.js` (`scripts/nf/build_unit_factors.py --check` in CI); the fourth-digit mismatch found in the first 5.0.16 pass is gone and `to_imperial` drops its `ingest=` argument. The parity generator is version 2 (hashes in `parity_hashes.json`).
- Timescale parity runner: one rule run over all equipment (the PGlite batching), text rule outputs kept in `rule_result.diagnostics.outputs`.
- **Sweep tuning phase 2 (#1589, Full edition).** Persisted SI role-limit overrides for the five sensor sweeps: one revision per save in `fdd.rule_config` (`rule_id` `SV-LIMITS`, `scope_key` `site` or `equip:<id>`, append-only, one active per scope), precedence shipped file, then site, then equipment. New on-request hook `tuning` (actions get / preview / save / reset / rollback / history) validates the merged set exactly like `validate_role_limits` before it stores anything; new Full-edition **Tuning** tab (plain JS + ECharts band chart) edits in display units (absolute temperature, temperature difference and rate are separate conversions; inH2O, cfm, gpm from `unit_factors.json`) and shows each value's SI number, source and consuming rule. The `fdd` hook (Timescale engine) re-renders the sweeps per equipment from the pack's new `role_limit_templates` (byte-identical to the pack SQL with the shipped limits, checked by `build_sql_pack.py` and a JS test) and records `config_revision`, `config_hash`, the rendered `rule_hash` and `effective_parameters` on every sweep row; an override that no longer validates is skipped loudly. Python: `open_fdd.rules.role_limit_overrides` (merge, conversions, storage helpers), `render_rule.render_template` / `fill_template`. No editor in Lite. No result changes until a revision is saved.
- Review follow-ups: the pager refuses overlapping offset pages and enforces `maxRecords`; the weather BACnet mirror never overwrites an AV it does not own; the optional zone reads on the dashboard are bounded (5 s) and run together; a lone NF Sites record is not lent to an unmatched site of a multi-site model; `install --skip-hooks` never replaces an older schema hook; the schema hook redacts the host, user and database of a `postgres://` option from driver errors.

## 5.0.15 — 2026-11-11 (app) / open-fdd 4.5.6 (PyPI)

Tidy-up; FDD results are unchanged (parity: compared=71 matched=47 known-divergent=24 unexpected=0).

- **Breaking (contract):** SQL input contract version 2 drops the scratch tables `authorized_series` and `equipment`. 0 of 77 rules read them; the hooks no longer fill them (two fewer TEMP tables and inserts per run). Rule SQL and packs are otherwise byte-identical. An integrator that built views for those two relations can delete them.
- One shared source (`shared/`) for the code both editions had hand-copied: `nf.js`, `model.js`, `theme-init.js`, `tree.css`, `version.js`, the weather hook, `settings.js`, the pager and `shapes.d.ts`. `python scripts/nf/sync_shared.py` writes the copies into `nf-app/` and `lite/`; `--check` (and a pytest) fails when one drifts.
- UI shell shared by Full and Lite (`shared/static/app-core.js`, `charts.js`, `theme.js`, `chart-page.js`, `tree.js`, `base.css`): the same top bar, tab router, Overview, Charts, Points, BACnet Server and Model & RDF in both editions; each edition's `app.js` only adds its own tabs. Lite now uses the same theme layer and chart catalog as Full (live light/dark switch, no page reload).
- The top bar shows only the site; every tab that needs an equip has its own equip picker, and weather is its own **Weather** entry (weather points are no longer listed as an equip's sensors).
- Every history view now opens on the last 7 days (was All). The "Weather vs outside air" chart is removed from Charts; the hour-of-day heat map has a sensor dropdown; "Other signals" plots every numeric signal with one y-axis per unit and a bottom lane for on/off points.
- One pager: `shared/paging.js` (CommonJS in the hooks, `OfddPaging` in the pages; pages load `paging.js` before `nf.js`). It replaces four inline copies.
- One weather hook source for both editions. Hook ids and entry points are unchanged. The BACnet mirror is on by default in both editions (the default is built into the hook, since NF drops hook-level config; Full's manifest now asks for the `normalgw.bacnet.v1/v2.readwrite` scopes it needs), and the app option `bacnetMirror: false` turns it off. Lite also gains the `latitude`/`longitude` option override.
- `sql/fdd/tuning_storage.sql` is documented as the tuning storage contract (no Open-FDD component reads or writes it; kept at its path for integrators). `openfdd.fdd_results` is documented as the durable integration output.
- Docs: "Hooks and data surface" tables (`nf-app/README.md`, `openfdd_agent_spec/ARCHITECTURE.md`).
- Removed the stray `nf-app/timescale/integration.diff`; moved the test-only `synthetic_dataset.js` from `nf-app/hooks/lib/` to `nf-app/tests/fixtures/`.

## 5.0.14 — 2026-11-11 (app) / open-fdd 4.5.5 (PyPI)

- Parity harness in the PyPI package (`open_fdd.parity`): `generate` (basic profile bit-identical to the JS generator; `edge` profile with null runs, gaps, jitter, duplicate and out-of-order rows, a DST week, planted faults), `reference`, `Policy`/`compare`, adapter interface, imperial-ingest helper. Known differences ship as data; `stress.py --profile` (#1591).
- Edge profile: 6 input-handling differences documented and pinned with reasons (FC8, FC9, VAV-7, VAV-1, FCU-VALVE-PASS-CLG, WX-1).
- Shared plot spec v1 (`open_fdd.plot_spec`, `nf-app/static/plot-spec.js`), model-only series selection. Canonical `rcx_presets.json` registry (42 presets, aliases, new `ahu-cooling-valves`/`ahu-heating-valves`), `palette.json`, `units.json`, `plot_spec.schema.json`; `docs/plot-spec.md`. No UI change yet.
- Installer bootstraps the NF-side schema probe on apps that predate it, so an upgrade from 5.0.12 or earlier needs no psql or DB route; `install --dry-run`; doctor WARN when the probe isn't installed yet (#1593, #1585).
- Doctor explains an HTML answer from the console URL as a likely front-door URL (#1594).

## 5.0.13 — 2026-11-11 (app) / open-fdd 4.5.4 (PyPI)

- Resolve the site timezone from the modeled site, a new validated `timezone` app option, or the NF Sites API before the browser zone and UTC in Full and Lite; show `UTC (fallback)` when nothing is set and make `doctor` warn (#1584).
- Read the Timescale schema version through a read-only NF-side `schema` hook so `doctor` and `install` need neither a database route nor `psql`; the `NF_TIMESCALE_PREFLIGHT_DSN` path remains the fallback for older releases (#1585).
- Count a stale result once in `doctor`; fault-timeline companions are reported separately (#1586).
- Prove with a mock NF that silently drops out-of-retention AddData samples that a supported run (`windowHours` within retention) never loses a timeline retry, and pin the unsupported limit (#1574).
- Parity: `tests/parity/stress.py` exits non-zero on an unlisted pandas-vs-SQL divergence or when fewer rules are compared than have a pandas twin, and prints a one-line summary (#1582).
- Parity: TRIM-3 and VAV-REHEAT stress differences root-caused and pinned with reasons: startup holdoff, and the request-sum role name, threshold and gate (#1582).
- Sensor sweeps: one typed SI role-limit source (`open_fdd/data/sensor_sweep_limits.json`) feeds the SQL renderer and pandas sweeps; defaults unchanged, pack byte-identical (#1581).
- Sensor sweeps: new plant roles (CHW flow, CHW differential pressure, condenser-water supply/return temperature, chiller kW) with conservative SI range limits (#1581).
- Docs: removed stale references to retired 4.x SQL engines.

## 5.0.12 - 2026-11-10

- Open chart history on All and add 1 h, 24 h, 1 week, and custom ranges (#1577).
- Collapse empty stale Faults lanes and keep assessed-zero results visible (#1578).
- Round coverage and fault duration labels for display (#1579).
- Explain how to preflight a loopback-published Timescale database from a separate deploy machine (#1576).
- Publish concise SQL, pandas, API, and NF install guides and remove internal episode notes from GitHub Pages (#1580).
- Run native SI pandas and SQL parity stress before the mock NF ZAP scan on every patch.

See the [NF install and upgrade guide](https://github.com/bbartling/open-fdd/blob/v5.1.3/docs/install.md).

## 5.0.11 - 2026-11-10

- Split large history requests so Faults lanes can render through NF's front door. Show a visible history error in the panel and retain the unit scales and mixed-history cutover (#1571, #1566).
- Publish sensor results only for roles the sweep assesses. Persist null fault hours for an assessable sensor with no coverage and keep numeric zero for an assessed sensor without faults (#1572).
- Check the Timescale schema before an install and in doctor. Restore the previous app if post-install verification fails (#1570).

See the [5.0.11 NF migration note](https://github.com/bbartling/open-fdd/blob/v5.1.3/docs/operations/nf/migrate-5.0.11.md).

## 5.0.10 - 2026-11-09

- Accept explicit NF and BACnet flow, pressure, temperature, and percent aliases. The hook reports skipped units and doctor warns when they occur (#1564).
- Write Open-FDD result attributes explicitly so NF's merge behavior clears obsolete values on the next run (#1563).
- Evaluate all five sensor sweeps by point UUID, including multiple sensors with the same role. Sensor points store fault and coverage hours, and the equipment summary retains the highest sensor fault hours. Timescale schema v3 adds `sensor_ref` and `role` and keys results by run, equipment, rule, and sensor (#1565).
- Show per-sensor fault results and timelines. Display hours and percentages on separate scales and trim summary history at the current output boundary (#1566).

See the [5.0.10 NF migration note](https://github.com/bbartling/open-fdd/blob/v5.1.3/docs/operations/nf/migrate-5.0.10.md) for point identity, the summary JSON shape, and the Timescale upgrade.

## 5.0.9 - 2026-11-09

- Documented the installer file-presence checks and tested the production HTTP client against NF's empty gRPC 500 response. Known files still fail on read errors (#1557, #1558).
- Shared StartHook argument handling across the history, analytics and SPARQL hooks. Installer verification preserves the run outcome when a Windows console cannot encode a hook event (#1559, #1560).
- Generated the standalone scratch DDL and NF pack schema from one typed SI input contract (#1547).
- Sensor sweeps now attribute fault hours to individual roles, count extended reporting gaps and use elapsed-time windows. Existing equipment results expose the worst sensor's hours and retain every assessed role's score (#1555).
- Bounded weather lookups and allowed time for fetch retries and writes in both editions. Redacted Timescale driver diagnostics that could expose short passwords.

## 5.0.8 - 2026-11-09

Hand-edit guard on NF consoles that answer a missing app-file GET with HTTP 500:

1. **Missing-file detection:** A path absent from the installed app's `files` list (from `GET /api/v1/apps`) is treated as not on the box. When a GET is still made, NF's observed not-found signature (HTTP 500, `Content-Type: application/grpc`, empty body) is treated as missing **only** for paths that are new relative to the box (not in that file list, or not in the last push manifest). Every other HTTP 500 still aborts the push. Response bodies are still never copied into error messages (#1554).
2. Unblocks installing releases that add new hook files (for example `/hooks/lib/paging.js` and `/hooks/lib/settings.js`) onto a 5.0.5 box whose console returns 500 instead of 404 for paths that are not there yet.
3. **History StartHook args:** `history.js` coerces NF's string→string StartHook map so a JSON-array `uuids` string and optional `windowHours` become the array / `from`+`to` that `historyRoute` expects (live console verification).
4. **Windows console:** `nf_app_sync.py` report_run no longer crashes when a hook event contains non-cp1252 Unicode.

## 5.0.7 - 2026-11-09

Follow-up to 5.0.6 CodeRabbit review:

1. **Hand-edit guard:** HTTP 500 on a remote file read no longer looks like a missing file; only 404 means missing. A read error on `/static/version.json` also propagates (no silent fall-back to the repo baseline). Non-auth HTTP error messages omit the response body so proxy/error pages cannot leak credentials.
2. **Credential redaction:** `redact` replaces the known `connectionString` before userinfo masking. Bare passwords of length ≥ 3 are replaced; shorter ones are not (avoids mangling diagnostics such as `connection refused`), while short passwords inside a connection string are still covered by the connectionString replace.
3. **Weather model lookup:** later-page and first-page non-404 point/query failures propagate (not an empty layer); the paginated model-site lookup uses a 45s deadline; the whole-run deadline and NF `invokeTimeout` are 120s so lookup + Open-Meteo fetch + writes still fit.
4. **Doctor Sites paging:** the Sites adapter forwards `pageToken` as well as `pageOffset`.

## 5.0.6 — 2026-11-09 (app) / open-fdd 4.5.3 (PyPI)

Patch for a live site where `fdd`, `history` and `weather` all failed every run after installing 5.0.5 ([#1550](https://github.com/bbartling/open-fdd/issues/1550)).

### Fixed

1. **Point-query paging** (the real cause of the frozen `fdd` results). NF `POST /api/v1/point/query` returns `totalCount` and **no next-page token**; it pages with `pageOffset`. Every reader followed only a token, so it read the first 500 records. Once results published by the `fdd` hook grew the model layer past 500 records the SITE fell off page 1, every run saw `0 equips` and wrote nothing. One pager per runtime now follows a token when there is one, else `pageOffset` until `totalCount` (or an empty / short page), and ends loudly on a repeated page, a short read or a hard cap (200000 records / 1000 pages); it never returns a truncated list. Hooks (`fdd`, `analytics`, `sparql`, `weather`: `nf-app/hooks/lib/paging.js`; the Lite weather hook inline), the static pages (`static/nf.js` `pageAll`, full and Lite; `schedule.js` gets a cap), `nf_app_sync.py` (`doctor` freshness and weather checks, the orphan scan), `scripts/nf/tools`, and `open_fdd.nf.NFClient.query_all` / `sites` (`page_all`). The dev mock NF now pages like NF.
2. **Hooks could not read the Timescale connection or the site coordinates.** NF stores app **options**, not a hook-definition `config`, and passes the option values to the hook as `ctx.config` (scalars only). `fdd`, `history` and `weather` now read them that way: `timescale` is a JSON string (or a `postgres://` URL), `windowHours` / `latitude` / `longitude` may be strings, blank options are "not set". Weather coordinates: the `latitude` / `longitude` options, then NF Sites, then the modeled site. A missing or unusable setting fails with one message naming where to set it (`Timescale connection settings not found: set the app option "timescale" ...`); the password and URL credentials never reach a log or error. `docs/install.md` documents the real mechanism (the old hook-config + `OPENFDD_PG_PASSWORD` instructions did not work on NF 3.10.x).
3. **"0 equipment" was reported as "required roles missing".** The `fdd` hook now fails with its own reason: `model empty: 0 equipment resolved from the model layer (...; N model records read of totalCount M)`, `model incomplete: ... although N published results exist`, or `model incomplete: N equipment but 0 points loaded`.
4. **`install` silently overwrote files edited on the box.** Every push records a manifest (sha256 per file) in `static/version.json`. The next `push` / `install` compares the box with it first and stops (exit 4, nothing written) when a file was hand-edited, listing the files; `--save-remote DIR` downloads the edited copies, `--force` overwrites. An older install without a manifest is compared with its installed commit (else the repo copy) with a warning. `doctor` lists hand-edited files (read-only). Text files are now uploaded with LF line endings whatever `core.autocrlf` is.
5. **`doctor` said `timescale: configured` when the hooks could not read it.** It now parses the `timescale` option the way the hooks do and fails on an unreadable value (never printing it); `weather coords` also reads the app options.

## 5.0.5 — 2026-11-09

Diagnostics patch: the deploy `doctor` names what actually failed, and the `fdd` hook can no longer report success while writing nothing.

### Fixed

1. **`doctor` called a refused connection an auth failure** ([#1549](https://github.com/bbartling/open-fdd/issues/1549)). `nf_app_sync.py` now classifies failures as `connectivity` (refused, DNS, unreachable, connect or read timeout: "credentials were not validated", with the hint to use the front-door URL, not NF's own loopback port), `tls` (certificate trust or host name: use `--ca-file` / `--pin-server-cert`, never a bypass) and `auth` (only real HTTP 401 / 403, distinguished, realm guidance kept). Messages carry scheme, host, port and path only; every failure exits non-zero and stays read-only. See [Troubleshooting](https://github.com/bbartling/open-fdd/blob/v5.1.3/docs/install.md#10-troubleshooting).
2. **`fdd` hook reported `STATE_SUCCESS` with every output stale** ([#1550](https://github.com/bbartling/open-fdd/issues/1550)). A run with eligible equips but no freshly assessed result now fails (NF records a non-success state). Stale reasons are distinct: `required roles missing`, `unit unusable (role ...)`, `no input data in window (newest sample at <ISO>)`. The run log and summary always carry the engine, data window, newest input sample (engine source and NF latest value) and eligible / evaluated / written / skipped / stale counts with reasons.
3. **`history` hook** returns `ok: true` with `reason` and `newest_source_ts` for an empty range, and `ok: false` with the error for a connection or query failure. See [FDD data access](https://github.com/bbartling/open-fdd/blob/v5.1.3/docs/fdd-data-access.md#checking-that-results-are-fresh).

### Added

- `doctor` check **fdd freshness**: FAIL when computed FDD points are older than 2x the fdd schedule while raw history is fresh.

## 5.0.4 — 2026-11-08

Deploy tooling and docs for installing Open-FDD on an existing NF site. All items below ship with the installer.

### Added

- **One-command installer** in `scripts/nf/hooks/nf_app_sync.py`: `install` (preflight, push, dependency install, verify), `doctor`, `uninstall`, and `--remove-old` (dry run unless `--yes`, driven by `app.json` `replaces`). New pages: [install guide](https://github.com/bbartling/open-fdd/blob/v5.1.3/docs/install.md) (editions, credentials, reachability, upgrade, uninstall, a 10-bug troubleshooting table) and [FDD data access](https://github.com/bbartling/open-fdd/blob/v5.1.3/docs/fdd-data-access.md) (where results live, how an API client reads status and timelines). New agent skill `install-upgrade-troubleshoot`.

### Fixed

1. **Caddy and NF logins diverging** had no recovery path: documented that both must share one user and password, a "which layer rejected me" table (`realm="restricted"` is Caddy, `nf-` is NF) and the recovery steps (test NF on loopback, `caddy hash-password` with the password on stdin plus a trailing newline, `caddy validate`, restart instead of `caddy reload` when `admin off`). `deploy/nf-caddy/README.md`.
2. **Portal API-key 401 on deploy** now says to use the console login.
3. **Caddy `/` redirect** is the `APP_ID` placeholder (`open-fdd` or `open-fdd-duckdb`), with the update procedure documented. Verified with `caddy adapt`.
4. **Push did not install npm dependencies** (`fdd` hook: `Cannot find package '@electric-sql/pglite'`): the installer installs them and restarts.
5. **Weather hook** reads latitude/longitude from the modeled Haystack site when NF's Sites API is empty.
6. **`history` hook** is skipped by a blanket `run` when Timescale is not configured.
7. **On-request hooks** (`sparql`, `analytics`) are no longer started by a blanket `run` without args.
8. **Open static routes vs NF console auth**: documented that opening a path in Caddy does not bypass NF's own login, and the recommended layout (Caddy owns the login). `deploy/nf-caddy/README.md`.
9. **Orphan hook points** after replacing an app: `--remove-old` lists them; documented the supported deletion (NF MCP `delete_points`, dry run first) and never reusing a point uuid on `POST /api/v1/bacnet/local`.
10. **Self-signed HTTPS front door**: `--ca-file` / `--pin-server-cert` for the deploy process, never global verification off.

## open-fdd 4.5.2 (PyPI) — 2026-11-07

- Python 3.14 and 3.15 are now supported (classifiers + a CI matrix over 3.10-3.15, `.github/workflows/python-matrix.yml`). Python 3.10 gets an `enum.StrEnum` backport (`open_fdd/_compat.py`); the app version is unchanged.

## 5.0.3 (app) / open-fdd 4.5.1 (PyPI) — 2026-11-07

### Added

- **Fault timeline.** The FDD hook now publishes a per-timestamp series for every fault rule that has one (68 of 77):
  a second result point per (equip, rule), marker `fault_timeline` (no `fdd`/`fault` marker, so the FDD table does not list
  it), with the rule's own confirmed flag at each assessed history timestamp: 1 = confirmed fault, 0 = ok, no sample = not
  assessed (never written as 0). Append-only (watermark attribute `fddTimelineThrough`), no duplicates. The SQL packs carry a
  `timeline_sql` per rule (`null` + `timeline_reason` for the 9 rules with no per-row flag: ratio, count and window-statistic
  rules); PGlite and SQLite are tested for parity, and confirmed seconds add up to `fault_hours`.
- **Read-only agent analytics tools**: on-request hook `analytics` (`nf-app/hooks/analytics.js`, `args.tool`):
  `analyze_ahu_weekly_runtime`, `analyze_mechanical_cooling`, `analyze_economizer`, `get_fdd_fault_timeline`,
  `resolve_equipment_roles`, `explain_missing_rcx_view`. They reuse the dashboard math (fine grid, schedule-aware), key every
  row by `equipUuid` and cannot write (the hook's HTTP client is a GET / read-POST allow-list). CLI:
  `open-fdd-nf analyze TOOL [--site --equip --rule --days --json]` (StartHook is sent once, never retried). Docs: `docs/python-tools.md`.
- Result and timeline points carry `equipUuid`; rules that use `occ_mode` carry `fddOccSource` (`point` | `schedule` | `default`).

### Fixed

- **Fault lane showed rolling `fault_pct > 0` as "in fault" and missing data as ok.** `rcxFaultData` now reads the timeline:
  a fault that cleared reads 0 even while the rolling 24 h percentage is still above 0, and unknown stays a gap (null).
  Without a timeline point (hook older than 5.0.3, or a rule without one) it falls back to the old `fault_pct` series, labelled
  approximate (dashed lane). The existing `fault_pct` point, uuid and meaning are unchanged: no migration is needed; the
  timeline fills in from the first 5.0.3 run (the whole trailing window, 24 h by default).
- **Two sites that both have an equip `AHU-1` shared one result point / fault lane.** `rcxResultPoint` / `rcxFaultData` now
  take the equip (record or `OfddEquip`) and match by NF equip uuid, else siteRef + equipRef; a bare equip id string is still
  accepted but cannot tell sites apart.
- **VAV-1 (and every rule with an optional `occ_mode`) scored occupied comfort limits around the clock without an `occ_mode`
  point.** The hook now synthesizes `occ_mode` from the site's NF schedule (holidays included) or the 4.x default calendar
  (Mon-Fri 07:00-17:00, site timezone) before the SQL runs. VAV-2 still requires a real `occ_mode` point.
- **RDF subjects collided across sites.** `modelToTurtle` (app and Lite) now uses the NF record uuid for site, equip and
  device subjects (points already did), else a site-prefixed id (`local:<siteRef>_<id>`); `siteRef` / `equipRef` / `deviceRef`
  point at those subjects. Anything that queried `local:<haystack id>` directly must switch to joining on `rdfs:label` and
  `phIoT:siteRef`; the SPARQL example `equips-kinds` now has a `site` column and groups per equip.
- `mergeFaultLanes` turned null (not assessed) into 0 when OR-ing several equips.

## 5.0.2 (app) / open-fdd 4.5.0 (PyPI) — 2026-11-07

### Added

- **`open_fdd.nf`** and the **`open-fdd-nf`** CLI (`info`, `model`, `pull`, `rules`, `report`): AI agents and engineers
  work directly against a local NF box or the Normal Online portal — load the Haystack model, bind rule roles,
  pull SI history as pandas DataFrames and run the pandas reference rules. Docs: `docs/python-tools.md`.
- `open-fdd-report` reads from NF (`--nf`) or the app's CSV export (`--csv`).
- FDD hook writes results in batches (NF `AddData` + one `UpdatePoints` per run): 10 equips × 20 rules goes from
  ~215 requests to 2. Retries only on 429/503; partial failures counted per point.
- README: Open-FDD Grok bot skills badge and button.

### Changed

- Open-FDD Lite: strict CSP on every page (no inline styles/handlers); RDF export matches the full edition
  (Brick time-series references, defined terms).
- PyPI package versioned separately (4.5.0) and published only by `open-fdd-v*` tags; app tags no longer trigger PyPI.
- `open_fdd.__version__` is the package version; `open-fdd-version` also shows the app version.
- README rewritten shorter.

### Removed

- Readers for the retired central API (`OpenFddApiSource`, central SPARQL consumer bundle), the 4.x `vibe19`
  compatibility shims, and the dead `--dump` / `--package` report inputs.

## 5.0.1 — 2026-11-07

Patch release from an external review (Codex / ChatGPT) and open issues. No new features; correctness, data safety and hardening.

### Fixed

- **TimescaleDB retention could delete NF or other apps' history (P1).** The size cap (default 100 GB) now only drops chunks of
  Open-FDD's own tables (`openfdd.*`); other hypertables only via an explicit, validated `retention_allowlist` (fails closed).
  Chunk budget, no-progress exit, `retention_preview()` dry run and a `retention_log`. Upgrading re-scopes an existing job in place.
- **Percent vs fraction (#1541).** Every command/position column has one declared scale (`sql/fdd/role_scales.json`): the hook
  converts by declared unit, the SQL rules and the pandas oracle no longer guess by magnitude; unitless command points are skipped,
  not guessed. A 1 % fan command is no longer read as full speed. Same rules on SQLite, PGlite and TimescaleDB.
- **Comfort fault-sample count used fixed bounds (#1542).** `fault_samples` now uses `ZONE_T_LO` / `ZONE_T_HI` like hours and pct.
- **Result identity is site-scoped.** Two sites with the same equipment id no longer share (and overwrite) a result point.
  5.0.0 result points are not reused; operators can delete them later.
- **Unknown is not healthy.** Fault rules with no coverage are `not-assessed` (no value written), results that could not be
  refreshed become `stale`, every result carries `fddStatus` / `fddReason` / `fddLastRun`, and a run with rule errors fails visibly.
- History route bounded before querying (span, bucket, UUIDs, max points, 20 s statement timeout, coverage/truncation flags).
  Explicitly selecting the Timescale engine without settings fails instead of silently falling back.
- UI client never auto-retries non-idempotent POSTs (e.g. "Run FDD now"); CSV export neutralizes spreadsheet formulas.
- SPARQL: read-only query policy (no UPDATE / SERVICE), single execution, model size limit, browser queries in a Web Worker
  with a 20 s kill. `nf_app_sync.py run` waits up to the hook's timeout, reports "still running" (exit 3), supports `--resume`.
- #1537 / #1538 (4.x analytics SQL): resolved by the 5.0 binding — regression tests in `nf-app/tests/binding-issues.test.mjs`.

### Changed

- Caddy front door: structured access log with secrets redacted; security posture documented (plain HTTP = trusted LAN/lab,
  HTTPS = production; the open read routes are an explicit choice). Clerk login script pinned to an exact version and the
  CSP exception documented truthfully.
- Destructive Timescale test fixture only runs in a throwaway, marked database it creates itself; CI runs the Timescale suite
  against a real TimescaleDB service and fails on skips.
- Installed version recorded as the NF app setting `version` on every deploy (also shown in the app header).
- `release/4.x` branch removed (4.x stays reachable at tag `v4.0.11-central`).

## 5.0.0 — 2026-11-06

Open-FDD is now a **Normal Framework (NF) app**: a complete reset. FDD and analytics math run in SI only; the UI
shows imperial or SI through a toggle.

### Added

- **`nf-app/`**, the full edition (app id `open-fdd`): UI tabs Overview, Charts, FDD, RCx, Points, Export (CSV),
  BACnet Server, and Model and RDF with a SPARQL panel. Hooks: `fdd` (hourly, 77 SQL rules in SQLite-WASM or PGlite),
  `weather` and `sparql` (`POST /api/v1/apps/open-fdd/hooks/sparql`, `args.query`, `args.format`).
- **`lite/`**, Open-FDD Lite (app id `open-fdd-duckdb`, formerly "Bench Viz") for 1 GB boxes: no FDD engine, no npm dependencies.
- RCx chart library (60 views) with faults always drawn as the bottom 0/1 lane (`rcxWithFaultLane`) and `rcx-parity.json`.
- CSV export for Excel; imperial/SI display toggle (`units.js`); RDF/Turtle export with Brick time-series references.
- Type-checked JavaScript (JSDoc + `tsc`), optional Caddy front door (`deploy/nf-caddy`), `scripts/nf/hooks/nf_app_sync.py` deploy tool.
- CI: NF app, pandas == SQL parity, security (ZAP against the mock NF, npm audit, gitleaks), docs, PyPI publish.
- Documentation site rebuilt for 5.0 with a generated rule reference (`scripts/nf/gen_rule_docs.py`), and a compact agent spec (`openfdd_agent_spec/`).

### Removed

- All Rust, the 4.x central stack, GHCR images, Timescale ingest, the qualification harnesses, the old React/static UI,
  and all 4.x docs, runbooks and agent prompts. See [docs](https://github.com/bbartling/open-fdd/blob/v5.1.3/docs/migration/nf-plugin/ARCHIVE_MAP.md).

## 4.x and earlier

4.x history: see tag `v4.0.11-central`.
