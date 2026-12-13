"""Haystack model from NF, role binding and SI equipment frames for the pandas rules.

Mirrors the NF app so a pandas run and the app's SQL run see the same inputs:

  * ``load_model``      = ``nf-app/static/model.js`` ``loadModel`` (model layer entities, then every
                          point of each site from the default layer, merged tags + latest value)
  * ``bind_equipment``  = ``nf-app/static/fdd.js`` ``bindRoles`` / ``equipPool`` / ``roleScore``
                          (site scoped; weather points only fill ``web_*`` roles; a class match
                          ranks before a marker match; the parent equipment gates ``equip_markers``
                          and ``equip_forbid``, and ``vav`` counts as ``airTerminalUnit``)
  * ``equipment_frames``= ``nf-app/hooks/fdd.js`` ``siPlan`` (SI by unit, percent -> fraction for
                          fraction roles, booleans 0/1, unitless fraction roles skipped)

Nothing site-specific lives here: sites, equipment, points and units all come from NF.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable, Mapping

from open_fdd.binding.model import (  # noqa: F401  re-exported: the generic binding lives in open_fdd.binding
    DATA_DIR, ENTITY_TYPES, FRACTION_UNIT, GENERIC, KIND_STAMP, STRICT_QUANTITY, EquipBinding, Model, Point,
    RolePlan, _is_web, _rule_input, bind_equipment, bind_roles, column_for, default_range, equip_kinds,
    equip_pool, frames_from_samples, has_kind_marker, id_of, load_catalog, markers_of, model_summary,
    role_columns, role_quantity, role_scales, role_score, roles_for_kinds, si_plan_for,
    site_name, to_point,
)
from open_fdd.binding.units import quantity_of, si_unit_of, to_si  # noqa: F401
from open_fdd.nf.client import NFClient, NFError


# ---------------------------------------------------------------------------- model
def load_model(client: NFClient) -> Model:
    """Sites, equipment, devices (model layer) and every point of each site (default layer)."""
    recs = client.query_all("model")
    of = lambda t: [r for r in recs if r.get("pointType") == t]  # noqa: E731
    sites, equips, devices = of("SITE"), of("EQUIPMENT"), of("DEVICE")
    if not sites:
        raise NFError("no Haystack site in this NF's model layer; tag the site, equipment and points first")
    points: list[Point] = []
    for s in sites:
        recs_s = client.query_all("default", {"field": {"property": "siteRef", "text": id_of(s)}})
        points.extend(to_point(r) for r in recs_s if r.get("pointType") not in ENTITY_TYPES)
    return Model(sites, equips, devices, points)


# ---------------------------------------------------------------------------- frames
def _frame_scope(model: Model, roles, site, equip) -> list[EquipBinding]:
    return [b for b in bind_equipment(model, roles=roles, site=site, equip=equip) if b.roles]


def equipment_frames(
    client: NFClient,
    model: Model,
    start: datetime,
    end: datetime,
    window_sec: int = 300,
    roles: Iterable[str] | None = None,
    site: str | None = None,
    equip: str | None = None,
    assume_single_feeder: bool = True,
) -> dict[tuple[str, str], "Any"]:
    """``{(site_id, equip_id): DataFrame}`` ready for ``open_fdd.rules``.

    * UTC DatetimeIndex, one column per bound role (pandas Haystack name, e.g. ``discharge-air-temp``)
    * values in SI, scaled per the role's declared scale
    * ``df.attrs``: ``equipment_id``, ``site_id``, ``equipment_type`` (stamp), ``role_units``
      (column -> unit), ``bindings`` (column -> {role, uuid, name, unit, source_unit, class}),
      ``skipped`` (role -> reason), ``window_sec``
    Equipment with no usable data in the range is left out.

    A feeder run proof (``airRef`` / water ref, or the site's only AHU when a VAV has no ``airRef``) is fetched
    with the equipment's own points and stamped as ``run-proof``, including when ``--equip`` does not include the feeder.
    """
    from open_fdd.run_proof import RUN_PROOF_COLUMN, feeder_proof_points

    scope = _frame_scope(model, roles, site, equip)
    proofs = feeder_proof_points(model, assume_single_feeder=assume_single_feeder)
    scope_keys = {(b.site, b.equip) for b in scope}
    uuids: list[str] = []
    for b in scope:
        uuids.extend(p.uuid for p in b.best().values())
    uuids.extend(proofs[k][0].uuid for k in scope_keys if k in proofs)
    data = client.point_data(sorted(set(uuids)), start, end, window_sec=window_sec) if uuids else {}
    frames = frames_from_samples(scope, data, window_sec)
    _stamp_feeder_proof(frames, data, {k: proofs[k] for k in scope_keys if k in proofs})
    return frames


def _stamp_feeder_proof(frames, data: Mapping[str, list], proofs: Mapping[tuple[str, str], tuple]) -> None:
    """Write the feeder's proof samples onto ``run-proof`` (same SI plan as a bound role)."""
    import pandas as pd

    from open_fdd.run_proof import RUN_PROOF_COLUMN

    for key, (point, role, via) in proofs.items():
        df = frames.get(key)
        if df is None or (RUN_PROOF_COLUMN in df.columns and df[RUN_PROOF_COLUMN].notna().any()):
            continue
        samples = data.get(point.uuid) or []
        if not samples:
            continue
        plan = si_plan_for(role, point)
        if plan.convert is None:
            continue
        idx = pd.DatetimeIndex([t for t, _ in samples], tz="UTC")
        series = plan.convert(pd.Series([v for _, v in samples], index=idx, dtype="float64"))
        df[RUN_PROOF_COLUMN] = series.reindex(df.index)
        df.attrs["run_proof_source"] = via
        df.attrs["run_proof_equip"] = point.equip_ref
