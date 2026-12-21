#!/usr/bin/env python3
"""Build and execute examples/notebooks/rdf_bindings_fault_flow.ipynb (5.2.0 education notebook)."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "examples/notebooks/rdf_bindings_fault_flow.ipynb"


def main(argv: list[str] | None = None) -> int:
    os.environ.setdefault("MPLBACKEND", "Agg")
    sys.path.insert(0, str(ROOT))
    import nbformat
    from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook

    from open_fdd.version import package_version

    pin = package_version()
    nb = new_notebook(
        cells=[
            new_markdown_cell(
                f"# RDF → SHACL → bindings → fault (FC1)\n\n"
                f"Educational walkthrough for Open-FDD **{pin}**: synthetic 223P model, SHACL validation, "
                "relational bindings, historian samples, then SQL / pandas / DataFusion agreement on FC1."
            ),
            new_markdown_cell(
                f"Install from a matching checkout: `pip install -e \".[notebook,ontology-align,datafusion,duckdb]\"` "
                f"(requires **open-fdd {pin}**)."
            ),
            new_code_cell(
                "from open_fdd.notebook.bootstrap import ensure_notebook_runtime\n"
                "ensure_notebook_runtime()"
            ),
            new_markdown_cell("## 1. Load synthetic RDF and SHACL shapes"),
            new_code_cell(
                "from pathlib import Path\n"
                "import tempfile\n"
                "from open_fdd.ontology_audit import shape_maps as sm\n"
                "from open_fdd.ontology_audit.shacl import validate_shacl\n"
                "from rdflib import Graph\n"
                "model_path, shapes_path = sm.spike_data_paths()\n"
                "g = Graph().parse(model_path, format='turtle')\n"
                "shapes = Graph().parse(shapes_path, format='turtle')\n"
                "report = validate_shacl(g, shapes, engine='shifty')\n"
                "print('SHACL conforms:', report['conforms'], 'engine:', report['engine'])"
            ),
            new_markdown_cell("## 2. Shifty temporary shape table → Gate 0 bindings"),
            new_code_cell(
                "import sqlite3\n"
                "tmp = Path(tempfile.mkdtemp())\n"
                "shy_path = sm.refresh_result_database(model_path, shapes_path, tmp / 'shy.sqlite')\n"
                "ts_map = sm.point_timeseries_map(model_path)\n"
                "conn = sqlite3.connect(shy_path)\n"
                "table = sm.RULE_SHAPE_TABLE['FC1']\n"
                "roles = ['discharge_air_static_pressure', 'discharge_air_static_pressure_setpoint', 'supply_fan_speed_command']\n"
                "bindings = sm.bindings_from_shape_table(conn, table, roles, ts_map=ts_map)\n"
                "full = sm.equip_focus_iri('ahu-fc1-full')\n"
                "print('FC1 bindings for full AHU:', bindings.get(full))\n"
                "conn.close()"
            ),
            new_markdown_cell("## 3. Synthetic historian → FC1 (pandas)"),
            new_code_cell(
                "import duckdb\n"
                "from open_fdd.architecture.independent_consumer import path_a_standalone_sql, path_b_pandas\n"
                "series = sm.spike_fc1_point_series(fault=True)\n"
                "from open_fdd.binding.turtle import read_turtle\n"
                "cat = sm.catalog_rule_bindings(read_turtle(model_path), 'FC1')\n"
                "rows = sm.binding_rows_from_map({full: cat['ahu-fc1-full']}, by_focus_iri=True)\n"
                "a = path_a_standalone_sql(series, rows, equipment_id=full)\n"
                "b = path_b_pandas(series, rows, equipment_id=full)\n"
                "print('SQL path fault_hours:', a.fault_hours)\n"
                "print('pandas path fault_hours:', b.fault_hours)"
            ),
            new_markdown_cell(
                "## 4. Authored SQL (10–20 lines) and inline pandas\n\n"
                "```sql\n"
                "WITH staged AS (\n"
                "  SELECT equipment_id, timestamp_utc,\n"
                "    discharge_air_static_pressure, discharge_air_static_pressure_setpoint,\n"
                "    supply_fan_speed_command AS fan_for_hi,\n"
                "    supply_fan_operating_status AS fan_on\n"
                "  FROM history\n"
                "),\n"
                "base AS (\n"
                "  SELECT equipment_id, timestamp_utc,\n"
                "    CASE WHEN fan_on > 0.05 AND discharge_air_static_pressure IS NOT NULL\n"
                "      AND discharge_air_static_pressure < discharge_air_static_pressure_setpoint - :eps_dsp\n"
                "      AND fan_for_hi >= 100.0 - :eps_vfd_spd THEN 1 ELSE 0 END AS raw_fault\n"
                "  FROM staged\n"
                ")\n"
                "SELECT equipment_id, SUM(raw_fault) * 300.0 / 3600.0 AS fault_hours FROM base GROUP BY 1;\n"
                "```\n\n"
                "```python\n"
                "raw = (\n"
                "    (d['discharge_air_static_pressure'] < d['discharge_air_static_pressure_setpoint'] - err)\n"
                "    & (fan > FAN_ON_MIN) & (speed >= fan_hi)\n"
                ")\n"
                "fault_hours = hours_true(confirm_fault(raw, confirm_min), poll_seconds)\n"
                "```"
            ),
            new_markdown_cell("## 5. Three-engine agreement (DuckDB SQL, pandas, DataFusion)"),
            new_code_cell(
                "%matplotlib inline\n"
                "from open_fdd import notebook as nb\n"
                "res = nb.rule('FC1').compare(nb.dataset(equips=4, days=2, profile='inject'))\n"
                "print(res.verdict, 'totals (pandas, sql, df):', res.totals)\n"
                "res.plot()"
            ),
        ],
        metadata={"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
    )
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true")
    args = ap.parse_args(argv)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    nbformat.write(nb, OUT)
    if args.execute:
        import nbconvert

        ep = nbconvert.preprocessors.ExecutePreprocessor(timeout=600, kernel_name="python3")
        ep.preprocess(nb, {"metadata": {"path": str(ROOT)}})
        nbformat.write(nb, OUT)
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
