# Open-FDD parity notebooks

The SQL rule pack, DataFusion parity SQL, and the pandas rules are shown side by side on the same synthetic SI data. One notebook per rule family, plus one for analytics. Each rule shows what the fault means, its equation, authored SQL, DataFusion-prepared SQL, inlined pandas, and a plot of the DuckDB SQL vs pandas verdict.

Install **open-fdd 4.6.2** from a matching checkout (`pip install -e ".[notebook,datafusion]"`) or local wheel, then run the capability check cell in each notebook. PyPI pin returns when a compatible wheel ships.

| Notebook | Rules | Verdicts | What it covers |
|---|---|---|---|
| [Sensor validation](faults_sensor_validation.ipynb) | 9 | not executed | Range, flatline, spike, rate, stale data, copied and clipped signals, mixing envelope, missing zone sensor. |
| [AHU air side](faults_ahu_air_side.ipynb) | 27 | not executed | ASHRAE Guideline 36 fault conditions FC1 to FC15, supply air, duct static, coils, valves, filters and reset advisories. |
| [AHU economizer and outdoor air](faults_ahu_economizer.ipynb) | 10 | not executed | Economizer, outdoor-air fraction, damper leakage and mechanical cooling in cool weather. |
| [VAV terminal units](faults_vav.ipynb) | 13 | not executed | Zone comfort, night setback, reheat, damper, airflow and parent-AHU checks of VAV boxes. |
| [Fan coil units](faults_fcu.ipynb) | 8 | not executed | Coil delivery, passing valves, damper feedback, CO2 ventilation, deadband and mode cycling of fan coils. |
| [Central plant](faults_central_plant.ipynb) | 12 | not executed | Chilled water, condenser water and cooling tower, hot water and trim-and-respond advisories, heat pump. |
| [Schedules, cycling and hunting](faults_operation.ipynb) | 5 | not executed | Unoccupied and always-on runtime, short cycling, control-output hunting. |
| [Weather, utility and summary metrics](faults_weather_utility_metrics.ipynb) | 8 | not executed | Outdoor temperature checks, BAS vs utility energy, and the zone and fan summary metrics. |
| [Analytics queries](analytics_sql_vs_pandas.ipynb) | 22 | each query shows its own verdict | The SQL analytics of the charts (box plots, zone band, economizer, run hours, anomaly screen) against their pandas twins. |
| [RDF bindings fault flow](rdf_bindings_fault_flow.ipynb) | FC1 | executed | 223P RDF, SHACL, relational bindings, historian samples, SQL / pandas / DataFusion agreement (5.2.0 education). |

`Match`: fault hours agree within 1e-6 h. `Known difference`: listed with a reason in `open_fdd/data/parity_known_differences.json`. `Mismatch`: a bug. `SQL only`: no pandas twin. `No fault`: both agree and nothing fired on the test data.

Regenerate (per release): `python scripts/gen_parity_notebooks.py --out examples/notebooks --jobs 3`. CI runs `tests/test_notebooks.py` on every PR that touches the generator or committed notebooks.

<sub>Package: open-fdd 4.6.2 · NF app 5.1.2.</sub>
