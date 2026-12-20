"""Box-plot statistics (box_plot_stats.sql / box_plot_outliers.sql) == the pandas twin open_fdd.analytics.box_plot, with the
fan-running filter (sql/fdd/run_proof.json).

SQLite and DuckDB run in-process. PostgreSQL runs only when POSTGRES_TEST_URL and OPENFDD_PG_TEST_DISPOSABLE=1 are set.
"""

from __future__ import annotations

import json
import math
import os
import secrets
import sqlite3
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import pytest

pd = pytest.importorskip("pandas")
np = pytest.importorskip("numpy")

from open_fdd.analytics import box_plot as bp  # noqa: E402
from open_fdd.analytics import point_stats as ps  # noqa: E402
from open_fdd.analytics import sql_box_plot as sbp  # noqa: E402
from open_fdd.analytics.sql_anomaly import create_core, load_core  # noqa: E402
from open_fdd.analytics.template_expand import expand_template  # noqa: E402
from open_fdd.run_proof import ProofNode, spec  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
T0 = 1_772_409_600_000
M10 = 600_000
H = 3_600_000
ZT = "zone_air_temperature"
STATUS, CMD = "supply_fan_operating_status", "supply_fan_command"


def _vav(rows, eq, role, values, *, t0=T0, step=M10 // 4, key=None):
    for i, v in enumerate(values):
        rows.append((key or f"{eq}/{role}", eq, role, t0 + i * step, v))


def _fan(rows, eq, role, pattern, hours=6, step=M10):
    """A proof signal: pattern is a function of the sample index; one sample every 10 minutes."""
    for i in range(hours * 6):
        rows.append((f"{eq}/{role}", eq, role, T0 + i * step, pattern(i)))


def _data(one_ahu=False):
    """Eight VAV cases on a 150 s grid, three AHUs (status; command only; status and a disagreeing command)."""
    rng = np.random.default_rng(5023)
    rows = []
    _fan(rows, "AHU-1", STATUS, lambda i: 1.0 if (i // 6) % 2 == 0 else 0.0)            # on hours 0, 2, 4
    if not one_ahu:
        _fan(rows, "AHU-2", CMD, lambda i: 0.8 if i % 12 < 6 else 0.0)                   # command only, on the first hour of two
        _fan(rows, "AHU-3", STATUS, lambda i: 0.0)                                       # status never on ...
        _fan(rows, "AHU-3", CMD, lambda i: 1.0)                                          # ... command always on: status wins
    # V-FILT: airRef AHU-1, a long series with a few real outliers; V-EQ: all equal; V-1 / V-4 / V-5: sample counts
    _vav(rows, "V-FILT", ZT, [21 + float(rng.normal(0, 0.6)) for _ in range(144)])
    rows[-3] = (rows[-3][0], "V-FILT", ZT, rows[-3][3], 35.0)
    rows[-90] = (rows[-90][0], "V-FILT", ZT, rows[-90][3], 3.5)
    _vav(rows, "V-EQ", ZT, [21.0] * 12)
    _vav(rows, "V-1", ZT, [20.0])
    _vav(rows, "V-4", ZT, [19.0, 20.0, 22.0, 30.0])
    _vav(rows, "V-5", ZT, [10.0, 12.0, 14.0, 16.0, 40.0])
    _vav(rows, "V-TIE", ZT, [5.0, 5.0, 5.0, 7.0, 7.0, 9.0, 9.0, 9.0, 9.0, 11.0])
    # the AHU-2 pair: command-only proof, a damper and a reheat valve (0-1)
    _vav(rows, "V-CMD", "damper_position", [round(0.05 * (i % 20), 6) for i in range(72)])
    _vav(rows, "V-CMD", "heating_valve_position", [0.0, 0.1, 0.3, 0.2, 0.9, 0.0] * 6)
    # V-OFF: its AHU (AHU-3) status is never on, so every sample is filtered out
    _vav(rows, "V-OFF", ZT, [20.0 + i * 0.1 for i in range(30)])
    # V-NONE: airRef names an AHU that does not exist: no proof, kept in full
    _vav(rows, "V-NONE", ZT, [18.0 + (i % 7) for i in range(40)])
    # V-BIG: 230 calm samples and 70 high outliers (the per-series cap of 50 bites)
    _vav(rows, "V-BIG", ZT, [20.0 + 0.01 * (i % 40) for i in range(230)] + [1000.0 + i for i in range(70)], step=M10 // 8)
    # an old proof: V-GAP's samples start two hours after AHU-4's last proof sample
    _fan(rows, "AHU-4", STATUS, lambda i: 1.0, hours=1)
    _vav(rows, "V-GAP", ZT, [20.0 + i for i in range(10)], t0=T0 + 3 * H, step=M10)
    _vav(rows, "V-GAP", ZT, [22.0 + i for i in range(10)], t0=T0 + 3 * H, step=M10, key="V-GAP/zt2")
    # NULL / NaN are not samples
    _vav(rows, "V-NAN", ZT, [20.0, None, float("nan"), 21.0, 22.0, 23.0, 24.0, 25.0, 25.5])
    long = pd.DataFrame(rows, columns=list(ps.LONG_COLUMNS))
    long["value"] = long["value"].astype(float)
    return long


def _nodes(one_ahu=False):
    pos = lambda *r: frozenset(r)  # noqa: E731
    vk = frozenset({"vav"})
    ahu = frozenset({"ahu"})
    nodes = [ProofNode("AHU-1", "s", roles=pos(STATUS), kinds=ahu)]
    air = {"V-FILT": "AHU-1", "V-EQ": "AHU-1", "V-1": "AHU-1", "V-4": "AHU-1", "V-5": "AHU-1", "V-TIE": "AHU-1",
           "V-BIG": "GONE", "V-CMD": "AHU-2", "V-OFF": "AHU-3", "V-NONE": "GONE", "V-GAP": "AHU-4", "V-NAN": "AHU-1"}
    if one_ahu:
        nodes += [ProofNode(v, "s", kinds=vk) for v in ("V-FILT", "V-EQ")]   # no airRef, one AHU: assumed
        return nodes
    nodes += [ProofNode("AHU-2", "s", roles=pos(CMD), kinds=ahu), ProofNode("AHU-3", "s", roles=pos(STATUS, CMD), kinds=ahu),
              ProofNode("AHU-4", "s", roles=pos(STATUS), kinds=ahu)]
    nodes += [ProofNode(v, "s", refs={"airRef": a}, kinds=vk) for v, a in air.items()]
    return nodes


def _connect(engine):
    if engine == "duckdb":
        return pytest.importorskip("duckdb").connect(":memory:")
    return sqlite3.connect(":memory:")


def _load(conn, engine, long):
    pts = long.drop_duplicates("point_key")
    points = [{"site_id": "local", "point_key": r.point_key, "equipment_id": r.equipment_id, "role": r.role}
              for r in pts.itertuples()]
    samples = [("local", r.point_key, int(r.ts_ms), None if pd.isna(r.value) else float(r.value)) for r in long.itertuples()]
    create_core(conn, engine)
    load_core(conn, engine, points, samples)


ROLES = (ZT, "damper_position", "heating_valve_position")


def _norm(df):
    recs = df.to_dict("records")
    for r in recs:
        for k, v in list(r.items()):
            if isinstance(v, float) and math.isnan(v):
                r[k] = None
            elif isinstance(v, (np.integer,)):
                r[k] = int(v)
            elif isinstance(v, (np.floating,)):
                r[k] = float(v)
    return recs


def _eq(got, want, label):
    assert len(got) == len(want), f"{label}: {len(got)} rows vs {len(want)}"
    for g, w in zip(got, want):
        assert g.keys() == w.keys()
        for k in g:
            a, b = g[k], w[k]
            if isinstance(a, float) or isinstance(b, float):
                assert (a is None) == (b is None), (label, k, g, w)
                if a is not None:
                    assert a == pytest.approx(b, abs=1.5e-6), (label, k, g, w)    # both rounded to 6 decimals
            else:
                assert a == b, (label, k, g, w)


def _check(conn, engine, long, nodes, **kw):
    pmap = bp.proof_map_from_nodes(nodes)
    args = dict(roles=ROLES, proof_map=pmap, **kw)
    got = sbp.run_box_stats_sql(conn, engine, **args)
    want = _norm(bp.box_plot_stats(long, **args))
    _eq(got, want, f"{engine} stats {kw}")
    for extra in ({}, {"total": 60}, {"per_series": 5}):
        o_got = sbp.run_box_outliers_sql(conn, engine, **args, **extra)
        o_want = _norm(bp.box_plot_outliers(long, **args, **extra))
        _eq(o_got, o_want, f"{engine} outliers {kw} {extra}")
    return {r["equipment_id"] + "|" + r["point_key"]: r for r in got}


@pytest.mark.parametrize("engine", ["sqlite", "duckdb"])
def test_sql_equals_pandas(engine):
    long = _data()
    conn = _connect(engine)
    try:
        _load(conn, engine, long)
        by = _check(conn, engine, long, _nodes())
        _check(conn, engine, long, _nodes(), use_filter=False)
        _check(conn, engine, long, _nodes(), start_ms=T0 + H, end_ms=T0 + 4 * H)
        _check(conn, engine, long, _nodes(), threshold=0.9)
        _check(conn, engine, long, _nodes(), max_gap_hours=3.0)
        _check(conn, engine, long, _nodes(), equipment_ids=["V-FILT", "V-BIG"])
        # fewer than 5 samples: NULL statistics, counts kept
        for key, n in (("V-1|V-1/zone_air_temperature", 1), ("V-4|V-4/zone_air_temperature", 4)):
            r = by[key]
            assert r["n"] == n == r["n_total"] and r["median"] is None and r["whisker_lo"] is None and r["n_outliers"] is None
        r5 = by["V-5|V-5/zone_air_temperature"]
        assert r5["n"] == 5 and r5["median"] == 14.0 and r5["p25"] == 12.0 and r5["p75"] == 16.0 and r5["n_outliers"] == 1
        assert (r5["iqr"], r5["whisker_hi"], r5["max"]) == (4.0, 16.0, 40.0)
        eq = by["V-EQ|V-EQ/zone_air_temperature"]
        assert (eq["min"], eq["p25"], eq["median"], eq["p75"], eq["max"], eq["iqr"], eq["n_outliers"]) == (21.0, 21.0, 21.0, 21.0, 21.0, 0.0, 0)
        tie = by["V-TIE|V-TIE/zone_air_temperature"]
        assert tie["median"] == 8.0 and tie["n_outliers"] == 0
        nan = by["V-NAN|V-NAN/zone_air_temperature"]
        assert nan["n_total"] == 7 and nan["filter_status"] == "filtered"        # NULL and NaN are not samples
    finally:
        conn.close()


def test_filter_semantics():
    long = _data()
    conn = sqlite3.connect(":memory:")
    try:
        _load(conn, "sqlite", long)
        by = _check(conn, "sqlite", long, _nodes())
        filt = by["V-FILT|V-FILT/zone_air_temperature"]
        assert filt["filter_status"] == "filtered" and filt["n_total"] == 144
        assert filt["n"] + filt["n_filtered_out"] == 144 and 60 < filt["n"] < 84        # AHU-1 on 3 of 6 hours
        off = by["V-OFF|V-OFF/zone_air_temperature"]                                     # status wins over the command
        assert off["filter_status"] == "filtered" and off["n"] == 0 and off["n_filtered_out"] == 30 and off["min"] is None
        none = by["V-NONE|V-NONE/zone_air_temperature"]
        assert none["filter_status"] == "no_run_proof_unfiltered" and none["n"] == none["n_total"] == 40 and none["n_filtered_out"] == 0
        gap = by["V-GAP|V-GAP/zone_air_temperature"]                                      # proof older than MAX_GAP_HOURS
        assert gap["filter_status"] == "filtered" and gap["n"] == 0 and gap["n_filtered_out"] == 10
        cmd = by["V-CMD|V-CMD/damper_position"]
        assert cmd["filter_status"] == "filtered" and 0 < cmd["n"] < cmd["n_total"]
        assert sbp.run_box_stats_sql(conn, "sqlite", roles=ROLES, proof_map=bp.proof_map_from_nodes(_nodes()), max_gap_hours=3.0)
        wide = {r["point_key"]: r for r in sbp.run_box_stats_sql(conn, "sqlite", roles=ROLES, max_gap_hours=5.0,
                                                                 proof_map=bp.proof_map_from_nodes(_nodes()))}
        assert wide["V-GAP/zone_air_temperature"]["n"] == 10                              # the older proof is accepted
        off_run = {r["point_key"]: r for r in sbp.run_box_stats_sql(conn, "sqlite", roles=ROLES, use_filter=False,
                                                                   proof_map=bp.proof_map_from_nodes(_nodes()))}
        assert {r["filter_status"] for r in off_run.values()} == {"off"} and off_run["V-OFF/zone_air_temperature"]["n"] == 30
    finally:
        conn.close()


@pytest.mark.parametrize("engine", ["sqlite", "duckdb"])
def test_assumed_single_ahu(engine):
    long = _data(one_ahu=True)
    long = long[long["equipment_id"].isin(["AHU-1", "V-FILT", "V-EQ"])]
    conn = _connect(engine)
    try:
        _load(conn, engine, long)
        by = _check(conn, engine, long, _nodes(one_ahu=True))
        assert by["V-FILT|V-FILT/zone_air_temperature"]["filter_status"] == "assumed_single_ahu"
        assert by["V-FILT|V-FILT/zone_air_temperature"]["n_filtered_out"] > 0
    finally:
        conn.close()


def test_outlier_caps_and_order():
    long = _data()
    conn = sqlite3.connect(":memory:")
    try:
        _load(conn, "sqlite", long)
        args = dict(roles=ROLES, proof_map=bp.proof_map_from_nodes(_nodes()))
        stats = {r["equipment_id"]: r for r in sbp.run_box_stats_sql(conn, "sqlite", **args)}
        assert stats["V-BIG"]["n_outliers"] == 70                                    # uncapped count
        out = sbp.run_box_outliers_sql(conn, "sqlite", **args)
        big = [o for o in out if o["equipment_id"] == "V-BIG"]
        assert len(big) == 50 and len(out) <= 500
        assert [o["value"] for o in big] == sorted((o["value"] for o in big), reverse=True)[:50]   # furthest first
        assert sbp.run_box_outliers_sql(conn, "sqlite", **args, total=7).__len__() == 7
    finally:
        conn.close()


def test_percentiles_are_pandas_quantile():
    rng = np.random.default_rng(3)
    for n in (5, 6, 7, 8, 9, 10, 11, 13, 100, 101):
        v = np.sort(rng.normal(0, 3, n))
        want = pd.Series(v).quantile([0.25, 0.5, 0.75]).to_list()
        assert bp._quantiles(v) == pytest.approx(want, abs=1e-12)


def test_contract_pins():
    defaults = json.loads((ROOT / "sql" / "fdd" / "runtime_defaults.json").read_text(encoding="utf-8"))
    assert bp.MAX_GAP_HOURS == defaults["MAX_GAP_HOURS"]
    ranks = bp.proof_roles()
    assert [r for r, _ in ranks][:2] == spec()["own"]["status"][:2] and ranks[-1][0] == spec()["own"]["command"][-1]
    for name in ("box_plot_stats", "box_plot_outliers"):
        repo = (ROOT / "sql" / "analytics" / f"{name}.sql").read_text(encoding="utf-8").replace("\r\n", "\n")
        assert sbp.template(name).replace("\r\n", "\n") == repo, name
    # the outliers query repeats the CTE chain of the stats query up to the fence step (after fragment expansion)
    def _prefix_through_fence(name: str) -> str:
        src = (ROOT / "sql" / "analytics" / name).read_text(encoding="utf-8")
        expanded = expand_template(src, name, strip_comments=True)
        return expanded[expanded.index("WITH proof_map") : expanded.index("fence AS (")]

    assert _prefix_through_fence("box_plot_stats.sql") == _prefix_through_fence("box_plot_outliers.sql")
    # the default roles are role names of the contract
    roles = {r["role"] for r in json.loads((ROOT / "roles" / "openfdd-roles.json").read_text(encoding="utf-8"))["roles"]}
    assert set(bp.BOX_ROLES) <= roles


def test_render_quotes_and_checks():
    sql = sbp.render_box_stats_sql("sqlite", site_id="s'1", roles=["x'y"], equipment_ids=["a'b"], start_ms=1, end_ms=2,
                                   proof_map=[("e'1", "c'1", 0)])
    assert "'s''1'" in sql and "'x''y'" in sql and "'a''b'" in sql and "'e''1'" in sql and "{" not in sql
    assert "1 = 0" in sbp.render_box_stats_sql("sqlite", roles=[])
    with pytest.raises(ValueError):
        sbp.render_box_stats_sql("sqlite", start_ms=5, end_ms=5)
    with pytest.raises(ValueError):
        sbp.render_box_outliers_sql("sqlite", per_series=0)
    with pytest.raises(ValueError):
        sbp.render_box_stats_sql("oracle")


@pytest.mark.skipif(not (os.environ.get("POSTGRES_TEST_URL") and os.environ.get("OPENFDD_PG_TEST_DISPOSABLE") == "1"),
                    reason="needs POSTGRES_TEST_URL and OPENFDD_PG_TEST_DISPOSABLE=1")
def test_postgres_matches_pandas():
    psycopg = pytest.importorskip("psycopg")
    long = _data()
    base = os.environ["POSTGRES_TEST_URL"]
    dbname = f"openfdd_box_{secrets.token_hex(6)}"
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{dbname}"')
    try:
        url = urlunparse(urlparse(base)._replace(path=f"/{dbname}"))
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute("SET TIME ZONE 'UTC'")
            _load(conn, "postgres", long)
            _check(conn, "postgres", long, _nodes())
            _check(conn, "postgres", long, _nodes(), use_filter=False)
    finally:
        with psycopg.connect(base, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')
