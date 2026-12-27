"""5.1.1 PR 2: load_rule_source expands {{> fragment}} includes; rejects traversal, unknowns."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sql" / "fdd"))
import render_rule  # noqa: E402


def test_load_rule_source_rejects_non_bare_names():
    for bad in ("../elapsed_hold.sql", "postgres/rules/ahu_ducthi.sql", "ahu_ducthi.sql/../x.sql", "", "ahu_ducthi"):
        with pytest.raises(ValueError, match="bare .sql file name"):
            render_rule.load_rule_source(bad)


def test_expand_includes_unknown_fragment(tmp_path, monkeypatch):
    monkeypatch.setattr(render_rule, "FRAGMENTS_DIR", tmp_path)
    with pytest.raises(ValueError, match="unknown fragment 'missing'"):
        render_rule._expand_includes("{{> missing}}", "probe.sql")


def test_expand_includes_expands_nested_fragments(tmp_path, monkeypatch):
    monkeypatch.setattr(render_rule, "FRAGMENTS_DIR", tmp_path)
    (tmp_path / "outer.sql").write_text("{{> inner}}\n", encoding="utf-8")
    (tmp_path / "inner.sql").write_text("SELECT 1\n", encoding="utf-8")
    assert render_rule._expand_includes("{{> outer}}", "probe.sql").strip() == "SELECT 1"


def test_expand_includes_rejects_malformed_markers():
    for bad in ("{{> ../x}}", "{{>elapsed_hold-x}}", "{{> elapsed hold}}", "{{> }}"):
        with pytest.raises(ValueError, match="malformed include"):
            render_rule._expand_includes(f"SELECT 1,\n{bad},\nSELECT 2", "probe.sql")


def test_expand_includes_rejects_unclosed_marker():
    with pytest.raises(ValueError, match="unclosed or leftover include marker"):
        render_rule._expand_includes("WITH x AS (SELECT 1),\n{{> elapsed_hold", "probe.sql")


def test_expand_includes_ignores_markers_in_comments_and_literals(tmp_path, monkeypatch):
    monkeypatch.setattr(render_rule, "FRAGMENTS_DIR", tmp_path)
    (tmp_path / "inner.sql").write_text("SELECT 9 AS x\n", encoding="utf-8")
    probe = (
        "-- doc only: {{> should_not_expand}}\n"
        "SELECT 1,\n"
        "'-- not a comment: {{> fake}}',\n"
        "/* block {{> also_fake}} */\n"
        "{{> inner}}\n"
    )
    out = render_rule._expand_includes(probe, "probe.sql")
    assert out.strip().endswith("SELECT 9 AS x")
    assert "-- doc only: {{> should_not_expand}}" in out
    assert "'-- not a comment: {{> fake}}'" in out
    assert "/* block {{> also_fake}} */" in out


def test_expand_includes_rejects_malformed_active_marker():
    with pytest.raises(ValueError, match="malformed include"):
        render_rule._expand_includes("SELECT {{> bad{name}}", "probe.sql")


def test_expand_includes_rejects_circular_chain(tmp_path, monkeypatch):
    monkeypatch.setattr(render_rule, "FRAGMENTS_DIR", tmp_path)
    (tmp_path / "a.sql").write_text("{{> b}}\n", encoding="utf-8")
    (tmp_path / "b.sql").write_text("{{> a}}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="circular include"):
        render_rule._expand_includes("{{> a}}", "probe.sql")


def test_packaged_notebook_expander_matches_load_rule_source():
    """PyPI notebook fragment JSON + the shared scanner == sql/fdd/render_rule.load_rule_source."""
    from open_fdd.notebook import render

    for name in ("fcu_damper_pos.sql", "econ7_ok_not_economizing.sql", "fc4_os_hunting.sql"):
        standalone = render_rule.load_rule_source(name)
        cats = __import__("json").loads((render_rule.ROOT / "tuning_catalog.json").read_text())["rules"]
        rule = next(r for r in cats if r["sql_file"] == name)
        raw = (render_rule.RULES_DIR / name).read_text(encoding="utf-8")
        packaged = render._expand_includes(raw, rule["rule_id"])
        assert packaged == standalone, name


def test_sql_include_scan_ignores_nested_comment_e_string_and_dollar_quote():
    from open_fdd.rules import sql_include_scan as scan

    assert list(scan.structural_include_markers("/* /* */ {{> x}} */ SELECT 1")) == []
    assert list(scan.structural_include_markers("SELECT E'it\\'s {{> x}}'")) == []
    assert list(scan.structural_include_markers("SELECT $$ {{> x}} $$")) == []
    err = scan.leftover_structural_include_error("SELECT {{> bad{name}}", "probe.sql")
    assert err and "malformed include" in err


def test_sql_include_scan_e_string_continuation_across_newline(tmp_path, monkeypatch):
    from open_fdd.notebook import render
    from open_fdd.rules import sql_include_scan as scan

    inside = "SELECT E'a'\n'it\\'s {{> ghost}}'\n"
    assert list(scan.structural_include_markers(inside)) == []
    probe = "SELECT E'a'\n'it\\'s', {{> inner}}\n"
    markers = list(scan.structural_include_markers(probe))
    assert len(markers) == 1 and scan.include_name(markers[0].group()) == "inner"
    monkeypatch.setattr(render_rule, "FRAGMENTS_DIR", tmp_path)
    (tmp_path / "inner.sql").write_text("SELECT 42 AS x\n", encoding="utf-8")
    expected_body = "SELECT 42 AS x\n"
    standalone = render_rule._expand_includes(
        "SELECT E'a'\n'it\\'s', {{> inner}}\n", "probe.sql"
    )
    assert expected_body in standalone
    assert "{{> inner}}" not in standalone
    fragments = {"inner": expected_body}
    packaged = render._expand_includes("SELECT E'a'\n'it\\'s', {{> inner}}\n", "RULE", fragments=fragments)
    assert packaged == standalone


def test_sql_include_scan_line_comment_ends_at_carriage_return(tmp_path, monkeypatch):
    from open_fdd.rules import sql_include_scan as scan

    sql = "-- ghost\r{{> inner}}\n"
    markers = list(scan.structural_include_markers(sql))
    assert len(markers) == 1 and scan.include_name(markers[0].group()) == "inner"
    monkeypatch.setattr(render_rule, "FRAGMENTS_DIR", tmp_path)
    (tmp_path / "inner.sql").write_text("SELECT 7\n", encoding="utf-8")
    out = render_rule._expand_includes(sql, "probe.sql")
    assert out == "-- ghost\rSELECT 7\n"


def test_sql_include_scan_positional_dollar_params_not_dollar_quotes(tmp_path, monkeypatch):
    from open_fdd.notebook import render as nb_render
    from open_fdd.rules import sql_include_scan as scan

    probe = "SELECT $1, {{> inner}}, $2\n"
    expected = "SELECT $1, SELECT 91, $2\n"
    markers = list(scan.structural_include_markers(probe))
    assert len(markers) == 1 and scan.include_name(markers[0].group()) == "inner"
    monkeypatch.setattr(render_rule, "FRAGMENTS_DIR", tmp_path)
    (tmp_path / "inner.sql").write_text("SELECT 91\n", encoding="utf-8")
    assert render_rule._expand_includes(probe, "probe.sql") == expected
    frags = {"inner": "SELECT 91\n"}
    assert nb_render._expand_includes(probe, "PROBE-RULE", fragments=frags) == expected
    assert list(scan.structural_include_markers("SELECT $$ plain $$, $tag$ x $tag$, $1")) == []


def test_sql_include_scan_identifier_foo_double_dollar_a_before_active_include(tmp_path, monkeypatch):
    from open_fdd.rules import sql_include_scan as scan

    probe = "SELECT foo$$a$, {{> inner}} FROM t\n"
    markers = list(scan.structural_include_markers(probe))
    assert len(markers) == 1 and scan.include_name(markers[0].group()) == "inner"
    monkeypatch.setattr(render_rule, "FRAGMENTS_DIR", tmp_path)
    (tmp_path / "inner.sql").write_text("SELECT 55\n", encoding="utf-8")
    assert "SELECT 55" in render_rule._expand_includes(probe, "probe.sql")


def test_sql_include_scan_unicode_dollar_tag_hides_include_in_literal(tmp_path, monkeypatch):
    from open_fdd.rules import sql_include_scan as scan

    tag = "$a\u0301$"
    hidden = tag + "'{{> ghost}}'" + tag
    active = tag + "'" + tag
    assert list(scan.structural_include_markers("SELECT " + hidden + "\n")) == []
    sql = "SELECT " + active + ", {{> inner}}\n"
    markers = list(scan.structural_include_markers(sql))
    assert len(markers) == 1 and scan.include_name(markers[0].group()) == "inner"
    monkeypatch.setattr(render_rule, "FRAGMENTS_DIR", tmp_path)
    (tmp_path / "inner.sql").write_text("SELECT 88\n", encoding="utf-8")
    out = render_rule._expand_includes(sql, "probe.sql")
    assert "SELECT 88" in out


def test_sql_include_scan_e_string_continuation_past_line_comment(tmp_path, monkeypatch):
    from open_fdd.rules import sql_include_scan as scan

    probe = "SELECT E'a' -- continuation\n'it\\'s', {{> inner}}\n"
    markers = list(scan.structural_include_markers(probe))
    assert len(markers) == 1 and scan.include_name(markers[0].group()) == "inner"
    monkeypatch.setattr(render_rule, "FRAGMENTS_DIR", tmp_path)
    (tmp_path / "inner.sql").write_text("SELECT 42 AS x\n", encoding="utf-8")
    out = render_rule._expand_includes(probe, "probe.sql")
    assert "SELECT 42 AS x" in out
    assert "{{> inner}}" not in out


def test_sql_include_scan_does_not_treat_dollar_inside_identifier_as_literal(tmp_path, monkeypatch):
    """``foo$tag$`` is an identifier; ``{{> inner}}`` after it must still expand."""
    from open_fdd.rules import sql_include_scan as scan

    probe = "SELECT foo$tag$, {{> inner}} FROM t"
    markers = list(scan.structural_include_markers(probe))
    assert len(markers) == 1 and scan.include_name(markers[0].group()) == "inner"
    monkeypatch.setattr(render_rule, "FRAGMENTS_DIR", tmp_path)
    (tmp_path / "inner.sql").write_text("SELECT 42\n", encoding="utf-8")
    out = render_rule._expand_includes(probe, "probe.sql")
    assert "SELECT 42" in out
    assert list(scan.structural_include_markers("SELECT $body$ {{> ghost}} $body$")) == []
    lit = "SELECT $body$ {{> ghost}} $body$, {{> inner}}"
    markers = list(scan.structural_include_markers(lit))
    assert len(markers) == 1 and scan.include_name(markers[0].group()) == "inner"
    (tmp_path / "inner.sql").write_text("SELECT 99\n", encoding="utf-8")
    assert "SELECT 99" in render_rule._expand_includes(lit, "probe.sql")


def test_real_marker_after_each_ignored_context_both_renderers(tmp_path, monkeypatch):
    from open_fdd.notebook import render

    monkeypatch.setattr(render_rule, "FRAGMENTS_DIR", tmp_path)
    (tmp_path / "inner.sql").write_text("SELECT 42 AS x\n", encoding="utf-8")
    probe = (
        "/* /* */ {{> ghost}} */ "
        "SELECT E'it\\'s {{> ghost}}', "
        "SELECT $$ {{> ghost}} $$, "
        "{{> inner}}"
    )
    out = render_rule._expand_includes(probe, "probe.sql")
    assert "SELECT 42 AS x" in out
    assert "SELECT 0" not in out  # decoy fragment must not expand from comment or literals
    fragments = {"inner": "SELECT 42 AS x\n", "ghost": "SELECT 0\n"}
    packaged = render._expand_includes(probe, "RULE", fragments=fragments)
    assert "SELECT 42 AS x" in packaged
    assert "SELECT 0" not in packaged


def test_openfdd_package_stays_importable_after_include_tests():
    """Regression: an earlier parity stub left a non-package open_fdd in sys.modules."""
    import open_fdd

    assert getattr(open_fdd, "__path__", None)
    from open_fdd import notebook  # noqa: F401


def test_elapsed_hold_include_expands_to_canonical_cte():
    text = render_rule.load_rule_source("ahu_ducthi.sql")
    assert "{{>" not in text
    assert "elapsed_hold AS (" in text
    # Leading fragment header is stripped; contract comments do not appear in expanded SQL.
    assert "Shared forward sample-and-hold" not in text


def test_pilot_rules_expand_shared_output_wrappers():
    """5.1.1 template pilot (#1943): FCU-DAMPER-POS and FC1 expand fan-on / streak / output fragments."""
    fcu = render_rule.load_rule_source("fcu_damper_pos.sql")
    fc1 = render_rule.load_rule_source("fc1_duct_static_low.sql")
    assert "{{>" not in fcu and "{{>" not in fc1
    # Screening shape: ELSE 0 fan-on, confirm streak, simple final + SELECT.
    assert "ELSE 0" in fcu and "END AS fan_on" in fcu
    assert "ranked AS (" in fcu and "final AS (" in fcu
    assert "FROM final" in fcu and "GROUP BY h.equipment_id" in fcu
    assert "active_hours" not in fcu
    # Gated shape: ELSE NULL fan-on, run-proof rp, mode_stable, gated cov SELECT.
    assert "ELSE NULL" in fc1 and "END AS fan_on" in fc1
    assert "rp AS (" in fc1 and "no_run_proof" in fc1
    assert "MODE_DELAY_ROWS_PRECEDING" in fc1
    assert "proof_active" in fc1 and "active_hours" in fc1
    assert "FROM final f" in fc1
    # Fragment headers stay out of expanded SQL.
    assert "Shared fan-on CASE" not in fcu and "Shared fan-on CASE" not in fc1
    assert "Shared fault-confirmation streak" not in fcu
    # Every pilot fragment is registered for the rules zip.
    names = (
        "fan_on_else_0", "fan_on_else_null", "mode_stable", "confirm_streak", "run_proof_rp_fan",
        "run_proof_rp_status",
        "final_confirmed", "final_confirmed_proof_active", "output_simple", "output_gated", "output_gated_cov",
        "require_occupied_off", "skip_required", "wx_oa_asof", "effective_oa",
    )
    for name in names:
        rel = f"{render_rule.FRAGMENTS_REL}/{name}.sql"
        assert rel in render_rule.LOADER_FILES
        assert (render_rule.FRAGMENTS_DIR / f"{name}.sql").is_file()


def test_remaining_families_use_shared_output_and_skip_fragments():
    """#1943: remaining standard families include confirm/output/skip (or run-proof) fragments."""
    samples = {
        "fc2_mat_low.sql": ("textbook_fc2_operating", "textbook_confirm_tail", "output_gated_cov"),
        "ahu_satdev.sql": ("run_proof_rp_fan", "confirm_streak", "skip_required", "output_gated"),
        # Textbook pilot (#2107): shared confirm/skip live in textbook_confirm_tail.
        "chw1_low_dt.sql": ("textbook_chw1_operating", "textbook_confirm_tail", "output_gated"),
        "fcu_htg_coil.sql": ("textbook_fcu_inputs", "textbook_confirm_simple_tail", "output_simple"),
        "trim3_hwst.sql": ("textbook_trim3_operating", "textbook_gated_output"),
        "econ6_econ_freezing.sql": ("run_proof_rp_fan", "wx_oa_asof", "confirm_streak", "skip_required", "output_gated"),
        "vav_reheat.sql": ("textbook_vav_reheat_operating", "textbook_gated_output"),
    }
    for name, markers in samples.items():
        raw = (render_rule.RULES_DIR / name).read_text(encoding="utf-8")
        for marker in markers:
            assert f"{{{{> {marker}}}}}" in raw, (name, marker)
        expanded = render_rule.load_rule_source(name)
        assert "{{>" not in expanded
        assert "skip AS (" in expanded and "skip_equipment" in expanded


def test_pilot_authored_sources_use_includes_not_inline_boilerplate():
    fcu = (render_rule.RULES_DIR / "fcu_damper_pos.sql").read_text(encoding="utf-8")
    fc1 = (render_rule.RULES_DIR / "fc1_duct_static_low.sql").read_text(encoding="utf-8")
    for marker in ("{{> textbook_fcu_inputs}}", "{{> textbook_confirm_simple_tail}}", "{{> output_simple}}"):
        assert marker in fcu
    for marker in ("{{> textbook_fc1_operating}}", "{{> textbook_confirm_tail}}", "{{> output_gated_cov}}"):
        assert marker in fc1
    # Mechanical fault predicates stay in the rule file.
    assert "dcmd - dpos > {{POSITION_ERROR}}" in fcu
    assert "discharge_air_static_pressure < discharge_air_static_pressure_setpoint - {{EPS_DSP}}" in fc1


def test_zone_comfort_rules_share_elapsed_hold_confirm_streak_and_occupied_gate():
    """#2026: ZONE-TEMP-SP / ZONE-CO2-HI / ZONE-RH expand the three shared fragments."""
    for name in ("zone_temp_sp.sql", "zone_co2_hi.sql", "zone_rh.sql"):
        raw = (render_rule.RULES_DIR / name).read_text(encoding="utf-8")
        assert "{{> elapsed_hold}}" in raw
        assert "{{> confirm_streak}}" in raw
        assert "{{> require_occupied_off}}" in raw
        assert "{{> skip_required}}" in raw
        expanded = render_rule.load_rule_source(name)
        assert "{{>" not in expanded
        assert "elapsed_hold AS (" in expanded
        assert "lagged AS (" in expanded
        assert "streak_elapsed" in expanded
        assert "has_occupancy = 0" in expanded
        assert "Shared forward sample-and-hold" not in expanded
        assert "Shared fault-confirmation streak" not in expanded
        assert "Shared occupied-gate arms" not in expanded
        assert "skip AS (" in expanded
        assert "skip_equipment" in expanded


def test_option_a_skip_is_registry_driven_and_shared():
    """#2008 Option A: skip_required expands COUNT(role)=0 from the catalog; occupancy when require_occupied is a parameter."""
    for name in (
        "econ4_low_oa_frac.sql", "oa1_low_oa_frac.sql", "ahu_satdev.sql",
    ):
        raw = (render_rule.RULES_DIR / name).read_text(encoding="utf-8")
        assert "{{> skip_required}}" in raw, name
    chw1 = (render_rule.RULES_DIR / "chw1_low_dt.sql").read_text(encoding="utf-8")
    assert "{{> textbook_confirm_tail}}" in chw1
    chw1_exp = render_rule.load_rule_source("chw1_low_dt.sql")
    assert "skip AS (" in chw1_exp and "skip_equipment" in chw1_exp
    for name in ("fc2_mat_low.sql", "fc14_chw_coil_dt_inactive.sql", "fc15_hw_coil_dt_inactive.sql"):
        raw = (render_rule.RULES_DIR / name).read_text(encoding="utf-8")
        assert "{{> textbook_confirm_tail}}" in raw, name
        expanded = render_rule.load_rule_source(name)
        assert "skip AS (" in expanded and "skip_equipment" in expanded
    fcu_htg = (render_rule.RULES_DIR / "fcu_htg_coil.sql").read_text(encoding="utf-8")
    assert "{{> textbook_confirm_simple_tail}}" in fcu_htg
    fcu_htg_exp = render_rule.load_rule_source("fcu_htg_coil.sql")
    assert "skip AS (" in fcu_htg_exp and "skip_equipment" in fcu_htg_exp
    vav1 = (render_rule.RULES_DIR / "vav1_comfort_fault.sql").read_text(encoding="utf-8")
    assert "{{> textbook_vav1_operating}}" in vav1
    assert "{{> textbook_zone_cov_confirm_tail}}" in vav1
    vav1_exp = render_rule.load_rule_source("vav1_comfort_fault.sql")
    assert "skip AS (" in vav1_exp and "skip_equipment" in vav1_exp
    trim1 = (render_rule.RULES_DIR / "trim1_duct_static.sql").read_text(encoding="utf-8")
    assert "{{> textbook_trim1_operating}}" in trim1
    assert "{{> textbook_gated_output}}" in trim1
    trim1_exp = render_rule.load_rule_source("trim1_duct_static.sql")
    assert "skip AS (" in trim1_exp and "skip_equipment" in trim1_exp
    for name, op, out in (
        ("vav_reheat.sql", "textbook_vav_reheat_operating", "textbook_gated_output"),
        ("vav_reheat_leak.sql", "textbook_vav_reheat_leak_operating", "textbook_gated_output"),
    ):
        raw = (render_rule.RULES_DIR / name).read_text(encoding="utf-8")
        assert f"{{{{> {op}}}}}" in raw, name
        assert f"{{{{> {out}}}}}" in raw, name
        expanded = render_rule.load_rule_source(name)
        assert "skip AS (" in expanded and "skip_equipment" in expanded
    fc14 = render_rule.render("FC14")
    assert "{{REQUIRED_ROLES_ALL_NULL}}" not in fc14
    assert "COUNT(cooling_coil_inlet_air_temperature) = 0" in fc14
    assert "COUNT(cooling_coil_outlet_air_temperature) = 0" in fc14
    assert "skip_equipment" in fc14
    vav = render_rule.render("VAV-1")
    assert "COUNT(zone_air_temperature) = 0" in vav
    assert "COUNT(occupancy_status) = 0" in vav
    trim = render_rule.render("TRIM-1")
    assert "COUNT(discharge_air_static_pressure_reset_request_count) = 0" in trim
    leak = render_rule.render("VAV-REHEAT-LEAK")
    assert "COUNT(discharge_air_volume_flow_rate) = 0" in leak
    for rid in ("ECON-4", "OA-1"):
        sql = render_rule.render(rid)
        assert "COUNT(mixed_air_temperature) = 0" in sql
        assert "COUNT(return_air_temperature) = 0" in sql
        assert "COUNT(outdoor_air_intake_temperature) = 0 AND COUNT(weather_service_air_temperature) = 0" in sql
        assert "FROM weather w" in sql
        assert "wx_oa_asof" in sql
        assert "WEB_ASOF_BOUND_SECONDS" not in sql
        assert "skip_equipment" in sql
    # SV-FLATLINE required_roles is empty: Option A does not apply (no skip CTE).
    flat = (render_rule.RULES_DIR / "sv_flatline.sql").read_text(encoding="utf-8")
    assert "{{> skip_required}}" not in flat
    assert "skip_equipment" not in render_rule.render("SV-FLATLINE")
    # Rules with an empty required_roles list must not render a dead CASE WHEN FALSE skip.
    for name, rid in (
        ("coil_perf.sql", "COIL-PERF"),
        ("filter_load.sql", "FILTER-LOAD"),
        ("pid_hunt_1.sql", "PID-HUNT-1"),
        ("sched_motor_offhrs.sql", "SCHED-MOTOR-OFFHRS"),
    ):
        raw = (render_rule.RULES_DIR / name).read_text(encoding="utf-8")
        assert "{{> skip_required}}" not in raw, name
        rendered = render_rule.render(rid)
        assert "CASE WHEN FALSE" not in rendered, rid
        assert "skip_equipment" not in rendered, rid


def test_fc_fcu_textbook_fragments_are_not_include_only_chains():
    """Codex #2112 bar: FC/FCU textbook fragments expose SQL, not stacked {{>}} placeholders."""
    frag_dir = render_rule.FRAGMENTS_DIR
    sql_markers = (
        "SELECT", "CASE", "FROM", "WITH", "CAST", "SUM(", "COUNT(", "EXTRACT",
        "DATE_TRUNC", "COALESCE", "GROUP BY", "LEFT JOIN",
    )
    names = sorted(frag_dir.glob("textbook_fc*.sql")) + sorted(frag_dir.glob("textbook_fcu*.sql"))
    for path in names:
        lines = [
            line.strip()
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("--")
        ]
        if not lines:
            continue
        has_sql = any(any(marker in line for marker in sql_markers) for line in lines)
        include_only = all(line.startswith("{{>") for line in lines)
        assert has_sql or not include_only, path.name


def test_every_confirm_tail_shares_one_hold():
    """One forward hold for all rules: a second copy would need its own idea of what unknown means (ADR-015)."""
    holds = [p.stem for p in render_rule.FRAGMENTS_DIR.glob("*.sql") if "elapsed_hold AS (" in p.read_text(encoding="utf-8")]
    assert sorted(holds) == ["elapsed_hold", "elapsed_hold_rated", "textbook_pid_hunt_elapsed_hold"], "the last two test for themselves"
    raw = (render_rule.RULES_DIR / "fc4_os_hunting.sql").read_text(encoding="utf-8")
    assert "{{> textbook_confirm_tail}}" in raw and "WHEN mode_known = 0 THEN NULL" in raw
    expanded = render_rule.load_rule_source("fc4_os_hunting.sql")
    assert "{{>" not in expanded and "streak_elapsed" in expanded and "skip_equipment" in expanded


def test_known_inputs_come_from_the_registry():
    fc1 = render_rule.render("FC1")
    assert "{{REQUIRED_ROLES_KNOWN}}" not in fc1
    for part in ("h.discharge_air_static_pressure IS NOT NULL", "h.operating_status IS NOT NULL", "h.operating_status <= 0.05",
                 "COALESCE(h.supply_fan_operating_status, h.supply_fan_command) IS NOT NULL"):
        assert part in fc1
    assert "h.weather_service_air_temperature IS NOT NULL" not in render_rule.render("MECH-OAT-1"), "it reads the weather table"


# Inlined in every rule now, kept for readers of open_fdd/data/sql_fragments.json (audit in #2125). Do not add to this set.
KEPT_FRAGMENTS = {
    "econ7_proof_active",
    "fc4_operating_state",
    "mech_proof_fault_when",
    "wx_same_source_air_dew_point_temperature",
    "wx_same_source_air_temperature",
}


def test_every_fragment_file_is_included_and_shipped():
    """A fragment nobody includes is dead SQL; an included one missing from LOADER_FILES breaks the release zip."""
    scan = render_rule._sql_include_scan
    files = {path.stem: path for path in render_rule.FRAGMENTS_DIR.glob("*.sql")}
    included = {
        scan.include_name(marker.group())
        for path in [*render_rule.RULES_DIR.glob("*.sql"), *files.values()]
        for marker in scan.structural_include_markers(path.read_text(encoding="utf-8"))
    }
    assert set(files) - included == KEPT_FRAGMENTS and included <= set(files)
    assert {f"{render_rule.FRAGMENTS_REL}/{name}.sql" for name in files} <= set(render_rule.LOADER_FILES)
