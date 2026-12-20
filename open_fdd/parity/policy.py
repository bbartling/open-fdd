"""The one compare policy: tolerance, fail on zero comparisons, fail on unexpected divergence, one-line verdict.

``compare(sql_rows, ref_rows, policy)`` takes

* ``sql_rows``: ``{rule_id: [row, ...]}`` as an engine adapter returns it (the contract output columns of the rule,
  e.g. ``equipment_id``, ``fault_hours``; per-sensor sweep rules also ``series_id``, ``sensor_role``, ``covered_hours``);
* ``ref_rows``: ``{rule_id: {equipment_id: {"pandas": hours | None, "status": str, ...}}}`` from ``reference()``.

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

    ``strict`` (default True): release-qualification mode. Row identities are validated *before* dict conversion
    or equipment-level aggregation. Missing, invented, duplicate, and conflicting rows fail the verdict. Set
    ``strict=False`` only for diagnostic subsets; qualification always uses the default.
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


def sql_result_key(row: dict) -> tuple:
    """Stable SQL row identity: equipment, physical series, sensor role, and timestamp when present.

    Per-sensor sweeps distinguish series even when two points share a Haystack role (legitimate repeated
    sensor bindings). Equipment-level rules use ``(equipment_id, '', '')``. Timeline / sample rows add
    the timestamp column the row actually carries (``timestamp_utc``, ``ts_epoch``, or ``ts_ms``).
    """
    key = (row.get("equipment_id", ""), row.get("series_id", ""), row.get("sensor_role", ""))
    for ts_key in _TS_IDENTITY_KEYS:
        if ts_key in row:
            return (*key, row.get(ts_key))
    return key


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


def _row_values_conflict(a: Mapping, b: Mapping) -> bool:
    """True when two rows share an identity but disagree on any non-identity cell."""
    for k in set(a) | set(b):
        if k in _IDENTITY_KEYS:
            continue
        if _cell_differs(a.get(k), b.get(k)):
            return True
    return False


def timeline_row_key(row: dict) -> tuple:
    """Timeline sample identity: equipment, series (sweeps), and the sample timestamp."""
    return (row.get("equipment_id", ""), row.get("series_id", ""),
            row.get("ts_epoch", row.get("ts_ms", row.get("timestamp_utc", ""))))


def inspect_timeline_rows(rows: Iterable[Mapping] | None, rule: str = "") -> list[str]:
    """Duplicate (equipment, series, timestamp) identities on a fault-lane SQL result."""
    prefix = f"{rule}: " if rule else ""
    seen: dict[tuple, Mapping] = {}
    out: list[str] = []
    for row in rows or []:
        if "ts_epoch" not in row and "ts_ms" not in row and "timestamp_utc" not in row:
            out.append(f"{prefix}timeline row missing timestamp identity {sql_result_key(dict(row))!r}")
            continue
        key = timeline_row_key(dict(row))
        if key in seen:
            kind = "conflicting duplicate" if _row_values_conflict(seen[key], row) else "duplicate"
            out.append(f"{prefix}{kind} timeline identity {key!r}")
        else:
            seen[key] = row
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


def inspect_sql_identities(sql_rows: Mapping[str, list[dict] | None] | None,
                           ref_rows: Mapping[str, Mapping[str, dict]] | None) -> dict[str, list[str]]:
    """Validate SQL row identities against the pandas reference *before* dict conversion or aggregation.

    Returns four lists: ``duplicate_identities``, ``conflicting_rows``, ``missing_rows``, ``invented_rows``.
    Repeated sensor bindings (same equipment + Haystack role, distinct ``series_id``) are not duplicates.
    """
    sql_rows = sql_rows or {}
    ref_rows = ref_rows or {}
    duplicate_identities: list[str] = []
    conflicting_rows: list[str] = []
    missing_rows: list[str] = []
    invented_rows: list[str] = []
    for rule, rows in sql_rows.items():
        seen: dict[tuple, dict] = {}
        for row in rows or []:
            key = sql_result_key(row)
            if key in seen:
                if _row_values_conflict(seen[key], row):
                    conflicting_rows.append(f"{rule}: conflicting duplicate identity {key!r}")
                else:
                    duplicate_identities.append(f"{rule}: duplicate identity {key!r}")
            else:
                seen[key] = row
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
            if pandas_assessed(ref.get("status")) and equip not in sql_equips:
                missing_rows.append(f"{rule}/{equip}: missing SQL row")
    return {"duplicate_identities": duplicate_identities, "conflicting_rows": conflicting_rows,
            "missing_rows": missing_rows, "invented_rows": invented_rows}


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


def compare(sql_rows: Mapping[str, list[dict]], ref_rows: Mapping[str, Mapping[str, dict]],
            policy: Policy | None = None) -> Verdict:
    """Compare engine rows with the pandas reference under ``policy`` (default: ``Policy.default()``).

    Row identities are inspected on the raw engine lists *before* ``sql_rows_by_equipment`` converts them
    to a dict or aggregates per-sensor series. Under ``policy.strict`` (the default) those mismatches fail
    the verdict even when last-write-wins aggregation would have matched pandas hours.
    """
    from open_fdd.parity.metric_ids import normalize_sql_rows_for_compare

    policy = policy or Policy.default()
    normalized = {rule: normalize_sql_rows_for_compare(rule, sql_rows.get(rule) if sql_rows else None)
                  for rule in set(sql_rows or ()) | set(ref_rows or ())}
    identity = inspect_sql_identities(normalized, ref_rows)
    row_set = (identity["duplicate_identities"] + identity["conflicting_rows"]
               + identity["missing_rows"] + identity["invented_rows"])
    per_rule: dict[str, dict] = {}
    agreed: dict[str, list[str]] = {}
    proof_mismatches: list[str] = []
    active_mismatches: list[str] = []
    for rule, ref_by_equip in ref_rows.items():
        sql = sql_rows_by_equipment(normalized.get(rule))
        per: dict[str, dict] = {}
        for equip, ref in ref_by_equip.items():
            row = sql.get(equip)
            no_proof = str(ref.get("status") or "") == "SKIPPED_NO_RUN_PROOF"
            if no_proof:
                # #1608: no run proof is SKIPPED on BOTH sides. A SQL row that still reports hours is a divergence.
                if row is None or row.get("fault_hours") is None:
                    agreed.setdefault(rule, []).append(equip)
                else:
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
                hours = float(row["fault_hours"])
                covered = row.get("covered_hours")
                sql_looks_assessed = hours > policy.abs_tol_h
                if ref_status.startswith("SKIPPED_MISSING_ROLES"):
                    sql_looks_assessed = sql_looks_assessed or (
                        covered is not None and float(covered) > 0
                    )
                # Metrics use NOT_ASSESSED*: SQL 0.0 is a measured zero, not a skip.
                # SKIPPED_EQUIPMENT_OFF with SQL 0 h is the off encoding (coverage may be > 0).
                # SKIPPED_MISSING_ROLES with SQL 0 and no coverage is not a covered PASS.
                if ref_status.startswith("NOT_ASSESSED") or sql_looks_assessed:
                    per[equip] = {"sql": float("nan"), "pandas": None, "status": ref_status}
                    proof_mismatches.append(f"{rule}/{equip}: pandas {ref_status}, SQL assessed")
                    continue
            item = {"sql": float(row["fault_hours"]), "pandas": ref.get("pandas"), "status": ref.get("status")}
            # #1723: compare denominators only where pandas assessed the rule (a pandas SKIPPED has no denominator).
            # None/NaN active_hours and negative covered_hours are #2131 (strict comparator); do not fold them in here.
            if row.get("active_hours") is not None and ref.get("active_samples") is not None and ref.get("pandas") is not None:
                sa = float(row["active_hours"])
                pa = (float(ref["active_hours"]) if ref.get("active_hours") is not None
                      else float(ref["active_samples"]) * policy.poll_seconds / 3600.0)
                item["sql_active_hours"], item["pandas_active_hours"] = sa, pa
                if abs(sa - pa) > policy.active_tol_h:
                    active_mismatches.append(f"{rule}/{equip}: SQL active_hours {sa:.2f} h vs pandas active {pa:.2f} h")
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
        invented_rows=identity["invented_rows"])
