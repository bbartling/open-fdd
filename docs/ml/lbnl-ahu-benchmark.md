# ML FDD benchmark on the LBNL single-duct AHU data

This page records how the `open-fdd[ml]` detectors and the Open-FDD pandas rule pack were tested on public, labeled
fault data, and what came out. Every number below was produced by `open-fdd-ml benchmark` (this branch of open-fdd) on the
files listed here; nothing is estimated or copied from a paper. Where a method does worse than the rules, the table says so.

## Data

Source: Lawrence Berkeley National Laboratory, *LBNL FDD Data Sets*, single-duct AHU (simulated), Granderson, Lin,
Chen, Casillas, Huang, Vrabie (2022), <https://faultdetection.lbl.gov/data/>, DOI
[10.25984/1881324](https://doi.org/10.25984/1881324), licensed
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). A VAV AHU serving one floor of the DOE large office reference
building, Chicago TMY weather, one year at 1-minute resolution per file, each fault present for the whole year.

Subset (8 of the 21 files). `open-fdd-ml download` fetches only these members of the 580 MB zip with HTTP range
requests (about 30 MB compressed each) into `$OPENFDD_ML_CACHE` or `~/.cache/open-fdd/lbnl`; the CSVs are never
committed:

| File | Label | Fault | Intensity |
|---|---|---|---|
| `AHU_annual.csv` | normal | none | fault-free |
| `coi_bias_4_annual.csv` | fault | SAT sensor bias | +4 °C (`coi_bias_*` in the zip = `sa_bias_*` in the data sheet) |
| `coi_bias_-4_annual.csv` | fault | SAT sensor bias | -4 °C |
| `oa_bias_4_annual.csv` | fault | OAT sensor bias | the four `oa_bias_*` members are byte-identical (same CRC-32) |
| `damper_stuck_010_annual.csv` | fault | OA damper stuck | 10 % (the normal minimum position) |
| `damper_stuck_075_annual.csv` | fault | OA damper stuck | 75 % |
| `coi_stuck_050_annual.csv` | fault | Cooling valve stuck | 50 % |
| `coi_leakage_050_annual.csv` | fault | Cooling valve leaking | the four `coi_leakage_*` members are byte-identical |

The repo commits only a two-day derived fixture (`tests/fixtures/lbnl_sdahu/`, with attribution) for the unit tests.

## Column to role mapping (SI)

Only the data sheet's "basic" BAS points are used, the points a real AHU usually has. Rows are subsampled every
5 minutes (a poll, not an average) onto a UTC index (the simulation has no time zone).

| LBNL column | Open-FDD role | Conversion |
|---|---|---|
| `SA_TEMP` | `discharge-air-temp` | °F to °C |
| `SA_TEMPSPT` | `discharge-air-temp-sp` | °F to °C |
| `MA_TEMP` | `mixed-air-temp` | °F to °C |
| `RA_TEMP` | `return-air-temp` | °F to °C |
| `OA_TEMP` | `outside-air-temp` | °F to °C |
| `OA_DMPR_DM` | `outside-air-damper` | command, 0-1 |
| `CHWC_VLV_DM` | `cooling-valve` | command, 0-1 |
| `SF_CS` | `fan-cmd` | 0-1 |
| `RF_CS` | `return-fan-cmd` | 0-1 |
| `SF_SPD_DM` | `fan-status` | 0/1 |
| `SA_SP` | `duct-static-pressure` | Pa (unit detected per file, see below) |
| `SA_SPSPT` | `duct-static-pressure-sp` | Pa, magnitude (unit detected per file) |
| `SYS_CTL` | `occupied` | 0/1 |

No heating valve, coil entering/leaving temperatures or airflow totals are mapped, so the rules that need them
(FC5-FC7, FC14, FC15, AHU-SIMUL, ECON-5 and others) skip. The public LBNL files have no weather-service sidecar; the
ML harness and scorecard copy the logged outdoor-air sensor (`OA_TEMP` → `outside-air-temp`) into the site weather role
as **local OAT as weather** (#2004) so dry-bulb rules (ECON-6, MECH-OAT-1, OAT-METEO, and others) can run. ECON-3 /
ECON-7 still need web dewpoint or relative humidity, which the harness does not invent. OAT-METEO compares BAS OAT to
that same series on LBNL, so it assesses agreement only (it does not catch an OAT sensor bias that does not appear in
the log).

Published-data quirks found while mapping, and how they are handled:

- Duct static is stored differently in the fault-free file (`SA_SP` about 403 Pa and nearly constant even with the fan
  off, `SA_SPSPT` 1.607 inH2O) and in every faulted file (`SA_SP` in inH2O and varying, `SA_SPSPT` -400.25).
  `open_fdd.ml.lbnl.static_to_pa` converts by magnitude. Because the *behavior* also differs between the runs, duct
  static is left out of the ML features (`BENCHMARK_ROLES`). In a first trial run that kept it, PCA flagged 98-100 % of
  every faulted file with fan command and duct static as the top contributors whatever the fault; that run is not
  reported as a result.
- The logged OAT of the `oa_bias` file equals the fault-free OAT (median difference +0.00 °C), so the bias acted on the
  controller but is not visible in the logged sensor. The logged SAT of `coi_bias_4` is also nearly unchanged
  (+0.05 °C); the fault shows in the cooling valve instead.
- The occupied schedule of the fault-free run differs from the faulted runs on about 4.5 % of minutes (an hour a day
  for part of the year), and its unoccupied temperatures run warmer. Activity is therefore computed per file.

## Protocol

1. **Split by ISO week**: odd weeks train, even weeks test, so both seasons are in each half.
2. **Training**: detectors that learn are fitted on the fault-free file's odd weeks only, active rows only. No method
   sees a faulted file before it is scored. Thresholds: the 99th percentile of the training score (PCA / SPE,
   gray-box residuals); `nu` / contamination 0.01 (one-class SVM, COPOD).
3. **Active rows**: supply fan proven on (`fan-status`) and occupied.
4. **Evaluation sample** (Frank, Lin, Granderson et al. 2019): a one-hour window in a test week with the unit active for
   at least half of its elapsed time (counted at the 5-minute cadence, not from rows present), flagged when at least
   25 % of its active points are flagged (a share of active time: 15 minutes only in a fully active hour).
5. **Labels**: every sample of a faulted file is a fault sample; every sample of the fault-free file is normal.
   FPR comes from the fault-free file, TPR and detection delay from each faulted file. Faults that are physically
   invisible in some hours (a valve stuck at 50 % when no cooling is needed, a damper stuck at its normal minimum)
   still count as fault samples, as in the LBNL framework, which caps every method's TPR.
6. **Detection delay**: hours from the first test window (early January) to the first flagged window. Because the
   faults last all year, this mostly shows the season in which a fault becomes visible.

| Row | What it is |
|---|---|
| `rules (all)` | Union of every Open-FDD pandas AHU rule that confirmed a fault (`open_fdd.ml.baseline`; gates and `confirm_min` as in parity) |
| `rules (tuned)` | The same minus rules whose one-hour FPR on the fault-free *training* weeks exceeds 5 % (advisories an engineer silences on a healthy unit); same training data as the ML rows |
| `pca` | PCA on 7 standardized roles (90 % variance), SPE above the training 99th percentile, per-role contributions |
| `grey_box` | Residuals against binned medians learned on normal data: OA fraction from the mixed-air balance vs damper command, cooling coil air-side delta-T vs valve command, SAT minus setpoint while the valve modulates |
| `ocsvm` | One-class SVM (scikit-learn) per operating mode (min OA, economizer only, mechanical at min OA, economizer + mechanical), seeded 4000-row subsample per mode. A refit replaces every mode model; a mode with no model in the latest fit is unassessed (`ModeGated.assessment()`), and a failed fit leaves the detector unfitted |
| `copod` | COPOD (pyod) per operating mode, roles constant within a mode dropped |
| `zscore`, `mad` | The existing `open_fdd.analytics.anomaly` rolling detectors on each role, one-day window, no training |

## Results

| Method | FPR % (fault-free) | TPR % SAT sensor bias +4 °C | TPR % SAT sensor bias -4 °C | TPR % OAT sensor bias ±2/±4 °C (files identical) | TPR % OA damper stuck 10 % (= minimum position) | TPR % OA damper stuck 75 % | TPR % Cooling valve stuck 50 % | TPR % Cooling valve leaking 10-50 % (files identical) | Mean TPR % |
|---|---|---|---|---|---|---|---|---|---|
| `rules (all)` | 92.4 | 93.7 | 92.9 | 93.4 | 93.3 | 67.5 | 92.7 | 93.4 | 89.6 |
| `rules (tuned)` | 3.1 | 39.3 | 44.9 | 12.2 | 44.8 | 57.9 | 45.4 | 10.0 | 36.4 |
| `pca` | 1.0 | 3.5 | 2.2 | 0.0 | 0.3 | 25.3 | 0.0 | 0.0 | 4.5 |
| `grey_box` | 3.2 | 59.8 | 100.0 | 2.3 | 41.9 | 87.7 | 7.7 | 3.5 | 43.3 |
| `ocsvm` | 4.7 | 100.0 | 100.0 | 14.0 | 43.1 | 51.1 | 99.8 | 11.0 | 59.9 |
| `copod` | 1.7 | 1.2 | 1.5 | 1.7 | 1.5 | 0.2 | 1.3 | 1.8 | 1.3 |
| `zscore` | 14.1 | 16.3 | 11.2 | 14.8 | 12.5 | 12.5 | 13.4 | 14.5 | 13.6 |
| `mad` | 57.1 | 61.9 | 45.8 | 61.7 | 61.4 | 63.1 | 56.5 | 61.0 | 58.8 |

Evaluation samples: one-hour windows in even ISO weeks with the fan on and occupied (2328 windows in the fault-free file).

Detection delay, hours from the first test window (early January) to the first flagged window:

| Method | SAT sensor bias +4 °C | SAT sensor bias -4 °C | OAT sensor bias ±2/±4 °C (files identical) | OA damper stuck 10 % (= minimum position) | OA damper stuck 75 % | Cooling valve stuck 50 % | Cooling valve leaking 10-50 % (files identical) |
|---|---|---|---|---|---|---|---|
| `rules (all)` | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `rules (tuned)` | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `pca` | 0 | 76 | never | 72 | 0 | never | never |
| `grey_box` | 0 | 0 | 0 | 6 | 0 | 0 | 24 |
| `ocsvm` | 0 | 0 | 0 | 0 | 798 | 0 | 0 |
| `copod` | 96 | 0 | 0 | 96 | 3432 | 0 | 0 |
| `zscore` | 2 | 0 | 4 | 4 | 1 | 3 | 4 |
| `mad` | 0 | 0 | 0 | 2 | 1 | 0 | 0 |

`rules (tuned)` leaves out, by their one-hour FPR on the fault-free training weeks: ECON-4 (59 %), OA-1 (58 %), RESET-1 (69 %).

Rules that confirmed a fault, by test windows flagged (top 4 per file):

| File | Rules (windows) |
|---|---|
| none fault-free | RESET-1 (1566), ECON-4 (1236), OA-1 (1219), AHU-SATDEV (55) |
| SAT sensor bias +4 °C | RESET-1 (1544), ECON-4 (1268), OA-1 (1243), FC8 (795) |
| SAT sensor bias -4 °C | RESET-1 (1544), ECON-4 (1256), OA-1 (1238), FC8 (965) |
| OAT sensor bias ±2/±4 °C (files identical) | RESET-1 (1544), ECON-4 (1268), OA-1 (1249), FC1 (169) |
| OA damper stuck 10 % (= minimum position) | ECON-4 (2168), OA-1 (2156), RESET-1 (1544), FC10 (945) |
| OA damper stuck 75 % | RESET-1 (1544), FC8 (910), VLV-1 (736), AHU-SATDEV (429) |
| Cooling valve stuck 50 % | RESET-1 (1544), ECON-4 (1251), OA-1 (1227), FC8 (974) |
| Cooling valve leaking 10-50 % (files identical) | RESET-1 (1544), ECON-4 (1270), OA-1 (1250), FC1 (155) |

Data checks: oa_bias file minus fault-free OAT: median +0.00 °C; coi_bias_4 file minus fault-free SAT (fan on): median +0.05 °C.

## What the numbers say

- **No method is good on its own.** The untuned rule pack flags most fault-free hours (design-level advisories that
  fire on the healthy unit: ECON-4 and OA-1 for the 10 % minimum OA; RESET-1 was the same for a fixed SAT setpoint
  until #1998, which treats a constant SP as no reset rather than a tracking fault), so its 90 % TPR means nothing.
  Silencing the remaining false alarms (`rules (tuned)`) gives 3.1 % FPR and 36.4 % mean TPR.
- **Gray-box residuals beat the tuned rules** at about the same FPR (3.2 % vs 3.1 %): 43.3 % mean TPR, much better on
  the damper stuck at 75 % (87.7 % vs 57.9 %) and the SAT bias -4 °C (100 % vs 44.9 %), but worse on the stuck valve
  (7.7 % vs 45.4 %), the damper stuck at minimum (41.9 % vs 44.8 %) and the OAT-bias file (2.3 % vs 12.2 %).
- **The mode-gated one-class SVM has the highest TPR** (59.9 % mean; 100 % on both SAT biases, 99.8 % on the stuck
  valve) at a higher FPR (4.7 %), and it cannot say which fault it saw.
- **PCA / SPE underperforms the rules** at its default threshold (1.0 % FPR, 4.5 % mean TPR). **COPOD is no better
  than chance**: it flags about its contamination rate in every file.
- **Z-score and MAD are not fault detectors here**: they flag faulty and fault-free hours at about the same rate
  (13-14 % and about 60 %). They find single-signal outliers, which is what `open-fdd-anomaly` uses them for.
- **No method detects the OAT-bias or valve-leakage files much above its false-positive rate**: the logged basic points
  barely change (see the data quirks).
- These are single-building, simulated results, with thresholds learned on the same unit's healthy weeks. They say
  nothing yet about transfer to another building.

## Reproduce

```bash
pip install "open-fdd[ml]"          # "open-fdd[ml-copod]" adds the COPOD row (pyod, numba)
open-fdd-ml download                 # about 240 MB compressed transferred, cached
open-fdd-ml benchmark --out lbnl-ahu-benchmark-results.md --json lbnl-ahu-benchmark.json
# a subset of methods: --methods rules,grey_box,ocsvm
```

The run is deterministic (seed 0) and took about 3 minutes on a workstation CPU, most of it the rolling MAD. The same
code runs on the committed fixture in `tests/test_ml_fdd.py`. The table above was produced on Linux (Python 3.13) and
reproduced row for row on Windows (Python 3.14) before merge.

## Use it on your own unit

```bash
open-fdd-ml detect ./AHU_1 --method grey_box --train-until 2026-06-01 --out ./ahu1_ml
open-fdd-ml detect ./AHU_1 --method pca --train ./AHU_1_known_good --out ./ahu1_ml_pca   # + contributions.png
# pca/grey_box/ocsvm/copod need exactly one of --train, --train-until or --exploratory-self-fit (output labeled
# exploratory). flags.csv has a phase column; summary.json counts evaluation rows only and records the training receipt.
```

`AHU_1` is the device folder `open-fdd-anomaly` reads (`history_wide.csv` in SI and `column_map.json`). Train only on
a period you know was healthy.

## Scorecard for any FDD output

`open-fdd-ml scorecard` scores episodes from any platform (Open-FDD SQL or pandas, or another tool) and prints one row
per metric: the target, the value, a Wilson 95 % interval for a proportion, the counts and a status. A metric whose input
is missing says `requires WO data` or `requires known-fault list`; nothing is guessed. Targets are defaults you can
override (`--target fdr=0.03`), not verdicts.

```bash
open-fdd-ml scorecard --episodes episodes.csv --known-faults faults.csv --work-orders wo.csv --out card.md --json card.json
open-fdd-ml scorecard --benchmark synthetic --by-rule      # the inject profile, pandas rules (--engine duckdb|both)
open-fdd-ml scorecard --benchmark lbnl                      # cached LBNL files; skipped when absent; the pandas sensor sweeps take minutes a file (--skip-sweeps)
```

```python
from open_fdd.ml.scorecard import MatchParams, score
card = score("episodes.csv", "wo.csv", "faults.csv", params=MatchParams(dedup_gap_hours=1.0))
print(card.to_markdown())
```

Inputs: episodes (`equipment_id, rule_id, start, end`), optional work orders (`outcome`, `episode_id` or `equipment_id` and
`time`) and known faults (`equipment_id`, `fault_type` or `rule_id`, `onset`, `end`). `--map FIELD=COLUMN` renames a column.

| Metric | Definition | Needs |
|---|---|---|
| False discovery rate (was "FAR") | false-alarm episodes / scored episodes. `--target far=` still works; the JSON lists `aliases: {far: fdr}` | work orders |
| False alarm rate (per 1000 run-hours) | alarms (episodes) on fault-free data / its run hours x 1000 (`--fault-free-run-hours`, `--fault-free-alarms`; the LBNL control supplies both) | fault-free data |
| Precision | true episodes / scored episodes (1 - FDR) | work orders |
| Missed detection rate, recall | known faults with no matching episode / known faults; recall = 1 - MDR. Matching uses the fault-type rule map (`--fault-rules FILE`, JSON type -> rule ids; a type the map lacks matches any rule) | known faults |
| Recall, any rule (weak) | the same with any episode on the equipment; shown only when a map or `--match-on-rule` is in use | known faults |
| F1 | harmonic mean of precision and recall | both |
| Time to detection | first matching episode start - the later of onset and `observable_from` (a known-faults column, or `--observable-from`), hours, median and p90, floor 0; a row counts the clamped ones | known faults |
| Diagnostic accuracy | confirmed episodes whose `cause` (else `rule_id`) equals the work order cause / confirmed episodes with a cause | work order cause |
| Labor actionability | actioned / labeled episodes (`no action` stays in the denominator) | work orders |
| Labeled coverage | labeled episodes / all episodes | work orders |
| Duplicate work-order share | duplicate work orders / all work orders (alarm fatigue) | work orders |
| No-action work orders | count. `--no-action-as excluded` (default) leaves them out of FDR and precision; `true` / `false` count them as such | work orders |

Labeled episodes are those matched to a non-duplicate work order. FDR, precision, actionability, diagnostic accuracy and
F1 read `limited` (the met / not met verdict moves to `verdict`) when labeled coverage is below
`--limited-coverage-floor` (0.5) or their n is below `--limited-n-floor` (20). Matching parameters: `--dedup-gap-hours`,
`--grace-before-onset-hours`, `--min-overlap-hours`, `--match-on-rule`, `--wo-window-hours` (defaults in `--help`). SQL
episodes are untimed (fault hours per equipment), so they give recall but no time to detection.

Synthetic `inject` benchmark (4 units, 2 days, seed 0): the 22 inject windows are the known faults with exact onsets;
pandas rules, an episode must come from the window's own rule. FDR, precision and F1 need work orders, which synthetic
data does not have, so they are limited. Slowest to detect: XS-COPY 1.92 h, VAV-4 1.58 h, FC4 0.92 h (the rules'
persistence and holdoff).

| Metric | Target | Value | 95 % CI | Counts | Status |
|---|---|---|---|---|---|
| Missed detection rate | < 10 % | 0.0 % | 0.0 to 14.9 % | 0 / 22 | met |
| Recall | >= 90 % | 100.0 % | 85.1 to 100.0 % | 22 / 22 | met |
| Time to detection, median (h) | < 24 | 0.08 | | n = 22 | met |
| Time to detection, p90 (h) | < 24 | 0.89 | | n = 22 | met |
| FDR, precision, F1, accuracy, actionability, coverage | | | | | requires WO data |

### LBNL benchmark with a fault-free control

The first LBNL scorecard was not trustworthy: recall matched per equipment (any of 19 269 episodes), per-rule recall
was 0 % (fault types were not mapped to rules), every time to detection read 29.17 h, and the fault-free file was
unused. That wait is the idle unit: every file starts on a no-schedule day, the fan first runs on 2018-01-02 06:00, so
no rule can see a fault before then. The faults themselves are active from the first row.

Method (`open_fdd.ml.lbnl_control`, `open_fdd.ml.lbnl.FAULT_RULES`):

- Every rule is scored on `AHU_annual.csv`; all its alarms are false. A faulted file is compared with it rule by rule on
  the samples where both units run.
- Onset is the first running sample (fan status or command above `FAN_ON_MIN` = 0.05, the shared fan-on level of #1984).
  Two tiers are published. The **floor**: a rule expected for the fault type alarms at least 24 h more than on the
  control, in an attributable run (faulted, not control) of at least 1 h; its first such run gives the time to
  detection. The **strong** tier: the floor plus that first run within 72 h of the onset and a delta of at least 5 % of
  the common run hours (or faulted hours at least 2x the control's). "Any rule" is the old number, weak.
- Proxy precision is credited alert hours over all alert hours of the file; the episode-weighted twin counts runs
  instead. There are no work orders: both are proxies.
- A rule that is not expected for the fault but alarms at least 24 h more than the control is **collateral** (a
  secondary effect): listed, never credited.
- The time-based false alarm rate counts every rule's episodes on the control over its run hours.
- `to_roles(profile="rules")` fixes three mapping bugs of the ML profile: fan speed is `SF_CS` (not the 0/1
  schedule), coil inlet and outlet are `MA_TEMP` and `SA_TEMP` (enables FC14), and role units are declared (without
  them the pandas sensor sweeps assess nothing). It also maps the actuator feedback `OA_DMPR` and `CHWC_VLV`, and
  converts duct static with the unit the dataset documentation declares per file (`lbnl.static_units`: the control
  stores `SA_SP` in Pa and `SA_SPSPT` in inH2O, every faulted file the reverse). `basic` keeps the magnitude guess of the
  published table.

| Fault type | Expected rules (the reason for each is in `FAULT_RULES`) |
|---|---|
| SAT sensor bias | FC8, FC12, FC14, VLV-1, FC13, AHU-SATDEV |
| OAT sensor bias | FC2, FC3, FC9, FC10, FC11, XS-MIX, ECON-1, ECON-2, ECON-4, OA-1, DMP-1 |
| OA damper stuck | ECON-1, ECON-2, ECON-4, OA-1, DMP-1, FC10 |
| Cooling valve stuck | VLV-1, FC14, COIL-PERF, FC12, FC13, AHU-SATDEV, FC8 |
| Cooling valve leaking | VLV-1, FC14, FC8 |

Scorecard (7 faulted files): floor (24 h) 7 / 7, strong 4 / 7, any rule (weak)
7 / 7; time to detection by an expected rule median 3.08 h, p90 720 h; no TTD is clamped. Proxy
precision over all files 26.3 % by hours, 26.7 % by episodes.
The control raises 1589 alarms in 5133 run hours: 310 per 1000 run-hours (all rules
except the four sensor sweeps). Raising the delta to 100 h loses `oa_bias_4` and `coi_leakage_050` (5 / 7). The three
files that miss the strong tier are the slow ones: `oa_bias_4` (first run at 1255 h), `damper_stuck_075` (366 h) and
`coi_leakage_050` (175 h).

| File | Fault | Floor | Strong | TTD (h) | Credited rules (delta h/yr vs control) | Collateral | Proxy precision (hours / episodes) |
|---|---|---|---|---|---|---|---|
| `coi_bias_4` | SAT sensor bias | yes | yes | 3.08 | FC8 +1352, AHU-SATDEV +1308 | ECON-4 | 25.4 % / 23.2 % |
| `coi_bias_-4` | SAT sensor bias | yes | yes | 3.08 | FC14 +1686, FC8 +1686, VLV-1 +1673, AHU-SATDEV +1462 | AHU-DUCTHI, FC9 | 45.4 % / 36.0 % |
| `oa_bias_4` | OAT sensor bias | yes | no | 1254.83 | FC9 +34 | FC8 | 0.4 % / 7.2 % |
| `damper_stuck_010` | OA damper stuck | yes | yes | 3.17 | ECON-4 +1692, OA-1 +1685, FC10 +1655 | FC11 | 37.0 % / 54.1 % |
| `damper_stuck_075` | OA damper stuck | yes | no | 366.33 | FC10 +588 | AHU-SATDEV, FC11, FC8, SV-RATE, VLV-1 | 7.6 % / 10.2 % |
| `coi_stuck_050` | Cooling valve stuck | yes | yes | 3.08 | FC8 +1696, VLV-1 +1558, FC14 +1412 | AHU-DUCTHI, FC9 | 37.1 % / 36.4 % |
| `coi_leakage_050` | Cooling valve leaking | yes | no | 174.58 | FC8 +70 (VLV-1 +36 at default; tune `mat_leak_delta` ~0.5–0.6 K for VLV credit, see #2003) | - | 0.9 % / 5.6 % |

False alarms on the fault-free file, top 10 of 12 rules above 0 h (`Off-schedule` = fan running while `SYS_CTL` reads
0, about 490 h a year in the simulation). RESET-1 was 3071 h/yr (59.8 % of run hours, 315 episodes) before #1998;
with the constant-SP gate it is 0 h on this file:

| Rule | False-alarm h/yr | Episodes/yr | % of run hours | Off-schedule h |
|---|---|---|---|---|
| SV-FLATLINE | 3650 | 771 | 71.1 | 0 |
| RESET-1 | 0 | 0 | 0 | 0 |
| ECON-4 | 2386 → ~0 (#1999) | 452 → ~0 | 46.5 → ~0 | 0 |
| OA-1 | 2347 → ~0 (#1999) | 444 → ~0 | 45.7 → ~0 | 0 |
| CMD-1 | 485 | 56 | 9.4 | 485 |
| XS-COPY | 425 | 48 | 8.3 | 370 |
| AHU-SATDEV | 33 | 113 | 0.7 | 0 |
| FC9 | 22 | 57 | 0.4 | 0 |
| SV-RATE | 18 | 102 | 0.4 | 0 |
| SV-SPIKE | 2 | 22 | 0.0 | 0 |

SQL against pandas on the real data (`open_fdd.ml.lbnl_parity.sql_vs_pandas`: the SQL pack on DuckDB, the same frames and
run proof; `AHU_annual` and `coi_stuck_050`, 54 rules compared): 50 match, 3 are known differences (FC14 -28.8 h,
SV-RATE, TRIM-1) and one is not:

| Rule | File | SQL h | pandas h | Cause |
|---|---|---|---|---|
| AHU-DUCTHI | `coi_stuck_050` | 0.0 | 62.75 | SQL gates on fan status, then command; pandas on the command only. The fan runs at full speed while the status reads 0 (the off-schedule hours), where the SQL counts nothing |

The OAT-bias file is almost the fault-free file in the logged points (see the data quirks). A stuck actuator shows
directly only against its command (`OA_DMPR` vs `OA_DMPR_DM`: more than 15 points apart in 99 % of run time at 75 %;
`CHWC_VLV` vs `CHWC_VLV_DM`: 99.6 % for the stuck valve, 0.1 % in the control), and no AHU rule compares an actuator
command with its feedback.

**Minimum outside air limit (#1999).** The dataset's 10 % is an OA damper position (~1.6 % estimated OA fraction). ECON-4 / OA-1 skip samples where the damper is below `min_oa_damper_pct` (default 15 %) unless `outdoor_air_intake_minimum` is bound, so the fault-free year no longer raises ~2350 h/yr on those rules. Damper stuck at minimum is ECON-1 / FC10; low OA with the damper commanded open stays ECON-4 / OA-1.

## References

- Granderson, J., Lin, G., et al. (2022). LBNL FDD Data Sets, single-duct AHU. DOI 10.25984/1881324.
- Frank, S., Lin, G., Jin, X., Singla, R., Farthing, A., Granderson, J. (2019). A performance evaluation framework for
  building fault detection and diagnosis algorithms. *Energy and Buildings* 192: 84-92. DOI 10.1016/j.enbuild.2019.03.024.
- Wang, S., Xiao, F. (2004). AHU sensor fault diagnosis using principal component analysis method. *Energy and
  Buildings* 36(2): 147-160. DOI 10.1016/j.enbuild.2003.10.002.
