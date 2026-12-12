# Open-FDD parity notebooks

The SQL rule pack and the pandas rules return the same answer on the same synthetic SI data. One notebook per rule family, plus one for the analytics. Each rule shows what the fault means, its equation, the SQL, the pandas code and a plot of both results.

Every notebook installs the package (`pip install "open-fdd[notebook]"`) and uses only `from open_fdd import notebook as nb`: it runs on Kaggle, Colab or a laptop without a checkout.

| Notebook | Rules | Verdicts | What it covers |
|---|---|---|---|
| [Sensor validation](https://github.com/bbartling/open-fdd/blob/notebooks/faults_sensor_validation.ipynb) | 9 | Match 3 · Known difference 1 · No fault 5 | Range, flatline, spike, rate, stale data, copied and clipped signals, mixing envelope, missing zone sensor. |
| [AHU air side](https://github.com/bbartling/open-fdd/blob/notebooks/faults_ahu_air_side.ipynb) | 24 | Match 18 · No fault 6 | ASHRAE Guideline 36 fault conditions FC1 to FC15, supply air, duct static, coils, valves, filters and reset advisories. |
| [AHU economizer and outdoor air](https://github.com/bbartling/open-fdd/blob/notebooks/faults_ahu_economizer.ipynb) | 10 | Match 8 · No fault 2 | Economizer, outdoor-air fraction, damper leakage and mechanical cooling in cool weather. |
| [VAV terminal units](https://github.com/bbartling/open-fdd/blob/notebooks/faults_vav.ipynb) | 13 | Match 6 · Known difference 1 · No fault 6 | Zone comfort, night setback, reheat, damper, airflow and parent-AHU checks of VAV boxes. |
| [Fan coil units](https://github.com/bbartling/open-fdd/blob/notebooks/faults_fcu.ipynb) | 8 | Match 3 · No fault 5 | Coil delivery, passing valves, damper feedback, CO2 ventilation, deadband and mode cycling of fan coils. |
| [Central plant](https://github.com/bbartling/open-fdd/blob/notebooks/faults_central_plant.ipynb) | 12 | Match 6 · Known difference 3 · No fault 3 | Chilled water, condenser water and cooling tower, hot water and trim-and-respond advisories, heat pump. |
| [Schedules, cycling and hunting](https://github.com/bbartling/open-fdd/blob/notebooks/faults_operation.ipynb) | 5 | Match 2 · No fault 3 | Unoccupied and always-on runtime, short cycling, control-output hunting. |
| [Weather, utility and summary metrics](https://github.com/bbartling/open-fdd/blob/notebooks/faults_weather_utility_metrics.ipynb) | 8 | Match 1 · SQL only 6 · No fault 1 | Outdoor temperature checks, BAS vs utility energy, and the zone and fan summary metrics. |
| [Analytics queries](https://github.com/bbartling/open-fdd/blob/notebooks/analytics_sql_vs_pandas.ipynb) | 22 | each query shows its own verdict | The SQL analytics of the charts (box plots, zone band, economizer, run hours, anomaly screen) against their pandas twins. |

All 89 fault rules: Match 47 · Known difference 5 · SQL only 6 · No fault 31.

`Match`: fault hours agree within 1e-6 h. `Known difference`: listed with a reason in `open_fdd/data/parity_known_differences.json`. `Mismatch`: a bug. `SQL only`: no pandas twin. `No fault`: both agree and nothing fired on the test data.

Rebuilt by the workflow `parity-notebooks.yml` (`scripts/gen_parity_notebooks.py`) on every push to `master` or `release/**` that changes the rules, the parity code or the notebook code, and on every `v*` tag; this branch is rewritten on every run.

<sub>Revision: release/5.1.0 @ 244f279, built 2026-12-12 01:48 UTC.</sub>
