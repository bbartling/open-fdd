"""The one compare policy: tolerance, fail on zero comparisons, fail on unexpected divergence, one-line verdict.

``compare(sql_rows, ref_rows, policy)`` takes

* ``sql_rows``: ``{rule_id: [row, ...]}`` as an engine adapter returns it (the contract output columns of the rule,
  e.g. ``equipment_id``, ``fault_hours``; per-sensor sweep rules also ``series_id``, ``sensor_role``, ``covered_hours``);
* ``ref_rows``: ``{rule_id: {equipment_id: {"pandas": hours | None, "status": str, ...}}}`` from ``reference()``.
* ``expected_identities`` (optional): binding/fixture identity tuples (equipment rows and
  per-sensor series), compared before reduction.
* ``timelines`` (optional): fault-lane SQL rows; identities are checked against the summary
  population, including false (unconfirmed) lanes.

A rule is *compared* when the reference has a twin for it and either the engine returned a non-null ``fault_hours``
for at least one equipment, or every equipment is unassessed on both sides (SQL NULL hours or no row, pandas
``NOT_ASSESSED*`` / ``SKIPPED*``). A rule *matches* when every equipment agrees within the policy tolerance. A rule
that does not match is *known* when the policy lists it, otherwise *unexpected*.

A known difference may also carry an *expected delta* per canonical dataset (``expected`` in
``parity_known_differences.json``, keyed ``profile/seed/equips/days`` like ``parity_hashes.json``): the L1 distance in
fault hours between SQL and pandas over all equipment (a skipped pandas side counts as 0 h), with a tolerance. On that
dataset ``compare`` fails when an observed delta leaves its band, so a pinned difference cannot grow (or silently
shrink) behind the rule name.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping
import math


def _finite(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _hours_problem(value) -> str | None:
    """Reason a present hours field is unusable: NULL, nonfinite, or negative."""
    if value is None:
        return "NULL"
    try:
        x = float(value)
    except (TypeError, ValueError):
        return "nonfinite"
    if not math.isfinite(x):
        return "nonfinite"
    if x < 0:
        return "negative"
    return None


def _hours_field_problem(row: Mapping, key: str) -> str | None:
    """Like :func:`_hours_problem`, but distinguishes a missing column from a NULL cell."""
    if key not in row:
        return "column absent"
    return _hours_problem(row.get(key))


def _nullable_covered_hours(rule: str) -> bool:
    """UTIL-* metrics emit NULL ``covered_hours``; ``output_gated_cov`` rules do not."""
    return str(rule).startswith("UTIL-")


def _full_release_output(row: Mapping, rule: str | None) -> bool:
    """True when the row is catalog/engine-shaped, not a hours-only compatibility fixture.

    Unit fixtures often carry only identity + ``fault_hours``. Full release output also
    carries declared extras (``covered_hours``, ``active_hours``, ``fault_pct``) or a
    contract identity beyond ``equipment_id`` (per-sensor ``series_id``).
    """
    contract = rule_output_columns(rule)
    id_keys = rule_identity_keys(rule)
    hours_only = set(id_keys) | {"fault_hours"}
    extras = (set(contract) if contract is not None else set(row)) - hours_only
    if any(k in row for k in extras):
        return True
    if contract is not None and any(k != "equipment_id" and k in row for k in id_keys):
        return True
    if contract is None:
        return any(k not in hours_only and k not in _IDENTITY_KEYS for k in row)
    return False


def _sql_row_label(rule: str, row: Mapping) -> str:
    """Diagnostic label: ``rule/equip`` or ``rule/equip/series`` for per-sensor rows."""
    equip = row.get("equipment_id", "") or ""
    if "series_id" in rule_identity_keys(rule):
        series = row.get("series_id") or ""
        if series:
            return f"{rule}/{equip}/{series}"
    return f"{rule}/{equip}"


def _coverage_problems(rule: str, row: Mapping, abs_tol_h: float) -> list[str]:
    """Coverage issues on one raw SQL row (before equipment/role reduction)."""
    cols = rule_output_columns(rule)
    declares = cols is None or "covered_hours" in cols
    if not declares or not _full_release_output(row, rule):
        return []
    if _nullable_covered_hours(rule) and row.get("covered_hours") is None:
        return []
    label = _sql_row_label(rule, row)
    why = _hours_field_problem(row, "covered_hours")
    if why:
        return [f"{label}: SQL covered_hours {why}"]
    cov = float(row["covered_hours"])
    out: list[str] = []
    fh = row.get("fault_hours")
    if fh is not None and _hours_problem(fh) is None and float(fh) > cov + abs_tol_h:
        out.append(f"{label}: SQL fault_hours {float(fh):.2f} h exceeds covered_hours {cov:.2f} h")
    ah = row.get("active_hours")
    if ah is not None and _hours_problem(ah) is None and float(ah) > cov + abs_tol_h:
        out.append(f"{label}: SQL active_hours {float(ah):.2f} h exceeds covered_hours {cov:.2f} h")
    return out


DATA_DIR = Path(__file__).resolve().parent.parent / "data"

#: Scopes of an entry in parity_known_differences.json.
SCOPES = ("all", "stress_only", "edge")


def _differences() -> list[dict]:
    return json.loads((DATA_DIR / "parity_known_differences.json").read_text(encoding="utf-8"))["differences"]


def known_differences(*scopes: str) -> dict[str, str]:
    """``{rule: reason}`` of the shipped known-difference list for the given scopes (default: ``all``)."""
    wanted = set(scopes or ("all",))
    bad = wanted - set(SCOPES)
    if bad:
        raise ValueError(f"unknown scope(s) {sorted(bad)}; expected {SCOPES}")
    return {d["rule"]: d["reason"] for d in _differences() if d["scope"] in wanted}


def expected_deltas(dataset: str) -> dict[str, dict]:
    """``{rule: {"hours": h, "tol": t}}`` pinned for the canonical dataset key ``profile/seed/equips/days`` (empty
    when the dataset is not canonical, i.e. no entry pins it)."""
    return {d["rule"]: dict(d["expected"][dataset]) for d in _differences() if dataset in d.get("expected", {})}


@dataclass(frozen=True)
class Policy:
    """Tolerances and the rules allowed to differ.

    ``abs_tol_h``: fault hours must agree within this many hours (both sides integrate forward sample holds on the
    same grid, so equal rules agree to floating-point noise). Per-sensor sweep rules compare per-role hours that the
    pandas oracle reports rounded to 0.001 h: ``sensor_abs_tol_h`` + ``sensor_rel_tol``.

    ``strict`` (default True): release-qualification mode. Row identities follow the rule contract and are
    validated *before* dict conversion or equipment-level aggregation. Missing, invented, duplicate,
    conflicting, blank, and unexpected-dimension rows fail the verdict. Catalog skip contracts
    (``SKIPPED_NO_RUN_PROOF``) still require the physical SQL row; ``strict=False`` is compatibility
    mode only (absence may agree). Qualification always uses the default.
    """

    known: Mapping[str, str] = field(default_factory=dict)
    pins: Mapping[str, Mapping[str, float]] = field(default_factory=dict)
    abs_tol_h: float = 1e-6
    sensor_abs_tol_h: float = 0.0005
    sensor_rel_tol: float = 1e-6
    require_all_twins: bool = True
    #: #1631: SQL ``active_hours`` (the run-proof denominator of ``fault_pct``) vs pandas active time (the rule's own
    #: operational gate x ``poll_seconds``). Informational: a difference is reported, never a failure (see
    #: sql/fdd/KNOWN_DIFFERENCES.md, "fault_pct denominators").
    poll_seconds: float = 300.0
    active_tol_h: float = 1.0
    strict: bool = True

    @classmethod
    def default(cls, profile: str = "basic", stress: bool = True, dataset: str | None = None, **overrides) -> "Policy":
        """The shipped policy. ``stress`` adds the ``stress_only`` differences (longer datasets), ``profile="edge"``
        adds the ``edge`` ones. ``dataset`` (``Dataset.key()``) turns on the expected-delta pins when that dataset is
        canonical (pinned in the known-difference list); other datasets are compared without pins.
        ``strict=True`` (the default) is the release-qualification comparator: row identities fail before aggregation."""
        scopes = ["all"] + (["stress_only"] if stress else []) + (["edge"] if profile == "edge" else [])
        return cls(known=known_differences(*scopes), pins=expected_deltas(dataset) if dataset else {}, **overrides)


@dataclass
class Verdict:
    compared: int
    twins: int
    matched: int
    known_divergent: int
    unexpected_rules: list[str]
    diverged: list[str]
    now_matching_but_listed: list[str]
    no_twin: list[str]
    per_rule: dict
    compared_rule_ids: list[str]
    ok: bool
    deltas: dict = field(default_factory=dict)
    pin_violations: list[str] = field(default_factory=list)
    #: rule -> equipment ids both sides skipped for no run proof (pandas SKIPPED_NO_RUN_PROOF, SQL fault_hours NULL)
    no_run_proof: dict = field(default_factory=dict)
    #: "rule/equipment" pairs where one side skipped for no run proof and the other assessed. Always a failure, even
    #: for a known-divergent rule: the known-difference list covers fault-hour deltas, never proof disagreements.
    proof_mismatches: list = field(default_factory=list)
    #: #1723: "rule/equipment: SQL active_hours X h vs pandas active Y h" beyond ``active_tol_h``. A failure since pandas
    #: divides run-proof gated rules by the same proven-on time (it was informational under #1631).
    active_hours_mismatches: list = field(default_factory=list)
    #: #2123: identity/cardinality mismatches collected before dict conversion or equipment-level aggregation.
    row_set_mismatches: list = field(default_factory=list)
    duplicate_identities: list = field(default_factory=list)
    conflicting_rows: list = field(default_factory=list)
    missing_rows: list = field(default_factory=list)
    invented_rows: list = field(default_factory=list)
    unexpected_dimensions: list = field(default_factory=list)

    @property
    def unexpected(self) -> int:
        return len(self.unexpected_rules)

    def summary(self, ok: bool | None = None) -> str:
        """``parity: compared=71 matched=47 known-divergent=24 unexpected=0 -> OK`` (pass ``ok`` to fold in other checks)."""
        flag = self.ok if ok is None else ok
        return (f"parity: compared={self.compared} matched={self.matched} known-divergent={self.known_divergent} "
                f"unexpected={self.unexpected} -> {'OK' if flag else 'FAIL'}")

    def to_dict(self) -> dict:
        return {"compared": self.compared, "matched": self.matched, "known_divergent": self.known_divergent,
                "unexpected": self.unexpected, "unexpected_rules": list(self.unexpected_rules),
                "pin_violations": list(self.pin_violations), "proof_mismatches": list(self.proof_mismatches),
                "active_hours_mismatches": list(self.active_hours_mismatches),
                "row_set_mismatches": list(self.row_set_mismatches),
                "duplicate_identities": list(self.duplicate_identities),
                "conflicting_rows": list(self.conflicting_rows),
                "missing_rows": list(self.missing_rows),
                "invented_rows": list(self.invented_rows),
                "unexpected_dimensions": list(self.unexpected_dimensions),
                "no_twin": list(self.no_twin),
                "ok": self.ok}


def verdict_from_counts(compared: int, twins: int, diverged: Iterable[str], known: Iterable[str]) -> dict:
    """Acceptance verdict for pandas-vs-SQL: fails on any unlisted divergence, a short comparison or zero compared."""
    diverged, known = set(diverged), set(known)
    unexpected = sorted(diverged - known)
    return {"compared": compared, "matched": compared - len(diverged), "known_divergent": len(diverged & known),
            "unexpected": len(unexpected), "unexpected_rules": unexpected,
            "ok": not unexpected and compared >= twins and compared > 0}


#: Timestamp columns that join the identity when present (timeline / analytics sample rows).
_TS_IDENTITY_KEYS = ("timestamp_utc", "ts_epoch", "ts_ms")
_IDENTITY_KEYS = ("equipment_id", "series_id", "sensor_role") + _TS_IDENTITY_KEYS
_OUTPUT_COLUMNS: dict[str, tuple[str, ...]] | None = None
_SWEEP_ROLES: dict[str, tuple[str, ...]] | None = None


def _tuning_output_columns() -> dict[str, tuple[str, ...]]:
    """Rule id -> contract output columns from the shipped tuning catalog."""
    global _OUTPUT_COLUMNS
    if _OUTPUT_COLUMNS is None:
        path = DATA_DIR / "tuning_catalog.json"
        if not path.is_file():
            path = Path(__file__).resolve().parents[2] / "sql" / "fdd" / "tuning_catalog.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        _OUTPUT_COLUMNS = {r["rule_id"]: tuple(r.get("output_columns") or ()) for r in doc["rules"]}
    return _OUTPUT_COLUMNS


def _sweep_assessable_roles() -> dict[str, tuple[str, ...]]:
    global _SWEEP_ROLES
    if _SWEEP_ROLES is None:
        path = DATA_DIR / "sensor_sweep_roles.json"
        _SWEEP_ROLES = {k: tuple(v) for k, v in json.loads(path.read_text(encoding="utf-8")).items()}
    return _SWEEP_ROLES


def rule_output_columns(rule_id: str | None) -> tuple[str, ...] | None:
    """Contract output columns for ``rule_id``, or None when the id is not in the catalog."""
    if not rule_id:
        return None
    return _tuning_output_columns().get(rule_id)


def rule_identity_keys(rule_id: str | None) -> tuple[str, ...]:
    """Identity columns the rule contract allows. Equipment-only rules are ``("equipment_id",)``.

    Unknown ids keep the full identity tuple so unit fixtures that are not catalog rules still key by
    series when those columns are present on the row.
    """
    cols = rule_output_columns(rule_id)
    if cols is None:
        return _IDENTITY_KEYS
    keys = tuple(k for k in _IDENTITY_KEYS if k in cols)
    return keys or ("equipment_id",)


def sql_result_key(row: dict, rule_id: str | None = None) -> tuple:
    """Stable SQL row identity from the rule contract, before dict conversion or aggregation.

    Per-sensor sweeps distinguish series even when two points share a Haystack role (legitimate repeated
    sensor bindings). Equipment-level rules (no ``series_id`` in ``output_columns``) key only by
    ``equipment_id``: an extra ``series_id`` does not split the identity. Timeline / sample rows add
    the timestamp column the row actually carries when that column is in the contract or, for unknown
    rule ids, when it is present on the row.
    """
    cols = rule_output_columns(rule_id)
    if cols is None:
        key = (row.get("equipment_id", ""), row.get("series_id", ""), row.get("sensor_role", ""))
        for ts_key in _TS_IDENTITY_KEYS:
            if ts_key in row:
                return (*key, row.get(ts_key))
        return key
    return tuple(row.get(k, "") for k in rule_identity_keys(rule_id))


def sql_rows_by_equipment(rows: list[dict] | None) -> dict[str, dict]:
    """Rows by equipment; per-sensor rows (``sensor_role``) are aggregated by role, equipment total = worst role.

    Repeated bindings of the same Haystack role on one equipment are legitimate when ``series_id`` differs:
    identity is ``(equipment_id, series_id, sensor_role)``. This helper aggregates *after* identity is
    established (worst hours per role). ``compare()`` rejects duplicate identities before calling it.
    """
    rows = rows or []
    if not any("sensor_role" in row for row in rows):
        return {r["equipment_id"]: r for r in rows}
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row["equipment_id"], []).append(row)
    out = {}
    for equip, group in grouped.items():
        by_role: dict[str, float] = {}
        for row in group:
            role = row.get("sensor_role")
            hours, covered = row.get("fault_hours"), row.get("covered_hours")
            if role is not None and hours is not None and covered is not None and float(covered) > 0:
                by_role[role] = max(float(hours), by_role.get(role, float("-inf")))
        out[equip] = {"equipment_id": equip, "fault_hours": max(by_role.values(), default=None),
                      "sensor_fault_hours": by_role, "sensor_series_rows": group}
    return out


def _cell_differs(v, w) -> bool:
    if v is None or w is None:
        return v is not w
    if isinstance(v, bool) or isinstance(w, bool):
        return v != w
    if isinstance(v, (int, float)) and isinstance(w, (int, float)):
        if not math.isfinite(v) or not math.isfinite(w):
            return True
        return abs(float(v) - float(w)) > 0.0
    return v != w


def _row_values_conflict(a: Mapping, b: Mapping, identity_keys: Iterable[str] | None = None) -> bool:
    """True when two rows share an identity but disagree on any non-identity cell."""
    skip = set(identity_keys if identity_keys is not None else _IDENTITY_KEYS)
    for k in set(a) | set(b):
        if k in skip:
            continue
        if _cell_differs(a.get(k), b.get(k)):
            return True
    return False


#: Catalog rules that omit skip equipment instead of emitting a NULL-hours row. Empty: every
#: catalog skip contract (``SKIPPED_NO_RUN_PROOF``) is a physical row. Compatibility uses
#: ``Policy(strict=False)`` or a rule id with no catalog contract.
NO_ROW_CONTRACTS: frozenset[str] = frozenset()


def catalog_requires_physical_row(rule_id: str | None) -> bool:
    """True when an equipment-only catalog rule must emit a SQL row for every pandas-ref identity.

    Per-sensor sweeps (``series_id`` in ``output_columns``) enumerate bindings instead: an
    equipment with no assessable sensor must not be required as a fabricated series row.
    """
    if not rule_id or rule_id in NO_ROW_CONTRACTS:
        return False
    cols = rule_output_columns(rule_id)
    if cols is None:
        return False
    return "series_id" not in cols


def timeline_row_key(row: dict, rule: str = "") -> tuple:
    """Timeline sample identity from the rule contract plus timestamp.

    Equipment-only rules (FC1) drop ``series_id`` so two unconfirmed rows at the same
    timestamp cannot hide behind an extra series key. Per-sensor sweeps keep ``series_id``.
    """
    subject = timeline_subject_key(row, rule)
    _ts_key, ts_val = _timeline_timestamp(row)
    return (*subject, ts_val)


def timeline_subject_key(row: Mapping, rule: str = "") -> tuple:
    """Declared-population key for a lane or summary row (false lanes included)."""
    equip = row.get("equipment_id", "") or ""
    if "series_id" in rule_identity_keys(rule) or rule_output_columns(rule) is None:
        return (equip, row.get("series_id", "") or "")
    return (equip,)


def _timeline_timestamp(row: Mapping) -> tuple[str | None, object]:
    for k in _TS_IDENTITY_KEYS:
        if k in row:
            return k, row.get(k)
    return None, None


def inspect_timeline_rows(rows: Iterable[Mapping] | None, rule: str = "", *,
                          declared_subjects: Iterable[tuple] | None = None,
                          required_subjects: Iterable[tuple] | None = None) -> list[str]:
    """Duplicate identities, blank timestamps, and invented/missing subjects on a fault lane.

    ``declared_subjects`` is the summary population: a lane row (including
    ``confirmed=False``) whose subject is not in it is invented. ``required_subjects``
    is the subset that must appear on the lane (summary rows with a non-null
    ``fault_hours``). Skip-shaped summary rows (NULL hours, no timeline) stay allowed.
    """
    prefix = f"{rule}: " if rule else ""
    seen: dict[tuple, Mapping] = {}
    out: list[str] = []
    id_keys = ("equipment_id", "series_id") + _TS_IDENTITY_KEYS
    subjects: set[tuple] = set()
    declared = set(declared_subjects) if declared_subjects is not None else None
    required = set(required_subjects) if required_subjects is not None else None
    for row in rows or []:
        ts_key, ts_val = _timeline_timestamp(row)
        if ts_key is None or ts_val is None or (isinstance(ts_val, str) and not ts_val.strip()):
            out.append(f"{prefix}timeline row missing timestamp identity {sql_result_key(dict(row), rule)!r}")
            continue
        subject = timeline_subject_key(row, rule)
        if not (row.get("equipment_id") or ""):
            out.append(f"{prefix}blank equipment_id identity")
        subjects.add(subject)
        if declared is not None and subject not in declared:
            out.append(f"{prefix}invented timeline subject {subject!r}")
        key = timeline_row_key(dict(row), rule)
        if key in seen:
            kind = "conflicting duplicate" if _row_values_conflict(seen[key], row, id_keys) else "duplicate"
            out.append(f"{prefix}{kind} timeline identity {key!r}")
        else:
            seen[key] = row
    if required is not None:
        for subject in sorted(required - subjects, key=repr):
            out.append(f"{prefix}missing timeline subject {subject!r}")
    return out


def timeline_parity_failures(rule: str, timeline_rows: Iterable[Mapping] | None,
                             summary_rows: Iterable[Mapping] | None = None, *,
                             abs_tol_h: float = 1e-6) -> list[str]:
    """Identity failures on a fault lane, then SUM(held_seconds WHERE confirmed) vs summary ``fault_hours``.

    All lane identities (including ``confirmed=False``) are checked against the declared summary
    population *before* summing. Invented subjects, blank timestamps, and missing expected
    subjects fail. The release comparison (``tests/parity/test_timeline_matches_total.py``) and
    ``compare(..., timelines=)`` both go through this helper. Iterables are materialized once.
    """
    timeline = list(timeline_rows or [])
    summary = None if summary_rows is None else list(summary_rows)
    declared = required = None
    if summary is not None:
        declared = {timeline_subject_key(r, rule) for r in summary}
        required = {timeline_subject_key(r, rule) for r in summary
                    if r.get("fault_hours") is not None}
    bad = inspect_timeline_rows(timeline, rule, declared_subjects=declared,
                                required_subjects=required)
    if summary is None:
        return bad
    lane: dict[tuple, float] = {}
    for row in timeline:
        key = timeline_subject_key(row, rule)
        if row.get("confirmed"):
            held = row.get("held_seconds") or 0
            try:
                x = float(held)
            except (TypeError, ValueError):
                bad.append(f"{rule} {key}: nonfinite held_seconds")
                continue
            if not math.isfinite(x):
                bad.append(f"{rule} {key}: nonfinite held_seconds")
                continue
            lane[key] = lane.get(key, 0.0) + x / 3600.0
    reported = {timeline_subject_key(r, rule): r.get("fault_hours") for r in summary}
    for key in set(lane) | set(reported):
        if key not in reported:
            bad.append(f"{rule} {key}: invented timeline subject (no summary row)")
            continue
        hours = reported[key]
        got = lane.get(key, 0.0)
        if hours is None:
            hours = 0.0
        if abs(got - float(hours)) > abs_tol_h:
            bad.append(f"{rule} {key}: timeline {got:.4f} h vs fault_hours {float(hours):.4f} h")
    return bad


def expected_identities_from_bindings(bindings: Iterable[Mapping], rule_id: str) -> set[tuple]:
    """Authoritative identity tuples from a binding/fixture list for one rule, before reduction."""
    return {sql_result_key(dict(b), rule_id) for b in bindings}


def expected_identities_from_dataset(ds) -> dict[str, set[tuple]]:
    """Per-sensor expected identities from ``dataset.series``, filtered to each sweep's assessable roles.

    Equipment-only catalog rules are not listed here: their expected physical row is every
    pandas-ref equipment, required by the skip-row contract in :func:`inspect_sql_identities`
    (``catalog_requires_physical_row``). Pass the result to ``compare(..., expected_identities=)``.
    """
    series = list(getattr(ds, "series", None) or [])
    if not series:
        return {}
    out: dict[str, set[tuple]] = {}
    for rule, roles in _sweep_assessable_roles().items():
        allowed = set(roles)
        bindings = [{"equipment_id": s["equipment_id"], "series_id": s["series_id"],
                     "sensor_role": s.get("sensor_role", s.get("role", ""))}
                    for s in series if s.get("role", s.get("sensor_role")) in allowed]
        if bindings:
            out[rule] = expected_identities_from_bindings(bindings, rule)
    return out


def rule_matches(per: dict, policy: Policy | None = None) -> bool:
    """True when every equipment of one compared rule agrees within the policy tolerance."""
    policy = policy or Policy()
    for v in per.values():
        if str(v.get("status") or "").upper().startswith("ERROR"):
            return False                      # the reference itself failed: never a match
        if not _finite(v.get("sql")) or (v.get("pandas") is not None and not _finite(v["pandas"])):
            return False
        for side in ("sql_sensor_fault_hours", "pandas_sensor_fault_hours"):
            if any(not _finite(x) for x in (v.get(side) or {}).values()):
                return False
        sql_roles = v.get("sql_sensor_fault_hours")
        pandas_roles = v.get("pandas_sensor_fault_hours")
        if sql_roles is not None or pandas_roles is not None:
            if sql_roles is None or pandas_roles is None or set(sql_roles) != set(pandas_roles):
                return False
            if any(abs(float(sql_roles[r]) - float(pandas_roles[r])) >
                   policy.sensor_abs_tol_h + policy.sensor_rel_tol * abs(float(sql_roles[r])) for r in sql_roles):
                return False
        p = v["pandas"]
        if p is None:
            if v["sql"] > policy.abs_tol_h:
                return False
            continue
        tol = (policy.sensor_abs_tol_h + policy.sensor_rel_tol * abs(float(v["sql"]))
               if "sql_sensor_fault_hours" in v else policy.abs_tol_h)
        if abs(p - v["sql"]) > tol:
            return False
    return True


def rule_delta(per: dict) -> float:
    """L1 distance in fault hours between SQL and pandas over the equipment of one compared rule (a skipped pandas
    side, ``None``, counts as 0 h)."""
    return sum(abs(float(v["sql"]) - (0.0 if v["pandas"] is None else float(v["pandas"]))) for v in per.values())


def pin_violations(per_rule: Mapping[str, dict], known: Iterable[str], pins: Mapping[str, Mapping[str, float]]) -> list[str]:
    """Known rules whose observed delta is outside the pinned band, or that have no pin on a pinned dataset."""
    bad = []
    for rule in sorted(set(known)):
        pin = pins.get(rule)
        if pin is None:
            bad.append(f"{rule}: no expected delta pinned for this dataset")
        elif rule not in per_rule:
            bad.append(f"{rule}: pinned {pin['hours']} h but the rule was not compared")
        else:
            got = rule_delta(per_rule[rule])
            if not math.isfinite(got) or abs(got - float(pin["hours"])) > float(pin["tol"]):
                bad.append(f"{rule}: delta {got:.4f} h, pinned {float(pin['hours']):.4f} +/- {float(pin['tol']):.4f} h")
    return bad


#: pandas statuses that mean the twin assessed the equipment (it has fault hours, possibly 0).
ASSESSED_STATUSES = ("FAULT", "PASS")
#: pandas statuses that mean it did not assess (no data, no proof, missing roles, off, error).
NOT_ASSESSED_STATUSES = ("NOT_ASSESSED", "SKIPPED", "INSUFFICIENT_DATA", "ERROR")


def pandas_assessed(status) -> bool:
    """True when the pandas twin assessed the equipment (FAULT or PASS). One definition for every check in compare().

    An empty status is not assessed. A status in neither list raises, so a new status gets an explicit decision here
    instead of silently counting as a skip.
    """
    s = str(status or "")
    if s.startswith(ASSESSED_STATUSES):
        return True
    if not s or s.startswith(NOT_ASSESSED_STATUSES):
        return False
    raise ValueError(f"unknown pandas status {s!r}: classify it in open_fdd.parity.policy (ASSESSED_STATUSES or NOT_ASSESSED_STATUSES)")


def _blank_identity(row: Mapping, keys: tuple[str, ...]) -> str | None:
    """Return the first required identity column that is missing or blank."""
    for k in keys:
        if k == "equipment_id" or k in _TS_IDENTITY_KEYS:
            val = row.get(k, "")
            if val is None or (isinstance(val, str) and not val.strip()):
                return k
            continue
        val = row.get(k, "")
        if val is None or (isinstance(val, str) and not str(val).strip()):
            return k
    return None


def inspect_sql_identities(sql_rows: Mapping[str, list[dict] | None] | None,
                           ref_rows: Mapping[str, Mapping[str, dict]] | None,
                           expected_identities: Mapping[str, Iterable[tuple]] | None = None) -> dict[str, list[str]]:
    """Validate SQL row identities against the contract and pandas reference *before* aggregation.

    Returns ``duplicate_identities``, ``conflicting_rows``, ``missing_rows``, ``invented_rows``,
    ``unexpected_dimensions``. Repeated sensor bindings (same equipment + Haystack role, distinct
    ``series_id``) are not duplicates. When ``expected_identities`` is passed (bindings/fixture), that
    set is the expected physical population and is compared before reduction. Catalog skip
    contracts still require a SQL row (``SKIPPED_NO_RUN_PROOF`` with NULL hours is not absence).
    Assessed full-release rows that declare ``covered_hours`` must include that column (UTIL-*
    may omit or NULL it). Hours-only compatibility fixtures are not full release output.
    ``NOT_ASSESSED*`` metric equipment may omit a SQL row; ``SKIPPED*`` skip contracts on
    equipment-only rules still require the physical NULL-hours row.
    """
    sql_rows = sql_rows or {}
    ref_rows = ref_rows or {}
    expected = {rule: set(keys) for rule, keys in (expected_identities or {}).items()}
    duplicate_identities: list[str] = []
    conflicting_rows: list[str] = []
    missing_rows: list[str] = []
    invented_rows: list[str] = []
    unexpected_dimensions: list[str] = []
    for rule, rows in sql_rows.items():
        contract = rule_output_columns(rule)
        id_keys = rule_identity_keys(rule)
        seen: dict[tuple, dict] = {}
        sql_keys: set[tuple] = set()
        for row in rows or []:
            if contract is not None:
                extra = [k for k in _IDENTITY_KEYS if k != "equipment_id" and k in row and k not in contract]
                if extra:
                    unexpected_dimensions.append(
                        f"{rule}/{row.get('equipment_id', '')}: unexpected dimension {extra} on equipment-only output"
                        if "series_id" not in contract else
                        f"{rule}/{row.get('equipment_id', '')}: unexpected dimension {extra}")
            blank = _blank_identity(row, id_keys) if contract is not None else None
            if blank:
                missing_rows.append(f"{rule}/{row.get('equipment_id', '')}: blank {blank} identity")
            equip = row.get("equipment_id", "")
            ref = (ref_rows.get(rule) or {}).get(equip) or {}
            declares_covered = contract is None or "covered_hours" in contract
            if (pandas_assessed(ref.get("status")) and declares_covered
                    and _full_release_output(row, rule)
                    and "covered_hours" not in row
                    and not _nullable_covered_hours(rule)):
                missing_rows.append(f"{_sql_row_label(rule, row)}: missing covered_hours column")
            key = sql_result_key(row, rule)
            sql_keys.add(key)
            if key in seen:
                if _row_values_conflict(seen[key], row, id_keys):
                    conflicting_rows.append(f"{rule}: conflicting duplicate identity {key!r}")
                else:
                    duplicate_identities.append(f"{rule}: duplicate identity {key!r}")
            else:
                seen[key] = row
        if rule in expected:
            for key in sorted(expected[rule] - sql_keys, key=repr):
                missing_rows.append(f"{rule}: missing identity {key!r}")
            for key in sorted(sql_keys - expected[rule], key=repr):
                invented_rows.append(f"{rule}: invented identity {key!r}")
        if rule not in ref_rows:
            invented_rows.append(f"{rule}: unexpected rule id")
            continue
        ref_equips = set(ref_rows[rule])
        sql_equips = {row.get("equipment_id", "") for row in (rows or [])}
        for equip in sorted(sql_equips - ref_equips):
            invented_rows.append(f"{rule}/{equip}: invented SQL row")
    for rule, ref_by_equip in ref_rows.items():
        sql_equips = {row.get("equipment_id", "") for row in (sql_rows.get(rule) or [])}
        for equip, ref in ref_by_equip.items():
            if equip in sql_equips:
                continue
            status = str(ref.get("status") or "")
            if pandas_assessed(status):
                missing_rows.append(f"{rule}/{equip}: missing SQL row")
            elif catalog_requires_physical_row(rule) and status.startswith("SKIPPED"):
                missing_rows.append(f"{rule}/{equip}: missing SQL row")
    return {"duplicate_identities": duplicate_identities, "conflicting_rows": conflicting_rows,
            "missing_rows": missing_rows, "invented_rows": invented_rows,
            "unexpected_dimensions": unexpected_dimensions}


def structural_failures(verdict: Verdict) -> list[str]:
    """Row-set, proof, and active-hours mismatches. Threshold-tie pin_violations are not structural."""
    return (list(verdict.row_set_mismatches) + list(verdict.proof_mismatches)
            + list(verdict.active_hours_mismatches))


def native_timescale_pandas_ok(ref: Verdict, ts: Verdict, threshold_tie_lines: Iterable[str]) -> tuple[bool, dict]:
    """Native-unit Timescale may differ from the SI pandas verdict on threshold-tie pin_violations only.

    Structural failures (missing/invented/duplicate/conflicting rows, proof mismatches, active-hours
    mismatches) always fail. A threshold-tie pin_violation cannot mask them.
    """
    tie_rules = {t.split(":")[0].split(".")[0] for t in threshold_tie_lines}
    pin_ties = [p for p in ts.pin_violations if p.split(":")[0] in tie_rules]
    untied = [p for p in ts.pin_violations if p.split(":")[0] not in tie_rules]
    keys = ("compared", "matched", "known_divergent", "unexpected", "unexpected_rules")
    ref_d, ts_d = ref.to_dict(), ts.to_dict()
    same_counts = all(ts_d[k] == ref_d[k] for k in keys)
    structural = structural_failures(ts)
    return same_counts and not untied and not structural, {
        "pin_violations_threshold_ties": pin_ties,
        "pin_violations_untied": untied,
        "same_verdict_counts": same_counts,
        "structural_failures": structural,
    }


def _fold_timeline_identities(identity: dict[str, list[str]],
                              timelines: Mapping[str, Iterable[Mapping] | None] | None,
                              sql_rows: Mapping[str, list[dict] | None] | None = None) -> None:
    """Append fault-lane identity failures into the same diagnostic lists ``compare`` serializes."""
    if not timelines:
        return
    sql_rows = sql_rows or {}
    for rule, rows in timelines.items():
        summary = sql_rows.get(rule)
        if summary is None:
            summary = []
        for line in timeline_parity_failures(rule, rows, summary):
            if "conflicting" in line:
                identity["conflicting_rows"].append(line)
            elif "duplicate" in line:
                identity["duplicate_identities"].append(line)
            elif "invented" in line:
                identity["invented_rows"].append(line)
            else:
                identity["missing_rows"].append(line)


def compare(sql_rows: Mapping[str, list[dict]], ref_rows: Mapping[str, Mapping[str, dict]],
            policy: Policy | None = None, *,
            expected_identities: Mapping[str, Iterable[tuple]] | None = None,
            timelines: Mapping[str, Iterable[Mapping] | None] | None = None) -> Verdict:
    """Compare engine rows with the pandas reference under ``policy`` (default: ``Policy.default()``).

    Row identities follow the rule contract and are inspected on the raw engine lists *before*
    ``sql_rows_by_equipment`` converts them to a dict or aggregates per-sensor series.
    Declared assessed columns (including ``covered_hours``) are required on full-release
    rows in that same pass; hours-only fixtures stay compatibility. ``expected_identities``
    is the authoritative binding/fixture set (equipment rows and per-sensor series,
    compared before reduction). ``timelines`` runs :func:`timeline_parity_failures`
    against the SQL summary population. Under ``policy.strict`` (the default) those
    mismatches fail the verdict even when last-write-wins aggregation would have matched
    pandas hours.
    """
    from open_fdd.parity.metric_ids import normalize_sql_rows_for_compare

    policy = policy or Policy.default()
    normalized = {rule: normalize_sql_rows_for_compare(rule, sql_rows.get(rule) if sql_rows else None)
                  for rule in set(sql_rows or ()) | set(ref_rows or ())}
    identity = inspect_sql_identities(normalized, ref_rows, expected_identities)
    _fold_timeline_identities(identity, timelines, normalized)
    row_set = (identity["duplicate_identities"] + identity["conflicting_rows"]
               + identity["missing_rows"] + identity["invented_rows"]
               + identity["unexpected_dimensions"])
    per_rule: dict[str, dict] = {}
    agreed: dict[str, list[str]] = {}
    proof_mismatches: list[str] = []
    active_mismatches: list[str] = []
    for rule, rows in normalized.items():
        ref_by = ref_rows.get(rule) or {}
        for row in rows or []:
            ref = ref_by.get(row.get("equipment_id", "")) or {}
            if pandas_assessed(ref.get("status")):
                active_mismatches.extend(_coverage_problems(rule, row, policy.abs_tol_h))
    for rule, ref_by_equip in ref_rows.items():
        sql = sql_rows_by_equipment(normalized.get(rule))
        per: dict[str, dict] = {}
        for equip, ref in ref_by_equip.items():
            row = sql.get(equip)
            no_proof = str(ref.get("status") or "") == "SKIPPED_NO_RUN_PROOF"
            if no_proof:
                # #1608: no run proof is SKIPPED on BOTH sides. A SQL row that still reports hours is a divergence.
                # Catalog skip contracts still require the physical NULL-hours row; absence is not agreement
                # under strict qualification. Unknown ids and ``strict=False`` keep the no-row compatibility path.
                if row is None:
                    if not (policy.strict and catalog_requires_physical_row(rule)):
                        agreed.setdefault(rule, []).append(equip)
                    continue
                if row.get("fault_hours") is None:
                    agreed.setdefault(rule, []).append(equip)
                    continue
                per[equip] = {"sql": float("nan"), "pandas": None, "status": ref.get("status")}   # never finite: no match
                proof_mismatches.append(f"{rule}/{equip}: pandas skipped for no run proof, SQL assessed")
                continue
            # #1670: a rule that reports its own assessment must agree on whether it assessed at all
            ref_status = str(ref.get("status") or "")
            if row is not None and "assessment" in row:
                sql_assessed = row.get("assessment") == "assessed"
                if sql_assessed and ref_status.startswith("NOT_ASSESSED"):
                    per[equip] = {"sql": float("nan"), "pandas": None, "status": ref_status}
                    proof_mismatches.append(f"{rule}/{equip}: pandas not assessed, SQL assessed")
                    continue
                if not sql_assessed and pandas_assessed(ref_status):
                    per[equip] = {"sql": float("nan"), "pandas": ref.get("pandas"), "status": ref_status}
                    proof_mismatches.append(f"{rule}/{equip}: SQL {row.get('assessment')}, pandas assessed")
                    continue
            if ref_status == "SKIPPED_EQUIPMENT_OFF":
                # #2123/#2124: never treat a confirmed-off fan as assessed, a measured %, or active time.
                if row is None:
                    per[equip] = {"sql": float("nan"), "pandas": None, "status": ref_status}
                    proof_mismatches.append(f"{rule}/{equip}: pandas {ref_status}, SQL returned no row")
                    continue
                if row.get("assessment") == "assessed":
                    per[equip] = {"sql": float("nan"), "pandas": None, "status": ref_status}
                    proof_mismatches.append(
                        f"{rule}/{equip}: pandas {ref_status}, SQL assessment {row.get('assessment')}")
                    continue
                if row.get("fault_pct") is not None:
                    per[equip] = {"sql": float("nan"), "pandas": None, "status": ref_status}
                    proof_mismatches.append(
                        f"{rule}/{equip}: pandas {ref_status}, SQL fault_pct {row.get('fault_pct')}")
                    continue
                active_h = row.get("active_hours")
                active_why = _hours_problem(active_h)
                if active_why and active_h is not None:
                    per[equip] = {"sql": float("nan"), "pandas": None, "status": ref_status}
                    proof_mismatches.append(
                        f"{rule}/{equip}: pandas {ref_status}, SQL active_hours {active_why}")
                    continue
                if active_h is not None and float(active_h) > policy.abs_tol_h:
                    per[equip] = {"sql": float("nan"), "pandas": None, "status": ref_status}
                    proof_mismatches.append(
                        f"{rule}/{equip}: pandas {ref_status}, SQL active_hours {float(active_h):.4f}")
                    continue
                if row.get("fault_hours") is not None:
                    per[equip] = {"sql": float("nan"), "pandas": None, "status": ref_status}
                    proof_mismatches.append(
                        f"{rule}/{equip}: pandas {ref_status}, SQL fault_hours {row.get('fault_hours')}")
                    continue
                agreed.setdefault(rule, []).append(equip)
                continue
            # sensor aggregates included: a null-hours, zero-coverage SQL row is SQL's skip
            if (row is not None and row.get("fault_hours") is None and "covered_hours" in row
                    and not row.get("covered_hours") and pandas_assessed(ref.get("status"))):
                # SQL SKIPPED (no proof) but pandas assessed the equipment: a divergence
                per[equip] = {"sql": float("nan"), "pandas": ref.get("pandas"), "status": ref.get("status")}
                proof_mismatches.append(f"{rule}/{equip}: SQL skipped, pandas assessed")
                continue
            if row is None or row.get("fault_hours") is None:
                if pandas_assessed(ref_status):
                    # #1890: pandas assessed the equipment but SQL dropped it (a lost join, a filter too narrow). Not a
                    # skip: a rule whose SQL loses an equipment must not pass because other equipment produced rows.
                    why = "SQL returned no row" if row is None else "SQL fault_hours NULL"
                    per[equip] = {"sql": float("nan"), "pandas": ref.get("pandas"), "status": ref_status}
                    proof_mismatches.append(f"{rule}/{equip}: pandas {ref_status}, {why}")
                elif str(ref_status).upper().startswith("ERROR"):
                    # pandas ERROR is a failed reference. It is not SQL-NULL agreement; rule_matches never sees
                    # agreed-only equipment. Identity/denominator checks stay on #2131.
                    why = "SQL returned no row" if row is None else "SQL fault_hours NULL"
                    per[equip] = {"sql": float("nan"), "pandas": None, "status": ref_status}
                    proof_mismatches.append(f"{rule}/{equip}: pandas {ref_status}, {why}")
                elif row is not None:
                    # #2124: SQL returned NULL hours and pandas is unassessed (NOT_ASSESSED* / SKIPPED*): both
                    # unknown, not a healthy 0. A missing SQL row is still a short comparison (require_all_twins).
                    agreed.setdefault(rule, []).append(equip)
                continue
            if ref_status and not pandas_assessed(ref_status):
                if (policy.strict and rule == "SCHED-MOTOR-OFFHRS"
                        and ref_status.startswith("SKIPPED_MISSING_ROLES")
                        and row.get("fault_hours") is not None):
                    per[equip] = {"sql": float("nan"), "pandas": None, "status": ref_status}
                    proof_mismatches.append(
                        f"{rule}/{equip}: pandas {ref_status}, SQL fault_hours {row.get('fault_hours')}")
                    continue
                hours = float(row["fault_hours"])
                covered = row.get("covered_hours")
                sql_looks_assessed = hours > policy.abs_tol_h
                if ref_status.startswith("SKIPPED_MISSING_ROLES"):
                    sql_looks_assessed = sql_looks_assessed or (
                        covered is not None and float(covered) > 0
                    )
                # Metrics use NOT_ASSESSED*: SQL 0.0 is a measured zero, not a skip.
                # SKIPPED_EQUIPMENT_OFF is handled above (NULL fault_hours, zero active_hours).
                # SKIPPED_MISSING_ROLES with SQL 0 and no coverage is not a covered PASS.
                if ref_status.startswith("NOT_ASSESSED") or sql_looks_assessed:
                    per[equip] = {"sql": float("nan"), "pandas": None, "status": ref_status}
                    proof_mismatches.append(f"{rule}/{equip}: pandas {ref_status}, SQL assessed")
                    continue
            item = {"sql": float(row["fault_hours"]), "pandas": ref.get("pandas"), "status": ref.get("status")}
            # Assessed catalog denominators must be finite and non-negative before subtracting.
            # #2124 skip/unassessed hours already returned above; this path is pandas-assessed.
            # ``active_hours`` is required only when pandas has a denominator to compare.
            # ``covered_hours`` (including fault/active subsets) is checked on raw rows
            # before reduction so per-sensor coverage cannot be dropped by role max.
            cols = rule_output_columns(rule)
            declared = None if cols is None else set(cols)
            pandas_has_active = ref.get("active_samples") is not None or ref.get("active_hours") is not None
            if pandas_assessed(ref_status) and pandas_has_active and (
                    declared is None or "active_hours" in declared):
                why = _hours_field_problem(row, "active_hours")
                if why:
                    active_mismatches.append(f"{rule}/{equip}: SQL active_hours {why}")
                elif ref.get("pandas") is not None:
                    sa = float(row["active_hours"])
                    pa = (float(ref["active_hours"]) if ref.get("active_hours") is not None
                          else float(ref["active_samples"]) * policy.poll_seconds / 3600.0)
                    item["sql_active_hours"], item["pandas_active_hours"] = sa, pa
                    if abs(sa - pa) > policy.active_tol_h:
                        active_mismatches.append(
                            f"{rule}/{equip}: SQL active_hours {sa:.2f} h vs pandas active {pa:.2f} h")
            if "sensor_fault_hours" in row:
                item["sql_sensor_fault_hours"] = row["sensor_fault_hours"]
                item["pandas_sensor_fault_hours"] = ref.get("pandas_sensor_fault_hours") or {}
                item["pandas_sensor_silence_hours"] = ref.get("pandas_sensor_silence_hours") or {}
            per[equip] = item
        if per:
            per_rule[rule] = per
    # a rule whose every equipment agrees on "no run proof" was compared and matched (unknown hours stay unknown)
    fully_skipped = [r for r in agreed if r not in per_rule]
    diverged = sorted(r for r, per in per_rule.items() if not rule_matches(per, policy))
    violations = pin_violations(per_rule, policy.known, policy.pins) if policy.pins else []
    v = verdict_from_counts(len(per_rule) + len(fully_skipped), len(ref_rows) if policy.require_all_twins else 0,
                            diverged, policy.known)
    compared_rules = sorted(list(per_rule.keys()) + fully_skipped)
    strict_fail = bool(policy.strict and row_set)
    return Verdict(
        compared=v["compared"], twins=len(ref_rows), matched=v["matched"], known_divergent=v["known_divergent"],
        unexpected_rules=v["unexpected_rules"], diverged=diverged,
        now_matching_but_listed=sorted(r for r in policy.known if r in per_rule and r not in diverged),
        no_twin=sorted(r for r in sql_rows if r not in ref_rows), per_rule=per_rule,
        compared_rule_ids=compared_rules,
        ok=v["ok"] and not violations and not proof_mismatches and not active_mismatches and not strict_fail,
        deltas={r: rule_delta(per) for r, per in per_rule.items() if r in policy.known}, pin_violations=violations,
        no_run_proof=agreed, proof_mismatches=proof_mismatches, active_hours_mismatches=sorted(active_mismatches),
        row_set_mismatches=row_set, duplicate_identities=identity["duplicate_identities"],
        conflicting_rows=identity["conflicting_rows"], missing_rows=identity["missing_rows"],
        invented_rows=identity["invented_rows"],
        unexpected_dimensions=identity["unexpected_dimensions"])
