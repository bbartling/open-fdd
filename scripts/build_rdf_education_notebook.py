#!/usr/bin/env python3
"""Build and execute examples/notebooks/rdf_to_fault_detection.ipynb (5.2.0 flagship education)."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "examples/notebooks/rdf_to_fault_detection.ipynb"


def build_notebook():
    """Return the flagship notebook structure (sources only; no execution)."""
    import nbformat
    from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook

    from open_fdd.version import package_version

    pin = package_version()
    return new_notebook(
        cells=[
            new_markdown_cell(
                f"# RDF → fault detection (FC1)\n\n"
                f"Open-FDD **{pin}** on a synthetic site: validate 223P Turtle with SHACL, derive bindings, "
                "run measurements through SQL, pandas, and DataFusion. "
                f"`pip install -e \".[notebook,ontology-align,datafusion,duckdb]\"` from a matching checkout."
            ),
            new_code_cell(
                "from open_fdd.notebook.bootstrap import ensure_notebook_runtime\n"
                "ensure_notebook_runtime()"
            ),
            new_code_cell(
                "from pathlib import Path\n"
                "import sqlite3, tempfile\n"
                "from rdflib import Graph\n"
                "from open_fdd.ontology_audit import shape_maps as sm\n"
                "from open_fdd.ontology_audit.shacl import validate_shacl\n"
                "model_path, shapes_path = sm.spike_data_paths()\n"
                "site = Graph().parse(model_path, format='turtle')\n"
                "shacl = validate_shacl(site, Graph().parse(shapes_path, format='turtle'), engine='shifty')\n"
                "print('SHACL conforms:', shacl['conforms'])"
            ),
            new_code_cell(
                "tmp = Path(tempfile.mkdtemp())\n"
                "shy_path = sm.refresh_result_database(model_path, shapes_path, tmp / 'shy.sqlite')\n"
                "ts_map = sm.point_timeseries_map(model_path)\n"
                "conn = sqlite3.connect(shy_path)\n"
                "table = sm.RULE_SHAPE_TABLE['FC1']\n"
                "roles = ['discharge_air_static_pressure', 'discharge_air_static_pressure_setpoint', 'supply_fan_speed_command']\n"
                "full = sm.equip_focus_iri('ahu-fc1-full')\n"
                "bindings = sm.bindings_from_shape_table(conn, table, roles, ts_map=ts_map).get(full)\n"
                "conn.close()\n"
                "print('FC1 bindings:', bindings)"
            ),
            new_markdown_cell("Synthetic historian series (Brick `ref:hasTimeseriesId`) feed wide `history` for FC1."),
            new_code_cell(
                "import duckdb\n"
                "from open_fdd.binding.turtle import read_turtle\n"
                "from open_fdd.architecture.independent_consumer import path_a_standalone_sql, path_b_pandas\n"
                "series = sm.spike_fc1_point_series(fault=True)\n"
                "cat = sm.catalog_rule_bindings(read_turtle(model_path), 'FC1')\n"
                "rows = sm.binding_rows_from_map({full: cat['ahu-fc1-full']}, by_focus_iri=True)\n"
                "sql_h = path_a_standalone_sql(series, rows, equipment_id=full).fault_hours\n"
                "py_h = path_b_pandas(series, rows, equipment_id=full).fault_hours\n"
                "print(f'FC1 fault_hours  SQL={sql_h:.3f}  pandas={py_h:.3f}')"
            ),
            new_markdown_cell(
                "Authored FC1 core (SI; confirm window applied in the full pack):\n\n"
                "```sql\n"
                "WITH staged AS (\n"
                "  SELECT equipment_id, timestamp_utc,\n"
                "    discharge_air_static_pressure, discharge_air_static_pressure_setpoint,\n"
                "    supply_fan_speed_command AS fan_for_hi, supply_fan_operating_status AS fan_on\n"
                "  FROM history\n"
                "),\n"
                "base AS (\n"
                "  SELECT equipment_id,\n"
                "    CASE WHEN fan_on > 0.05\n"
                "      AND discharge_air_static_pressure < discharge_air_static_pressure_setpoint - :eps_dsp\n"
                "      AND fan_for_hi >= 100.0 - :eps_vfd_spd THEN 1 ELSE 0 END AS raw_fault\n"
                "  FROM staged\n"
                ")\n"
                "SELECT equipment_id, SUM(raw_fault) * poll_seconds / 3600.0 AS fault_hours FROM base GROUP BY 1;\n"
                "```\n\n"
                "```python\n"
                "raw = (\n"
                "    (d['discharge_air_static_pressure'] < d['discharge_air_static_pressure_setpoint'] - err)\n"
                "    & (fan > FAN_ON_MIN) & (speed >= fan_hi)\n"
                ")\n"
                "fault_hours = hours_true(confirm_fault(raw, confirm_min), poll_seconds)\n"
                "```"
            ),
            new_code_cell(
                "%matplotlib inline\n"
                "from open_fdd import notebook as nb\n"
                "res = nb.rule('FC1').compare(nb.dataset(equips=4, days=2, profile='inject'))\n"
                "print(res.verdict, 'totals (pandas, SQL, DataFusion):', res.totals)\n"
                "res.plot()"
            ),
        ],
        metadata={"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
    )


def main(argv: list[str] | None = None) -> int:
    os.environ.setdefault("MPLBACKEND", "Agg")
    sys.path.insert(0, str(ROOT))
    import nbformat

    nb = build_notebook()
    assert len(nb.cells) <= 15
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
    print(f"wrote {OUT.relative_to(ROOT)} ({len(nb.cells)} cells)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
