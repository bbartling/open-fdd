"""CI gates for the engineering notebook library (114 computations + catalog)."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GEN = ROOT / "scripts" / "gen_engineering_notebooks.py"
EXAMPLES = ROOT / "examples" / "notebooks"

nbformat = pytest.importorskip("nbformat")


def _load_gen():
    spec = importlib.util.spec_from_file_location("gen_engineering_notebooks", GEN)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["gen_engineering_notebooks"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def eng():
    return _load_gen()


def test_inventory_covers_114():
    from open_fdd.notebook.engineering_inventory import inventory_problems

    assert inventory_problems() == []


def _engineering_notebook_paths():
    from open_fdd.notebook.engineering_inventory import all_computations

    return frozenset(c.rel_path for c in all_computations())


def test_all_notebooks_build_without_execute(eng, tmp_path_factory):
    out = tmp_path_factory.mktemp("eng_nb")
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(
        [sys.executable, str(GEN), "--all", "--no-execute", "--out", str(out)],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(ROOT),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for rel in _engineering_notebook_paths():
        assert (out / rel).is_file(), rel
    assert (out / "getting_started.ipynb").is_file()
    assert (out / "README.md").is_file()


def test_reader_blocks_respect_line_limits():
    from open_fdd.notebook import _data, engineering_display as ed
    from open_fdd.notebook.source_blocks import AUTHORED_INLINE_MAX

    for rid in _data.rule_ids():
        sql = ed.reader_fault_sql(rid)
        n = len(sql.splitlines())
        assert 5 <= n <= AUTHORED_INLINE_MAX, (rid, n)
        assert "{{" not in sql
        py = ed.reader_fault_pandas(rid)
        assert len(py.splitlines()) <= AUTHORED_INLINE_MAX
    for name in _data.analytics_names():
        sql = ed.reader_analytics_sql(name)
        assert len(sql.splitlines()) <= AUTHORED_INLINE_MAX, name
        assert "{{" not in sql
        py = ed.reader_analytics_pandas(name)
        assert len(py.splitlines()) <= AUTHORED_INLINE_MAX


def _flat(sql: str) -> list[str]:
    return [" ".join(ln.split()) for ln in sql.splitlines() if ln.strip() and not ln.lstrip().startswith("--")]


def test_the_shown_sql_is_the_rule_from_its_shipped_file():
    """5.2.0 showed a shared step (the streak counter, a hold) in place of the fault test for many rules, and made-up SQL for some."""
    import re

    from open_fdd.notebook import _data, engineering_display as ed
    from open_fdd.notebook.engineering_sql import _authored_parts
    from open_fdd.notebook.source_blocks import _pack_sql_prepared_for_datafusion

    seen: dict[str, str] = {}
    for rid in _data.rule_ids():
        shown, authored = ed.reader_fault_sql(rid), _data.authored_rule_sql(rid)
        body = "\n".join(_flat(shown))
        assert re.search(r"AS (raw_fault|cond_fault|fault_hours|comfort_pct|fan_runtime_hours|avg_zone_temp)\b", body), rid
        assert body not in seen, f"{rid} shows the same SQL as {seen[body]}"
        seen[body] = rid
        own, final, _ = _authored_parts(authored)
        step = next((b for _, b in own if re.search(r"AS (raw_fault|cond_fault)\b", b)), final)
        for setting in set(re.findall(r"\{\{([A-Z][A-Z0-9_]+)\}\}", step)):
            assert re.search(rf"/\* {setting.removeprefix('SV_')}", shown), f"{rid}: {setting} is not shown"
        # "none of them in the fault test"
        prepared = set(_flat(_pack_sql_prepared_for_datafusion(rid)))
        if "is_unoccupied(" not in shown:
            plain = set(_flat(re.sub(r" */\* [A-Z0-9_]+ \*/", "", shown)))
            moved = {ln for ln in _flat(_data_rule_sql(rid)) if ln not in prepared}
            assert not (plain & moved), f"{rid}: DataFusion respells the fault test"
    for name in _data.analytics_names():
        if name == "economizer_metrics":
            continue                                          # its own test runs it against the shipped query
        file = " ".join(re.sub(r"\{[a-z_]+\}", "", _data.analytics_sql(name)).split())
        for line in _flat(ed.reader_analytics_sql(name)):
            plain = re.sub(r"[^ ]+ /\* [a-z_]+ \*/|'local'|/\* one line per bin edge \*/", "", line)
            words = [w for w in re.findall(r"[a-z_]{4,}", plain) if w not in file]
            assert not words, f"{name}: {words} is not in the shipped query"


def _data_rule_sql(rule_id: str) -> str:
    from open_fdd.notebook.render import render_sql

    return render_sql(rule_id)


def test_committed_sources_match_generator(eng, tmp_path):
    rels = sorted(_engineering_notebook_paths())
    paths = [EXAMPLES / rel for rel in rels]
    if not all(p.is_file() for p in paths):
        pytest.skip("engineering notebooks not fully committed yet")
    out = tmp_path / "fresh"
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    proc = subprocess.run(
        [
            sys.executable,
            str(GEN),
            "--all",
            "--no-execute",
            "--out",
            str(out),
            "--stamp",
            eng.default_stamp(),
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(ROOT),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    drift = []
    for path in paths:
        rel = path.relative_to(EXAMPLES)
        fresh = out / rel
        a = eng.notebook_cell_sources(nbformat.read(path, as_version=4))
        b = eng.notebook_cell_sources(nbformat.read(fresh, as_version=4))
        if a != b:
            drift.append(str(rel))
    gs = EXAMPLES / "getting_started.ipynb"
    if gs.is_file():
        a = eng.notebook_cell_sources(nbformat.read(gs, as_version=4))
        b = eng.notebook_cell_sources(nbformat.read(out / "getting_started.ipynb", as_version=4))
        if a != b:
            drift.append("getting_started.ipynb")
    assert drift == []


def test_committed_has_no_forbidden_content(eng):
    from open_fdd.notebook import engineering_display as ed

    problems: list[str] = []
    for rel in sorted(_engineering_notebook_paths()):
        path = EXAMPLES / rel
        if not path.is_file():
            continue
        nb = nbformat.read(path, as_version=4)
        blob = path.name + nbformat.writes(nb)
        problems.extend(eng.find_forbidden_links(blob))
        text = "\n".join(c.source for c in nb.cells)
        ed.scan_reader_text(problems, text, where=rel)
        if "html.escape(str(r.sql))" in text or "Expanded SQL" in text:
            problems.append(f"{rel}: expanded SQL appendix in notebook")
        if "<details>" in text:
            problems.append(f"{rel}: collapsed HTML appendix")
    assert problems == []


def test_committed_executed_with_pngs():
    from open_fdd.notebook import _data
    from open_fdd.notebook.engineering_inventory import analytics_notebook_relpath, fault_notebook_relpath

    def png_count(nb) -> int:
        code = [c for c in nb.cells if c.cell_type == "code"]
        return sum(
            1
            for c in code
            for o in c.get("outputs", [])
            if o.get("data", {}).get("image/png")
        )

    problems: list[str] = []
    rels = sorted(_engineering_notebook_paths())
    if not all((EXAMPLES / rel).is_file() for rel in rels):
        pytest.skip("engineering notebooks not fully committed yet")

    for rel in rels:
        path = EXAMPLES / rel
        nb = nbformat.read(path, as_version=4)
        code = [c for c in nb.cells if c.cell_type == "code"]
        errs = [o for c in code for o in c.get("outputs", []) if o.output_type == "error"]
        if errs:
            problems.append(f"{rel}: {len(errs)} error outputs")

    for rid in _data.rule_ids():
        rel = fault_notebook_relpath(rid)
        path = EXAMPLES / rel
        if not path.is_file():
            problems.append(f"missing {rel}")
            continue
        nb = nbformat.read(path, as_version=4)
        n = png_count(nb)
        if n != 2:
            problems.append(f"{rel}: expected 2 image/png (overview + zoom), got {n}")

    for name in _data.analytics_names():
        rel = analytics_notebook_relpath(name)
        path = EXAMPLES / rel
        if not path.is_file():
            problems.append(f"missing {rel}")
            continue
        nb = nbformat.read(path, as_version=4)
        n = png_count(nb)
        if n != 1:
            problems.append(f"{rel}: expected 1 image/png, got {n}")

    assert problems == []


def test_reader_sql_parses_and_runs():
    from open_fdd.notebook import _data, engineering_display as ed
    from open_fdd.notebook.engineering_sql import (
        smoke_reader_analytics_sql,
        smoke_reader_fault_sql,
    )

    for rid in _data.rule_ids():
        sql = ed.reader_fault_sql(rid)
        smoke_reader_fault_sql(rid, sql)
    for name in _data.analytics_names():
        sql = ed.reader_analytics_sql(name)
        smoke_reader_analytics_sql(name, sql)


def test_catalog_links_all_built_notebooks():
    readme = (EXAMPLES / "README.md").read_text(encoding="utf-8")
    assert "planned" not in readme, "README still lists planned notebooks; run gen --all"
    for c in __import__("open_fdd.notebook.engineering_inventory", fromlist=["all_computations"]).all_computations():
        assert f"]({c.rel_path})" in readme, c.rel_path


def test_reader_pandas_ast_valid():
    from open_fdd.notebook.engineering_pandas import validate_all_reader_pandas

    validate_all_reader_pandas()


def test_reader_pandas_blocks_compile_as_exec():
    from open_fdd.notebook import _data, engineering_display as ed

    for rid in _data.rule_ids():
        code = ed.reader_fault_pandas(rid)
        compile(code, f"fault-{rid}", "exec")
    for name in _data.analytics_names():
        code = ed.reader_analytics_pandas(name)
        compile(code, f"analytics-{name}", "exec")


def test_reader_pandas_forbids_display_padding():
    from open_fdd.notebook import _data, engineering_display as ed
    from open_fdd.notebook.engineering_pandas import _DISPLAY_FORBIDDEN

    for rid in _data.rule_ids():
        text = ed.reader_fault_pandas(rid)
        for forbidden in _DISPLAY_FORBIDDEN:
            assert forbidden not in text, f"{rid} contains padded line {forbidden!r}"
    for name in _data.analytics_names():
        text = ed.reader_analytics_pandas(name)
        for forbidden in _DISPLAY_FORBIDDEN:
            assert forbidden not in text, f"{name} contains padded line {forbidden!r}"


def test_sv_rate_reader_matches_portable():
    import pandas as pd

    from open_fdd.notebook.engineering_display import reader_fault_pandas
    from open_fdd.rules.sensor_rate_portable import _operating_status_energized_at, _sql_fault_hours

    def reader_fault_hours(mapped: pd.DataFrame, p: dict) -> float:
        code = reader_fault_pandas("SV-RATE")
        ns: dict = {
            "pd": pd,
            "mapped": mapped,
            "p": p,
            "poll": 300.0,
            "_operating_status_energized_at": _operating_status_energized_at,
            "shown_fault_hours": None,
        }
        exec(compile(code, "SV-RATE-reader", "exec"), ns)  # noqa: S102
        return float(ns["shown_fault_hours"])

    base_p = {
        "rate_per_h": 3.333333,
        "max_gap_hours": 1.0,
        "confirm_min": 15.0,
        "require_run_proof": 1.0,
    }
    confirm_s = float(base_p["confirm_min"]) * 60.0
    idx4 = pd.date_range("2024-01-01", periods=4, freq="5min", tz="UTC")
    ser4 = pd.Series([0.0, 5.0, 10.0, 15.0], index=idx4)
    gate4 = _operating_status_energized_at(ser4.index, pd.DataFrame({"operating_status": 1.0}, index=idx4), base_p, max_gap_hours=1.0)
    end4 = float(idx4.max().timestamp())
    fh4, cov4 = _sql_fault_hours(
        ser4,
        gate=gate4,
        rate_per_h=3.333333,
        max_gap_hours=1.0,
        confirm_seconds=confirm_s,
        equipment_observed_end_epoch=end4,
    )
    assert fh4 == 0.0
    assert abs(cov4 - 0.25) < 1e-9
    mapped4 = pd.DataFrame({"discharge_air_temperature": ser4, "operating_status": 1.0}, index=idx4)
    assert abs(reader_fault_hours(mapped4, base_p) - fh4) < 1e-9

    idx5 = pd.date_range("2024-01-01", periods=5, freq="5min", tz="UTC")
    ser5 = pd.Series([0.0, 5.0, 10.0, 15.0, 20.0], index=idx5)
    idx5_ext = idx5.append(pd.DatetimeIndex([idx5[-1] + pd.Timedelta(minutes=10)]))
    mapped5 = pd.DataFrame(
        {"discharge_air_temperature": ser5.reindex(idx5_ext), "operating_status": 1.0},
        index=idx5_ext,
    )
    gate5 = _operating_status_energized_at(ser5.index, mapped5, base_p, max_gap_hours=1.0)
    equip_end5 = float(mapped5.index.max().timestamp())
    fh5, _ = _sql_fault_hours(
        ser5,
        gate=gate5,
        rate_per_h=3.333333,
        max_gap_hours=1.0,
        confirm_seconds=confirm_s,
        equipment_observed_end_epoch=equip_end5,
    )
    assert fh5 > 0.0
    assert abs(reader_fault_hours(mapped5, base_p) - fh5) < 1e-9

    idx_gap = pd.DatetimeIndex(
        [
            pd.Timestamp("2024-01-01", tz="UTC"),
            pd.Timestamp("2024-01-01 00:05", tz="UTC"),
            pd.Timestamp("2024-01-01 02:05", tz="UTC"),
            pd.Timestamp("2024-01-01 02:10", tz="UTC"),
        ]
    )
    ser_gap = pd.Series([0.0, 50.0, 0.0, 50.0], index=idx_gap)
    gate_gap = pd.Series(True, index=idx_gap)
    fh_gap, _ = _sql_fault_hours(
        ser_gap, gate=gate_gap, rate_per_h=3.333333, max_gap_hours=1.0, confirm_seconds=confirm_s
    )
    assert fh_gap == 0.0
    gate_series = _operating_status_energized_at(
        ser_gap.index,
        pd.DataFrame({"operating_status": 1.0}, index=idx_gap),
        base_p,
        max_gap_hours=1.0,
    )
    mapped_gap = pd.DataFrame({"operating_status": 1.0, "discharge_air_temperature": ser_gap}, index=idx_gap)
    assert abs(reader_fault_hours(mapped_gap, base_p) - fh_gap) < 1e-9

    import numpy as np

    rng = np.random.default_rng(7)
    for _ in range(80):
        n = int(rng.integers(3, 12))
        idx = pd.date_range("2024-06-01", periods=n, freq=pd.Timedelta(minutes=int(rng.integers(1, 15))), tz="UTC")
        vals = rng.uniform(0, 30, size=n)
        if rng.random() < 0.3 and n > 4:
            gap_at = int(rng.integers(1, n - 1))
            tail = idx[gap_at + 1 :] + pd.Timedelta(hours=float(rng.uniform(1.2, 3.0)))
            idx = idx[: gap_at + 1].append(tail)
        ser = pd.Series(vals, index=idx)
        on = rng.random(len(ser)) > 0.2
        p = {
            "rate_per_h": float(rng.uniform(1.0, 8.0)),
            "max_gap_hours": float(rng.uniform(0.5, 2.0)),
            "confirm_min": float(rng.integers(5, 25)),
            "require_run_proof": 1.0,
        }
        mapped = pd.DataFrame(
            {"discharge_air_temperature": ser, "operating_status": on.astype(float)},
            index=ser.index,
        )
        gate = _operating_status_energized_at(ser.index, mapped, p, max_gap_hours=p["max_gap_hours"])
        equip_end = float(mapped.index.max().timestamp())
        fh, _ = _sql_fault_hours(
            ser,
            gate=gate,
            rate_per_h=p["rate_per_h"],
            max_gap_hours=p["max_gap_hours"],
            confirm_seconds=p["confirm_min"] * 60.0,
            equipment_observed_end_epoch=equip_end,
        )
        assert abs(reader_fault_hours(mapped, p) - fh) < 1e-9

    block = reader_fault_pandas("SV-RATE")
    assert "end = float(mapped.index.max().timestamp())" in block
    assert "confirm_min" in block
    assert "confirm_seconds" not in block
    assert "_sql_fault_hours" not in block
    assert "_shown_fault_p" not in block


def test_reader_sql_no_repeated_fillers():
    from open_fdd.notebook import _data, engineering_display as ed
    from open_fdd.notebook.engineering_sql import assert_reader_sql_no_fillers

    for rid in _data.rule_ids():
        sql = ed.reader_fault_sql(rid)
        assert_reader_sql_no_fillers(sql, rid)
        if rid == "SV-RATE":
            assert "flagged AS" in sql and "AS raw_fault" in sql
            assert "delta" in sql.lower() and "dt_hours" in sql.lower()
            assert sql.count("-- SI thresholds from tuning catalog") == 0
        if rid == "SV-STALE":
            assert "WITH final AS" in sql
            assert "FROM intervals" in sql
            assert "named fragment inlined" not in sql
    for name in _data.analytics_names():
        assert_reader_sql_no_fillers(ed.reader_analytics_sql(name), name)


def test_sv_spike_reader_limit_matches_catalog():
    import numpy as np
    import pandas as pd

    from open_fdd.notebook.engineering_display import reader_fault_pandas
    from open_fdd.rules.cookbook_catalog import (
        SPIKE_SENSOR_ROLES,
        _role_type_scale,
        _sweep_limits,
        _sweep_profile,
    )

    role = next(r for r in SPIKE_SENSOR_ROLES if "temperature" in r)
    p = {"spike_scale": 1.25, "spike_scale_temperature": 2.0}
    limits = _sweep_limits(p)
    spike = _sweep_profile(p, role, limits, "SV-SPIKE")["spike_delta"]
    type_scale = _role_type_scale(p, role, kind="spike")
    expected = spike * type_scale * float(p.get("spike_scale", 1.0))
    idx = pd.date_range("2024-01-01", periods=6, freq="5min", tz="UTC")
    mapped = pd.DataFrame({role: [20.0, 20.0, 20.0, 120.0, 120.0, 120.0]}, index=idx)
    poll = 300.0
    ns: dict = {
        "pd": pd,
        "np": np,
        "mapped": mapped,
        "p": p,
        "poll": poll,
        "poll_seconds": poll,
        "limits": limits,
        "SPIKE_SENSOR_ROLES": SPIKE_SENSOR_ROLES,
        "shown_fault": None,
    }
    for name in (
        "_sweep_limits",
        "_sweep_profile",
        "_role_type_scale",
        "_sweep_energized",
        "_publish_elapsed_sweep",
    ):
        ns[name] = __import__("open_fdd.rules.cookbook_catalog", fromlist=[name]).__dict__[name]
    exec(compile(reader_fault_pandas("SV-SPIKE"), "SV-SPIKE-reader", "exec"), ns)  # noqa: S102
    ser = pd.to_numeric(mapped[role], errors="coerce").dropna().sort_index()
    jumps = ser.diff().abs()
    gaps = ser.index.to_series().diff().dt.total_seconds()
    max_silence_seconds = float(p.get("max_silence_hours", 0.5)) * 3600.0
    jumped = jumps.where(gaps <= max_silence_seconds, np.nan).gt(expected).fillna(False)
    assert float(expected) > 0.0
    assert jumped.iloc[3], "step jump should exceed computed spike limit"
    assert "type_scale * float(p.get('spike_scale'" in reader_fault_pandas("SV-SPIKE")


def test_committed_notebook_pandas_reader_fences_compile():
    import re

    from open_fdd.notebook.engineering_inventory import all_computations

    rels = [c.rel_path for c in all_computations()]
    if not all((EXAMPLES / rel).is_file() for rel in rels):
        pytest.skip("engineering notebooks not fully committed yet")
    pat = re.compile(r"## pandas algorithm\n\n```python\n(.*?)```", re.S)
    for rel in rels:
        nb = nbformat.read(EXAMPLES / rel, as_version=4)
        blob = "\n".join(c.source for c in nb.cells if c.cell_type == "markdown")
        m = pat.search(blob)
        assert m, f"{rel}: missing pandas reader fence"
        compile(m.group(1), f"{rel}-pandas", "exec")


def test_util_monthly_reader_sql_matches_visible_pandas():
    from open_fdd.notebook import engineering_display as ed
    from open_fdd.notebook.engineering_sql import assert_util_monthly_reader_sql

    assert_util_monthly_reader_sql(ed.reader_fault_sql("UTIL-MONTHLY"))


def test_metric_readers_show_production_math():
    from open_fdd.notebook.engineering_pandas import assert_metric_readers_not_wrappers

    assert_metric_readers_not_wrappers()


def test_metric_readers_match_oracle_on_dataset():
    import math

    from open_fdd.notebook.data import dataset
    from open_fdd.notebook.engineering_pandas import evaluate_metric_hand_snippet
    from open_fdd.notebook.metric_twins import (
        METRIC_PRIMARY_KEY,
        METRIC_RULE_IDS,
        _params,
        metric_values_close,
    )
    from open_fdd.parity.metric_twins import reference_metric_rule

    data = dataset(equips=4, days=4, seed=7, profile="inject")
    poll = float(data.ds.step_seconds)
    params_by_rule = {rid: _params(rid, poll) for rid in METRIC_RULE_IDS}
    data.prefetch(list(METRIC_RULE_IDS))
    for rid in METRIC_RULE_IDS:
        ev = data.evaluate(rid)
        assert ev.status == "MATCH", f"{rid}: SQL vs oracle on inject: {ev.error!r}"
        oracle = reference_metric_rule(
            rid,
            frames=data.frames,
            history=data.history,
            utility_interval=data.ds.utility_interval,
            utility_monthly=data.ds.utility_monthly,
            params=params_by_rule[rid],
        )
        shown = evaluate_metric_hand_snippet(
            rid,
            frames=data.frames,
            history=data.history,
            utility_interval=data.ds.utility_interval,
            utility_monthly=data.ds.utility_monthly,
            params=params_by_rule[rid],
        )
        pk = METRIC_PRIMARY_KEY[rid]
        for eid, row in oracle.items():
            expected = row.get(pk) if row.get(pk) is not None else row.get("pandas")
            got = shown.get(eid)
            if expected is None and got is None:
                continue
            if expected is None or got is None:
                raise AssertionError(f"{rid} {eid}: snippet {got!r} vs oracle {expected!r}")
            if isinstance(expected, float) and isinstance(got, float):
                if not (math.isfinite(expected) and math.isfinite(got)):
                    raise AssertionError(f"{rid} {eid}: non-finite snippet/oracle")
                if not metric_values_close(got, expected):
                    raise AssertionError(f"{rid} {eid}: snippet {got!r} vs oracle {expected!r}")
            elif got != expected:
                raise AssertionError(f"{rid} {eid}: snippet {got!r} vs oracle {expected!r}")


def test_committed_notebooks_parity_verdict_in_outputs():
    from open_fdd.notebook import datafusion as dfmod

    if not dfmod.available():
        pytest.skip("DataFusion not installed")
    problems: list[str] = []
    for rel in sorted(_engineering_notebook_paths()):
        path = EXAMPLES / rel
        if not path.is_file():
            continue
        nb = nbformat.read(path, as_version=4)
        for c in nb.cells:
            if c.cell_type != "code":
                continue
            for o in c.get("outputs", []):
                if o.output_type == "error":
                    problems.append(f"{rel}: kernel error {o.get('ename')}")
                if o.output_type in ("stream", "execute_result"):
                    text = o.get("text", "") if o.output_type == "stream" else str(o.get("data", {}))
                    if isinstance(text, list):
                        text = "".join(text)
                    if "Three-way parity: MISMATCH" in text:
                        problems.append(f"{rel}: three-way parity MISMATCH in output")
    assert problems == []


def test_notebooks_link_to_root_catalog():
    for rel in sorted(_engineering_notebook_paths()):
        path = EXAMPLES / rel
        if not path.is_file():
            pytest.skip("pilot notebooks not committed")
        nb = nbformat.read(path, as_version=4)
        blob = "\n".join(c.source for c in nb.cells if c.cell_type == "markdown")
        if "notebook catalog" in blob:
            assert "../../README.md" in blob, rel


def _econ_metric_frames(eq_rows: list[dict], *, extra_df: list[dict] | None = None):
    import pandas as pd
    from open_fdd.parity.analytics_leg import ECON_COLS

    base = {c: (1.0 if "hours" in c or "resid" in c or c == "dt_min_f" else 1) for c in ECON_COLS}
    base["has_damper"] = True
    base["equipment_type"] = "AHU"
    base["dt_min_f"] = 3.0

    def build(rows):
        out = []
        for r in rows:
            row = {**base, **r}
            out.append(row)
        return pd.DataFrame(out)

    sql = build(eq_rows)
    pan = build(eq_rows)
    df = build(extra_df if extra_df is not None else eq_rows)
    return sql, pan, df


def test_engineering_analytics_parity_table_cases(monkeypatch):
    import pandas as pd

    from open_fdd.notebook import engineering_display as ed
    from open_fdd.notebook import datafusion as dfmod
    from open_fdd.notebook.analytics import Analytic, AnalyticResult

    analytic = Analytic("economizer_metrics")
    data = object()

    sql, pan, _ = _econ_metric_frames([{"equipment_id": "a", "fan_on_hours": 1.0}])
    pan = pan.copy()
    pan.loc[0, "fan_on_hours"] = 2.0
    res = AnalyticResult(analytic, data, sql, pan, ["mismatch"], datafusion=None)
    monkeypatch.setattr(dfmod, "available", lambda: True)
    tbl = ed.engineering_analytics_parity_table(res)
    assert ed.engineering_analytics_parity_verdict(tbl) == "MISMATCH"

    sql, pan, df = _econ_metric_frames([{"equipment_id": "a", "fan_on_hours": 1.0}])
    res2 = AnalyticResult(analytic, data, sql, pan, [], df)
    tbl2 = ed.engineering_analytics_parity_table(res2)
    assert ed.engineering_analytics_parity_verdict(tbl2) == "MATCH"

    monkeypatch.setattr(dfmod, "available", lambda: False)
    res3 = AnalyticResult(analytic, data, sql, pan, [], None)
    tbl3 = ed.engineering_analytics_parity_table(res3)
    assert ed.engineering_analytics_parity_verdict(tbl3) == "MISMATCH"
    assert (tbl3["df_status"] == "unavailable").all()

    sql, pan, df = _econ_metric_frames([{"equipment_id": "a", "fan_on_hours": 1.0}], extra_df=[{"equipment_id": "b", "fan_on_hours": 1.0}])
    monkeypatch.setattr(dfmod, "available", lambda: True)
    res4 = AnalyticResult(analytic, data, sql, pan, ["key"], df)
    tbl4 = ed.engineering_analytics_parity_table(res4)
    assert ed.engineering_analytics_parity_verdict(tbl4) == "MISMATCH"
    assert (tbl4["df_status"] == "missing_row").any()

    monkeypatch.setattr(dfmod, "available", lambda: True)
    empty3 = AnalyticResult(analytic, data, pd.DataFrame(), pd.DataFrame(), [], pd.DataFrame())
    tbl5 = ed.engineering_analytics_parity_table(empty3)
    assert ed.engineering_analytics_parity_verdict(tbl5) == "MATCH"

    monkeypatch.setattr(dfmod, "available", lambda: False)
    empty_no_df = AnalyticResult(analytic, data, sql.iloc[:0], pan.iloc[:0], [], None)
    tbl6 = ed.engineering_analytics_parity_table(empty_no_df)
    assert ed.engineering_analytics_parity_verdict(tbl6) == "MISMATCH"
    assert tbl6.iloc[0]["df_status"] == "unavailable"

    sql, pan, df = _econ_metric_frames([{"equipment_id": "a", "fan_on_hours": 1.0}])
    pan = pan.copy()
    pan.loc[0, "equipment_type"] = "VAV"
    res_lbl = AnalyticResult(analytic, data, sql, pan, [], df)
    monkeypatch.setattr(dfmod, "available", lambda: True)
    tbl7 = ed.engineering_analytics_parity_table(res_lbl)
    assert ed.engineering_analytics_parity_verdict(tbl7) == "MISMATCH"
    et_rows = tbl7[tbl7["metric"] == "equipment_type"]
    assert len(et_rows) == 1 and et_rows.iloc[0]["delta_sql_pandas"] == ""

    pan2 = pan.copy()
    pan2.loc[0, "fan_on_hours"] = None
    res_null = AnalyticResult(analytic, data, sql, pan2, [], df)
    tbl8 = ed.engineering_analytics_parity_table(res_null)
    assert ed.engineering_analytics_parity_verdict(tbl8) == "MISMATCH"


def test_plot_lanes_match_sql_on_winning_sensor():
    """SV-RATE / SV-STALE figures must plot the same winning-sensor timeline as SQL."""
    from open_fdd.notebook import figures as fig
    from open_fdd.notebook.data import dataset
    from open_fdd.notebook.rules import rule

    data = dataset(equips=4, days=4, seed=7, profile="inject")
    for rid, equip in (("SV-RATE", "AHU-2"), ("SV-STALE", "AHU-4")):
        res = rule(rid).compare(data)
        pl, sl = fig.pandas_lane(res, equip), fig.sql_lane(res, equip)
        assert pl is not None and sl is not None
        assert len(pl) == len(sl) > 0
        assert pl.index.equals(sl.index)
        assert (pl == sl).all()
        assert float(pl.sum()) == float(sl.sum())


def _episode_hours(eps) -> float:
    from open_fdd.notebook.figures import HOUR

    return sum((b - a) / HOUR for a, b in eps)


def test_sv_sweep_episode_windows_use_held_seconds():
    """Episode shading must sum confirmed held_seconds, not median poll spacing."""
    import pandas as pd

    from open_fdd.notebook import figures as fig
    from open_fdd.notebook.data import dataset
    from open_fdd.notebook.rules import rule

    data = dataset(equips=4, days=7, seed=0, profile="inject")
    for rid, equip, want_eps, want_h in (
        ("SV-STALE", "AHU-4", 1, 159.0 + 1 / 6),
        ("SV-RATE", "AHU-2", 55, 39.25),
    ):
        res = rule(rid).compare(data)
        sql_tl = fig._winning_series_timeline_df(fig._timeline_sql_df(res, equip))
        pan_tl = fig._pandas_sweep_timeline_df(res, equip)
        se = fig.episodes_from_timeline(sql_tl)
        pe = fig.episodes_from_timeline(pan_tl)
        assert len(se) == want_eps
        assert len(pe) == want_eps
        assert _episode_hours(se) == pytest.approx(want_h, abs=1e-6)
        assert _episode_hours(pe) == pytest.approx(want_h, abs=1e-6)
    stale = rule("SV-STALE").compare(data)
    sql_tl = fig._winning_series_timeline_df(fig._timeline_sql_df(stale, "AHU-4"))
    pe = fig.episodes_from_timeline(fig._pandas_sweep_timeline_df(stale, "AHU-4"))
    first = pe[0]
    assert first[0] == pd.Timestamp("2026-01-05 08:45:00+00:00")   # the last sample at 08:15, then half an hour of grace
    assert first[1] == pd.Timestamp("2026-01-11 23:55:00+00:00")


def test_confirmed_windows_irregular_gap():
    """Irregular held_seconds must drive window ends (not a uniform step)."""
    import pandas as pd

    from open_fdd.notebook.figures import confirmed_windows

    tl = pd.DataFrame(
        [
            {"ts_epoch": 0.0, "confirmed": 1, "held_seconds": 4200.0},
            {"ts_epoch": 5000.0, "confirmed": 1, "held_seconds": 300.0},
        ]
    )
    eps = confirmed_windows(tl)
    assert len(eps) == 2
    assert eps[0][1] - eps[0][0] == pd.Timedelta(seconds=4200)
    assert eps[1][1] - eps[1][0] == pd.Timedelta(seconds=300)


def _synthetic_sv_rate_oracle(
    sensor_minutes: list[int],
    sensor_values: list[float],
    *,
    history_minutes: list[int] | None = None,
):
    """Minimal DuckDB pack load; return SQL timeline, summary row, pandas timeline and minutes."""
    from datetime import datetime, timedelta, timezone

    import pandas as pd

    from open_fdd.notebook import figures as fig
    from open_fdd.notebook.render import render_sql
    from open_fdd.parity.dataset import generate
    from open_fdd.parity.duckdb_adapter import DuckDBAdapter
    from open_fdd.rules.sensor_rate_portable import (
        _operating_status_energized_at,
        _rate_threshold_for_role,
        _series_from_sensor_history,
        _sql_fault_hours,
        sv_rate_timeline_frame,
    )

    hist_mins = sorted(set(history_minutes or sensor_minutes))
    val_by_min = dict(zip(sensor_minutes, sensor_values, strict=True))
    ds = generate(seed=1, equips=1, days=1, profile="basic")
    equip = ds.equipment[0]["equipment_id"]
    sid = f"series-{equip}-discharge_air_temperature"
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    tmpl = ds.history[0].copy()
    hist = []
    for m in hist_mins:
        row = dict(tmpl)
        row["equipment_id"] = equip
        row["ts"] = int((base + timedelta(minutes=m)).timestamp() * 1000)
        row["operating_status"] = 1.0
        if m in val_by_min:
            row["discharge_air_temperature"] = float(val_by_min[m])
        else:
            row["discharge_air_temperature"] = None
        hist.append(row)
    ds.history = hist
    ds.series = [
        {
            "equipment_id": equip,
            "series_id": sid,
            "role": "discharge_air_temperature",
            "unit": "DEG_C",
        }
    ]
    ds.__dict__.pop("sensor_history", None)
    ds.__dict__.pop("_rows_by_equip", None)

    tuning: dict = {}
    ad = DuckDBAdapter()
    ad.load(ds)
    raw_tl = pd.DataFrame(ad.sql(render_sql("SV-RATE", tuning, "timeline_sql")))
    raw_sum = pd.DataFrame(ad.sql(render_sql("SV-RATE", tuning, "sql")))
    ad.close()
    sql_tl = fig._winning_series_timeline_df(raw_tl[raw_tl["equipment_id"] == equip])
    sql_row = raw_sum[raw_sum["series_id"] == sid].iloc[0]

    sh_rows = [r for r in ds.sensor_history if r["series_id"] == sid]
    ser = _series_from_sensor_history(sh_rows)
    idx = pd.DatetimeIndex(
        [base + timedelta(minutes=m) for m in hist_mins],
        tz=timezone.utc,
    )
    op = pd.Series(1.0, index=idx)
    frame = pd.DataFrame({"operating_status": op}, index=idx)
    equip_end = float(idx.max().timestamp())
    p = {**tuning, "rate_per_h": 3.333333, "max_gap_hours": 1.0, "confirm_min": 10.0}
    max_gap = float(p["max_gap_hours"])
    confirm_s = float(p["confirm_min"]) * 60.0
    gate = _operating_status_energized_at(ser.index, frame, p, max_gap_hours=max_gap)
    rate_thr = _rate_threshold_for_role("discharge_air_temperature", p)
    pan_tl = sv_rate_timeline_frame(
        ser,
        gate=gate,
        rate_per_h=rate_thr,
        max_gap_hours=max_gap,
        confirm_seconds=confirm_s,
        equipment_observed_end_epoch=equip_end,
    )
    pan_fh, pan_ch = _sql_fault_hours(
        ser,
        gate=gate,
        rate_per_h=rate_thr,
        max_gap_hours=max_gap,
        confirm_seconds=confirm_s,
        equipment_observed_end_epoch=equip_end,
    )
    return sql_tl, sql_row, pan_tl, pan_fh, pan_ch


def _minutes(hours_float: float) -> float:
    return hours_float * 60.0


def test_sv_rate_timeline_windows_match_rendered_sql():
    """Pandas ``timeline_sql`` twin must use forward holds at each sample (not the next timestamp)."""
    import pandas as pd

    from open_fdd.notebook.figures import episodes_from_timeline

    vals = [10.0, 25.0, 10.0, 25.0]
    cases: list[tuple[list[int], list[tuple[pd.Timestamp, pd.Timestamp]]]] = [
        (
            [0, 5, 10, 25],
            [
                (
                    pd.Timestamp("2026-01-01 00:10:00+00:00"),
                    pd.Timestamp("2026-01-01 00:25:00+00:00"),
                )
            ],
        ),
        ([0, 5, 10, 15], []),
    ]
    for minutes, want_eps in cases:
        sql_tl, _sql_row, pan_tl, *_rest = _synthetic_sv_rate_oracle(minutes, vals)
        sql_eps = episodes_from_timeline(sql_tl)
        pan_eps = episodes_from_timeline(pan_tl)
        assert sql_eps == want_eps
        assert pan_eps == want_eps
        assert len(sql_tl) == len(pan_tl)
        for sql_row, pan_row in zip(
            sql_tl.sort_values("ts_epoch").itertuples(),
            pan_tl.sort_values("ts_epoch").itertuples(),
            strict=True,
        ):
            assert sql_row.ts_epoch == pytest.approx(pan_row.ts_epoch)
            assert int(sql_row.confirmed) == int(pan_row.confirmed)
            assert sql_row.held_seconds == pytest.approx(pan_row.held_seconds)


def test_sv_rate_summary_minutes_match_rendered_sql():
    """Aggregate fault/covered minutes must match timeline rows and DuckDB summary SQL."""
    import pandas as pd

    from open_fdd.notebook.figures import episodes_from_timeline

    vals = [10.0, 25.0, 10.0, 25.0]
    cases: list[dict] = [
        {
            "sensor_minutes": [0, 5, 10, 15],
            "history_minutes": None,
            "want_eps": [],
            "want_fault_min": 0.0,
            "want_covered_min": 15.0,
        },
        {
            "sensor_minutes": [0, 5, 10],
            "history_minutes": [0, 5, 10, 25],
            "want_eps": [
                (
                    pd.Timestamp("2026-01-01 00:10:00+00:00"),
                    pd.Timestamp("2026-01-01 00:25:00+00:00"),
                )
            ],
            "want_fault_min": 15.0,
            "want_covered_min": 25.0,
        },
        {
            "sensor_minutes": [0, 5, 10, 25],
            "history_minutes": None,
            "want_eps": [
                (
                    pd.Timestamp("2026-01-01 00:10:00+00:00"),
                    pd.Timestamp("2026-01-01 00:25:00+00:00"),
                )
            ],
            "want_fault_min": 15.0,
            "want_covered_min": 25.0,
        },
        {
            "sensor_minutes": [0, 10],
            "history_minutes": [0, 10, 80],
            "want_eps": [],
            "want_fault_min": 0.0,
            "want_covered_min": 10.0,
        },
    ]
    for case in cases:
        kw = {}
        if case["history_minutes"] is not None:
            kw["history_minutes"] = case["history_minutes"]
        sql_tl, sql_row, pan_tl, pan_fh, pan_ch = _synthetic_sv_rate_oracle(
            case["sensor_minutes"], vals[: len(case["sensor_minutes"])], **kw
        )
        sql_eps = episodes_from_timeline(sql_tl)
        pan_eps = episodes_from_timeline(pan_tl)
        assert pan_eps == case["want_eps"]
        assert sql_eps == case["want_eps"]
        assert _minutes(pan_fh) == pytest.approx(case["want_fault_min"], abs=1e-6)
        assert _minutes(pan_ch) == pytest.approx(case["want_covered_min"], abs=1e-6)
        assert _minutes(float(sql_row["fault_hours"])) == pytest.approx(case["want_fault_min"], abs=1e-6)
        assert _minutes(float(sql_row["covered_hours"])) == pytest.approx(case["want_covered_min"], abs=1e-6)


def test_fcu_aggregate_only_plot_labels_sql_lane():
    from open_fdd.notebook import figures as fig
    from open_fdd.notebook.data import dataset
    from open_fdd.notebook.rules import rule

    data = dataset(equips=4, days=4, seed=7, profile="inject")
    for rid in ("FCU-DEADBAND", "FCU-MODE-CYCLE", "FCU-SENSOR-NULL"):
        res = rule(rid).compare(data)
        assert fig.sql_aggregate_only(res)
        hrs = res.ev.hours
        equip = max(hrs, key=lambda e: hrs[e][0] or 0)   # the one with the most fault time
        assert fig.sql_lane(res, equip) is None
        pl = fig.pandas_lane(res, equip)
        assert pl is not None and float(pl.sum()) > 0


def test_removing_issue_numbers_leaves_whole_sentences():
    from open_fdd.notebook.source_blocks import sanitize_shown_source

    assert sanitize_shown_source("per sample (#1916; the SQL twin)") == "per sample (the SQL twin)"
    for rel in _engineering_notebook_paths():
        text = "\n".join(cell.source for cell in nbformat.read(EXAMPLES / rel, as_version=4).cells)
        assert "(; " not in text and "(, " not in text, rel


def test_displayed_functions_are_whole_and_keep_their_return():
    """A reader copies the block: a helper that lost its ``return`` answers None, and a cut rule answers nothing (#2127)."""
    import ast

    from open_fdd.notebook import _data
    from open_fdd.notebook import engineering_display as ed

    shown = {rid: ed.reader_fault_pandas(rid) for rid in _data.rule_ids()}
    shown.update({name: ed.reader_analytics_pandas(name) for name in _data.analytics_names()})
    functions = [(cid, fn) for cid, text in shown.items() for fn in ast.walk(ast.parse(text)) if isinstance(fn, ast.FunctionDef)]
    assert len(functions) > 40
    assert [(cid, fn.name) for cid, fn in functions if not any(isinstance(n, ast.Return) for n in ast.walk(fn))] == []


def test_xs_copy_reader_equals_the_rule():
    import pandas as pd

    from open_fdd.notebook.engineering_display import reader_fault_pandas
    from open_fdd.parity import generate
    from open_fdd.rules import cross_sensor as module

    ds = generate(0, 4, 3, "inject")
    faults = 0
    for equipment in ds.equipment:
        rows = [r for r in ds.history if r["equipment_id"] == equipment["equipment_id"]]
        d = pd.DataFrame(rows, index=pd.to_datetime([r["ts"] for r in rows], unit="ms", utc=True))
        ns = {**vars(module), "d": d, "p": {}}
        exec(compile(reader_fault_pandas("XS-COPY"), "XS-COPY-reader", "exec"), ns)  # noqa: S102
        want = module.xs_copy(d, {}, 300.0)
        assert ns["shown_fault"].tolist() == want.tolist()
        faults += int(want.sum())
    assert faults > 0


def test_help_line_names_the_sql_of_its_own_notebook():
    from open_fdd import notebook as nb
    from open_fdd.notebook.engineering_display import expanded_sql_help_markdown

    assert 'nb.rule("ECON-1").sql' in expanded_sql_help_markdown("rule", "ECON-1")
    help_line = expanded_sql_help_markdown("analytics", "economizer_metrics")
    assert 'nb.analytics("economizer_metrics").sql' in help_line and "pack-postgres" not in help_line
    for column in ("median_resid", "mae_resid"):
        assert column in str(nb.analytics("economizer_metrics").sql)


def test_reader_analytics_sql_has_no_comma_before_the_final_select():
    """DuckDB 2 accepts it, PostgreSQL and older DuckDB do not."""
    import re

    from open_fdd.notebook import _data
    from open_fdd.notebook import engineering_display as ed

    assert [n for n in _data.analytics_names() if re.search(r"\),\s*\n(--[^\n]*\n)*SELECT", ed.reader_analytics_sql(n))] == []
