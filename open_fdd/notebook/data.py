"""The dataset a notebook runs on, and the cache of what ran on it.

``dataset(equips=2, days=7)`` generates deterministic synthetic SI data (``open_fdd.parity.generate``). The first rule that
runs loads it into in-process DuckDB with the shipped SQL pack; the pandas twin runs on the same data. Both results are kept, so
``Rule.compare`` after ``scoreboard`` costs nothing.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from open_fdd.notebook import _data

_CURRENT: "Data | None" = None


def classify_compare_status(v, rid: str, policy) -> tuple[str, str | None]:
    """Map a ``compare()`` verdict to notebook status. Structural identity failures are never MATCH."""
    from open_fdd.parity.policy import structural_failures

    structural = structural_failures(v)
    if structural:
        return "MISMATCH", "; ".join(structural)
    if rid in v.diverged:
        return ("KNOWN DIFFERENCE" if rid in policy.known else "MISMATCH"), None
    if rid in v.per_rule or rid in v.no_run_proof:
        return "MATCH", None
    return "NOT COMPARED", None


def datafusion_compare_note(dv) -> str | None:
    """Notebook DataFusion note from ``compare()`` structural failures, including denominators."""
    from open_fdd.parity.policy import structural_failures

    failures = structural_failures(dv)
    return "; ".join(failures) if failures else None


@dataclass
class Evaluation:
    """SQL rows and pandas result of one rule on one dataset, plus the policy verdict."""

    rule_id: str
    sql_rows: list[dict] | None
    ref: dict | None                       # {equipment: {"pandas": hours | None, "status": str, ...}} or None: no pandas twin
    error: str | None
    status: str
    policy: object = None
    df_rows: list[dict] | None = None
    datafusion_error: str | None = None
    datafusion_match: bool | None = None   # None when DataFusion is not installed
    hours: dict = field(default_factory=dict)   # {equipment: [pandas h | None, DuckDB SQL h | None, DataFusion h | None]}
    metric_detail: dict | None = None      # metric rules: {equipment: [{key, unit, pandas, sql, datafusion}, ...]}
    metric_pandas: dict | None = None      # raw pandas oracle rows for metric rules
    row_set_mismatches: list = field(default_factory=list)


class Data:
    """Synthetic SI data of ``equips`` equipment over ``days`` days, with its SQL (DuckDB) and pandas runs cached."""

    def __init__(self, ds):
        from open_fdd.parity import Policy

        self.ds = ds
        self.equipment = [e["equipment_id"] for e in ds.equipment]
        self.policy = Policy.default(profile=ds.profile, dataset=None)
        self._adapter = None
        self._df_adapter = None
        self._frames: dict | None = None
        self._weather = None
        self._cache: dict = {}
        self._leg = None
        self._core = None

    # ---------------------------------------------------------------- views
    def __repr__(self) -> str:
        d = self.ds
        return (f"Data({len(self.equipment)} equipment {self.equipment}, {d.days} days, {d.step_seconds // 60}-minute samples, "
                f"{len(d.history)} history rows; profile {d.profile!r}, seed {d.seed})")

    @property
    def history(self) -> list[dict]:
        return self.ds.history

    @property
    def frames(self) -> dict:
        """``{equipment: UTC-indexed frame}`` with the Haystack role columns the pandas rules read."""
        if self._frames is None:
            from open_fdd.parity.pandas_ref import equip_frame, weather_frame

            self._frames = {e: equip_frame(self.ds, e) for e in self.equipment}
            self._weather = weather_frame(self.ds)
        return self._frames

    @property
    def weather(self):
        self.frames  # noqa: B018
        return self._weather

    @property
    def conn(self):
        """The DuckDB connection with the SQL inputs loaded (history, weather, ...)."""
        return self._load()._conn

    @property
    def pack(self) -> dict:
        return _data.pack()

    # ---------------------------------------------------------------- engines
    def _load(self):
        if self._adapter is None:
            from open_fdd.parity.duckdb_adapter import DuckDBAdapter

            self._adapter = DuckDBAdapter()
            self._adapter.load(self.ds)
        return self._adapter

    def _load_datafusion(self):
        if self._df_adapter is None:
            from open_fdd.parity.datafusion_adapter import DataFusionAdapter

            self._df_adapter = DataFusionAdapter()
            self._df_adapter.load(self.ds)
        return self._df_adapter

    def close(self) -> None:
        """Release the DuckDB connection (it is reopened on the next run)."""
        if self._adapter is not None:
            self._adapter.close()
            self._adapter = None
        if self._df_adapter is not None:
            self._df_adapter.close()
            self._df_adapter = None
        if self._core is not None:
            self._core[0].__exit__(None, None, None)
            self._core = None

    def _run(self, rule_ids: list[str], tuning: dict | None) -> None:
        """Run the SQL and the pandas twin of ``rule_ids`` and fill the cache (a tuning is one rule at a time)."""
        from open_fdd.parity import compare, expected_identities_from_dataset
        from open_fdd.parity.pandas_ref import reference_from_frames
        from open_fdd.notebook import datafusion as df
        from open_fdd.notebook.metric_twins import (
            METRIC_KEYS,
            METRIC_RULE_IDS,
            _reference_metric,
            compare_metric_rows,
        )
        from open_fdd.notebook.render import render_sql

        key = tuple(sorted((tuning or {}).items()))
        ad = self._load()
        rule_sql = {r: render_sql(r, tuning) for r in rule_ids} if tuning else None
        sql_rows = ad.run(rule_ids, rule_sql=rule_sql)
        errors = dict(ad.stats.get("errors", {}))
        df_rows_map: dict[str, list[dict]] = {}
        df_errors: dict[str, str] = {}
        if df.available():
            df_ad = self._load_datafusion()
            df_rows_map = df_ad.run(rule_ids, rule_sql=rule_sql)
            df_errors = dict(df_ad.stats.get("errors", {}))
        ref = reference_from_frames(
            self.frames,
            self.weather,
            float(self.ds.step_seconds),
            rule_ids,
            tuning,
            input_point=getattr(self.ds, "input_point", None) or [],
            dataset=self.ds,
        )
        for rid in rule_ids:
            pan_metric = None
            rows = sql_rows.get(rid)
            err = next((v for k, v in errors.items() if k.endswith(" " + rid)), None)
            broken = next((i["status"] for i in (ref.get(rid) or {}).values() if str(i.get("status", "")).startswith("ERROR")), None)
            if broken:      # reference_from_frames reports a failing twin as a status instead of raising
                status, v, err = "PANDAS ERROR", None, broken
            elif err or rows is None:
                status, v = "SQL ERROR", None
            elif rid in METRIC_RULE_IDS:
                pan_metric: dict | None = None
                if rows is None:
                    status, v = "SQL ERROR", None
                else:
                    pan_metric = _reference_metric(
                        rid,
                        self.frames,
                        poll_seconds=float(self.ds.step_seconds),
                        utility_interval=getattr(self.ds, "utility_interval", None),
                        utility_monthly=getattr(self.ds, "utility_monthly", None),
                        history=self.history,
                        tuning=tuning,
                    )
                    from open_fdd.notebook.metric_twins import METRIC_ABS_TOL

                    ok, note = compare_metric_rows(
                        rows, pan_metric, metric_keys=METRIC_KEYS[rid], abs_tol=METRIC_ABS_TOL
                    )
                    status = "MATCH" if ok else "MISMATCH"
                    if not ok:
                        err = note
                    ref = ref.copy()
                    ref[rid] = {e: {"pandas": None, "status": "METRIC"} for e in pan_metric}
                    v = None
            elif rid not in ref:
                status, v = "NO PANDAS TWIN", None
            else:
                v = compare({rid: rows}, {rid: ref[rid]}, self.policy,
                            expected_identities=expected_identities_from_dataset(self.ds))
                status, note = classify_compare_status(v, rid, self.policy)
                if note:
                    err = note
            df_rows = df_rows_map.get(rid) if df.available() else None
            df_err = next((v for k, v in df_errors.items() if k.endswith(" " + rid)), None)
            if df.available():
                if df_err:
                    df_ok, df_note = False, df_err
                    df_rows = None
                elif df_rows is None:
                    df_ok, df_note = False, "DataFusion returned no rows"
                elif rid in METRIC_RULE_IDS and rows is not None:
                    from open_fdd.notebook.metric_twins import METRIC_ABS_TOL

                    df_ok, df_note = compare_metric_rows(
                        rows,
                        {str(r["equipment_id"]): r for r in df_rows if r.get("equipment_id")},
                        metric_keys=METRIC_KEYS[rid],
                        abs_tol=METRIC_ABS_TOL,
                    )
                else:
                    df_ok, df_note = df.fault_hours_agree(rows, df_rows)
                    if df_ok and rid in ref:
                        dv = compare({rid: df_rows}, {rid: ref[rid]}, self.policy,
                                     expected_identities=expected_identities_from_dataset(self.ds))
                        note = datafusion_compare_note(dv)
                        if note:
                            df_ok, df_note = False, note
            else:
                df_ok, df_note = True, None
            ev = Evaluation(rid, rows, ref.get(rid), err, status, self.policy)
            if v is not None:
                ev.row_set_mismatches = list(v.row_set_mismatches)
            ev.df_rows = df_rows
            ev.datafusion_error = df_err or (None if df_ok or not df.available() else df_note)
            ev.datafusion_match = None if not df.available() else (df_ok and not df_err)
            if rid in METRIC_RULE_IDS and rows is not None and pan_metric is not None:
                from open_fdd.notebook.metric_twins import build_metric_detail

                ev.metric_pandas = pan_metric
                ev.metric_detail = build_metric_detail(rid, rows, pan_metric, df_rows)
                ev.hours = _metric_hours_slot(rid, ev.metric_detail)
            else:
                ev.hours = _hours(rows, ref.get(rid), df_rows)
            self._cache[(rid, key)] = ev

    def evaluate(self, rule_id: str, tuning: dict | None = None) -> Evaluation:
        """The cached :class:`Evaluation` of one rule (run now when it has not run on this dataset)."""
        key = (rule_id, tuple(sorted((tuning or {}).items())))
        if key not in self._cache:
            self._run([rule_id], tuning)
        return self._cache[key]

    def prefetch(self, rule_ids) -> None:
        """Run every not yet cached rule of ``rule_ids`` in one go (the SQL rules one after the other, on one load)."""
        todo = [r for r in rule_ids if (r, ()) not in self._cache]
        if todo:
            self._run(todo, None)


def _metric_hours_slot(rule_id: str, detail: dict | None) -> dict:
    """Scoreboard slots: primary metric field per equipment (not fault hours)."""
    from open_fdd.notebook.metric_twins import METRIC_PRIMARY_KEY

    pk = METRIC_PRIMARY_KEY[rule_id]
    out: dict[str, list] = {}
    for eid, fields in (detail or {}).items():
        row = next((f for f in fields if f["key"] == pk), None)
        if row is None:
            continue
        out[eid] = [row.get("pandas"), row.get("sql"), row.get("datafusion")]
    return out


def _hours(rows, ref, df_rows=None) -> dict:
    """{equipment: [pandas h | None, DuckDB SQL h | None, DataFusion h | None]}"""
    from open_fdd.notebook import datafusion as df

    out: dict[str, list] = {}
    for e, item in (ref or {}).items():
        out[e] = [item.get("pandas"), None, None]
    for e, h in df.sql_fault_hours(rows).items():
        out.setdefault(e, [None, None, None])[1] = h
    for e, h in df.sql_fault_hours(df_rows).items():
        out.setdefault(e, [None, None, None])[2] = h
    return out


def dataset(equips: int = 2, days: int = 7, profile: str = "basic", seed: int = 0) -> Data:
    """Deterministic synthetic SI data (5-minute samples) of ``equips`` pieces of equipment over ``days`` days.

    ``profile``: ``basic`` (clean) or ``edge`` (jitter, gaps, duplicates); see ``open_fdd.parity.PROFILES``. The same arguments
    give the same data. The latest dataset is the default of ``Rule.compare()`` and ``scoreboard()``.
    """
    from open_fdd.parity import generate

    global _CURRENT
    _CURRENT = Data(generate(seed=seed, equips=equips, days=days, profile=profile))
    return _CURRENT


def current(data=None) -> Data:
    """``data`` as a :class:`Data` (a parity ``Dataset`` is wrapped), else the latest ``dataset(...)``."""
    global _CURRENT
    if data is None:
        if _CURRENT is None:
            _CURRENT = dataset()
        return _CURRENT
    if isinstance(data, Data):
        return data
    if hasattr(data, "history_columns") and hasattr(data, "equipment"):
        return Data(data)
    raise TypeError(f"expected nb.dataset(...) or an open_fdd.parity Dataset, got {type(data).__name__}")
