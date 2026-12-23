"""SQL that turns the shared ``fdd.rdf_*`` bindings plus your historian into the rule input relations.

The host supplies one relation of raw samples, usually a view over its own tables::

    site_id, external_ref_id, timestamp_utc, value     -- value in the point's native unit, one row per series and time

:func:`history_insert_sql` renders one plain ``INSERT`` for a computation. It runs unchanged on PostgreSQL/Timescale and
DuckDB, needs no graph library, and is the only place where the binding's unit conversion is applied::

    python -m open_fdd.rdf_bindings.history_sql FC3 --samples my_schema.samples

* Only bindings whose validation row conforms are used. Everything else keeps its reason in ``fdd.rdf_validation_status``.
* ``history.equipment_id`` is ``fdd.rdf_equipment.equipment_id``, which is unique across sites, so sites cannot mix.
* ``operating_status`` comes from a bound proof role (``sql/fdd/run_proof.json``: status first, then command). With no
  bound proof it stays NULL and the rule reports ``no_run_proof``. Proof is never assumed.
"""
from __future__ import annotations

import argparse
import re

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

_BOUND = """WITH bound AS (
  SELECT e.equipment_id, b.site_id, b.role, b.external_ref_id, b.target_si_unit, b.si_scale, b.si_offset
  FROM fdd.rdf_point_bindings b
  JOIN fdd.rdf_validation_status v
    ON v.site_id = b.site_id AND v.equipment_uri = b.equipment_uri
   AND v.computation_id = b.computation_id AND v.subject_id = b.subject_id
  JOIN fdd.rdf_equipment e ON e.site_id = b.site_id AND e.equipment_uri = b.equipment_uri
  WHERE b.computation_id = '{computation_id}' AND v.conforms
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


def history_insert_sql(computation_id: str, *, samples: str) -> str:
    """Render the ``INSERT`` into ``history`` (equipment rules) or ``sensor_history`` (one series per sensor)."""
    comp = _computation(computation_id)
    samples = _checked(samples, _RELATION)
    bound = _BOUND.format(computation_id=comp.computation_id.replace("'", "''"))
    if comp.subject_grain == "sensor":
        return f"""INSERT INTO sensor_history (equipment_id, series_id, sensor_role, unit, timestamp_utc, value)
{bound}
SELECT b.equipment_id, b.external_ref_id, b.role, b.target_si_unit, s.timestamp_utc,
  s.value * b.si_scale + b.si_offset
FROM bound b
JOIN {samples} s ON s.site_id = b.site_id AND s.external_ref_id = b.external_ref_id
"""
    own = spec()["own"]
    proof_order = [*own["status"], *own["command"]]
    roles = dict.fromkeys((*required_roles_for_computation(comp), *optional_roles_for_computation(comp)))
    roles.pop(RUN_PROOF_COLUMN, None)
    columns = [_checked(role, _ROLE) for role in roles]
    rank = "\n".join(f"      WHEN '{_checked(role, _ROLE)}' THEN {n}" for n, role in enumerate(proof_order, 1))
    pivots = ",\n".join(f"  MAX(CASE WHEN role = '{role}' THEN value_si END) AS {role}" for role in columns)
    return f"""INSERT INTO history (equipment_id, timestamp_utc, {", ".join(columns)}, {RUN_PROOF_COLUMN})
{bound},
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
GROUP BY equipment_id, timestamp_utc
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Print the SQL that loads a computation's inputs from the RDF bindings.")
    ap.add_argument("computation_id")
    ap.add_argument("--samples", default="historian_samples", help="your sample relation (schema.name)")
    args = ap.parse_args(argv)
    print(history_insert_sql(args.computation_id, samples=args.samples), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
