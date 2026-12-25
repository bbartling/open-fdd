"""The pandas code a rule notebook shows is run here and must give the shipped twin's answer, also when an input is missing."""
from __future__ import annotations

import ast
import sys

import pytest

np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")
pytest.importorskip("duckdb")

from open_fdd.analytics.weather_resolver import inject_oa_t_for_physics  # noqa: E402
from open_fdd.notebook import _data  # noqa: E402
from open_fdd.notebook import engineering_pandas as shown  # noqa: E402
from open_fdd.notebook.metric_twins import METRIC_RULE_IDS  # noqa: E402
from open_fdd.notebook.rules import Rule  # noqa: E402
from open_fdd.parity import generate  # noqa: E402
from open_fdd.parity.pandas_ref import PANDAS_ID, equip_frame, weather_frame  # noqa: E402
from open_fdd.rules import RULES_BY_ID, cookbook_catalog  # noqa: E402
from open_fdd.rules.runner import _params_for_rule, merge_weather  # noqa: E402

POLL = 300.0
RULES = [rid for rid in _data.rule_ids() if rid not in METRIC_RULE_IDS and rid != "SV-RATE"]
# SV-RATE shows the hours of one sensor, not a mask: test_sv_rate_reader_matches_portable covers it.


@pytest.fixture(scope="module")
def frames():
    """``[(frame a rule reads, frame OAT-METEO reads)]`` of two units, as the runner prepares them."""
    ds = generate(0, 4, 2, "inject")
    weather = weather_frame(ds)
    merged = [merge_weather(equip_frame(ds, e["equipment_id"]), weather) for e in ds.equipment[:2]]
    return [(inject_oa_t_for_physics(d), d) for d in merged]


def _run_shown(rule_id: str, frame, params: dict):
    code = shown.fault_reader_pandas(rule_id)
    module = sys.modules[Rule(rule_id).pandas.__module__]
    names = {**vars(cookbook_catalog), **vars(module), "np": np, "pd": pd, "d": frame, "mapped": frame,
             "p": params, "poll": POLL, "poll_seconds": POLL}
    exec(compile(code, f"<shown {rule_id}>", "exec"), names)  # noqa: S102
    last = ast.parse(code).body[-1]
    return names[last.name](frame, params, POLL) if isinstance(last, ast.FunctionDef) else names["shown_fault"]


def _missing_inputs(rule, frame):
    """Nothing missing, then each input of the rule, then all weather."""
    weather = [c for c in frame.columns if c.startswith(("weather_service", "web_", "wx_"))]
    roles = dict.fromkeys([*rule.required_roles, *rule.optional_roles, "supply_fan_command", "supply_fan_operating_status"])
    return [[], *([r] for r in roles if r in frame.columns), *([weather] if weather else [])]


@pytest.mark.parametrize("rule_id", RULES)
def test_shown_code_gives_the_answer_of_the_shipped_function(frames, rule_id):
    rule, twin = RULES_BY_ID[PANDAS_ID.get(rule_id, rule_id)], Rule(rule_id).pandas

    def params():
        return {**_params_for_rule(rule, {}), "metrics_out": {}, "equipment_type": "AHU",
                "units_map": dict(frames[0][0].attrs.get("role_units") or {})}

    def mask(value, index):
        return pd.Series(value).reindex(index).fillna(False).astype(bool)

    compared = 0
    for physics, raw in frames:
        frame = raw if rule_id == "OAT-METEO" else physics
        for missing in _missing_inputs(rule, frame):
            d = frame.drop(columns=missing)
            d.attrs = {k: v for k, v in frame.attrs.items() if k != "sensor_history"}
            try:
                want = mask(twin(d.copy(), params(), POLL), d.index)
            except KeyError:
                continue                 # the runner reports this input as missing and never calls the rule
            got = mask(_run_shown(rule_id, d.copy(), params()), d.index)
            assert got.equals(want), f"{rule_id} without {missing or 'nothing'}: {int(got.sum())} samples, shipped {int(want.sum())}"
            compared += 1
    assert compared >= len(frames)


def _names(code: str) -> tuple[set[str], set[str]]:
    """``(names read, names given a value)`` in a block."""
    nodes = list(ast.walk(ast.parse(code)))
    stored = {n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    stored |= {n.name for n in nodes if isinstance(n, (ast.FunctionDef, ast.ExceptHandler))} | {n.arg for n in nodes if isinstance(n, ast.arg)}
    stored |= {(a.asname or a.name).split(".")[0] for n in nodes if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    return {n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}, stored


@pytest.mark.parametrize("name", _data.analytics_names())
def test_shown_analytics_code_defines_every_name_it_uses(name):
    """Each name is set in the block, an input of the shipped function, or a helper of its module; and the block ends in a result."""
    import builtins
    import importlib
    import inspect

    from open_fdd.notebook.analytics import TWINS

    module_name, qualified = TWINS[name].split(":")
    module = importlib.import_module(module_name)
    inputs = set(inspect.signature(getattr(module, qualified.rsplit(".", 1)[-1])).parameters)
    code = shown.analytics_reader_pandas(name)
    read, stored = _names(code)
    known = stored | inputs | set(vars(module)) | set(vars(builtins)) | {"mapped", "run", "oat"}   # inputs its first line names
    assert read <= known, sorted(read - known)
    assert "shown_fault" not in stored


def test_shown_economizer_code_gives_the_shipped_metrics():
    from open_fdd.analytics import core

    ds = generate(0, 4, 2, "inject")
    for e in ds.equipment:
        frame = equip_frame(ds, e["equipment_id"])
        for missing in ([], ["outdoor_air_intake_damper_position_command"]):
            d = frame.drop(columns=missing)
            d.attrs["equipment_type"] = "AHU"
            shipped = core.economizer_free_cooling_diagnostics({e["equipment_id"]: d}, {})
            names = {**vars(core), "mapped": d}
            exec(shown.analytics_reader_pandas("economizer_metrics"), names)  # noqa: S102
            [want] = shipped["metrics"].to_dict("records")
            for key, value in names["metrics"].items():
                assert value == pytest.approx(want[key], nan_ok=True), (e["equipment_id"], key)
            exec(shown.analytics_reader_pandas("economizer_points"), names)  # noqa: S102
            points = shipped["points"]
            for key, column in (("d_or", "delta_or_f"), ("d_mr", "delta_mr_f"), ("mat_resid", "mat_resid_f"), ("oa_frac_pct", "oa_frac_temp_pct")):
                np.testing.assert_allclose(names["points"][key].to_numpy(dtype=float), points[column].to_numpy(dtype=float), err_msg=key)


def _analytics_block(name: str, module, **inputs) -> dict:
    names = {**vars(module), **inputs}
    exec(shown.analytics_reader_pandas(name), names)  # noqa: S102
    return names


def test_shown_runtime_and_scatter_code_gives_the_shipped_numbers():
    from open_fdd.analytics import core, sql_reset_scatter

    ds = generate(0, 4, 9, "inject")
    frame = equip_frame(ds, ds.equipment[1]["equipment_id"])
    frame = frame.drop(frame.index[200:260])                                   # five hours without data
    run, oat = frame["supply_fan_operating_status"], frame["outdoor_air_intake_temperature"]

    weekly = _analytics_block("motor_weekly_runtime", core, run=run)["weekly"]
    want = core._weekly_run_hours_by_week(core._is_on(run).astype(float), run.index, POLL, None)
    assert weekly["run_hours"].tolist() == pytest.approx([h for h in want.tolist() if h > 0]) and len(weekly) == 2

    bins = _analytics_block("mech_cooling_oat_bins", core, run=run > 0.5, oat=oat)["bins"]
    rows = core._bin_runtime_rows(equipment_id="e", source="s", source_kind="k", series_kind="d", series_id="e", oat=oat,
                                  mask=run > 0.5, nominal_seconds=POLL, bin_width_f=5.0)
    assert bins["bin_label"].tolist() == [r["bin_label"] for r in rows] and len(rows) > 1
    assert bins["run_hours"].tolist() == pytest.approx([r["hours"] for r in rows], abs=0.006)

    y = frame["discharge_air_temperature_setpoint"]
    pairs = _analytics_block("reset_scatter", sql_reset_scatter, y=y, x=oat, max_age_seconds=None)["pairs"]
    pd.testing.assert_frame_equal(pairs, sql_reset_scatter.reset_scatter_pairs(y, oat), check_dtype=False)


def test_shown_sql_uses_no_duckdb_only_function():
    """The shown SQL is meant for any engine; PostgreSQL has no median(), for one."""
    import re

    from open_fdd.notebook import engineering_display as display

    only_duckdb = re.compile(r"\b(median|quantile_cont|quantile|mode|arg_max|arg_min|max_by|min_by|epoch|epoch_ms|list|list_\w+|strftime|any_value)\s*\(", re.I)
    shown_sql = {rid: display.reader_fault_sql(rid) for rid in _data.rule_ids()}
    shown_sql.update({name: display.reader_analytics_sql(name) for name in _data.analytics_names()})
    assert {name: m.group(0) for name, sql in shown_sql.items() if (m := only_duckdb.search(sql))} == {}


def test_every_committed_notebook_keeps_the_cell_budget():
    nbformat = pytest.importorskip("nbformat")
    from pathlib import Path

    from open_fdd.notebook.engineering_inventory import all_computations

    folder = Path(__file__).resolve().parents[1] / "examples" / "notebooks"
    assert {c.rel_path: n for c in all_computations() if (n := len(nbformat.read(folder / c.rel_path, as_version=4).cells)) > 15} == {}


def test_an_early_return_is_never_turned_into_an_assignment():
    with pytest.raises(ValueError, match="early return"):
        shown._exec_safe_display("if d is None:\n    return 0\nreturn d + 1")
    assert shown._exec_safe_display("x = d\nreturn x").splitlines() == ["x = d", "shown_fault = x"]
