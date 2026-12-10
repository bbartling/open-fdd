"""Fault-free control and expected-rule scoring for the LBNL benchmark (#1993).

Pure functions on boolean rule masks, so they run on small fixtures. Inputs are per file: ``runs[file][rule]`` (confirmed
fault, a boolean Series on a UTC index), ``on[file]`` (the unit is running) and the fault type of each faulted file.

* **Onset.** LBNL faults last the whole year from the first sample, but the unit is off for the first 29 h of the run
  (the simulated calendar starts on a day with no schedule), so no rule can see anything until the fan starts. The
  scorecard therefore takes the onset of a known fault as the first sample at which the faulted unit runs
  (:func:`effective_onset`). Measured from the first row, every file reads the same wait (29.17 h).
* **Same window.** A faulted file is compared with the fault-free file on the samples where both units run
  (``common``), rule by rule: ``delta_h`` = faulted hours - fault-free hours, ``attributable`` = faulted and not
  fault-free at the same timestamp.
* **Credit.** A fault is *detected by an expected rule* when a rule in ``fault_rules[fault type]`` has ``delta_h`` of at
  least ``min_delta_hours`` and an attributable run of at least ``min_run_hours``. The first such run gives the time to
  detection. "Any rule" (no mapping, no baseline) is kept only as the weak number.
* **Proxy precision** (there are no work orders): in a faulted file, alert hours of credited rules / all alert hours,
  on the common window. On the fault-free file every alert is false. A proxy, not a precision.
"""

from __future__ import annotations

from typing import Mapping

import pandas as pd

BASELINE = "AHU_annual.csv"


def _bool(mask: pd.Series, index: pd.Index) -> pd.Series:
    return mask.reindex(index).fillna(False).astype(bool)


def hours(mask: pd.Series, step_hours: float) -> float:
    return float(mask.sum()) * step_hours


def run_starts(mask: pd.Series, min_samples: int = 1) -> list[pd.Timestamp]:
    """Start times of the runs of True with at least ``min_samples`` samples."""
    m = mask.fillna(False).astype(bool)
    if not m.any():
        return []
    run = (m != m.shift()).cumsum()
    sizes = m[m].groupby(run[m]).size()
    return [grp.index[0] for k, grp in m[m].groupby(run[m]) if sizes[k] >= min_samples]


def running(frame: pd.DataFrame) -> pd.Series:
    """The unit runs: fan status or fan command above 0.5 (roles of :mod:`open_fdd.ml.lbnl`)."""
    on = pd.Series(False, index=frame.index)
    for role in ("supply_fan_operating_status", "supply_fan_command"):
        if role in frame:
            on |= frame[role].fillna(0) > 0.5
    return on


def effective_onset(on: pd.Series) -> pd.Timestamp | None:
    """First sample at which the unit runs (``on`` True), the earliest a fault can be seen."""
    o = on.fillna(False).astype(bool)
    return o.index[o.argmax()] if o.any() else None


def baseline_table(runs: Mapping[str, pd.Series], status: Mapping[str, str], on: pd.Series, step_hours: float,
                   occupied: pd.Series | None = None) -> list[dict]:
    """The fault-free control: per rule, confirmed fault hours and episodes over the year (all of them false alarms).

    ``off_schedule_hours`` counts those hours that fall where ``occupied`` is False (the LBNL fan runs ~490 h a year
    while the schedule reads off)."""
    run_h = hours(on, step_hours)
    rows = []
    for rule in sorted(set(runs) | set(status)):
        m = runs.get(rule)
        h = hours(m, step_hours) if m is not None else 0.0
        rows.append({"rule": rule, "status": status.get(rule, "FAULT" if m is not None else ""), "hours": round(h, 2),
                     "episodes": len(run_starts(m)) if m is not None else 0,
                     "off_schedule_hours": None if occupied is None or m is None else round(hours(m & ~_bool(occupied, m.index), step_hours), 2),
                     "pct_of_run_hours": round(100.0 * h / run_h, 2) if run_h else None})
    return sorted(rows, key=lambda r: (-r["hours"], r["rule"]))


def analyze(runs: Mapping[str, Mapping[str, pd.Series]], on: Mapping[str, pd.Series], faults: Mapping[str, str],
            fault_rules: Mapping[str, tuple], *, baseline: str = BASELINE, step_hours: float = 5 / 60,
            min_delta_hours: float = 24.0, min_run_hours: float = 1.0) -> dict:
    """Per faulted file: expected-rule detection, delta against the fault-free file, time to detection, proxy precision."""
    base_runs, base_on = runs[baseline], on[baseline]
    min_samples = max(1, int(round(min_run_hours / step_hours)))
    files, pooled = [], {}
    for name, fault in faults.items():
        f_runs, f_on = runs[name], on[name]
        idx = f_on.index.intersection(base_on.index)
        common = _bool(f_on, idx) & _bool(base_on, idx)
        onset = effective_onset(f_on)
        expected = list(fault_rules.get(fault, ((), ""))[0])
        rows, credited_starts = [], {}
        for rule in sorted(set(f_runs) | set(base_runs)):
            f = _bool(f_runs.get(rule, pd.Series(False, index=idx)), idx) & common
            b = _bool(base_runs.get(rule, pd.Series(False, index=idx)), idx) & common
            attributable = f & ~b
            f_h, b_h = hours(f, step_hours), hours(b, step_hours)
            starts = run_starts(attributable, min_samples)
            is_expected = rule in expected
            credited = bool(is_expected and f_h - b_h >= min_delta_hours and starts)
            ttd = (starts[0] - onset).total_seconds() / 3600.0 if credited and onset is not None else None
            rows.append({"rule": rule, "expected": is_expected, "hours": round(f_h, 2), "baseline_hours": round(b_h, 2),
                         "delta_hours": round(f_h - b_h, 2), "attributable_hours": round(hours(attributable, step_hours), 2),
                         "credited": credited, "first_attributable": starts[0].isoformat() if starts else None,
                         "ttd_h": None if ttd is None else round(max(ttd, 0.0), 3)})
            if credited:
                credited_starts[rule] = attributable
            p = pooled.setdefault(rule, {"alert_hours": 0.0, "credited_hours": 0.0, "files": 0})
            p["alert_hours"] += f_h
            p["credited_hours"] += hours(attributable, step_hours) if credited else 0.0
            p["files"] += 1 if f_h else 0
        alert_h = sum(r["hours"] for r in rows)
        credited_h = sum(r["attributable_hours"] for r in rows if r["credited"])
        ttds = [r["ttd_h"] for r in rows if r["credited"] and r["ttd_h"] is not None]
        files.append({
            "file": name, "fault_type": fault, "expected_rules": expected,
            "onset_raw": f_on.index[0].isoformat(), "onset": onset.isoformat() if onset is not None else None,
            "common_hours": round(hours(common, step_hours), 1),
            "detected_expected": bool(credited_starts), "credited_rules": sorted(credited_starts),
            "expected_fired": sorted(r["rule"] for r in rows if r["expected"] and r["hours"] > 0),
            "detected_any_rule": any(r["hours"] > 0 for r in rows), "ttd_h": min(ttds) if ttds else None,
            "alert_hours": round(alert_h, 2), "credited_hours": round(credited_h, 2),
            "proxy_precision": round(credited_h / alert_h, 4) if alert_h else None,
            "proxy_far": round(1.0 - credited_h / alert_h, 4) if alert_h else None,
            "rules": sorted(rows, key=lambda r: (-r["delta_hours"], r["rule"])),
            "_masks": credited_starts})
    by_rule = []
    for rule, p in sorted(pooled.items()):
        a = p["alert_hours"]
        by_rule.append({"rule": rule, "faulted_alert_hours": round(a, 2), "credited_hours": round(p["credited_hours"], 2),
                        "proxy_far": round(1.0 - p["credited_hours"] / a, 4) if a else None})
    return {"files": files, "by_rule": by_rule,
            "params": {"min_delta_hours": min_delta_hours, "min_run_hours": min_run_hours, "step_hours": step_hours}}


def fault_table_markdown(result: Mapping) -> str:
    """Per fault file: expected rules that detected it, time to detection, strongest deltas, proxy precision."""
    lines = ["| File | Fault | Detected by an expected rule | Any rule (weak) | TTD from onset (h) | Credited rules | "
             "Top delta (rule: h) | Proxy precision |", "|---|---|---|---|---|---|---|---|"]
    for f in result["files"]:
        top = ", ".join(f"{r['rule']}: {r['delta_hours']:+.0f}" for r in f["rules"][:3] if r["delta_hours"] > 0) or "none"
        prec = "n/a" if f["proxy_precision"] is None else f"{100 * f['proxy_precision']:.1f} %"
        ttd = "never" if f["ttd_h"] is None else f"{f['ttd_h']:.2f}"
        lines.append(f"| {f['file']} | {f['fault_type']} | {'yes' if f['detected_expected'] else 'no'} | "
                     f"{'yes' if f['detected_any_rule'] else 'no'} | {ttd} | {', '.join(f['credited_rules']) or '-'} | "
                     f"{top} | {prec} |")
    return "\n".join(lines) + "\n"


def baseline_markdown(rows: list[dict], top: int = 15) -> str:
    """Fault-free control: the rules with the most false-alarm hours per year."""
    lines = ["| Rule | Status | False-alarm h/yr | Episodes/yr | % of run hours | Off-schedule h |", "|---|---|---|---|---|---|"]
    shown = [r for r in rows if r["hours"] > 0][:top]
    for r in shown:
        lines.append(f"| {r['rule']} | {r['status']} | {r['hours']:.1f} | {r['episodes']} | {r['pct_of_run_hours']} | {r.get('off_schedule_hours')} |")
    rest = sum(1 for r in rows if r["hours"] > 0) - len(shown)
    quiet = sum(1 for r in rows if r["hours"] == 0 and r["status"] in ("PASS", "FAULT"))
    skipped = sum(1 for r in rows if str(r["status"]).startswith("SKIPPED"))
    lines.append(f"\n{rest} more rules above 0 h; {quiet} ran with 0 h; {skipped} skipped for missing roles.")
    return "\n".join(lines) + "\n"
