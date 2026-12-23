"""core.sql migration safety: classification matches the rename map, and old databases migrate once on PostgreSQL."""
import json
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests" / "parity"))
from adapters import disposable_database, postgres_configured  # noqa: E402

CORE = (ROOT / "sql/fdd/schema/core.sql").read_text(encoding="utf-8")


def _array(body: str) -> set[str]:
    return set(re.findall(r"'([^']+)'", body))


def _marked(name: str) -> str:
    found = re.search(rf"-- <<{name}>>\n(.*)\n-- <<end {name}>>", CORE, re.S)
    assert found, name
    return found.group(1)


def test_status_queries_use_the_same_role_and_tuning_sets_as_the_migration():
    blocks = re.findall(r"FROM \(VALUES\n(.*?)\n    \) AS m\(old_role, role\)", CORE, re.S)
    assert len(blocks) == 2
    pair_sets = [set(re.findall(r"\('([^']+)', '([^']+)'\)", block)) for block in blocks]
    assert pair_sets[0] == pair_sets[1]
    old = {a for a, _b in pair_sets[0]}
    do_roles = re.findall(r"percent_roles text\[\] := (ARRAY\[.*?\]);", CORE, re.S)
    do_keys = re.findall(r"percent_keys text\[\] := (ARRAY\[.*?\]);", CORE, re.S)
    assert old == _array(_marked("legacy_roles"))
    assert len(do_roles) == 1 and _array(do_roles[0]) == _array(_marked("percent_roles"))
    assert len(do_keys) == 1 and _array(do_keys[0]) == _array(_marked("percent_keys"))
    point = _marked("point_shape")
    config = _marked("config_shape")
    assert "$1::text[]" in point and "$2::text[]" in point and "$3::integer" in point
    assert "$4::bigint" in config and "$5::bigint" in config
    fn = CORE.split("CREATE OR REPLACE FUNCTION fdd.core_migration_status()", 1)[1].split("\n$fn$;", 1)[0]
    assert fn.count("'sat'") == 1
    assert "SELECT 1, 4" not in CORE


VALVE, DAMPER = "cooling_valve_position_command", "outdoor_air_intake_damper_position_command"

# (schema_version, points before {key: (role, si_scale)}, tuning before, shape, points after, tuning after)
SCENARIOS = {
    "legacy roles and fractions are converted once": (
        4,
        {"valve": ("clg_valve_pct", 1), "damper": ("oa_damper_pct", 0.01), "fan": ("fan_cmd", 1)},
        {"econ1_damper_max": 0.05, "roles": {"sat": "x"}},
        "legacy",
        {"valve": (VALVE, 100), "damper": (DAMPER, 1), "fan": ("supply_fan_command", 1)},
        {"econ1_damper_max": 5, "roles": {"discharge_air_temperature": "x"}},
    ),
    "schema 6 renames a legacy role and does not rescale tuning": (
        6,
        {"fan": ("fan_cmd", 1)},
        {"econ1_damper_max": 0.05, "roles": {"sat": "x"}},
        "legacy",
        {"fan": ("supply_fan_command", 1)},
        {"econ1_damper_max": 0.05, "roles": {"discharge_air_temperature": "x"}},
    ),
    "modern rows without a version stamp are left alone": (
        6,
        {"valve": (VALVE, 1), "speed": ("supply_fan_speed_command", 100)},
        {"econ1_damper_max": 5, "confirm_min": 15},
        "modern",
        {"valve": (VALVE, 1), "speed": ("supply_fan_speed_command", 100)},
        {"econ1_damper_max": 5, "confirm_min": 15},
    ),
    "an old database with an unrenamed role stays legacy": (
        4,
        {"sat": ("sat", 1), "dat": ("discharge_air_temperature", 1), "valve": (VALVE, 1)},
        {"econ1_damper_max": 0.05, "reset_slope": 2},
        "legacy",
        {"sat": ("discharge_air_temperature", 1), "dat": ("discharge_air_temperature", 1), "valve": (VALVE, 100)},
        {"econ1_damper_max": 5, "reset_slope": 2},
    ),
    "schema 6 keeps a percent tuning value of 1 or below": (
        6,
        {"valve": (VALVE, 1)},
        {"econ1_damper_max": 0.5, "reset_slope": 1},
        "modern",
        {"valve": (VALVE, 1)},
        {"econ1_damper_max": 0.5, "reset_slope": 1},
    ),
    "a modern percent scale keeps small tuning values on schema 4": (
        4,
        {"speed": ("supply_fan_speed_command", 100)},
        {"econ1_damper_max": 0.5},
        "modern",
        {"speed": ("supply_fan_speed_command", 100)},
        {"econ1_damper_max": 0.5},
    ),
}


@pytest.fixture
def database():
    if not postgres_configured():
        pytest.skip("needs POSTGRES_TEST_URL and OPENFDD_PG_TEST_DISPOSABLE=1")
    with disposable_database(os.environ["POSTGRES_TEST_URL"], "migration") as conn:
        conn.execute(CORE)
        conn.execute("CREATE SCHEMA openfdd; CREATE TABLE openfdd.config (key text PRIMARY KEY, value jsonb NOT NULL)")
        yield conn


def _before(conn, schema_version, points, tuning=None):
    """Rows as an older release left them: no core version stamp."""
    conn.execute("DELETE FROM fdd.schema_meta")
    conn.execute("INSERT INTO openfdd.config VALUES ('schema_version', to_jsonb(%s::int))", (schema_version,))
    for key, (role, scale) in points.items():
        conn.execute("INSERT INTO fdd.point (site_id, point_key, role, si_scale) VALUES ('s', %s, %s, %s)", (key, role, scale))
    if tuning is not None:
        conn.execute(
            """INSERT INTO fdd.rule_config (site_id, rule_id, scope_key, revision, parameters, created_by)
               VALUES ('s', 'ECON-1', 'site', 1, %s::jsonb, 'test')""",
            (json.dumps(tuning),),
        )


def _status(conn):
    return conn.execute("SELECT schema_version, core_version, shape FROM fdd.core_migration_status()").fetchone()


def _points(conn):
    return {key: (role, scale) for key, role, scale in conn.execute("SELECT point_key, role, si_scale FROM fdd.point")}


def _tuning(conn):
    return conn.execute("SELECT parameters FROM fdd.rule_config").fetchone()[0]


def test_an_empty_database_is_stamped(database):
    assert _status(database)[1:] == (5, "empty")
    database.execute(CORE)
    assert _status(database)[1:] == (5, "empty")


@pytest.mark.parametrize("name", SCENARIOS)
def test_migration(database, name):
    schema_version, points, tuning, shape, points_after, tuning_after = SCENARIOS[name]
    _before(database, schema_version, points, tuning)
    assert _status(database) == (schema_version, None, shape)
    assert _points(database) == points, "reading the status changes nothing"
    for _ in range(2):   # the second run changes nothing
        database.execute(CORE)
        assert _points(database) == points_after
        assert _tuning(database) == tuning_after
        assert _status(database)[1] == 5


def test_mixed_rows_are_refused(database):
    import psycopg

    points = {"old": ("clg_valve_pct", 1), "new": (VALVE, 1)}
    _before(database, 6, points)
    assert _status(database)[2] == "mixed"
    with pytest.raises(psycopg.errors.DataException, match="mixed legacy and modern"):
        database.execute(CORE)
    assert _points(database) == points
    assert _status(database)[1] is None
