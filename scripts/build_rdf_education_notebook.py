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

    from open_fdd.architecture.education_fc1 import fc1_education_markdown
    from open_fdd.version import package_version

    pin = package_version()
    return new_notebook(
        cells=[
            new_markdown_cell(
                f"# RDF → fault detection (FC1)\n\n"
                f"Open-FDD **{pin}** on a synthetic site: validate 223P Turtle with SHACL, derive bindings, "
                "run measurements through SQL, pandas, DataFusion, and the Gate 0 RDF projection path. "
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
                "    assert_fc1_engine_parity,\n"
                "    fc1_mode_delay_negative_control,\n"
                "    path_a_standalone_sql,\n"
                "    path_b_pandas,\n"
                "    path_c_rdf_shacl_shifty,\n"
                "    path_d_datafusion,\n"
                ")\n"
                "from open_fdd.notebook import datafusion as dfleg\n"
                "if not dfleg.available():\n"
                "    raise RuntimeError('DataFusion extra required for this notebook')\n"
                "series = sm.spike_fc1_point_series(fault=True)\n"
                "rows = [(full, role, bindings[role]) for role in roles]\n"
                "sql_h = path_a_standalone_sql(series, rows, equipment_id=full).fault_hours\n"
                "py_h = path_b_pandas(series, rows, equipment_id=full).fault_hours\n"
                "rd_h = path_c_rdf_shacl_shifty(Path(shy_path), model_path, shapes_path, series, equipment_id=full).fault_hours\n"
                "df_h = path_d_datafusion(series, rows, equipment_id=full).fault_hours\n"
                "assert_fc1_engine_parity(sql_h, py_h, rd_h, df_h)\n"
                "unstable_h = fc1_mode_delay_negative_control(rows, equipment_id=full, stable_hours=sql_h)\n"
                "print(\n"
                "    f'FC1 fault_hours  SQL={sql_h:.3f}  pandas={py_h:.3f}  DataFusion={df_h:.3f}  '\n"
                "    f'RDF projection={rd_h:.3f}  mode-delay control={unstable_h:.3f}'\n"
                ")"
            ),
            new_markdown_cell(fc1_education_markdown()),
            new_code_cell(
                "%matplotlib inline\n"
                "import matplotlib.pyplot as plt\n"
                "labels = ['SQL pack', 'pandas', 'DataFusion', 'RDF projection']\n"
                "vals = [sql_h, py_h, df_h, rd_h]\n"
                "plt.bar(labels, vals, color=['#1f77b4', '#ff7f0e', '#9467bd', '#2a9d6f'])\n"
                "plt.ylabel('FC1 fault_hours (h)')\n"
                "plt.title('Same Shifty bindings — four independent engines')\n"
                "plt.show()"
            ),
        ],
        metadata={"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
    )


def main(argv: list[str] | None = None) -> int:
    os.environ.setdefault("MPLBACKEND", "Agg")
    sys.path.insert(0, str(ROOT))
    import nbformat
    from open_fdd.notebook import datafusion as dfleg

    if not dfleg.available():
        raise SystemExit("DataFusion extra required (pip install -e '.[datafusion]')")

    nb = build_notebook()
    assert len(nb.cells) <= 15
    ap = argparse.ArgumentParser()
    ap.add_argument("--execute", action="store_true")
    args = ap.parse_args(argv)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    nbformat.write(nb, OUT)
    if args.execute:
        from nbconvert.preprocessors import ExecutePreprocessor

        ep = ExecutePreprocessor(timeout=600, kernel_name="python3")
        ep.preprocess(nb, {"metadata": {"path": str(ROOT)}})
        nbformat.write(nb, OUT)
    print(f"wrote {OUT.relative_to(ROOT)} ({len(nb.cells)} cells)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
