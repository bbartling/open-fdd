"""FDD performance scorecard for any platform's fault episodes (#1993).

Input is plain tables (CSV, JSON or lists of dicts) with no NF or engine dependency:

* **episodes** (required): ``equipment_id, rule_id, start, end`` and an optional ``cause`` (diagnosis) and
  ``episode_id``. They can come from Open-FDD SQL or pandas, or from any other FDD tool.
* **work orders** (optional): ``outcome`` (``actioned``, ``no action``, ``false alarm`` or ``duplicate``) plus either an
  ``episode_id`` or ``equipment_id`` and a ``time``; an optional ``rule_id`` and the ``cause`` found.
* **known faults** (optional): ``equipment_id``, ``fault_type`` (or ``rule_id``), ``onset`` and ``end`` (empty = open).

Column names are the defaults of :class:`Columns`; every one can be mapped to a column of your file. Output is one row per
metric (target, value, Wilson 95 % interval for a proportion, counts, status), as JSON and Markdown. Where the inputs lack
what a metric needs, the status says so (``requires WO data``, ``requires known-fault list``); nothing is guessed. The
targets are configurable defaults (:data:`DEFAULT_TARGETS`); they only set the ``met`` / ``not met`` status.

Matching rules (all explicit parameters of :class:`MatchParams`):

* **Dedup.** Episodes of the same equipment and rule whose gap is at most ``dedup_gap_hours`` (default 0: only overlapping
  or touching episodes) merge into one episode before anything is counted.
* **Known fault matching.** An episode matches a known fault of the same equipment when it overlaps
  ``[onset - grace_before_onset_hours, end]`` by at least ``min_overlap_hours`` (default 0: touching counts; default grace
  0). ``match_on_rule`` (default off) also requires the episode's rule to equal the fault's ``rule_id`` (else
  ``fault_type``). An episode without timestamps matches by equipment (and rule) alone and has no detection time.
* **Work order matching.** By ``episode_id`` when both tables have it (an id of a merged episode maps to the merged one).
  Otherwise a work order matches the same-equipment (and same-rule, when both have it) episode with the latest start at or
  before the work order time and within ``wo_window_hours`` (default 72) after the episode's end. An episode with several
  work orders takes the earliest.

Metric definitions:

* ``labeled`` episodes: those matched to a work order whose outcome is not ``duplicate`` (duplicates are counted and left
  out). ``false alarm`` outcomes are false episodes; ``actioned`` and ``no action`` are true (a real condition, acted on
  or not).
* FAR = false / labeled; precision = true / labeled (= 1 - FAR); actionability = actioned / labeled.
* MDR = known faults with no matching episode / known faults; recall = 1 - MDR; F1 = harmonic mean of precision and recall.
* Time to detection = first matching episode start minus onset, in hours, clamped at 0 (an episode inside the grace window
  before the onset counts as 0); median and p90 (linear interpolation) over the detected faults with timed episodes. The
  target applies to each of the two rows.
* Diagnostic accuracy = confirmed episodes (labeled, not false alarm, with a work order cause) whose diagnosis (the
  episode's ``cause``, else its ``rule_id``) equals the work order cause, case-insensitively or through ``cause_map``
  (rule id -> accepted causes), / all such confirmed episodes.

``wilson`` and the timestamp parser come from :mod:`open_fdd.ml.review_eval`.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from open_fdd.ml.review_eval import _ts, wilson

SCORECARD_VERSION = 1

#: metric -> (operator, value). Proportions are fractions (0.05 = 5 %), time to detection is hours. Configurable.
DEFAULT_TARGETS: dict[str, tuple[str, float]] = {
    "far": ("<", 0.05),
    "precision": (">=", 0.85),
    "mdr": ("<", 0.10),
    "recall": (">=", 0.90),
    "f1": (">=", 0.87),
    "ttd_median_h": ("<", 24.0),
    "ttd_p90_h": ("<", 24.0),
    "diagnostic_accuracy": (">", 0.80),
    "actionability": (">", 0.75),
}
METRIC_ORDER = ("far", "precision", "mdr", "recall", "f1", "ttd_median_h", "ttd_p90_h", "diagnostic_accuracy",
                "actionability")
METRIC_LABELS = {
    "far": "False alarm rate", "precision": "Precision", "mdr": "Missed detection rate", "recall": "Recall",
    "f1": "F1", "ttd_median_h": "Time to detection, median (h)", "ttd_p90_h": "Time to detection, p90 (h)",
    "diagnostic_accuracy": "Diagnostic accuracy", "actionability": "Labor actionability",
}
PROPORTIONS = {"far", "precision", "mdr", "recall", "diagnostic_accuracy", "actionability"}
_OPS = {"<": lambda v, t: v < t, "<=": lambda v, t: v <= t, ">": lambda v, t: v > t, ">=": lambda v, t: v >= t}

OUTCOMES = {
    "actioned": "actioned", "action": "actioned", "action taken": "actioned", "fixed": "actioned", "resolved": "actioned",
    "no action": "no action", "no_action": "no action", "none": "no action", "noaction": "no action",
    "false alarm": "false alarm", "false_alarm": "false alarm", "false": "false alarm", "false positive": "false alarm",
    "duplicate": "duplicate", "dup": "duplicate",
}


@dataclass(frozen=True)
class Columns:
    """Column names of the input tables. Override any of them to match a file; none is site specific."""

    equipment: str = "equipment_id"
    rule: str = "rule_id"
    start: str = "start"
    end: str = "end"
    cause: str = "cause"
    episode_id: str = "episode_id"
    wo_time: str = "time"
    wo_outcome: str = "outcome"
    fault_type: str = "fault_type"
    onset: str = "onset"
    fault_end: str = "end"


@dataclass(frozen=True)
class MatchParams:
    """The matching parameters (see the module docstring). Hours are float hours."""

    grace_before_onset_hours: float = 0.0
    min_overlap_hours: float = 0.0
    dedup_gap_hours: float = 0.0
    wo_window_hours: float = 72.0
    match_on_rule: bool = False


# ---------------------------------------------------------------------------------------------------------------------
# input
# ---------------------------------------------------------------------------------------------------------------------
def load_table(source: str | Path | Iterable[Mapping[str, Any]] | None, key: str | None = None) -> list[dict] | None:
    """Rows of a CSV or JSON file (or an in-memory list of dicts). JSON may be a list or an object holding ``key``."""
    if source is None:
        return None
    if not isinstance(source, (str, Path)):
        return [dict(r) for r in source]
    path = Path(source)
    if path.suffix.lower() == ".csv":
        import pandas as pd

        frame = pd.read_csv(path, dtype=str, keep_default_na=False)
        return [{k: (v if v != "" else None) for k, v in row.items()} for row in frame.to_dict("records")]
    text = path.read_text(encoding="utf-8").strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(data, dict):
        if key is None or not isinstance(data.get(key), list):
            raise ValueError(f"{path}: expected a list, or an object with a {key!r} list")
        data = data[key]
    if not isinstance(data, list):
        raise ValueError(f"{path}: expected a list of rows")
    return [dict(r) for r in data]


def _clean(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return value


def _str(value: Any) -> str | None:
    value = _clean(value)
    return None if value is None else str(value).strip()


def _norm_episodes(rows: list[dict], c: Columns) -> list[dict]:
    out = []
    for i, r in enumerate(rows):
        if _str(r.get(c.equipment)) is None:
            raise ValueError(f"episode {i}: lacks {c.equipment!r}")
        start, end = _ts(_clean(r.get(c.start))), _ts(_clean(r.get(c.end)))
        if start is None and end is not None:
            start = end
        if end is None and start is not None:
            end = start
        if start is not None and end < start:
            raise ValueError(f"episode {i}: end before start")
        out.append({"id": _str(r.get(c.episode_id)) or f"ep{i}", "eq": _str(r.get(c.equipment)),
                    "rule": _str(r.get(c.rule)), "start": start, "end": end, "cause": _str(r.get(c.cause))})
    return out


def _dedup(eps: list[dict], gap_hours: float) -> tuple[list[dict], dict[str, str]]:
    """Merge same equipment + rule episodes whose gap is <= ``gap_hours``. Returns the merged list and id -> merged id."""
    import pandas as pd

    gap = pd.Timedelta(hours=gap_hours)
    timed = sorted((e for e in eps if e["start"] is not None), key=lambda e: (e["eq"], e["rule"] or "", e["start"]))
    merged: list[dict] = []
    remap: dict[str, str] = {}
    for e in timed:
        last = merged[-1] if merged else None
        if last and last["eq"] == e["eq"] and last["rule"] == e["rule"] and e["start"] - last["end"] <= gap:
            last["end"] = max(last["end"], e["end"])
            last["cause"] = last["cause"] or e["cause"]
            remap[e["id"]] = last["id"]
        else:
            merged.append(dict(e))
            remap[e["id"]] = e["id"]
    untimed, seen = [], set()
    for e in eps:
        if e["start"] is None and (e["eq"], e["rule"]) not in seen:   # untimed: one detection per equipment + rule
            seen.add((e["eq"], e["rule"]))
            untimed.append(dict(e))
        if e["start"] is None:
            remap[e["id"]] = next(u["id"] for u in untimed if (u["eq"], u["rule"]) == (e["eq"], e["rule"]))
    return merged + untimed, remap


def _norm_faults(rows: list[dict], c: Columns) -> list[dict]:
    out = []
    for i, r in enumerate(rows):
        onset = _ts(_clean(r.get(c.onset)))
        if _str(r.get(c.equipment)) is None or onset is None:
            raise ValueError(f"known fault {i}: needs {c.equipment!r} and {c.onset!r}")
        ftype = _str(r.get(c.fault_type))
        out.append({"eq": _str(r.get(c.equipment)), "type": ftype, "rule": _str(r.get(c.rule)) or ftype, "onset": onset,
                    "end": _ts(_clean(r.get(c.fault_end)))})
    return out


def _norm_wos(rows: list[dict], c: Columns) -> list[dict]:
    out = []
    for i, r in enumerate(rows):
        raw = (_str(r.get(c.wo_outcome)) or "").lower()
        if raw not in OUTCOMES:
            raise ValueError(f"work order {i}: outcome {r.get(c.wo_outcome)!r} is not one of actioned, no action, "
                             "false alarm, duplicate")
        out.append({"episode_id": _str(r.get(c.episode_id)), "eq": _str(r.get(c.equipment)), "rule": _str(r.get(c.rule)),
                    "time": _ts(_clean(r.get(c.wo_time))), "outcome": OUTCOMES[raw], "cause": _str(r.get(c.cause))})
    return out


# ---------------------------------------------------------------------------------------------------------------------
# matching
# ---------------------------------------------------------------------------------------------------------------------
def _hours(delta) -> float:
    return delta.total_seconds() / 3600.0


def _match_faults(eps: list[dict], faults: list[dict], p: MatchParams) -> list[dict]:
    """Per known fault: ``detected`` and the first matching episode start (``None`` when only untimed episodes match)."""
    import pandas as pd

    grace, need = pd.Timedelta(hours=p.grace_before_onset_hours), pd.Timedelta(hours=p.min_overlap_hours)
    out = []
    for f in faults:
        lo = f["onset"] - grace
        starts, hit, untimed = [], False, False
        for e in eps:
            if e["eq"] != f["eq"] or (p.match_on_rule and e["rule"] != f["rule"]):
                continue
            if e["start"] is None:
                hit = untimed = True
                continue
            hi_end = f["end"]
            overlap = (min(e["end"], hi_end) if hi_end is not None else e["end"]) - max(e["start"], lo)
            if overlap >= pd.Timedelta(0) and overlap >= need:
                hit = True
                starts.append(e["start"])
        first = min(starts) if starts else None
        ttd = max(0.0, _hours(first - f["onset"])) if first is not None else None
        out.append({"fault": f, "detected": hit, "ttd_h": ttd, "untimed_only": hit and first is None and untimed})
    return out


def _match_wos(eps: list[dict], wos: list[dict], remap: dict[str, str], p: MatchParams) -> dict[str, dict]:
    """Episode id -> its work order (earliest). Work orders that match no episode are counted by the caller."""
    import pandas as pd

    window = pd.Timedelta(hours=p.wo_window_hours)
    by_id = {e["id"]: e for e in eps}
    found: dict[str, dict] = {}

    def take(eid: str, wo: dict) -> None:
        cur = found.get(eid)
        if cur is None or (wo["time"] is not None and (cur["time"] is None or wo["time"] < cur["time"])):
            found[eid] = wo

    for wo in wos:
        eid = remap.get(wo["episode_id"], wo["episode_id"]) if wo["episode_id"] else None
        if eid in by_id:
            take(eid, wo)
            continue
        if wo["eq"] is None or wo["time"] is None:
            continue
        best = None
        for e in eps:
            if e["eq"] != wo["eq"] or e["start"] is None or (wo["rule"] and e["rule"] and wo["rule"] != e["rule"]):
                continue
            if e["start"] <= wo["time"] <= e["end"] + window and (best is None or e["start"] > best["start"]):
                best = e
        if best is not None:
            take(best["id"], wo)
    return found


# ---------------------------------------------------------------------------------------------------------------------
# metrics
# ---------------------------------------------------------------------------------------------------------------------
def _percentile(sorted_vals: list[float], q: float) -> float:
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def _target(targets: Mapping[str, Any], metric: str) -> tuple[str, float]:
    t = targets.get(metric, DEFAULT_TARGETS[metric])
    if isinstance(t, (int, float)):
        return DEFAULT_TARGETS[metric][0], float(t)
    op, val = t
    if op not in _OPS:
        raise ValueError(f"target {metric}: operator {op!r} is not one of {', '.join(_OPS)}")
    return op, float(val)


def _fmt_target(metric: str, op: str, val: float) -> str:
    return f"{op} {val:g}" if metric.startswith("ttd") or metric == "f1" else f"{op} {val * 100:g} %"


@dataclass
class Scorecard:
    """The scorecard: ``rows`` (one per metric), the ``counts`` they come from, and the parameters used."""

    rows: list[dict]
    counts: dict
    params: dict
    targets: dict
    title: str = "FDD performance scorecard"
    version: int = SCORECARD_VERSION

    def row(self, metric: str) -> dict:
        return next(r for r in self.rows if r["metric"] == metric)

    def to_json(self) -> dict:
        return {"version": self.version, "title": self.title, "params": self.params, "counts": self.counts,
                "targets": self.targets, "metrics": self.rows}

    def to_markdown(self) -> str:
        lines = [f"## {self.title}", "", "| Metric | Target | Value | 95 % CI (Wilson) | Counts | Status |", "|---|---|---|---|---|---|"]
        for r in self.rows:
            lines.append(f"| {r['label']} | {r['target']} | {_fmt_value(r)} | {_fmt_ci(r)} | {_fmt_counts(r)} | {_fmt_status(r)} |")
        c = self.counts
        lines += ["", f"Episodes {c['episodes']} ({c['episodes_after_dedup']} after dedup), known faults {c['known_faults']}, "
                      f"work orders {c['work_orders']} (matched {c['work_orders_matched']}, duplicates {c['duplicates']})."]
        return "\n".join(lines) + "\n"


def _fmt_value(r: dict) -> str:
    v = r["value"]
    if v is None:
        return "n/a"
    if r["metric"] in PROPORTIONS:
        return f"{v * 100:.1f} %"
    return f"{v:.2f}"


def _fmt_ci(r: dict) -> str:
    ci = r["ci95"]
    return "" if not ci else f"{ci[0] * 100:.1f} to {ci[1] * 100:.1f} %"


def _fmt_counts(r: dict) -> str:
    c = r["counts"]
    if "numerator" in c:
        return f"{c['numerator']} / {c['denominator']}"
    if "n" in c:
        return f"n = {c['n']}"
    return ""


def _fmt_status(r: dict) -> str:
    return r["status"] + (f" ({r['note']})" if r.get("note") else "")


def _row(metric: str, targets: Mapping[str, Any], *, value=None, ci=None, counts=None, status: str, note: str = "") -> dict:
    op, val = _target(targets, metric)
    return {"metric": metric, "label": METRIC_LABELS[metric], "target": _fmt_target(metric, op, val), "target_op": op,
            "target_value": val, "value": value, "ci95": ci, "counts": counts or {}, "status": status, "note": note}


def _verdict(metric: str, targets: Mapping[str, Any], value: float) -> str:
    op, val = _target(targets, metric)
    return "met" if _OPS[op](value, val) else "not met"


def _proportion(metric: str, k: int, n: int, targets: Mapping[str, Any], missing: str) -> dict:
    if missing:
        return _row(metric, targets, status=missing)
    if n == 0:
        return _row(metric, targets, counts={"numerator": 0, "denominator": 0}, status="no data")
    v = k / n
    return _row(metric, targets, value=round(v, 4), ci=wilson(k, n), counts={"numerator": k, "denominator": n},
                status=_verdict(metric, targets, v))


def score(
    episodes: str | Path | Iterable[Mapping[str, Any]],
    work_orders: str | Path | Iterable[Mapping[str, Any]] | None = None,
    known_faults: str | Path | Iterable[Mapping[str, Any]] | None = None,
    *,
    targets: Mapping[str, Any] | None = None,
    params: MatchParams | None = None,
    columns: Columns | None = None,
    cause_map: Mapping[str, Iterable[str]] | None = None,
    notes: Mapping[str, str] | None = None,
    title: str = "FDD performance scorecard",
) -> Scorecard:
    """Score ``episodes`` against optional work orders and a known-fault list. Tables are files or lists of dicts.

    ``targets`` maps a metric (see :data:`DEFAULT_TARGETS`) to a number (keeps the default operator) or ``(op, value)``.
    ``notes`` adds a note to a metric's row (for example ``{"precision": "limited: synthetic data has no work orders"}``).
    """
    p, c, tg = params or MatchParams(), columns or Columns(), dict(targets or {})
    unknown = set(tg) - set(DEFAULT_TARGETS)
    if unknown:
        raise ValueError(f"unknown target metric(s): {', '.join(sorted(unknown))}")
    ep_rows = load_table(episodes, "episodes")
    wo_rows = load_table(work_orders, "work_orders")
    kf_rows = load_table(known_faults, "known_faults")
    if ep_rows is None:
        raise ValueError("episodes are required")
    eps_raw = _norm_episodes(ep_rows, c)
    eps, remap = _dedup(eps_raw, p.dedup_gap_hours)
    wos = _norm_wos(wo_rows, c) if wo_rows is not None else None
    faults = _norm_faults(kf_rows, c) if kf_rows else None

    # --- work order metrics
    need_wo = "" if wos else "requires WO data"
    matched = _match_wos(eps, wos or [], remap, p) if wos else {}
    dup = [e for e, w in matched.items() if w["outcome"] == "duplicate"]
    labeled = {e: w for e, w in matched.items() if w["outcome"] != "duplicate"}
    false = sum(1 for w in labeled.values() if w["outcome"] == "false alarm")
    n_lab = len(labeled)
    true = n_lab - false
    actioned = sum(1 for w in labeled.values() if w["outcome"] == "actioned")
    by_id = {e["id"]: e for e in eps}
    cause_hits = cause_n = 0
    cmap = {k: {str(x).lower() for x in v} for k, v in (cause_map or {}).items()}
    for eid, w in labeled.items():
        if w["outcome"] == "false alarm" or not w["cause"]:
            continue
        cause_n += 1
        e = by_id[eid]
        wo_cause = w["cause"].lower()
        if (e["cause"] or e["rule"] or "").lower() == wo_cause or wo_cause in cmap.get(e["rule"] or "", set()):
            cause_hits += 1
    cause_missing = need_wo or ("" if any(w["cause"] for w in (wos or [])) else "requires WO cause")

    # --- known fault metrics
    need_kf = "" if faults else "requires known-fault list"
    det = _match_faults(eps, faults, p) if faults else []
    n_f = len(faults or [])
    n_miss = sum(1 for d in det if not d["detected"])
    ttds = sorted(d["ttd_h"] for d in det if d["ttd_h"] is not None)

    rows = [
        _proportion("far", false, n_lab, tg, need_wo),
        _proportion("precision", true, n_lab, tg, need_wo),
        _proportion("mdr", n_miss, n_f, tg, need_kf),
        _proportion("recall", n_f - n_miss, n_f, tg, need_kf),
    ]
    prec, rec = rows[1], rows[3]
    if prec["value"] is not None and rec["value"] is not None:
        p_, r_ = prec["value"], rec["value"]
        f1 = 0.0 if p_ + r_ == 0 else 2 * p_ * r_ / (p_ + r_)
        rows.append(_row("f1", tg, value=round(f1, 4), counts={"precision": p_, "recall": r_}, status=_verdict("f1", tg, f1)))
    else:
        miss = [x.removeprefix("requires ") for x in (need_wo, need_kf) if x]
        rows.append(_row("f1", tg, status="requires " + " and ".join(miss) if miss else "no data"))
    if need_kf:
        rows += [_row("ttd_median_h", tg, status=need_kf), _row("ttd_p90_h", tg, status=need_kf)]
    elif not ttds:
        why = "requires episode timestamps" if any(d["untimed_only"] for d in det) else "no data"
        rows += [_row("ttd_median_h", tg, counts={"n": 0}, status=why), _row("ttd_p90_h", tg, counts={"n": 0}, status=why)]
    else:
        med, p90 = _percentile(ttds, 0.5), _percentile(ttds, 0.9)
        rows += [_row("ttd_median_h", tg, value=round(med, 3), counts={"n": len(ttds)}, status=_verdict("ttd_median_h", tg, med)),
                 _row("ttd_p90_h", tg, value=round(p90, 3), counts={"n": len(ttds)}, status=_verdict("ttd_p90_h", tg, p90))]
    rows += [_proportion("diagnostic_accuracy", cause_hits, cause_n, tg, cause_missing),
             _proportion("actionability", actioned, n_lab, tg, need_wo)]
    for r in rows:
        if notes and notes.get(r["metric"]):
            r["note"] = notes[r["metric"]]

    counts = {"episodes": len(eps_raw), "episodes_after_dedup": len(eps), "known_faults": n_f,
              "work_orders": len(wos or []), "work_orders_matched": len(matched), "duplicates": len(dup),
              "labeled_episodes": n_lab}
    params_out = {**asdict(p), "columns": asdict(c)}
    targets_out = {m: list(_target(tg, m)) for m in METRIC_ORDER}
    return Scorecard(rows=rows, counts=counts, params=params_out, targets=targets_out, title=title)


def score_by_rule(episodes, work_orders=None, known_faults=None, **kwargs) -> dict[str, Scorecard]:
    """One scorecard per rule: the episodes and the known faults (by ``rule_id``, else ``fault_type``) of that rule."""
    c = kwargs.get("columns") or Columns()
    eps = load_table(episodes, "episodes") or []
    wos = load_table(work_orders, "work_orders")
    kfs = load_table(known_faults, "known_faults") or []
    out = {}
    for rule in sorted({_str(k.get(c.rule)) or _str(k.get(c.fault_type)) or "" for k in kfs} - {""}):
        out[rule] = score([e for e in eps if _str(e.get(c.rule)) == rule],
                          None if wos is None else [w for w in wos if _str(w.get(c.rule)) in (None, rule)],
                          [k for k in kfs if (_str(k.get(c.rule)) or _str(k.get(c.fault_type))) == rule],
                          title=f"{rule}", **kwargs)
    return out


def by_rule_markdown(cards: Mapping[str, Scorecard], overall: Scorecard | None = None) -> str:
    """Compact per-rule table (recall, MDR, TTD median and p90) from :func:`score_by_rule`, plus the overall card."""
    lines = ["| Rule | Known faults | Recall | MDR | TTD median (h) | TTD p90 (h) |", "|---|---|---|---|---|---|"]
    for rule, card in cards.items():
        r = {m: card.row(m) for m in ("recall", "mdr", "ttd_median_h", "ttd_p90_h")}
        lines.append(f"| {rule} | {card.counts['known_faults']} | {_fmt_value(r['recall'])} | {_fmt_value(r['mdr'])} | "
                     f"{_fmt_value(r['ttd_median_h'])} | {_fmt_value(r['ttd_p90_h'])} |")
    text = "\n".join(lines) + "\n"
    return text if overall is None else overall.to_markdown() + "\n" + text


# ---------------------------------------------------------------------------------------------------------------------
# episodes from flag series, and the built-in benchmarks
# ---------------------------------------------------------------------------------------------------------------------
def episodes_from_mask(mask, equipment_id: str, rule_id: str, step: Any = None) -> list[dict]:
    """Runs of True in a boolean Series (UTC DatetimeIndex) as episodes. ``end`` is the last True sample plus ``step``
    (default: the median sample spacing)."""
    import pandas as pd

    m = mask.fillna(False).astype(bool)
    if not m.any():
        return []
    idx = m.index
    step = pd.Timedelta(step) if step is not None else (pd.Series(idx[1:] - idx[:-1]).median() if len(idx) > 1 else pd.Timedelta(0))
    run = (m != m.shift()).cumsum()
    out = []
    for _, grp in m[m].groupby(run[m]):
        out.append({"equipment_id": equipment_id, "rule_id": rule_id, "start": grp.index[0].isoformat(),
                    "end": (grp.index[-1] + step).isoformat()})
    return out


def synthetic_inject_benchmark(engine: str = "pandas", seed: int = 0) -> dict:
    """The synthetic ``inject`` profile (4 units, 2 days) as a benchmark: the known-fault list is its inject windows
    (rule, equipment, exact onset and end); episodes come from the pandas twins (``engine="pandas"``, timed) and/or the
    SQL pack on DuckDB (``"duckdb"``: the pack returns fault hours per equipment, not timestamps, so those episodes are
    untimed and give detection but no time to detection; ``"both"`` returns both).

    Returns ``{"known_faults": [...], "episodes": {engine: [...]}, "notes": {...}}``. Whole-series signals of the inject
    profile (SCHED-247, FCU-SENSOR-NULL, XS-CLIP) have no window and are not in the known-fault list.
    """
    import pandas as pd

    from open_fdd.parity.dataset import INJECT_EQUIPS, generate

    if engine not in ("pandas", "duckdb", "both"):
        raise ValueError("engine must be pandas, duckdb or both")
    ds = generate(seed, INJECT_EQUIPS, 2, "inject")
    windows = ds.meta["inject"]["windows"]
    faults = [{"equipment_id": w["equipment_id"], "fault_type": w["rule"], "rule_id": w["rule"],
               "onset": pd.Timestamp(w["start_ms"], unit="ms", tz="UTC").isoformat(),
               "end": pd.Timestamp(w["end_ms"], unit="ms", tz="UTC").isoformat()} for w in windows]
    rules = sorted({w["rule"] for w in windows})
    episodes: dict[str, list[dict]] = {}
    if engine in ("pandas", "both"):
        episodes["pandas"] = _pandas_episodes(ds, rules)
    if engine in ("duckdb", "both"):
        episodes["duckdb"] = _duckdb_episodes(ds, rules)
    return {"known_faults": faults, "episodes": episodes,
            "notes": {"precision": "limited: synthetic data has no work orders", "far": "limited: synthetic data has no work orders"}}


def _pandas_episodes(ds, rules: list[str]) -> list[dict]:
    import copy

    from open_fdd.parity.pandas_ref import equip_frame, pandas_rule_result, weather_frame

    weather = weather_frame(ds)
    out: list[dict] = []
    for e in ds.equipment:
        frame = equip_frame(ds, e["equipment_id"])
        for rule in rules:
            df = frame.copy()
            df.attrs = copy.deepcopy(frame.attrs)
            try:
                _h, status, res = pandas_rule_result(rule, df, weather, float(ds.step_seconds))
            except Exception:  # noqa: BLE001 - a rule that cannot run on this unit has no episodes
                continue
            mask = getattr(res, "confirmed_fault", None) if res is not None else None
            if mask is not None and status == "FAULT":
                out += episodes_from_mask(mask, e["equipment_id"], rule, step=f"{ds.step_seconds}s")
    return out


def _duckdb_episodes(ds, rules: list[str]) -> list[dict]:
    from open_fdd.parity.duckdb_adapter import DuckDBAdapter
    from open_fdd.parity.adapters import run_adapter

    results = run_adapter(DuckDBAdapter(), ds, rules)
    out = []
    for rule, rows in results.items():
        for eq in sorted({r["equipment_id"] for r in rows if float(r.get("fault_hours") or 0.0) > 0.0}):
            out.append({"equipment_id": eq, "rule_id": rule, "start": None, "end": None})
    return out


def lbnl_benchmark(cache_dir: str | Path | None = None, files=None, rules: list[str] | None = None, *,
                   profile: str = "rules", min_delta_hours: float = 24.0, min_run_hours: float = 1.0) -> dict:
    """The LBNL single-duct AHU files as a benchmark with a fault-free control (:mod:`open_fdd.ml.lbnl_control`).

    Every faulted file is one known fault present all year; its onset is the first sample at which the unit runs (the unit
    is off for the first 29 h of every file, so the first row is not an onset a rule can see). A fault is detected when a
    rule *expected* for its type (:data:`open_fdd.ml.lbnl.FAULT_RULES`) alarms at least ``min_delta_hours`` more than on
    ``AHU_annual.csv`` over the samples where both units run, in an attributable run of ``min_run_hours``. Episodes in
    the result are those credited episodes (``"expected rules"``) and, for comparison only, every rule's episodes
    (``"any rule (weak)"``). Raises ``FileNotFoundError`` (with the download hint) when a file is not in the cache;
    nothing is downloaded here. The ``"lbnl"`` key holds the per-fault, per-rule and fault-free control tables.
    """
    from open_fdd.ml import lbnl, lbnl_control as ctl
    from open_fdd.ml.baseline import run_rule_pack

    files = list(files or lbnl.SDAHU_SUBSET)
    if not any(f.fault == "none" for f in files):
        raise ValueError("the fault-free file is required: it is the control")
    cache = Path(cache_dir) if cache_dir is not None else lbnl.default_cache_dir()
    paths = {f.name: cache / f.name for f in files}
    missing = [str(p) for p in paths.values() if not p.is_file()]
    if missing:
        raise FileNotFoundError(f"LBNL data not found ({missing[0]}{' and others' if len(missing) > 1 else ''}); "
                                "run `open-fdd-ml download` first (about 240 MB), or pass --cache")
    base = next(f.name for f in files if f.fault == "none")
    runs, status, on, occupied = {}, {}, {}, {}
    for f in files:
        frame = lbnl.load_sdahu_csv(paths[f.name], profile=profile)
        run = run_rule_pack(frame, poll_seconds=300.0, rules=rules)
        runs[f.name], status[f.name] = run.flags, run.status
        on[f.name] = ctl.running(frame)
        occupied[f.name] = frame["occupancy_status"] > 0.5 if "occupancy_status" in frame else None
    faults = {f.name: f.fault for f in files if f.fault != "none"}
    res = ctl.analyze(runs, on, faults, {k: v for k, v in lbnl.FAULT_RULES.items()}, baseline=base,
                      min_delta_hours=min_delta_hours, min_run_hours=min_run_hours)
    res["baseline"] = ctl.baseline_table(runs[base], status[base], on[base], res["params"]["step_hours"], occupied[base])
    res["fault_rules"] = {k: {"rules": list(v[0]), "reason": v[1]} for k, v in lbnl.FAULT_RULES.items()}
    res["profile"] = profile
    credited, weak = [], []
    for fr in res["files"]:
        for rule, mask in fr.pop("_masks").items():
            credited += episodes_from_mask(mask, fr["file"], rule, step="5min")
        for rule, mask in runs[fr["file"]].items():
            weak += episodes_from_mask(mask, fr["file"], rule, step="5min")
    known = [{"equipment_id": fr["file"], "fault_type": fr["fault_type"], "onset": fr["onset"], "end": None} for fr in res["files"]]
    limited = "limited: LBNL data has no work orders (see the proxy precision in the fault table)"
    return {"known_faults": known, "episodes": {"expected rules (credited)": credited, "any rule (weak)": weak},
            "notes": {"precision": limited, "far": limited}, "lbnl": res}


# ---------------------------------------------------------------------------------------------------------------------
# CLI (open-fdd-ml scorecard)
# ---------------------------------------------------------------------------------------------------------------------
DESCRIPTION = (
    "Score FDD episodes from any platform: false alarm rate, precision, missed detection rate, recall, F1, time to "
    "detection, diagnostic accuracy and labor actionability, each with its target, Wilson 95 %% interval, counts and a "
    "status. Metrics whose inputs are missing say so (requires WO data, requires known-fault list). Built-in benchmarks: "
    "--benchmark synthetic (the inject profile) and --benchmark lbnl (cached LBNL files)."
)


def add_arguments(p) -> None:
    p.add_argument("--episodes", type=Path, help="CSV or JSON of episodes: equipment_id, rule_id, start, end[, cause, episode_id]")
    p.add_argument("--work-orders", type=Path, help="CSV or JSON of work orders: outcome, episode_id or equipment_id + time[, rule_id, cause]")
    p.add_argument("--known-faults", type=Path, help="CSV or JSON of known faults: equipment_id, fault_type (or rule_id), onset[, end]")
    p.add_argument("--benchmark", choices=("synthetic", "lbnl"), help="score a built-in benchmark instead of --episodes")
    p.add_argument("--engine", choices=("pandas", "duckdb", "both"), default="pandas",
                   help="synthetic benchmark: pandas rules (timed episodes), the SQL pack on DuckDB (untimed) or both (default pandas)")
    p.add_argument("--cache", type=Path, default=None, help="LBNL cache dir (default $OPENFDD_ML_CACHE or ~/.cache/open-fdd/lbnl)")
    p.add_argument("--skip-sweeps", action="store_true",
                   help="lbnl benchmark: leave out the four pandas sensor sweeps (SV-RANGE, -FLATLINE, -SPIKE, -STALE), which take "
                        "minutes per file on 1-year data; the rest runs in about 10 s a file")
    p.add_argument("--by-rule", action="store_true", help="add a per-rule table (needs known faults with a rule_id or fault_type)")
    p.add_argument("--grace-before-onset-hours", type=float, default=0.0, help="an episode may start this long before a fault's onset and still match (default 0)")
    p.add_argument("--min-overlap-hours", type=float, default=0.0, help="least overlap of an episode with a fault (default 0: touching counts)")
    p.add_argument("--dedup-gap-hours", type=float, default=0.0, help="merge same equipment + rule episodes whose gap is at most this (default 0)")
    p.add_argument("--wo-window-hours", type=float, default=72.0, help="a work order matches an episode up to this long after it ends (default 72)")
    p.add_argument("--match-on-rule", action="store_true", help="a known fault is matched only by an episode of the same rule_id")
    p.add_argument("--target", action="append", default=[], metavar="METRIC=VALUE",
                   help="override a target, e.g. far=0.03 or ttd_median_h=12 (fractions, hours); repeatable. Metrics: " + ", ".join(METRIC_ORDER))
    p.add_argument("--map", action="append", default=[], metavar="FIELD=COLUMN",
                   help="your column name for a field (" + ", ".join(Columns.__dataclass_fields__) + "); repeatable")
    p.add_argument("--out", type=Path, help="write the Markdown scorecard here")
    p.add_argument("--json", type=Path, help="write the JSON scorecard here")


def _kv(items: list[str], what: str) -> dict[str, str]:
    out = {}
    for item in items:
        k, sep, v = item.partition("=")
        if not sep or not k or not v:
            raise ValueError(f"{what} expects NAME=VALUE, got {item!r}")
        out[k.strip()] = v.strip()
    return out


def run_cli(args) -> int:
    import sys

    params = MatchParams(args.grace_before_onset_hours, args.min_overlap_hours, args.dedup_gap_hours, args.wo_window_hours,
                         bool(args.match_on_rule))
    mapping = _kv(args.map, "--map")
    bad = set(mapping) - set(Columns.__dataclass_fields__)
    if bad:
        raise ValueError(f"--map: unknown field(s) {', '.join(sorted(bad))}")
    columns = Columns(**mapping)
    targets = {k: float(v) for k, v in _kv(args.target, "--target").items()}
    notes = None
    if args.benchmark:
        try:
            if args.benchmark == "synthetic":
                bench = synthetic_inject_benchmark(args.engine)
            else:
                from open_fdd.ml.baseline import ahu_rule_ids

                slow = {"SV-RANGE", "SV-FLATLINE", "SV-SPIKE", "SV-STALE"}
                bench = lbnl_benchmark(args.cache, rules=[r for r in ahu_rule_ids() if r not in slow] if args.skip_sweeps else None)
        except FileNotFoundError as exc:
            print(f"skipped: {exc}", file=sys.stderr)
            return 0
        params = MatchParams(params.grace_before_onset_hours, params.min_overlap_hours, params.dedup_gap_hours,
                             params.wo_window_hours, args.benchmark == "synthetic" or params.match_on_rule)
        eps_by = bench["episodes"] if isinstance(bench["episodes"], dict) else {args.benchmark: bench["episodes"]}
        sources = {k: (eps, None, bench["known_faults"]) for k, eps in eps_by.items()}
        notes = bench["notes"]
        columns = Columns()
    else:
        if not args.episodes:
            raise ValueError("give --episodes FILE or --benchmark synthetic|lbnl")
        sources = {"": (args.episodes, args.work_orders, args.known_faults)}
    md, js = [], {}
    for name, (eps, wos, kfs) in sources.items():
        title = "FDD performance scorecard" + (f": {args.benchmark}, {name}" if args.benchmark else "")
        card = score(eps, wos, kfs, targets=targets, params=params, columns=columns, notes=notes, title=title)
        cards = score_by_rule(eps, wos, kfs, targets=targets, params=params, columns=columns) if args.by_rule and args.benchmark != "lbnl" else None
        md.append(by_rule_markdown(cards, card) if cards else card.to_markdown())
        js[name or "scorecard"] = {**card.to_json(), **({"by_rule": {r: c.to_json() for r, c in cards.items()}} if cards else {})}
    if args.benchmark == "lbnl":
        from open_fdd.ml import lbnl_control as ctl

        res = bench["lbnl"]
        md.append("## LBNL: detection by an expected rule, per fault file\n\n" + ctl.fault_table_markdown(res))
        md.append("## LBNL: fault-free control (AHU_annual.csv), false-alarm hours per rule\n\n" + ctl.baseline_markdown(res["baseline"]))
        js["lbnl"] = res
    text = "\n".join(md)
    payload = next(iter(js.values())) if len(js) == 1 else js
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    if args.json:
        args.json.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    print(text)
    return 0
