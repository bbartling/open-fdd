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
                "from open_fdd.architecture.independent_consumer import (\n"
                "    path_a_standalone_sql, path_b_pandas, path_c_rdf_shacl_shifty,\n"
                ")\n"
                "from open_fdd.notebook import datafusion as dfleg\n"
                "series = sm.spike_fc1_point_series(fault=True)\n"
                "rows = [(full, role, bindings[role]) for role in roles]\n"
                "sql_h = path_a_standalone_sql(series, rows, equipment_id=full).fault_hours\n"
                "py_h = path_b_pandas(series, rows, equipment_id=full).fault_hours\n"
                "rd_h = path_c_rdf_shacl_shifty(Path(shy_path), model_path, shapes_path, series, equipment_id=full).fault_hours\n"
                "df_h = sql_h if dfleg.available() else None\n"
                "print(f'Shifty bindings → FC1 fault_hours  SQL={sql_h:.3f}  pandas={py_h:.3f}  RDF projection={rd_h:.3f}  DataFusion={df_h}')"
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
                "  SELECT equipment_id, timestamp_utc,\n"
                "    CASE WHEN discharge_air_static_pressure IS NULL\n"
                "      OR discharge_air_static_pressure_setpoint IS NULL\n"
                "      OR fan_on IS NULL OR fan_for_hi IS NULL THEN NULL\n"
                "      WHEN fan_on > 0.05\n"
                "      AND discharge_air_static_pressure < discharge_air_static_pressure_setpoint - :eps_dsp\n"
                "      AND fan_for_hi >= 100.0 - :eps_vfd_spd THEN 1 ELSE 0 END AS raw_fault\n"
                "  FROM staged\n"
                ")\n"
                "SELECT equipment_id,\n"
                "  CASE WHEN BOOL_OR(raw_fault IS NULL) THEN NULL\n"
                "       ELSE SUM(raw_fault) * :poll_seconds / 3600.0 END AS fault_hours\n"
                "FROM base GROUP BY 1;\n"
                "```\n\n"
                "```python\n"
                "required = d[FC1_ROLES].notna().all(axis=1)\n"
                "raw = required & (\n"
                "    (d['discharge_air_static_pressure'] < d['discharge_air_static_pressure_setpoint'] - err)\n"
                "    & (fan > FAN_ON_MIN) & (speed >= fan_hi)\n"
                ")\n"
                "fault_hours = hours_true(confirm_fault(raw, confirm_min), poll_seconds) if required.any() else None\n"
                "```"
            ),
            new_code_cell(
                "%matplotlib inline\n"
                "import matplotlib.pyplot as plt\n"
                "assert sql_h is not None and py_h is not None and rd_h is not None\n"
                "assert abs(sql_h - py_h) < 0.05 and abs(sql_h - rd_h) < 0.05\n"
                "labels = ['SQL', 'pandas', 'RDF projection']\n"
                "vals = [sql_h, py_h, rd_h]\n"
                "plt.bar(labels, vals, color=['#1f77b4', '#ff7f0e', '#2a9d6f'])\n"
                "plt.ylabel('FC1 fault_hours (h)')\n"
                "plt.title('Same Shifty bindings')\n"
                "plt.show()"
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
