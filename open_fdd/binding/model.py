"""Vendor-agnostic binding of a Haystack/223P point model to the Open-FDD roles (model, role binding and SI plan), with no NF dependency."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from open_fdd.binding.units import quantity_of, si_unit_of, to_si  # noqa: F401

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
GENERIC = {"point", "his", "cur", "writable"}
ENTITY_TYPES = ("SITE", "EQUIPMENT", "DEVICE")
STRICT_QUANTITY = ("temperature", "pressure", "flow")
FRACTION_UNIT = re.compile(r"^(ratio|fraction|frac|0-1|0\.\.1|0 to 1|unitless ratio)$", re.I)

# Catalog equipment kind -> equipment stamp the pandas rules understand.
KIND_STAMP = {
    "vav": "VAV", "ahu": "AHU", "chiller": "CHILLER", "chwPlant": "CHW_PLANT",
    "cooling_tower": "COOLING_TOWER", "boiler": "BOILER", "heatpump": "HP", "meter": "METER",
    "baseboard": "ZONE_OTHER", "zone_other": "ZONE_OTHER", "weather": "WEATHER", "general": "GENERAL",
}


# ---------------------------------------------------------------------------- data files
@lru_cache(maxsize=1)
def load_catalog() -> dict:
    """``fdd-catalog.json`` shipped in the package."""
    return json.loads((DATA_DIR / "fdd-catalog.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def role_scales() -> dict[str, str]:
    """``role_scales.json``: SQL role -> ``fraction | boolean | percent_rh | text | si:<unit>``."""
    return json.loads((DATA_DIR / "role_scales.json").read_text(encoding="utf-8"))["roles"]


@lru_cache(maxsize=1)
def role_columns() -> dict[str, str]:
    """``role_map.json``: SQL role -> the Haystack column name the pandas rules read."""
    return json.loads((DATA_DIR / "role_map.json").read_text(encoding="utf-8"))


def column_for(role: str) -> str:
    """Pandas column for a rule input.

    The column is the role name the reference rules read (``discharge_air_temperature``).
    ``role`` may be that name, a legacy key (``sat``) or the older hyphenated column
    (``discharge-air-temp``).
    The rule-input name is :func:`open_fdd.point_roles.resolve`.
    """
    from open_fdd.point_roles import pandas_column

    return pandas_column(role)


# ---------------------------------------------------------------------------- model
@dataclass
class Point:
    uuid: str
    name: str
    dis: str
    tags: list[str]
    unit: str
    kind: str
    equip_ref: str
    site_ref: str
    weather_ref: str
    device_ref: str
    cls: str
    latest: dict | None
    rec: dict = field(repr=False, default_factory=dict)

    def has(self, *markers: str) -> bool:
        return all(m in self.tags for m in markers)


@dataclass
class Model:
    sites: list[dict]
    equips: list[dict]
    devices: list[dict]
    points: list[Point]


def id_of(rec: Mapping[str, Any]) -> str:
    return (rec.get("attrs") or {}).get("id") or rec.get("name") or ""


def markers_of(rec: Mapping[str, Any]) -> list[str]:
    return [m for m in ((rec.get("attrs") or {}).get("markers") or "").split(",") if m]


def to_point(rec: Mapping[str, Any]) -> Point:
    a = rec.get("attrs") or {}
    tags = markers_of(rec)
    return Point(
        uuid=rec.get("uuid", ""),
        name=" ".join(t for t in tags if t not in GENERIC and t != "sensor") or rec.get("name", ""),
        dis=a.get("dis") or rec.get("name", ""),
        tags=tags,
        unit=a.get("unit", ""),
        kind=a.get("kind") or "Number",
        equip_ref=a.get("equipRef", ""),
        site_ref=a.get("siteRef", ""),
        weather_ref=a.get("weatherStationRef", ""),
        device_ref=a.get("deviceRef", ""),
        cls=a.get("class", ""),
        latest=rec.get("latestValue"),
        rec=dict(rec),
    )


def site_name(model: Model, site_id: str) -> str:
    for s in model.sites:
        if id_of(s) == site_id:
            return (s.get("attrs") or {}).get("dis") or s.get("name") or site_id
    return site_id


# ---------------------------------------------------------------------------- binding
def has_kind_marker(markers: set[str], m: str) -> bool:
    """A catalog kind marker on an equip. A Haystack 4 conjunct (``hot-water-plant``) matches the literal tag or every
    part (``hot``, ``water``, ``plant``); twin of static/fdd.js ``hasKindMarker``."""
    return m in markers or ("-" in m and all(x in markers for x in m.split("-")))


def equip_kinds(equip: Mapping[str, Any], catalog: Mapping | None = None) -> list[str]:
    cat = catalog or load_catalog()
    ms = set(markers_of(equip))
    return [k for k, marks in cat["equipment_kinds"].items() if any(has_kind_marker(ms, m) for m in marks)]


def _is_web(role: str, definition: Mapping | None = None) -> bool:
    """Weather roles bind only weather points. ``web_*`` is the older prefix; ``weather_service_*`` is the role name."""
    if definition and definition.get("binding_scope") == "weather":
        return True
    return role.startswith("web_") or role.startswith("weather_service_")


def equip_parent_markers(equip: Mapping[str, Any] | None, catalog: Mapping | None = None) -> set[str] | None:
    """Markers of the parent equipment, plus ``equip_marker_implies`` (``vav`` counts as ``airTerminalUnit``).

    ``None`` when no equipment was passed: the point-only score, for a lookup that is not one equip.
    """
    if equip is None:
        return None
    raw = set(markers_of(equip))
    implies = ((catalog or {}).get("equip_marker_implies") or {})
    out = set(raw)
    for marker in raw:
        out.update(implies.get(marker) or [])
    return out


def parent_allows(definition: Mapping, parent: set[str] | None) -> bool:
    """``equip_markers`` must all be on the parent; ``equip_forbid`` must all be absent. No parent skips the check."""
    if parent is None:
        return True
    if any(not has_kind_marker(parent, marker) for marker in (definition.get("equip_markers") or [])):
        return False
    return not any(has_kind_marker(parent, marker) for marker in (definition.get("equip_forbid") or []))


def marker_score(tags: Iterable[str], definition: Mapping) -> int:
    """2 when ``tags`` carries every one of the role's own ``markers``, 1 for every marker of one ``alt_markers`` set, else 0.

    Either way the tags must also carry every one of the role's ``custom_markers``.
    """
    have = set(tags)

    def carries(need: Iterable[str] | None) -> bool:
        return bool(need) and all(marker in have for marker in need)

    if any(marker not in have for marker in definition.get("custom_markers") or []):
        return 0
    if carries(definition.get("markers")):
        return 2
    return 1 if any(carries(need) for need in definition.get("alt_markers") or []) else 0


def score_point(*, tags: Iterable[str], cls: str, weather: bool, role: str, definition: Mapping,
                parent: set[str] | None = None) -> int:
    """How well a point fills ``role``: 3 NF class, 2 the role's own markers, 1 an ``alt_markers`` set, 0 not at all.

    ``parent`` is the expanded parent-equipment marker set. Omit it only for a lookup that is not one equip.
    """
    if definition.get("binding_scope") == "derived":   # computed by the consumer, never bound from tags
        return 0
    if _is_web(role, definition) != weather:
        return 0
    if not parent_allows(definition, parent):
        return 0
    have = list(tags)
    if any(marker in have for marker in (definition.get("forbid") or [])):
        return 0
    if cls and cls in (definition.get("classes") or []):
        return 3
    return marker_score(have, definition)


def role_score(p: Point, role: str, definition: Mapping, parent: set[str] | None = None) -> int:
    """How well ``p`` fills ``role`` (0 = not at all): class 3, own markers 2, ``alt_markers`` 1."""
    return score_point(tags=p.tags, cls=p.cls, weather=p.has("weather"), role=role, definition=definition, parent=parent)


def bind_roles(roles: Iterable[str], pool: list[Point], catalog: Mapping | None = None,
               equip: Mapping[str, Any] | None = None) -> dict[str, list[Point]]:
    """Points of ``pool`` that fill each role, best first (class, own markers, ``alt_markers``, then by name).

    ``equip`` is the parent equipment. Its markers gate ``equip_markers`` / ``equip_forbid``.
    """
    cat = catalog or load_catalog()
    parent = equip_parent_markers(equip, cat)
    out: dict[str, list[Point]] = {}
    for role in roles:
        d = cat["roles"].get(role)
        scored = [] if not d else [(role_score(p, role, d, parent), p) for p in pool]
        out[role] = [p for s, p in sorted(((s, p) for s, p in scored if s > 0),
                                          key=lambda sp: (-sp[0], sp[1].name))]
    return out


def equip_pool(equip: Mapping[str, Any], model: Model) -> list[Point]:
    """An equip's tagged points plus its site's weather points. Never crosses sites (equip ids are
    only unique within a site)."""
    eid = id_of(equip)
    site = (equip.get("attrs") or {}).get("siteRef", "")
    return [p for p in model.points
            if p.has("point") and (not site or p.site_ref == site) and (p.equip_ref == eid or p.has("weather"))]


def roles_for_kinds(kinds: Iterable[str], catalog: Mapping | None = None) -> list[str]:
    """Every role a rule applicable to these equipment kinds reads (required + optional)."""
    cat = catalog or load_catalog()
    ks = set(kinds)
    seen: dict[str, None] = {}
    for rule in cat["rules"]:
        rk = rule.get("equipment_kinds") or []
        if rk and not (ks & set(rk)):
            continue
        for r in [*rule.get("required_roles", []), *rule.get("optional_roles", [])]:
            seen.setdefault(r, None)
    return list(seen)


@dataclass
class EquipBinding:
    site: str
    equip: str
    dis: str
    kinds: list[str]
    equip_rec: dict = field(repr=False)
    roles: dict[str, list[Point]]  # only roles with at least one candidate

    @property
    def stamp(self) -> str:
        for k in KIND_STAMP:
            if k in self.kinds:
                return KIND_STAMP[k]
        return ""

    def best(self) -> dict[str, Point]:
        """The point each role reads: the best match whose unit the role can use, else the best match (skipped with its reason)."""
        return {r: next((p for p in pts if si_plan_for(r, p).convert is not None), pts[0])
                for r, pts in self.roles.items() if pts}


def bind_equipment(model: Model, roles: Iterable[str] | None = None, site: str | None = None,
                   equip: str | None = None, catalog: Mapping | None = None) -> list[EquipBinding]:
    """Bind roles for every equip (optionally one site / one equip, matched on id or display name)."""
    cat = catalog or load_catalog()
    want_roles = list(roles) if roles else None
    out: list[EquipBinding] = []
    for e in model.equips:
        a = e.get("attrs") or {}
        e_site = a.get("siteRef", "")
        if site and site not in (e_site, site_name(model, e_site)):
            continue
        if equip and equip.lower() not in (id_of(e).lower(), str(a.get("dis") or e.get("name") or "").lower()):
            continue
        kinds = equip_kinds(e, cat)
        candidate_roles = want_roles or roles_for_kinds(kinds, cat)
        bound = bind_roles(candidate_roles, equip_pool(e, model), cat, e)
        out.append(EquipBinding(e_site, id_of(e), a.get("dis") or e.get("name") or id_of(e), kinds, e,
                                {r: pts for r, pts in bound.items() if pts}))
    return out


# ---------------------------------------------------------------------------- SI plan
def role_quantity(role: str, catalog: Mapping | None = None) -> str | None:
    cat = catalog or load_catalog()
    name = str((cat["roles"].get(role) or {}).get("name") or role)
    if re.search(r"request|count", name):
        return None
    if re.search(r"temp|dewpoint|wetbulb", name):
        return "temperature"
    if "pressure" in name:
        return "pressure"
    if re.search(r"airflow|(^|-)flow($|-)", name):
        return "flow"
    return None


@dataclass
class RolePlan:
    convert: Callable[[Any], Any] | None  # vectorised over a pandas Series; None = role skipped
    unit: str
    reason: str = ""
    scaled: bool = False


def si_plan_for(role: str, p: Point, catalog: Mapping | None = None) -> RolePlan:
    """SI scale and offset for one bound role."""
    unit = p.unit or ""
    probe = to_si(1, unit)
    scale = role_scales().get(role) or (load_catalog()["roles"].get(role) or {}).get("scale")
    is_bool = bool(re.match(r"^bool", p.kind or "", re.I))
    skip = lambda why: RolePlan(None, unit, why)  # noqa: E731
    pct = bool(probe) and probe.quantity == "percent" and not re.search("rh", unit, re.I)
    if scale in ("fraction", "boolean"):
        if scale == "fraction":
            if is_bool or FRACTION_UNIT.match(unit):
                return RolePlan(lambda s: s, "fraction")
            if pct:
                return RolePlan(lambda s: s / 100.0, "fraction", scaled=True)
            return skip(f'is a fraction 0-1 but unit "{unit}" is not a percent or fraction' if unit
                        else "is a fraction 0-1 but its point has no unit (0-100 or 0-1 cannot be told apart)")
        if probe and not pct and not FRACTION_UNIT.match(unit):
            return skip(f'is a 0/1 status but unit "{unit}" is a {probe.quantity}')
        div = (not is_bool) and pct

        def to_bool(s, div=div):
            x = s / 100.0 if div else s
            if not hasattr(x, "where"):
                try:
                    v = float(x)
                except (TypeError, ValueError):
                    return None
                return v if -1e-9 <= v <= 1 + 1e-9 else None
            return x.where((x >= -1e-9) & (x <= 1 + 1e-9)).clip(0.0, 1.0)

        return RolePlan(to_bool, "bool", scaled=div)
    if scale == "PERCENT":
        # The declared unit and kind decide, never the size of the values: a valve at 1 % is not a valve at 100 %.
        if is_bool:  # on is 100 %, also when the history stores a Bool as 0/100
            return RolePlan(lambda s: (s != 0).astype("float64").mul(100.0).where(s.notna()), "PERCENT", scaled=True)
        if FRACTION_UNIT.match(unit):
            return RolePlan(lambda s: s * 100.0, "PERCENT", scaled=True)
        if pct:
            return RolePlan(lambda s: s, "PERCENT")
        return skip(f'is a percent 0-100 but unit "{unit}" is not a percent or fraction' if unit
                    else "is a percent 0-100 but its point has no unit (0-100 or 0-1 cannot be told apart)")
    if scale == "text":
        return skip("is a text role; numeric history cannot feed it")
    want = role_quantity(role, catalog)
    if probe:
        if want and probe.quantity != want:
            return skip(f'is a {want} but unit "{unit}" is a {probe.quantity}')
        from open_fdd.binding.units import convert_series
        return RolePlan(lambda s, u=unit: convert_series(s, u)[0], probe.unit)
    if want in STRICT_QUANTITY:
        return skip(f"({want}) has " + (f'unknown unit "{unit}"' if unit else "no unit"))
    return RolePlan(lambda s: s, unit)


def frames_from_samples(
    scope: list[EquipBinding],
    data: Mapping[str, list],
    window_sec: int = 300,
    pins: Mapping[tuple[str, str], Mapping[str, Point]] | None = None,
    sweep_marker: str | None = None,
) -> dict[tuple[str, str], "Any"]:
    """The frame assembly of ``equipment_frames`` for samples already fetched (``{uuid: [(utc datetime, value)]}``).

    Shared by every path that feeds the pandas rules (NF ``point/data``, the SPARQL data client) so they build the
    same SI frames. ``pins`` (``{(site, equip): {role: Point}}``) override the catalog's best point for a role
    (an explicit ``ofddRole`` / ``?role`` binding).

    ``sweep_marker`` (e.g. ``"sensor"``): the SV sweep population is the numeric columns whose bound point carries
    that marker, stamped as ``df.attrs["sweep_units"]`` (column -> SI unit) and preferred by the rule runner over
    ``role_units``. Default ``None`` keeps the earlier behaviour (every unit-bearing column is swept).
    """
    import pandas as pd

    out: dict[tuple[str, str], pd.DataFrame] = {}
    for b in scope:
        cols: dict[str, Any] = {}
        bindings: dict[str, dict] = {}
        units: dict[str, str] = {}
        skipped: dict[str, str] = {}
        sweep: dict[str, str] = {}
        best = {**b.best(), **dict((pins or {}).get((b.site, b.equip)) or {})}
        for role, p in best.items():
            samples = data.get(p.uuid) or []
            if not samples:
                skipped[role] = "no history in the requested range"
                continue
            col = column_for(role)
            idx = pd.DatetimeIndex([t for t, _ in samples], tz="UTC")
            if role_scales().get(role) == "text" and any(isinstance(v, str) for _, v in samples):
                # a text role (occupancy mode, ...) keeps its text; NF point/data only ever returns numbers
                if col not in cols:
                    cols[col] = pd.Series([v for _, v in samples], index=idx)  # pandas infers the text dtype
                    units[col] = ""
                    bindings[col] = {"role": role, "uuid": p.uuid, "name": p.dis, "unit": "", "source_unit": p.unit,
                                     "class": p.cls}
                continue
            plan = si_plan_for(role, p)
            if plan.convert is None:
                skipped[role] = plan.reason
                continue
            if col in cols:
                continue
            series = pd.Series([v for _, v in samples], index=idx, dtype="float64")
            cols[col] = plan.convert(series)
            units[col] = plan.unit
            if sweep_marker and p.has(sweep_marker) and plan.unit:
                sweep[col] = plan.unit
            bindings[col] = {"role": role, "uuid": p.uuid, "name": p.dis, "unit": plan.unit,
                             "source_unit": p.unit, "class": p.cls}
        if not cols:
            continue
        df = pd.DataFrame(cols).sort_index()
        df.index.name = "timestamp_utc"
        df.attrs.update({
            "equipment_id": b.equip, "site_id": b.site, "equipment_type": b.stamp,
            "role_units": units, "bindings": bindings, "skipped": skipped, "window_sec": window_sec,
            "equipment_name": b.dis,
        })
        if sweep_marker:
            df.attrs["sweep_units"] = sweep
        out[(b.site, b.equip)] = df
    return out


def default_range(days: float, now: datetime | None = None) -> tuple[datetime, datetime]:
    end = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    return end - timedelta(days=days), end


def _rule_input(role: str) -> str:
    from open_fdd.point_roles import resolve

    return resolve(role) or role


def model_summary(model: Model, bindings: list[EquipBinding] | None = None) -> list[dict]:
    """Plain dicts: one per equip with its kinds and the point bound to each role."""
    out = []
    for b in bindings if bindings is not None else bind_equipment(model):
        best = b.best()
        out.append({
            "site": b.site, "equip": b.equip, "dis": b.dis, "kinds": b.kinds, "type": b.stamp,
            "roles": {r: {"input": _rule_input(r), "column": column_for(r), "point": p.dis,
                          "uuid": p.uuid, "unit": p.unit, "scale": role_scales().get(r, "")}
                      for r, p in best.items()},
        })
    return out
