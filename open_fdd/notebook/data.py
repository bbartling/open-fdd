"""The dataset a notebook runs on, and the cache of what ran on it.

``dataset(equips=2, days=7)`` generates deterministic synthetic SI data (``open_fdd.parity.generate``). The first rule that
runs loads it into in-process DuckDB with the shipped SQL pack; the pandas twin runs on the same data. Both results are kept, so
``Rule.compare`` after ``scoreboard`` costs nothing.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from open_fdd.notebook import _data

_CURRENT: "Data | None" = None


@dataclass
class Evaluation:
    """SQL rows and pandas result of one rule on one dataset, plus the policy verdict."""

    rule_id: str
    sql_rows: list[dict] | None
    ref: dict | None                       # {equipment: {"pandas": hours | None, "status": str, ...}} or None: no pandas twin
    error: str | None
    status: str
    policy: object = None
    hours: dict = field(default_factory=dict)   # {equipment: [pandas h | None, SQL h | None]}


class Data:
    """Synthetic SI data of ``equips`` equipment over ``days`` days, with its SQL (DuckDB) and pandas runs cached."""

    def __init__(self, ds):
        from open_fdd.parity import Policy

        self.ds = ds
        self.equipment = [e["equipment_id"] for e in ds.equipment]
        self.policy = Policy.default(profile=ds.profile, dataset=None)
        self._adapter = None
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

    def close(self) -> None:
        """Release the DuckDB connection (it is reopened on the next run)."""
        if self._adapter is not None:
            self._adapter.close()
            self._adapter = None
        if self._core is not None:
            self._core[0].__exit__(None, None, None)
            self._core = None

    def _run(self, rule_ids: list[str], tuning: dict | None) -> None:
        """Run the SQL and the pandas twin of ``rule_ids`` and fill the cache (a tuning is one rule at a time)."""
        from open_fdd.parity import compare
        from open_fdd.parity.pandas_ref import reference_from_frames
        from open_fdd.notebook.render import render_sql

        key = tuple(sorted((tuning or {}).items()))
        ad = self._load()
        rule_sql = {r: render_sql(r, tuning) for r in rule_ids} if tuning else None
        sql_rows = ad.run(rule_ids, rule_sql=rule_sql)
        errors = dict(ad.stats.get("errors", {}))
        ref = reference_from_frames(
            self.frames, self.weather, float(self.ds.step_seconds), rule_ids, tuning,
            input_point=getattr(self.ds, "input_point", None) or [],
        )
        for rid in rule_ids:
            rows = sql_rows.get(rid)
            err = next((v for k, v in errors.items() if k.endswith(" " + rid)), None)
            broken = next((i["status"] for i in (ref.get(rid) or {}).values() if str(i.get("status", "")).startswith("ERROR")), None)
            if broken:      # reference_from_frames reports a failing twin as a status instead of raising
                status, v, err = "PANDAS ERROR", None, broken
            elif err or rows is None:
                status, v = "SQL ERROR", None
            elif rid not in ref:
                status, v = "NO PANDAS TWIN", None
            else:
                v = compare({rid: rows}, {rid: ref[rid]}, self.policy)
                if rid in v.diverged:
                    status = "KNOWN DIFFERENCE" if rid in self.policy.known else "MISMATCH"
                elif rid in v.per_rule or rid in v.no_run_proof:
                    status = "MATCH"
                else:
                    status = "NOT COMPARED"
            ev = Evaluation(rid, rows, ref.get(rid), err, status, self.policy)
            ev.hours = _hours(rows, ref.get(rid))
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


def _hours(rows, ref) -> dict:
    """{equipment: [pandas h | None, SQL h | None]}"""
    from open_fdd.parity.policy import sql_rows_by_equipment

    out = {}
    for e, item in (ref or {}).items():
        out[e] = [item.get("pandas"), None]
    for e, row in sql_rows_by_equipment(rows).items():
        h = row.get("fault_hours")
        out.setdefault(e, [None, None])[1] = None if h is None else float(h)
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
