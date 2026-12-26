"""Render vetted numeric tuning into a PostgreSQL rule; no DB connection required.

All tuning values are SI (degC, delta-degC, Pa, L/s, ...); the rules read SI inputs."""
import argparse, importlib.util, json, math, re, sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
SWEEP_ROLE_SOURCE = REPO_ROOT / "open_fdd" / "data" / "sensor_sweep_roles.json"
ROLE_MAP_SOURCE = ROOT / "role_map.json"

# The sweep limits are validated by the same module the pandas sweeps use (one SI source of truth:
# open_fdd/data/sensor_sweep_limits.json). Loaded by path so this renderer does not import the pandas package.
_spec = importlib.util.spec_from_file_location("_sensor_sweep_catalog", REPO_ROOT / "open_fdd" / "rules" / "sensor_sweep_catalog.py")
sweep_catalog = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("_sensor_sweep_catalog", sweep_catalog)
_spec.loader.exec_module(sweep_catalog)

_sis_spec = importlib.util.spec_from_file_location(
    "_sql_include_scan", REPO_ROOT / "open_fdd" / "rules" / "sql_include_scan.py"
)
_sql_include_scan = importlib.util.module_from_spec(_sis_spec)
sys.modules.setdefault("_sql_include_scan", _sql_include_scan)
_sis_spec.loader.exec_module(_sql_include_scan)

# The occupied zone temperature range (5.0.22): validated by the same module the pandas runner and the analytics use
# (open_fdd/analytics/zone_band.py). Loaded by path for the same reason as above.
_zspec = importlib.util.spec_from_file_location("_zone_band", REPO_ROOT / "open_fdd" / "analytics" / "zone_band.py")
zone_band_lib = importlib.util.module_from_spec(_zspec)
sys.modules.setdefault("_zone_band", zone_band_lib)
_zspec.loader.exec_module(zone_band_lib)

_RANGE_SCALE = {"absolute_temperature": "{{RANGE_SCALE_TEMPERATURE}}", "relative_humidity": "{{RANGE_SCALE_HUMIDITY}}",
                "air_pressure": "{{RANGE_SCALE_PRESSURE}}"}
_SPIKE_SCALE = {"absolute_temperature": "{{SPIKE_SCALE_TEMPERATURE}}", "relative_humidity": "{{SPIKE_SCALE_HUMIDITY}}",
                "air_pressure": "{{SPIKE_SCALE_PRESSURE}}"}

# One loader for every consumer of a rule's source SQL: the default render (_render), the tuning templates
# (scripts/nf/build_sql_pack.py rule_tuning_templates) and the standalone renderer in the release zip (templates/ ships
# this file plus RULE_SOURCE_GLOB and LOADER_FILES). It returns the structurally expanded SQL with every {{TOKEN}} still
# in place. Structural includes use {{> name}} and expand from FRAGMENTS_DIR (nested; circular includes are rejected).
# Authored rule .sql files with {{> ...}} / {{TOKEN}} are templates; the expanded SQL in the generated pack
# (and render()/render_rule.py output) is the runnable form for DuckDB and PostgreSQL/Timescale.
RULES_DIR = ROOT / 'postgres' / 'rules'
RULES_REL = RULES_DIR.relative_to(REPO_ROOT).as_posix()           # single source for the rules directory path
RULE_SOURCE_GLOB = f'{RULES_REL}/*.sql'                           # repo-relative, what the release zip ships under templates/
FRAGMENTS_DIR = ROOT / 'postgres' / 'fragments'
FRAGMENTS_REL = FRAGMENTS_DIR.relative_to(REPO_ROOT).as_posix()
# Repo-relative non-rule files the loader needs (shared SQL fragments). Tuple so callers cannot mutate it.
# Every fragment a rule may {{> include}} must be listed so the rules zip ships it.
LOADER_FILES = (
    f'{FRAGMENTS_REL}/elapsed_hold.sql',
    f'{FRAGMENTS_REL}/confirm_streak.sql',
    f'{FRAGMENTS_REL}/require_occupied_off.sql',
    f'{FRAGMENTS_REL}/fan_on_else_0.sql',
    f'{FRAGMENTS_REL}/fan_on_else_null.sql',
    f'{FRAGMENTS_REL}/mode_stable.sql',
    f'{FRAGMENTS_REL}/run_proof_rp_fan.sql',
    f'{FRAGMENTS_REL}/run_proof_rp_status.sql',
    f'{FRAGMENTS_REL}/skip_required.sql',
    f'{FRAGMENTS_REL}/wx_oa_asof.sql',
    f'{FRAGMENTS_REL}/wx_econ_dew_points.sql',
    f'{FRAGMENTS_REL}/wx_same_source_air_temperature.sql',
    f'{FRAGMENTS_REL}/wx_same_source_air_dew_point_temperature.sql',
    f'{FRAGMENTS_REL}/effective_oa.sql',
    f'{FRAGMENTS_REL}/final_confirmed.sql',
    f'{FRAGMENTS_REL}/final_confirmed_proof_active.sql',
    f'{FRAGMENTS_REL}/output_simple.sql',
    f'{FRAGMENTS_REL}/output_simple_rp_fan.sql',
    f'{FRAGMENTS_REL}/output_gated.sql',
    f'{FRAGMENTS_REL}/output_gated_cov.sql',
    f'{FRAGMENTS_REL}/fc4_operating_state.sql',
    f'{FRAGMENTS_REL}/mode_state.sql',
    f'{FRAGMENTS_REL}/portable_unoccupied.sql',
    f'{FRAGMENTS_REL}/require_occupied_off_hold.sql',
    f'{FRAGMENTS_REL}/final_confirmed_cov.sql',
    f'{FRAGMENTS_REL}/output_simple_cov.sql',
    f'{FRAGMENTS_REL}/oat_meteo_bindings.sql',
    f'{FRAGMENTS_REL}/oat_meteo_point_timeline.sql',
    f'{FRAGMENTS_REL}/sv_sweep_through_valid.sql',
    f'{FRAGMENTS_REL}/sv_sweep_streak_scored.sql',
    f'{FRAGMENTS_REL}/sv_sweep_per_sensor_select.sql',
    f'{FRAGMENTS_REL}/short_cycle_duty_events.sql',
    f'{FRAGMENTS_REL}/fan_startup_holdoff.sql',
    f'{FRAGMENTS_REL}/pid_hunt_output_chain.sql',
    f'{FRAGMENTS_REL}/pid_window_inputs.sql',
    f'{FRAGMENTS_REL}/pid_any_output_by_time.sql',
    f'{FRAGMENTS_REL}/sv_sweep_flatline_through_valid.sql',
    f'{FRAGMENTS_REL}/sv_sweep_rate_streak_scored.sql',
    f'{FRAGMENTS_REL}/textbook_sv_flatline_window.sql',
    f'{FRAGMENTS_REL}/textbook_sv_rate_intervals.sql',
    f'{FRAGMENTS_REL}/textbook_sv_stale_plumbing.sql',
    f'{FRAGMENTS_REL}/filter_load_h.sql',
    f'{FRAGMENTS_REL}/filter_load_effort_baseline.sql',
    f'{FRAGMENTS_REL}/fan_startup_holdoff_demand.sql',
    f'{FRAGMENTS_REL}/mech_proof_pick.sql',
    f'{FRAGMENTS_REL}/mech_proof_role_columns.sql',
    f'{FRAGMENTS_REL}/econ7_h.sql',
    f'{FRAGMENTS_REL}/econ7_cooling_demand.sql',
    f'{FRAGMENTS_REL}/econ7_proof_active.sql',
    f'{FRAGMENTS_REL}/mech_oat_weather_asof.sql',
    f'{FRAGMENTS_REL}/mech_proof_fault_when.sql',
    f'{FRAGMENTS_REL}/fc4_os_hourly_chain.sql',
    f'{FRAGMENTS_REL}/output_gated_cov_mode_loop.sql',
    f'{FRAGMENTS_REL}/fan_on_vav_airflow.sql',
    f'{FRAGMENTS_REL}/vav4_sustain_confirm.sql',
    f'{FRAGMENTS_REL}/output_vav4_rp_scalar.sql',
    f'{FRAGMENTS_REL}/xs_copy_pair_matches.sql',
    f'{FRAGMENTS_REL}/xs_copy_run_spans.sql',
    f'{FRAGMENTS_REL}/xs_assessed_streak_final.sql',
    f'{FRAGMENTS_REL}/xs_assessed_hours_output.sql',
    f'{FRAGMENTS_REL}/xs_clip_fan_gated_values.sql',
    f'{FRAGMENTS_REL}/xs_clip_top_flags.sql',
    f'{FRAGMENTS_REL}/xs_clip_signal_stats.sql',
    f'{FRAGMENTS_REL}/xs_mix_inputs.sql',
    f'{FRAGMENTS_REL}/xs_mix_streak_final.sql',
    f'{FRAGMENTS_REL}/xs_mix_runproof_output.sql',
    f'{FRAGMENTS_REL}/fan_on_h_supply.sql',
    f'{FRAGMENTS_REL}/plant_chw_proof_h.sql',
    f'{FRAGMENTS_REL}/plant_proof_on_chw.sql',
    f'{FRAGMENTS_REL}/plant_startup_holdoff_proof.sql',
    f'{FRAGMENTS_REL}/textbook_startup_fan.sql',
    f'{FRAGMENTS_REL}/textbook_confirm_tail.sql',
    f'{FRAGMENTS_REL}/textbook_confirm_simple_tail.sql',
    f'{FRAGMENTS_REL}/textbook_confirm_plain_tail.sql',
    f'{FRAGMENTS_REL}/textbook_confirm_proof_tail.sql',
    f'{FRAGMENTS_REL}/textbook_proof_active_fan.sql',
    f'{FRAGMENTS_REL}/textbook_proof_active_status.sql',
    f'{FRAGMENTS_REL}/oa_fraction_threshold_columns.sql',
    f'{FRAGMENTS_REL}/oa1_fraction_threshold_columns.sql',
    f'{FRAGMENTS_REL}/coil_perf_pairs.sql',
    f'{FRAGMENTS_REL}/coil_perf_output.sql',
    f'{FRAGMENTS_REL}/filter_load_avail.sql',
    f'{FRAGMENTS_REL}/filter_load_assess.sql',
    f'{FRAGMENTS_REL}/filter_load_output.sql',
    f'{FRAGMENTS_REL}/mech_oat_output.sql',
    f'{FRAGMENTS_REL}/textbook_econ3_operating.sql',
    f'{FRAGMENTS_REL}/textbook_econ4_operating.sql',
    f'{FRAGMENTS_REL}/textbook_econ5_operating.sql',
    f'{FRAGMENTS_REL}/textbook_econ6_operating.sql',
    f'{FRAGMENTS_REL}/textbook_econ7_operating.sql',
    f'{FRAGMENTS_REL}/textbook_oa1_operating.sql',
    f'{FRAGMENTS_REL}/textbook_dmp1_operating.sql',
    f'{FRAGMENTS_REL}/textbook_ahu_satdev_operating.sql',
    f'{FRAGMENTS_REL}/textbook_ahu_simul_operating.sql',
    f'{FRAGMENTS_REL}/textbook_ahu_ducthi_operating.sql',
    f'{FRAGMENTS_REL}/textbook_mech_oat_operating.sql',
    f'{FRAGMENTS_REL}/textbook_coil_perf_operating.sql',
    f'{FRAGMENTS_REL}/textbook_filter_load_operating.sql',
    f'{FRAGMENTS_REL}/textbook_econ1_operating.sql',
    f'{FRAGMENTS_REL}/textbook_fc7_operating.sql',
    f'{FRAGMENTS_REL}/textbook_chw1_operating.sql',
    f'{FRAGMENTS_REL}/elapsed_hold_rated.sql',
    f'{FRAGMENTS_REL}/hw_oat_confirm_output.sql',
    f'{FRAGMENTS_REL}/hw_oat_weather_chain.sql',
    f'{FRAGMENTS_REL}/oat_meteo_equipment_output.sql',
    f'{FRAGMENTS_REL}/output_chw_noload.sql',
    f'{FRAGMENTS_REL}/plant_chw_flow_h.sql',
    f'{FRAGMENTS_REL}/plant_chw_hydronic_h.sql',
    f'{FRAGMENTS_REL}/plant_chw_supply_h.sql',
    f'{FRAGMENTS_REL}/plant_proof_on_chw_pump.sql',
    f'{FRAGMENTS_REL}/plant_proof_on_hydronic.sql',
    f'{FRAGMENTS_REL}/sched247_confirm_final.sql',
    f'{FRAGMENTS_REL}/sched247_output.sql',
    f'{FRAGMENTS_REL}/sched247_proof_verdict.sql',
    f'{FRAGMENTS_REL}/short_cycle_hold_output.sql',
    f'{FRAGMENTS_REL}/short_cycle_proof_chain.sql',
    f'{FRAGMENTS_REL}/textbook_chw2_operating.sql',
    f'{FRAGMENTS_REL}/textbook_chw3_operating.sql',
    f'{FRAGMENTS_REL}/textbook_chw4_operating.sql',
    f'{FRAGMENTS_REL}/textbook_chw_noload_confirm.sql',
    f'{FRAGMENTS_REL}/textbook_chw_noload_operating.sql',
    f'{FRAGMENTS_REL}/textbook_cov_confirm_output.sql',
    f'{FRAGMENTS_REL}/textbook_cw_plant_operating.sql',
    f'{FRAGMENTS_REL}/textbook_cw_tower_operating.sql',
    f'{FRAGMENTS_REL}/textbook_fc1_operating.sql',
    f'{FRAGMENTS_REL}/textbook_fc2_operating.sql',
    f'{FRAGMENTS_REL}/textbook_fc3_operating.sql',
    f'{FRAGMENTS_REL}/textbook_fc4_operating.sql',
    f'{FRAGMENTS_REL}/textbook_fc5_operating.sql',
    f'{FRAGMENTS_REL}/textbook_fc6_operating.sql',
    f'{FRAGMENTS_REL}/textbook_fc8_operating.sql',
    f'{FRAGMENTS_REL}/textbook_fc9_operating.sql',
    f'{FRAGMENTS_REL}/textbook_fc10_operating.sql',
    f'{FRAGMENTS_REL}/textbook_fc11_operating.sql',
    f'{FRAGMENTS_REL}/textbook_fc12_operating.sql',
    f'{FRAGMENTS_REL}/textbook_fc13_sat_high_operating.sql',
    f'{FRAGMENTS_REL}/textbook_fc14_operating.sql',
    f'{FRAGMENTS_REL}/textbook_fc15_operating.sql',
    f'{FRAGMENTS_REL}/textbook_fcu_deadband_plumbing.sql',
    f'{FRAGMENTS_REL}/textbook_fcu_inputs.sql',
    f'{FRAGMENTS_REL}/textbook_fcu_mode_cycle_plumbing.sql',
    f'{FRAGMENTS_REL}/textbook_fcu_sensor_null_plumbing.sql',
    f'{FRAGMENTS_REL}/textbook_fan_runtime_hold.sql',
    f'{FRAGMENTS_REL}/textbook_fault_elapsed_hold.sql',
    f'{FRAGMENTS_REL}/textbook_gated_output.sql',
    f'{FRAGMENTS_REL}/textbook_hp1_operating.sql',
    f'{FRAGMENTS_REL}/textbook_pid_hunt_elapsed_hold.sql',
    f'{FRAGMENTS_REL}/textbook_pid_hunt_hours.sql',
    f'{FRAGMENTS_REL}/textbook_reset1_operating.sql',
    f'{FRAGMENTS_REL}/textbook_sched_motor_base.sql',
    f'{FRAGMENTS_REL}/textbook_sched_motor_confirm.sql',
    f'{FRAGMENTS_REL}/textbook_vlv1_operating.sql',
    f'{FRAGMENTS_REL}/textbook_wx1_lag.sql',
    f'{FRAGMENTS_REL}/textbook_xs_copy_assessment.sql',
    f'{FRAGMENTS_REL}/textbook_xs_mix_operating.sql',
    f'{FRAGMENTS_REL}/output_vav6_gated.sql',
    f'{FRAGMENTS_REL}/output_zone_assessed.sql',
    f'{FRAGMENTS_REL}/output_zone_co2.sql',
    f'{FRAGMENTS_REL}/output_zone_temp_known.sql',
    f'{FRAGMENTS_REL}/textbook_trim1_operating.sql',
    f'{FRAGMENTS_REL}/textbook_trim3_operating.sql',
    f'{FRAGMENTS_REL}/textbook_trim4_operating.sql',
    f'{FRAGMENTS_REL}/textbook_vav1_operating.sql',
    f'{FRAGMENTS_REL}/textbook_vav3_operating.sql',
    f'{FRAGMENTS_REL}/textbook_vav4_operating.sql',
    f'{FRAGMENTS_REL}/textbook_vav5_operating.sql',
    f'{FRAGMENTS_REL}/textbook_vav6_confirm_output.sql',
    f'{FRAGMENTS_REL}/textbook_vav6_operating.sql',
    f'{FRAGMENTS_REL}/textbook_vav7_operating.sql',
    f'{FRAGMENTS_REL}/textbook_vav_ahu_leave_operating.sql',
    f'{FRAGMENTS_REL}/textbook_vav_reheat_leak_operating.sql',
    f'{FRAGMENTS_REL}/textbook_vav_reheat_operating.sql',
    f'{FRAGMENTS_REL}/textbook_zone_comfort_pct_body.sql',
    f'{FRAGMENTS_REL}/textbook_zone_co2_operating.sql',
    f'{FRAGMENTS_REL}/textbook_zone_cov_confirm_tail.sql',
    f'{FRAGMENTS_REL}/textbook_zone_rh_operating.sql',
    f'{FRAGMENTS_REL}/textbook_zone_temp_sp_operating.sql',
    f'{FRAGMENTS_REL}/util_bas_raw.sql',
    f'{FRAGMENTS_REL}/util_interval_joined.sql',
    f'{FRAGMENTS_REL}/util_monthly_rollups.sql',
)
_SQL_IDENT_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
# Loose match for every include marker; the inner name is validated strictly (rejects ../, hyphens, spaces, empty).
_INCLUDE_NAME_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
_MAX_INCLUDE_DEPTH = 32
_BARE_NAME_RE = re.compile(r'^[A-Za-z0-9_]+\.sql$')

def _strip_fragment_header(text):
    """Drop leading blank or ``--`` lines so fragment doc headers do not affect expanded SQL."""
    lines = text.splitlines(keepends=True)
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped == '' or stripped.startswith('--'):
            i += 1
            continue
        break
    return ''.join(lines[i:]).rstrip('\n')

def _fragment_sql(path):
    """One fragment file body (header stripped; nested ``{{>}}`` intact). Used when syncing PyPI fragment JSON."""
    return _strip_fragment_header(path.read_text(encoding='utf-8'))

def _load_fragment_body(name, parent_source, active):
    """Expand one named fragment (and its nested includes), detecting cycles."""
    if name in active:
        chain = ' -> '.join((*active, name))
        raise ValueError(f'circular include ({chain}) included from {parent_source}')
    if len(active) >= _MAX_INCLUDE_DEPTH:
        raise ValueError(f'too many include expansion passes in {parent_source}')
    path = FRAGMENTS_DIR / f'{name}.sql'
    if path.resolve().parent != FRAGMENTS_DIR.resolve() or not path.is_file():
        raise ValueError(f'unknown fragment {name!r} included from {parent_source}')
    raw = _strip_fragment_header(path.read_text(encoding='utf-8'))
    return _expand_includes(raw, f'{name}.sql', active | {name})

def _expand_includes(text, source_name, active=frozenset()):
    """Replace each structural ``{{> fragment}}`` with the expanded fragment body."""
    parts, pos = [], 0
    for match in _sql_include_scan.structural_include_markers(text):
        parts.append(text[pos : match.start()])
        marker = match.group(0)
        name = _sql_include_scan.include_name(marker)
        if not _INCLUDE_NAME_RE.fullmatch(name):
            raise ValueError(f'malformed include {marker!r} in {source_name}')
        parts.append(_load_fragment_body(name, source_name, active))
        pos = match.end()
    parts.append(text[pos:])
    result = ''.join(parts)
    err = _sql_include_scan.leftover_structural_include_error(result, source_name)
    if err:
        raise ValueError(err)
    return result

# outdoor_air_intake_temperature is present when the BAS role has any sample, or the weather series does: a history column,
# or a weather row at most WEB_ASOF_BOUND_SECONDS older than some history row of this equipment. Weather and history are
# read once in time order, so the cost grows with their size. (Testing every pair took DuckDB two minutes on a week of
# data.) The skip CTE aliases history as h.
_OA_EFFECTIVE_ALL_NULL = """(COUNT(outdoor_air_intake_temperature) = 0 AND COUNT(weather_service_air_temperature) = 0 AND (
      SELECT COUNT(*) FROM (
        SELECT equipment_id, asof_kind,
          epoch_seconds - MAX(weather_epoch) OVER (
            PARTITION BY equipment_id ORDER BY epoch_seconds, asof_kind ROWS UNBOUNDED PRECEDING
          ) AS weather_age
        FROM (
          SELECT equipment_id, EXTRACT(EPOCH FROM timestamp_utc) AS epoch_seconds, 1 AS asof_kind, NULL AS weather_epoch
          FROM history
          UNION ALL
          SELECT e.equipment_id, EXTRACT(EPOCH FROM w.timestamp_utc), 0, EXTRACT(EPOCH FROM w.timestamp_utc)
          FROM weather w CROSS JOIN (SELECT DISTINCT equipment_id FROM history) e
          WHERE w.weather_service_air_temperature IS NOT NULL
        ) stream
      ) wx
      WHERE wx.equipment_id = h.equipment_id AND wx.asof_kind = 1 AND wx.weather_age <= {{WEB_ASOF_BOUND_SECONDS}}
    ) = 0)"""


# Fan-state rules (open_fdd.rules.cookbook_catalog.FAN_STATE_RULES): status OR command is a known
# fan state. An all-NULL supply_fan_command alone is not a required-role skip when status is bound
# (pandas _missing_roles); FC6 still reads the command itself. CMD-1 and AHU-DUCTHI are not in this set.
_FAN_STATE_RULE_IDS = frozenset({
    'FC1', 'FC2', 'FC3', 'FC4', 'FC5', 'FC6', 'FC7', 'FC8', 'FC9', 'FC10', 'FC11', 'FC12', 'FC13', 'FC14', 'FC15',
    'AHU-SATDEV', 'AHU-SIMUL', 'ECON-1', 'ECON-3', 'ECON-4', 'ECON-5', 'ECON-6', 'ECON-7', 'DMP-1', 'VLV-1', 'OA-1',
    'RESET-1', 'HP-1', 'COIL-PERF', 'PID-HUNT-1',
})


def _required_roles_all_null_sql(rule):
    """HAVING-style predicate: any required role is NULL on every row of the equipment (#2008 Option A).

    Role names come from the registry (tuning catalog). ``outdoor_air_intake_temperature`` is the
    effective value (BAS role, else the weather series), matching pandas ``oa_t_effective``.
    Occupancy is optional at bind time (a calendar can fill it); when the rule has
    ``require_occupied``, an all-NULL occupancy_status is the same skip.
    For fan-state rules (not FC6), ``supply_fan_command`` skips only when neither status nor command
    is bound — the same as pandas FAN_STATE_RULES / ``run_proof_rp_fan``.
    """
    parts, seen = [], set()
    rid = rule.get('rule_id')
    for name in rule.get('required_roles') or []:
        if name in seen:
            continue
        seen.add(name)
        if not _SQL_IDENT_RE.fullmatch(name):
            raise ValueError(f'invalid required role {name!r} on {rid}')
        if name == 'outdoor_air_intake_temperature':
            parts.append(_OA_EFFECTIVE_ALL_NULL)
        elif name == 'supply_fan_command' and rid in _FAN_STATE_RULE_IDS and rid != 'FC6':
            parts.append('COUNT(supply_fan_operating_status) + COUNT(supply_fan_command) = 0')
        else:
            parts.append(f'COUNT({name}) = 0')
    if 'require_occupied' in (rule.get('parameters') or {}):
        parts.append('({{REQUIRE_OCCUPIED}} >= 0.5 AND COUNT(occupancy_status) = 0)')
    return ' OR '.join(parts) if parts else 'FALSE'


# These two read outdoor air through {{> effective_oa}}: without any BAS sample the weather stands in, and the rule itself says when both
# are missing. MECH-OAT-1 and HW-OAT-1 take the weather from the weather table, not from history, and say so themselves too.
_EFFECTIVE_OA_RULE_IDS = frozenset({'ECON-4', 'OA-1'})
_WEATHER_TABLE_RULE_IDS = frozenset({'MECH-OAT-1', 'HW-OAT-1'})
# VLV-1 proves a leak against the setpoint or against mixed air: one of the two is enough for a fault, and the rule itself asks for both
# before it calls the valve tight.
_EITHER_ROLES = {'VLV-1': ('discharge_air_temperature_setpoint', 'mixed_air_temperature')}


def _required_roles_known_sql(rule):
    """Row predicate over ``history h``: every input the rule requires has a value (ADR-015).

    The twin of :func:`_required_roles_all_null_sql` for one row instead of the whole window. A run-proof gated rule also needs its proof,
    and a fan-state rule the fan's status or command. Equipment proven off needs nothing else: off is a known answer.
    """
    rid, parts = rule.get('rule_id'), []
    fan_state = rid in _FAN_STATE_RULE_IDS and rid != 'FC6'
    for name in dict.fromkeys(rule.get('required_roles') or []):
        if not _SQL_IDENT_RE.fullmatch(name):
            raise ValueError(f'invalid required role {name!r} on {rid}')
        if name in _EITHER_ROLES.get(rid, ()) or (name == 'supply_fan_command' and fan_state) or (rid in _WEATHER_TABLE_RULE_IDS and name.startswith('weather_service_')):
            continue
        if name == 'outdoor_air_intake_temperature' and rid in _EFFECTIVE_OA_RULE_IDS:
            parts.append(f'(h.{name} IS NOT NULL OR COUNT(h.{name}) OVER (PARTITION BY h.equipment_id) = 0)')
        else:
            parts.append(f'h.{name} IS NOT NULL')
    if fan_state and rid != 'PID-HUNT-1':    # PID-HUNT-1 also takes the run proof as the fan state
        parts.append('COALESCE(h.supply_fan_operating_status, h.supply_fan_command) IS NOT NULL')
    if rule.get('operating_status') == 'gated':
        return ('({{REQUIRE_RUN_PROOF}} < 0.5 OR h.operating_status IS NOT NULL)'
                f" AND (({{{{REQUIRE_RUN_PROOF}}}} >= 0.5 AND h.operating_status <= 0.05) OR ({' AND '.join(parts) or '1 = 1'}))")
    return ' AND '.join(parts) if parts else '1 = 1'


def fill_required_roles(sql, rule):
    """Fill the two registry predicates of the shared hold and skip steps."""
    for key, predicate in (('REQUIRED_ROLES_ALL_NULL', _required_roles_all_null_sql), ('REQUIRED_ROLES_KNOWN', _required_roles_known_sql)):
        marker = '{{' + key + '}}'
        if marker in sql:
            sql = sql.replace(marker, predicate(rule))
    return sql


def load_rule_source(sql_file):
    """Structurally expanded SQL of one rule file (bare name under postgres/rules/), numeric tokens intact."""
    if not isinstance(sql_file, str) or not _BARE_NAME_RE.fullmatch(sql_file):
        raise ValueError(f'rule source must be a bare .sql file name, got {sql_file!r}')
    path = RULES_DIR / sql_file
    if not path.is_file():
        raise ValueError(f'rule source not found: {sql_file}')
    return _expand_includes(path.read_text(encoding='utf-8'), sql_file)

def _num(value):
    """Six-decimal SI literal (half-up), e.g. 1.666667, 20.0, 870.94."""
    return repr(float(Decimal(repr(float(value))).quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP)))

_SENSOR_RULE_FIELDS = {'SV-RANGE': ('lo', 'hi'), 'SV-SPIKE': ('spike_delta',), 'SV-FLATLINE': ('flat_tol',),
                       'SV-RATE': ('rate_per_h',)}

_NO_FAULT_SPIKE_LIMIT = '1.0e100'
_NO_FAULT_RANGE_LOW = '-1.0e100'
_NO_FAULT_RANGE_HIGH = '1.0e100'

def fragment_keys(rule_id):
    """Placeholder keys substituted for per-role limit data on a sweep rule."""
    keys = FRAGMENT_KEYS.get(rule_id)
    if keys is None:
        return ()
    return keys if isinstance(keys, tuple) else (keys,)

def _sweep_fragments(rule, role_limits, sql_by_name, names):
    """SQL fragments for the per-role limits of one sweep rule, in role-limit file order. #1763: a sensor with its own
    value for this rule gets its own arm (series_id = '<id>'), first, and its role's arm leaves it out."""
    entries = [role_limits['roles'][n] for n in role_limits['roles'] if n in names]
    frag = {}
    rid = rule['rule_id']
    own = [s for _, s in sorted((role_limits.get('sensors') or {}).items())
           if s['role'] in names and any(f in s['fields'] for f in _SENSOR_RULE_FIELDS.get(rid, ()))]
    def sid_of(s):   # the id is validated (sweep_catalog.SERIES_ID_RE): safe as a SQL literal
        return f"series_id = '{s['series_id']}'"
    def exclude(role):
        ids = ["'" + s['series_id'] + "'" for s in own if s['role'] == role]
        return f" AND series_id NOT IN ({','.join(ids)})" if ids else ''
    heads = [(s, f"{sid_of(s)} AND sensor_role = '{sql_by_name[s['role']]}'") for s in own] + \
            [(e, f"sensor_role = '{sql_by_name[e['role']]}'{exclude(e['role'])}") for e in entries]
    if rid == 'SV-RANGE':
        whens_lo, whens_hi = [], []
        for e, head in heads:
            c = _num((Decimal(repr(e['lo'])) + Decimal(repr(e['hi']))) / 2)
            h = _num((Decimal(repr(e['hi'])) - Decimal(repr(e['lo']))) / 2)
            scale = _RANGE_SCALE.get(e['quantity'])
            hs = h + (' * ' + scale if scale else '')
            whens_lo.append(f"WHEN {head} THEN ({c} - {hs})")
            whens_hi.append(f"WHEN {head} THEN ({c} + {hs})")
        frag['SV_RANGE_LOW'] = (f"CASE {' '.join(whens_lo)} ELSE {_NO_FAULT_RANGE_LOW} END" if whens_lo
                                else _NO_FAULT_RANGE_LOW)
        frag['SV_RANGE_HIGH'] = (f"CASE {' '.join(whens_hi)} ELSE {_NO_FAULT_RANGE_HIGH} END" if whens_hi
                                 else _NO_FAULT_RANGE_HIGH)
    elif rid == 'SV-SPIKE':
        whens = []
        for e, head in heads:
            scale = _SPIKE_SCALE.get(e['quantity'])
            lim = _num(e['spike_delta']) + (' * ' + scale if scale else '')
            whens.append(f"WHEN {head} THEN {lim}")
        frag['SV_SPIKE_LIMIT'] = (f"CASE {' '.join(whens)} ELSE {_NO_FAULT_SPIKE_LIMIT} END" if whens
                                  else _NO_FAULT_SPIKE_LIMIT)
    elif rid == 'SV-FLATLINE':   # SV-STALE (#1673) is a missing-data rule: no per-role value tolerance
        field, tuner = 'flat_tol', '{{FLATLINE_TOL}}'
        groups = {}
        for e in entries:
            v = sweep_catalog.explicit_role_value(e, field, role_limits)
            if v is not None:
                groups.setdefault(_num(v), []).append(sql_by_name[e['role']])
        whens = ''.join(f" WHEN {sid_of(s)} THEN {_num(s[field])}" for s in own)
        whens += ''.join(" WHEN sensor_role IN (" + ','.join("'" + r + "'" for r in roles) + ") THEN " + v for v, roles in groups.items())
        frag['SV_FLATLINE_TOL'] = f'CASE{whens} ELSE {tuner} END' if whens else tuner
    elif rid == 'SV-RATE':
        base = '({{STEADY_FAULT_PER_HOUR}} * {{SENSOR_SPAN}} / 100.0)'
        whens = ''.join(f" WHEN {sid_of(s)} THEN ({_num(s['rate_per_h'])} * {{{{SENSOR_SPAN}}}} / 100.0)" for s in own)
        for e in entries:
            v = sweep_catalog.explicit_role_value(e, 'rate_per_h', role_limits)
            if v is not None:
                whens += f" WHEN sensor_role = '{sql_by_name[e['role']]}' THEN ({_num(v)} * {{{{SENSOR_SPAN}}}} / 100.0)"
        frag['SV_RATE_THRESHOLD'] = f'(CASE{whens} ELSE {base} END)' if whens else base
    return frag

# Sweep rules with persisted role-limit overrides (#1589) are re-rendered at run time from a template: the SQL with every
# per-role limit fragment left as a sentinel, plus the numbers those fragments reference. fill_template() below and
# a host's own renderer fill it the same way; with the shipped limits the result is byte-identical
# to render() (scripts/nf/build_sql_pack.py checks it).
FRAGMENT_KEYS = {'SV-RANGE': ('SV_RANGE_LOW', 'SV_RANGE_HIGH'), 'SV-SPIKE': ('SV_SPIKE_LIMIT',),
                 'SV-FLATLINE': ('SV_FLATLINE_TOL',), 'SV-RATE': ('SV_RATE_THRESHOLD',)}
_PLACEHOLDER = re.compile(r'\{\{([A-Z_0-9]+)\}\}')

def sentinel(key):
    return f'__OFDD_{key}__'

_LEGACY_ROLE_LIMIT_SENTINELS = frozenset({'SV_RANGE_BANDS', 'SV_SPIKE_BANDS'})
_ROLE_LIMIT_SENTINEL_RE = re.compile(r'__OFDD_[A-Z0-9_]+__')

def assert_role_limit_template_resolved(template_sql, rule_id):
    """Refuse silent half-filled SQL when the pack and renderer disagree on SV-* limit fragment keys."""
    for key in _LEGACY_ROLE_LIMIT_SENTINELS:
        tok = sentinel(key)
        if tok in template_sql:
            raise ValueError(
                f'{rule_id} role-limit template uses deprecated {tok}; upgrade the SQL pack and NF app together '
                '(role_limit_templates version >= 2: SV_RANGE_LOW/SV_RANGE_HIGH and SV_SPIKE_LIMIT).'
            )
    left = _ROLE_LIMIT_SENTINEL_RE.findall(template_sql)
    if left:
        raise ValueError(
            f'{rule_id} role-limit template has unresolved sentinels {left}; '
            'the app is newer than the pack (install the matching open-fdd pack).'
        )

def _format_value(value):
    return str(int(value)) if float(value).is_integer() else repr(float(value))

def render(rule_id, poll_seconds=300, overrides=None, parameter_controls=None, role_limits=None, zone_band=None):
    return _render(rule_id, poll_seconds, overrides, parameter_controls, role_limits, zone_band=zone_band)[0]

def render_template(rule_id, poll_seconds=300, overrides=None, parameter_controls=None):
    """{sql, fragment, sql_roles, values} for a sweep rule: sql has the role-limit fragment as sentinel(fragment);
    values are the formatted numbers the fragment's own placeholders take; sql_roles maps canonical role -> SQL role."""
    keys = fragment_keys(rule_id)
    if not keys:
        raise ValueError(f'{rule_id} has no role-limit fragment')
    sql, values, inverse = _render(rule_id, poll_seconds, overrides, parameter_controls, None, sentinels=True)
    names = json.loads(SWEEP_ROLE_SOURCE.read_text(encoding='utf-8'))[rule_id]
    used = {}
    frags = _sweep_fragments({'rule_id': rule_id}, sweep_catalog.load_role_limits(), inverse, set(names))
    probe = ''.join(frags[k] for k in keys)
    # every placeholder a fragment can reference, whatever the limits (CASE arms appear only with explicit values)
    probe += ' {{MAX_SILENCE_SECONDS}} {{SENSOR_SPAN}} {{SPIKE_SCALE}} ' + ' '.join(_RANGE_SCALE.values()) + ' ' + ' '.join(_SPIKE_SCALE.values())
    probe += ' {{FLATLINE_TOL}}' if rule_id == 'SV-FLATLINE' else ''
    probe += ' {{STEADY_FAULT_PER_HOUR}}' if rule_id == 'SV-RATE' else ''
    for k in sorted(set(_PLACEHOLDER.findall(probe))):
        if k in values:
            used[k] = _format_value(values[k])
    return {'sql': sql, 'fragment': keys[0], 'fragments': list(keys),
            'sql_roles': {name: inverse[name] for name in names}, 'values': used}

def fill_template(template_sql, rule_id, values, sql_roles, role_limits):
    """The rule SQL (or its timeline) for these role limits: the fragment rendered, its placeholders resolved, the sentinel replaced."""
    frags = _sweep_fragments({'rule_id': rule_id}, role_limits, sql_roles, set(sql_roles))
    def resolve(text):
        def replace(match):
            if match[1] not in values:
                raise ValueError(f'Unresolved placeholder {match[1]} in the {rule_id} fragment')
            return values[match[1]]
        return _PLACEHOLDER.sub(replace, text)
    out = template_sql
    for key, text in frags.items():
        resolved = resolve(text)
        out = out.replace(sentinel(key), resolved)
    assert_role_limit_template_resolved(out, rule_id)
    return out

def _render(rule_id, poll_seconds=300, overrides=None, parameter_controls=None, role_limits=None, sentinels=False, zone_band=None):
    rules = json.loads((ROOT / 'tuning_catalog.json').read_text())['rules']
    rule = next((r for r in rules if r['rule_id'] == rule_id or rule_id in r.get('aliases',[])), None)
    if rule is None:
        raise ValueError(f'Unknown rule: {rule_id}')
    if not math.isfinite(poll_seconds) or poll_seconds < 1:
        raise ValueError('poll_seconds must be finite and >= 1')
    values = json.loads((ROOT / 'runtime_defaults.json').read_text())
    # #1671: fixed per-rule safeguards that are no longer user tuners (the shipped defaults; see tuning_catalog.json)
    values.update(rule.get('internal_constants') or {})
    controls = parameter_controls if parameter_controls is not None else rule['parameters']
    chosen = {k: d['default'] for k,d in controls.items()}
    overrides = dict(overrides or {})
    # #1608: require_operational_gate is the old name of require_run_proof (kept as an alias; the new name wins)
    if 'require_operational_gate' in overrides and 'require_operational_gate' not in controls and 'require_run_proof' in controls:
        legacy = overrides.pop('require_operational_gate')
        overrides.setdefault('require_run_proof', legacy)
    # #1673: keys a rule renamed (aliases) or retired; the new name wins over its alias, a retired key is refused
    legacy = rule.get('legacy_parameters') or {}
    for old, new in legacy.get('aliases', {}).items():
        if old in overrides and old not in controls and new in controls:
            value = overrides.pop(old)
            overrides.setdefault(new, value)
    for old in legacy.get('retired', []):
        if old in overrides and old not in controls:
            raise ValueError(f'{rule_id}.{old} was retired: {legacy.get("note", "")}')
    for key,value in overrides.items():
        if key not in controls:
            raise ValueError(f'Unknown tuner {key} for {rule_id}; use catalog keys (confirm_min is minutes)')
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
            raise ValueError(f'{key} must be a finite number')
        d = controls[key]
        if not d['min'] <= value <= d['max']:
            raise ValueError(f'{key} outside [{d["min"]}, {d["max"]}]')
        chosen[key] = value
        if not d['effect_in_sql']:
            print(f'WARNING: {rule_id}.{key} has no effect in this SQL; see catalog.',file=sys.stderr)
    # 5.0.22: the site's occupied zone temperature range ({lo_c, hi_c} degC) feeds the comfort pairs (VAV-1 zone_t_lo/hi,
    # SCHED-1 comfort_low/high) under any explicit override. An unusable band is ignored (the shipped default stays).
    if zone_band is not None:
        band = zone_band_lib.resolve_band(zone_band)
        if band['source'] == 'saved':
            chosen = zone_band_lib.apply_to_params(chosen, band, explicit=overrides.keys())
    for key,d in controls.items():
        if key != 'confirm_min':
            values[d['sql_placeholder']] = chosen[key]
    # Apply legacy masters only when explicitly overridden; preserve explicit per-sensor choices.
    if 'mix_tol' in overrides:
        for key in ('eps_mat','eps_oat','eps_rat','eps_sat','eps_ccet','eps_cclt','eps_hcet','eps_hclt'):
            if key not in overrides:
                values[key.upper()] = chosen['mix_tol']
    # supply_tol is the legacy SAT master: it sets EPS_SAT only when eps_sat itself was not saved (#1725), as the
    # pandas runner does. A saved eps_sat always wins.
    if 'supply_tol' in overrides and 'eps_sat' not in overrides:
        values['EPS_SAT'] = chosen['supply_tol']
    values['MODE_DELAY_MIN'] = max(values.get('MODE_DELAY_MIN',0), values.get('STARTUP_DELAY_MIN',0))
    values['POLL_SECONDS'] = poll_seconds
    # a rule with no confirm control (SV-STALE, #1673) keeps the runtime default, like the JS twin (rule-tuning.js)
    values['CONFIRM_SECONDS'] = chosen['confirm_min'] * 60 if 'confirm_min' in chosen else values.get('CONFIRM_SECONDS', 600)
    values['CONFIRM_ROWS'] = max(1,math.ceil(values['CONFIRM_SECONDS']/poll_seconds))
    for key,value in list(values.items()):
        if key.endswith('_HOURS') and value > 0:
            prefix = key[:-6]
            values[prefix+'_SECONDS'] = round(value * 3600)
            rows = max(6 if prefix == 'FIXED_FLOW' else 1,math.ceil(value*3600/poll_seconds))
            values[prefix+'_ROWS'] = rows
            values[prefix+'_ROWS_PRECEDING'] = rows-1
            values[prefix+'_MIN_PERIODS'] = max(3,rows//2)
    for prefix in ('MODE_DELAY','STARTUP_DELAY'):
        rows = max(1,math.ceil(values.get(prefix+'_MIN',0)*60/poll_seconds))
        values[prefix+'_ROWS'] = rows
        values[prefix+'_ROWS_PRECEDING'] = rows-1
    # OAT-METEO joins web weather as-of: bound = web cadence + margin (same as central's renderer).
    if 'WEB_CADENCE_SECONDS' in values and 'WEB_ASOF_MARGIN_SECONDS' in values:
        values['WEB_ASOF_BOUND_SECONDS'] = round(values['WEB_CADENCE_SECONDS'] + values['WEB_ASOF_MARGIN_SECONDS'])
    # data_segment breaks in {{> sv_sweep_through_valid}}: silence cap (most sweeps) vs inter-sample gap (SV-RATE).
    if rule['rule_id'] == 'SV-RATE':
        values['SWEEP_SEGMENT_GAP_SECONDS'] = round(float(values.get('MAX_GAP_HOURS', 1)) * 3600)
    elif rule['rule_id'] in ('SV-RANGE', 'SV-SPIKE'):
        values['SWEEP_SEGMENT_GAP_SECONDS'] = values.get('MAX_SILENCE_SECONDS', 1800)
    sql = load_rule_source(rule['sql_file'])
    if '{{ASSESSABLE_ROLES}}' in sql:
        sweep_roles = json.loads(SWEEP_ROLE_SOURCE.read_text(encoding='utf-8'))
        role_map = json.loads(ROLE_MAP_SOURCE.read_text(encoding='utf-8'))
        inverse = {name: role for role, name in role_map.items()}
        names = sweep_roles.get(rule['rule_id'])
        if not names:
            raise ValueError(f'No canonical assessable roles for {rule_id}')
        missing = [name for name in names if name not in inverse]
        if missing:
            raise ValueError(f'Canonical sweep roles missing SQL mappings for {rule_id}: {missing}')
        sql_roles = [inverse[name] for name in names]
        allowed = ', '.join("'" + role.replace("'", "''") + "'" for role in sql_roles)
        sql = sql.replace('{{ASSESSABLE_ROLES}}', allowed)
        # Per-role SI limits (range bands, spike deltas, flatline/stale tolerances, rate thresholds).
        # role_limits: a sweep_catalog.load_role_limits() result; default = open_fdd/data/sensor_sweep_limits.json.
        limits = role_limits if role_limits is not None else sweep_catalog.load_role_limits()
        for key, text in _sweep_fragments(rule, limits, inverse, set(names)).items():
            sql = sql.replace('{{' + key + '}}', sentinel(key) if sentinels else text)
    else:
        inverse = {}
    sql = fill_required_roles(sql, rule)
    # Substitution is numeric only; data scope/identifiers belong in bound application queries.
    def replace(match):
        key = match[1]
        if key not in values:
            raise ValueError(f'Unresolved placeholder {key} in {rule_id}')
        return _format_value(values[key])
    return _PLACEHOLDER.sub(replace, sql), values, inverse

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('rule_id')
    p.add_argument('--poll-seconds',type=float,default=300)
    p.add_argument('--params',default='{}',help='JSON tuner overrides')
    p.add_argument('--zone-band',default=None,help='JSON {"lo_c":..,"hi_c":..} occupied zone temperature range (degC)')
    args = p.parse_args()
    try:
        print(render(args.rule_id,args.poll_seconds,json.loads(args.params),zone_band=json.loads(args.zone_band) if args.zone_band else None))
    except (ValueError,TypeError) as exc:
        p.error(str(exc))
