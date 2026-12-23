"""RDF bindings on DuckDB and PostgreSQL: sync, unit conversion, run proof, site isolation and model defects (#2016, #2119)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

pytest.importorskip("rdflib")
pytest.importorskip("shifty")

from rdflib import RDFS, Graph, Literal, URIRef  # noqa: E402

from open_fdd.rdf_bindings import ingest as ing  # noqa: E402
from open_fdd.rdf_bindings import reason_codes as rc  # noqa: E402
from open_fdd.rdf_bindings import sync, units  # noqa: E402
from open_fdd.rdf_bindings.dialect import execute, insert_rows, transaction  # noqa: E402
from open_fdd.rdf_bindings.history_sql import history_insert_sql  # noqa: E402
from open_fdd.rdf_bindings.rdf_model import model_content_hash  # noqa: E402

from pg_disposable import database  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REF = "https://brickschema.org/schema/Brick/ref#"
OTHER_SITE = "urn:ofdd-spike:site-2"
INPUTS_DDL = ROOT / "sql/fdd/input_contract.sql"
PACK = json.loads((ROOT / "open_fdd/data/pack-postgres.json").read_text(encoding="utf-8"))
START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def local(name: str) -> URIRef:
    return URIRef(f"urn:ofdd-spike:{name}")


@pytest.fixture(params=["duckdb", "postgres"])
def con(request):
    if request.param == "postgres":
        with database() as connection:
            yield connection
        return
    duckdb = pytest.importorskip("duckdb")
    connection = duckdb.connect()
    connection.execute("SET TimeZone = 'UTC'")
    yield connection
    connection.close()


def ingest(tmp_path: Path, edit=lambda graph: None) -> ing.IngestTables:
    """Pilot model with ``edit`` applied, through SHACL and Shifty."""
    manifest = ing.load_pilot_manifest()
    graph = Graph()
    for path in manifest.model_files:
        graph.parse(path, format="turtle")
    edit(graph)
    work = tmp_path / f"m{len(list(tmp_path.iterdir()))}"
    work.mkdir()
    model = work / "model.ttl"
    graph.serialize(destination=model, format="turtle")
    shifty_db = sqlite3.connect(ing.refresh_shifty_database(model, manifest.shape_files, work / "shifty.sqlite"))
    try:
        return ing.ingest_from_shifty(shifty_db, manifest=manifest, model_path=model)
    finally:
        shifty_db.close()


def status(tables: ing.IngestTables, computation: str, equipment: str) -> list[dict]:
    return [
        row
        for row in tables.validation_status
        if row["computation_id"] == computation and row["equipment_uri"] == str(local(equipment))
    ]


def drop_series(graph: Graph, point: str) -> None:
    graph.remove((local(point), URIRef(f"{REF}hasExternalReference"), None))


def set_series(graph: Graph, point: str, series: str) -> None:
    for node in graph.objects(local(point), URIRef(f"{REF}hasExternalReference")):
        graph.set((node, URIRef(f"{REF}hasTimeseriesId"), Literal(series)))


# --- model defects ------------------------------------------------------------------------------------------------


def test_model_hash_follows_the_ingested_model(tmp_path):
    base = ingest(tmp_path)
    assert ingest(tmp_path).model_hash == base.model_hash
    renamed = ingest(tmp_path, lambda g: g.set((local("chiller-chw1-full"), RDFS.label, Literal("renamed"))))
    assert renamed.model_hash != base.model_hash
    assert {r["equipment_id"] for r in renamed.equipment} == {r["equipment_id"] for r in base.equipment}


def test_model_hash_ignores_layout_but_not_blank_node_content(tmp_path):
    turtle = '@prefix : <urn:t:> . :a :ref [ :id "1" ] . :b :ref [ :id "2" ; :in [ :id "3" ] ] .'
    same = '@prefix : <urn:t:> . :b :ref [ :in [ :id "3" ] ; :id "2" ] . :a :ref [ :id "1" ] .'
    swapped = '@prefix : <urn:t:> . :a :ref [ :id "2" ] . :b :ref [ :id "1" ; :in [ :id "3" ] ] .'
    deeper = turtle.replace('"3"', '"4"')

    def digest(text):
        return model_content_hash(Graph().parse(data=text, format="turtle"), [])

    assert digest(turtle) == digest(same)
    assert len({digest(turtle), digest(swapped), digest(deeper)}) == 3


def test_required_point_without_a_series_is_not_assessed(tmp_path):
    tables = ingest(tmp_path, lambda g: drop_series(g, "pt-chw-supply"))
    [row] = status(tables, "CHW-1", "chiller-chw1-full")
    assert (row["conforms"], row["reason_code"]) == (False, rc.MISSING_REQUIRED_ROLE)
    assert json.loads(row["missing_roles"]) == ["supply_chilled_water_temperature"]
    assert "no historian series: supply_chilled_water_temperature" in row["diagnostic_detail"]


def test_any_of_role_without_a_series_does_not_satisfy_its_group(tmp_path):
    base = ingest(tmp_path)
    assert status(base, "economizer_metrics", "ahu-fc3-full")[0]["conforms"]
    oat = next(
        r["point_uri"]
        for r in base.point_bindings
        if r["computation_id"] == "economizer_metrics" and r["role"] == "outdoor_air_intake_temperature" and r["point_uri"]
    )
    tables = ingest(tmp_path, lambda g: drop_series(g, oat.removeprefix("urn:ofdd-spike:")))
    [row] = status(tables, "economizer_metrics", "ahu-fc3-full")
    assert (row["conforms"], json.loads(row["missing_roles"])) == (False, ["oat"])


@pytest.mark.parametrize("edit", [lambda g: g.remove((local("pt-dat-solo"), None, None)), lambda g: drop_series(g, "pt-dat-solo")])
def test_missing_sensor_is_reported_not_dropped(tmp_path, edit):
    [row] = status(ingest(tmp_path, edit), "SV-RANGE", "ahu-sv-solo")
    assert (row["subject_id"], row["conforms"], row["reason_code"]) == ("", False, rc.MISSING_REQUIRED_ROLE)
    assert json.loads(row["missing_roles"]) == ["discharge_air_temperature"]


def test_series_claimed_by_two_sensors_is_ambiguous(tmp_path, con):
    def share(graph):
        set_series(graph, "pt-dat-north", "ts-shared")
        set_series(graph, "pt-dat-south", "ts-shared")

    tables = ingest(tmp_path, share)
    [row] = status(tables, "SV-RANGE", "ahu-sv-twin")
    assert (row["conforms"], row["reason_code"]) == (False, rc.AMBIGUOUS_EXTERNAL_REF)
    site = tables.equipment[0]["site_id"]
    sync.apply_portable_ddl_migrate(con)
    sync.atomic_sync_site(con, tables, site)  # used to break the primary key and lose the whole site refresh


# --- units --------------------------------------------------------------------------------------------------------


def test_every_contract_unit_is_convertible_and_matches_qudt():
    contract = json.loads((ROOT / "sql/fdd/input_contract.json").read_text(encoding="utf-8"))
    needed = {str(meta["scale"]) for meta in contract["roles"].values()} - units._DIMENSIONLESS_SI_TARGETS
    assert needed <= set(units._CONVERSIONS)

    qudt = Graph().parse(ROOT / "open_fdd/ontology_audit/data/223p/closure/qudt-3.4.0-shacl-all.ttl", format="turtle")

    def factors(name: str) -> tuple[float, float]:
        unit = URIRef(units.UNIT + name)
        multiplier = qudt.value(unit, URIRef(units.QUDT + "conversionMultiplier"))
        assert multiplier is not None, f"{name} is not a QUDT unit"
        return float(multiplier), float(qudt.value(unit, URIRef(units.QUDT + "conversionOffset")) or 0.0)

    for target, sources in units._CONVERSIONS.items():
        to_mul, to_off = factors(target)
        for source, (scale, offset) in sources.items():
            mul, off = factors(source)
            for value in (0.0, 1.0, 100.0):
                expected = (value + off) * mul / to_mul - to_off
                # 3e-4: the canonical table's therm is the IT therm, QUDT's THERM_US is 0.02 % smaller
                assert value * scale + offset == pytest.approx(expected, rel=3e-4, abs=1e-9), (source, target)


# --- database -----------------------------------------------------------------------------------------------------


def test_sync_is_repeatable_isolated_and_all_or_nothing(tmp_path, con):
    tables = ingest(tmp_path)
    site = tables.equipment[0]["site_id"]
    other = sync.snapshot_tables(tables)
    sync.rekey_site(other, OTHER_SITE)
    sync.apply_portable_ddl_migrate(con)
    sync.apply_portable_ddl_migrate(con)
    sync.atomic_sync_site(con, tables, site)
    sync.atomic_sync_site(con, other, OTHER_SITE)
    before = sync.fetch_site_tables(con, site)
    sync.atomic_sync_site(con, tables, site)
    again = sync.fetch_site_tables(con, site)
    assert (again.point_bindings, again.validation_status, again.subject_map) == (
        before.point_bindings,
        before.validation_status,
        before.subject_map,
    )
    assert sync.count_site_rows(con, site) == {
        "fdd.rdf_equipment": len(tables.equipment),
        "fdd.rdf_point_bindings": len(tables.point_bindings),
        "fdd.binding_subject_map": len(tables.subject_map),
        "fdd.rdf_topology_edges": len(tables.topology_edges),
        "fdd.rdf_design_params": 0,
        "fdd.rdf_validation_status": len(tables.validation_status),
    }

    broken = sync.snapshot_tables(tables)
    broken.validation_status.append(dict(broken.validation_status[0]))
    with pytest.raises(Exception, match="(?i)duplicate|constraint"):
        sync.atomic_sync_site(con, broken, site)
    assert sync.fetch_site_tables(con, site).validation_status == before.validation_status

    sync.atomic_sync_site(con, ing.IngestTables(), site)
    assert set(sync.count_site_rows(con, site).values()) == {0}
    assert sync.count_site_rows(con, OTHER_SITE)["fdd.rdf_point_bindings"] == len(tables.point_bindings)


def test_upgrade_adds_unit_evidence_as_untrusted(con):
    ddl = ing.PORTABLE_DDL.read_text(encoding="utf-8")
    con.execute(ddl.replace("  unit_evidence_valid BOOLEAN NOT NULL DEFAULT TRUE,\n", ""))
    execute(
        con,
        "INSERT INTO fdd.rdf_point_bindings (site_id, equipment_uri, computation_id, role, is_required, binding_scope, "
        "target_si_unit) VALUES ('s', 'e', 'FC1', 'r', TRUE, 'own', 'PA')",
    )
    ing.apply_portable_ddl(con)
    ing.apply_portable_ddl(con)
    assert con.execute("SELECT unit_evidence_valid FROM fdd.rdf_point_bindings").fetchall() == [(False,)]


def test_postgres_sync_joins_the_callers_transaction(tmp_path):
    tables = ingest(tmp_path)
    site = tables.equipment[0]["site_id"]
    with database() as pg:
        sync.apply_portable_ddl_migrate(pg)
        with pytest.raises(RuntimeError), transaction(pg):
            sync.atomic_sync_site(pg, tables, site)
            raise RuntimeError("caller changed its mind")
        assert set(sync.count_site_rows(pg, site).values()) == {0}


# --- bindings to rule inputs --------------------------------------------------------------------------------------


def load_samples(con, rows: list[tuple[str, str, float]], *, steps: int = 25) -> None:
    con.execute(
        "CREATE TABLE historian_samples (site_id TEXT, external_ref_id TEXT, timestamp_utc TIMESTAMPTZ, value DOUBLE PRECISION)"
    )
    insert_rows(
        con,
        "historian_samples",
        [
            {"site_id": site, "external_ref_id": series, "timestamp_utc": START + timedelta(minutes=5 * i), "value": value}
            for site, series, value in rows
            for i in range(steps)
        ],
    )


def load_inputs(con, computation: str) -> None:
    """Rule input tables from the published contract, filled only by the rendered SQL."""
    con.execute(INPUTS_DDL.read_text(encoding="utf-8"))
    con.execute(history_insert_sql(computation, samples="historian_samples"))


def run_rule(con, rule_id: str) -> dict[str, tuple[float | None, float]]:
    """Equipment id -> (fault_hours, covered_hours) from the shipped rule SQL."""
    rows = con.execute(PACK["rules"][rule_id]["sql"].rstrip().rstrip(";")).fetchall()
    return {row[0]: (None if row[1] is None else float(row[1]), float(row[2])) for row in rows}


def equipment_id(tables: ing.IngestTables, name: str) -> str:
    return next(r["equipment_id"] for r in tables.equipment if r["equipment_uri"] == str(local(name)))


def series_of(tables: ing.IngestTables, computation: str, equipment: str) -> dict[str, str]:
    return {
        r["role"]: r["external_ref_id"]
        for r in tables.point_bindings
        if r["computation_id"] == computation and r["equipment_uri"] == str(local(equipment)) and r["external_ref_id"]
    }


def test_fc3_from_bindings_converts_units_once_and_keeps_sites_apart(tmp_path, con):
    """Mixed air 30 degC against 10 outdoor / 20 return, 25 samples five minutes apart.

    By hand: the first sample is start-up, the fault confirms after 10 min, so 22 of the 24 intervals count: 110 min.
    Site 2 reuses every id with a healthy 20 degC mixed air. The mixed-air sensor reports degF, so a missed or repeated
    conversion changes both answers.
    """
    base = ingest(tmp_path)
    mixed = next(
        r["point_uri"].removeprefix("urn:ofdd-spike:")
        for r in base.point_bindings
        if r["computation_id"] == "FC3" and r["equipment_uri"] == str(local("ahu-fc3-full")) and r["role"] == "mixed_air_temperature"
    )
    has_unit = URIRef(units.QUDT + "hasUnit")
    tables = ingest(tmp_path, lambda g: g.set((local(mixed), has_unit, URIRef(units.UNIT + "DEG_F"))))
    site = tables.equipment[0]["site_id"]
    other = sync.snapshot_tables(tables)
    sync.rekey_site(other, OTHER_SITE)
    sync.apply_portable_ddl_migrate(con)
    sync.atomic_sync_site(con, tables, site)
    sync.atomic_sync_site(con, other, OTHER_SITE)

    series = series_of(tables, "FC3", "ahu-fc3-full")
    native = {"outdoor_air_intake_temperature": 10.0, "return_air_temperature": 20.0, "supply_fan_command": 1.0}
    samples = [(s, series[role], value) for s in (site, OTHER_SITE) for role, value in native.items()]
    samples += [(site, series["mixed_air_temperature"], 86.0), (OTHER_SITE, series["mixed_air_temperature"], 68.0)]
    load_samples(con, samples)
    load_inputs(con, "FC3")

    faulted, healthy = equipment_id(tables, "ahu-fc3-full"), equipment_id(other, "ahu-fc3-full")
    result = run_rule(con, "FC3")
    assert set(result) == {faulted, healthy}
    assert result[faulted] == pytest.approx((110 / 60, 2.0))
    assert result[healthy] == pytest.approx((0.0, 2.0))
    temps = con.execute("SELECT DISTINCT equipment_id, mixed_air_temperature, operating_status FROM history").fetchall()
    assert {row[0]: row[1:] for row in temps} == {
        faulted: (pytest.approx(30.0), 1.0),
        healthy: (pytest.approx(20.0), 1.0),
    }


def test_unbound_fan_proof_is_unassessed_not_a_healthy_zero(tmp_path, con):
    """The FC1 pilot shape binds no fan status, so nothing may claim the fan is running."""
    tables = ingest(tmp_path)
    site = tables.equipment[0]["site_id"]
    sync.apply_portable_ddl_migrate(con)
    sync.atomic_sync_site(con, tables, site)
    native = {
        "discharge_air_static_pressure": 80.0,
        "discharge_air_static_pressure_setpoint": 323.0,
        "supply_fan_speed_command": 100.0,
    }
    series = series_of(tables, "FC1", "ahu-fc1-full")
    load_samples(con, [(site, series[role], value) for role, value in native.items()])
    load_inputs(con, "FC1")
    assert con.execute("SELECT COUNT(*), COUNT(operating_status) FROM history").fetchone() == (25, 0)
    assert run_rule(con, "FC1") == {equipment_id(tables, "ahu-fc1-full"): (None, 0.0)}


def test_sensor_rules_get_one_series_per_eligible_sensor(tmp_path, con):
    tables = ingest(tmp_path)
    site = tables.equipment[0]["site_id"]
    sync.apply_portable_ddl_migrate(con)
    sync.atomic_sync_site(con, tables, site)
    load_samples(con, [(site, "ts-dat-north", 13.0), (site, "ts-dat-south", 99.0), (site, "ts-dat-solo", 14.0)], steps=3)
    load_inputs(con, "SV-RANGE")
    rows = con.execute(
        "SELECT series_id, sensor_role, unit, MIN(value), MAX(value), COUNT(*) FROM sensor_history GROUP BY 1, 2, 3 ORDER BY 1"
    ).fetchall()
    # ts-dat-solo is outside the pilot shape, so it is NOT_ASSESSED and must not reach the rule
    assert [tuple(r) for r in rows] == [
        ("ts-dat-north", "discharge_air_temperature", "DEG_C", 13.0, 13.0, 3),
        ("ts-dat-south", "discharge_air_temperature", "DEG_C", 99.0, 99.0, 3),
    ]


@pytest.mark.parametrize("samples", ["a.b.c", "samples; DROP TABLE x", "", 'x"y'])
def test_sample_relation_must_be_a_plain_name(samples):
    with pytest.raises(ValueError):
        history_insert_sql("FC3", samples=samples)
