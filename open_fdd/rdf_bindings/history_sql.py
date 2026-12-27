"""SQL that turns the shared ``fdd.rdf_*`` bindings plus your historian into the rule input relations.

The host supplies one relation of raw samples, usually a view over its own tables::

    site_id, external_ref_id, timestamp_utc, value     -- value in the point's native unit

:func:`history_insert_sql` renders plain ``INSERT`` statements for one fault rule. They run unchanged on
PostgreSQL/Timescale and DuckDB, need no graph library, and are the only place where the binding's unit conversion is
applied::

    python -m open_fdd.rdf_bindings.history_sql FC3 --samples my_schema.samples

* Equipment rules fill ``history``. Sensor rules (``SV-*``) fill ``sensor_history`` with one series per sensor, and
  ``history`` with the run proof and setpoints they read from the equipment.
* Only bindings whose validation row conforms are used. Everything else keeps its reason in ``fdd.rdf_validation_status``.
* Two samples of one point at the same instant keep the larger value, the loader policy of the input contract.
* ``equipment_id`` is ``fdd.rdf_equipment.equipment_id``, which is unique across sites, so sites cannot mix.
* ``operating_status`` comes from the equipment's own bound proof role (``sql/fdd/run_proof.json``: status first, then
  command). With no bound proof it stays NULL and the rule reports ``no_run_proof``. Proof is never assumed.
* With a window, ``sweep_series`` declares every bound sensor, so SV-STALE also reports one that sent nothing at all.

Each rule gets the points it reads and no others. FAULT-ELAPSED-HOURS and ZONE-COMFORT-PCT read one point, so a gap in it has no rows here,
while a history of all the equipment's points has some: the covered time around a gap can differ by up to an hour.

The host still loads what does not come from equipment points: ``weather``, ``utility_interval``, ``utility_monthly`` and the
derived ``zone_satisfied_fraction``.
"""
from __future__ import annotations

import argparse
import re
from datetime import datetime
from typing import Sequence

from open_fdd.rdf_bindings.catalog_shapes import catalog_computations
from open_fdd.rdf_bindings.ingest import (
    ComputationPilot,
    load_pilot_manifest,
    optional_roles_for_computation,
    required_roles_for_computation,
)
from open_fdd.run_proof import RUN_PROOF_COLUMN, spec

_RELATION = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)?$")
_ROLE = re.compile(r"^[a-z][a-z0-9_]*$")

_BOUND = """bound AS (
  SELECT e.equipment_id, b.site_id, b.role, b.external_ref_id, b.target_si_unit, b.si_scale, b.si_offset
  FROM fdd.rdf_point_bindings b
  JOIN fdd.rdf_equipment e ON e.site_id = b.site_id AND e.equipment_uri = b.equipment_uri
  JOIN fdd.rdf_validation_status v
    ON v.site_id = b.site_id AND v.equipment_uri = b.equipment_uri
   AND v.computation_id = b.computation_id AND v.subject_id = b.subject_id
  WHERE b.computation_id = '{computation_id}' AND v.conforms
    AND b.unit_evidence_valid AND b.external_ref_id IS NOT NULL
)"""
# Equipment points of a sensor rule: usable as soon as one of the equipment's sensors is.
_CONTEXT = """bound AS (
  SELECT e.equipment_id, b.site_id, b.role, b.external_ref_id, b.target_si_unit, b.si_scale, b.si_offset
  FROM fdd.rdf_point_bindings b
  JOIN fdd.rdf_equipment e ON e.site_id = b.site_id AND e.equipment_uri = b.equipment_uri
  JOIN (
    SELECT DISTINCT site_id, equipment_uri FROM fdd.rdf_validation_status
    WHERE computation_id = '{computation_id}' AND conforms
  ) v ON v.site_id = b.site_id AND v.equipment_uri = b.equipment_uri
  WHERE b.computation_id = '{computation_id}' AND b.subject_id = ''
    AND b.unit_evidence_valid AND b.external_ref_id IS NOT NULL
)"""


def _computation(computation_id: str) -> ComputationPilot:
    for comp in [*catalog_computations(), *load_pilot_manifest().computations]:
        if comp.computation_id == computation_id:
            return comp
    raise KeyError(f"no consumer shape is registered for {computation_id!r}")


def _checked(value: str, pattern: re.Pattern[str]) -> str:
    if not pattern.match(value):
        raise ValueError(f"not a plain SQL identifier: {value!r}")
    return value


def _history_sql(roles: Sequence[str], *, bound: str, samples: str) -> str:
    """One row per equipment and time, one column per role, plus the resolved run proof."""
    own = spec()["own"]
    columns = [_checked(role, _ROLE) for role in dict.fromkeys(roles) if role != RUN_PROOF_COLUMN]
    rank = "\n".join(
        f"      WHEN '{_checked(role, _ROLE)}' THEN {n}" for n, role in enumerate([*own["status"], *own["command"]], 1)
    )
    pivots = ",\n".join(f"  MAX(CASE WHEN role = '{role}' THEN value_si END) AS {role}" for role in columns)
    return f"""INSERT INTO history (equipment_id, timestamp_utc, {", ".join(columns)}, {RUN_PROOF_COLUMN})
WITH {bound},
ranked AS (
  SELECT bound.*, CASE role
{rank}
    END AS proof_rank
  FROM bound
),
proven AS (
  SELECT ranked.*, MIN(proof_rank) OVER (PARTITION BY equipment_id) AS best_proof FROM ranked
),
converted AS (
  SELECT p.equipment_id, p.role, p.proof_rank, p.best_proof, s.timestamp_utc,
    s.value * p.si_scale + p.si_offset AS value_si
  FROM proven p
  JOIN {samples} s ON s.site_id = p.site_id AND s.external_ref_id = p.external_ref_id
)
SELECT equipment_id, timestamp_utc,
{pivots},
  MAX(CASE WHEN proof_rank = best_proof THEN value_si END) AS {RUN_PROOF_COLUMN}
FROM converted
GROUP BY equipment_id, timestamp_utc;
"""


def _sensor_history_sql(*, bound: str, samples: str) -> str:
    return f"""INSERT INTO sensor_history (equipment_id, series_id, sensor_role, unit, timestamp_utc, value)
WITH {bound}
SELECT b.equipment_id, b.external_ref_id, b.role, b.target_si_unit, s.timestamp_utc,
  MAX(s.value * b.si_scale + b.si_offset)
FROM bound b
JOIN {samples} s ON s.site_id = b.site_id AND s.external_ref_id = b.external_ref_id
GROUP BY b.equipment_id, b.external_ref_id, b.role, b.target_si_unit, s.timestamp_utc;
"""


def _sweep_series_sql(window: tuple[datetime, datetime], *, bound: str) -> str:
    start, end = window
    if start.tzinfo is None or end.tzinfo is None or start >= end:
        raise ValueError("the window needs two time-zone aware times, start before end")
    return f"""INSERT INTO sweep_series (equipment_id, series_id, sensor_role, unit, window_start, window_end)
WITH {bound}
SELECT equipment_id, external_ref_id, role, target_si_unit,
  TIMESTAMPTZ '{start.isoformat(sep=" ")}', TIMESTAMPTZ '{end.isoformat(sep=" ")}'
FROM bound;
"""


def history_insert_sql(computation_id: str, *, samples: str, window: tuple[datetime, datetime] | None = None) -> str:
    """Render the ``INSERT`` statements that load one rule's inputs. ``window`` only matters to sensor rules."""
    comp = _computation(computation_id)
    samples = _checked(samples, _RELATION)
    quoted = comp.computation_id.replace("'", "''")
    bound = _BOUND.format(computation_id=quoted)
    if comp.subject_grain != "sensor":
        roles = (*required_roles_for_computation(comp), *optional_roles_for_computation(comp))
        return _history_sql(roles, bound=bound, samples=samples)
    statements = [_sensor_history_sql(bound=bound, samples=samples)]
    if comp.context_roles:
        context = _CONTEXT.format(computation_id=quoted)
        statements.append(_history_sql(comp.context_roles, bound=context, samples=samples))
    if window:
        statements.append(_sweep_series_sql(window, bound=bound))
    return "\n".join(statements)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Print the SQL that loads a computation's inputs from the RDF bindings.")
    ap.add_argument("computation_id")
    ap.add_argument("--samples", default="historian_samples", help="your sample relation (schema.name)")
    ap.add_argument("--window", nargs=2, type=datetime.fromisoformat, metavar=("START", "END"), help="ISO times with an offset")
    args = ap.parse_args(argv)
    window = tuple(args.window) if args.window else None
    print(history_insert_sql(args.computation_id, samples=args.samples, window=window), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
