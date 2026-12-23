"""Role binding contract for analytics computations (#2118 Gate 0).

Fault rules keep flat ``required_roles`` from the SQL catalog. Analytics stems may declare
``any_of`` groups (OR-ed alternatives) in ``contract/gate0_schema.json``, matching
``sql/analytics/roles.json`` notes.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping, Sequence

from open_fdd.rdf_bindings import reason_codes as rc
from open_fdd.rdf_bindings.units import binding_row_unit_valid

_GATE0_SCHEMA = Path(__file__).resolve().parent / "contract" / "gate0_schema.json"


# Derived by the host, never a point: run proof and the zone roll-up.
DERIVED_ROLES = frozenset({"operating_status", "zone_satisfied_fraction"})


@lru_cache(maxsize=None)
def rule_input_roles(rule_id: str) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """``(required, optional, proof)`` point roles of a fault rule.

    Required roles come from the catalog. Optional ones are the other contract roles its shipped SQL reads, so the list
    cannot fall behind the SQL. ``proof`` holds the remaining run-proof roles, for a rule that reads ``operating_status``:
    any one of them can prove the equipment runs, so two points on one of them make only that role unusable.
    """
    from open_fdd.binding.model import load_catalog
    from open_fdd.parity.packaged_sql_data import load_json

    catalog = load_catalog()
    rule = next(r for r in catalog["rules"] if r["id"] == rule_id)
    sql = re.sub(r"--[^\n]*|'[^']*'", " ", load_json("pack-postgres.json")["rules"][rule_id]["sql"])
    words = set(re.findall(r"[a-z_][a-z0-9_]*", sql))
    required = tuple(dict.fromkeys(rule["required_roles"]))
    optional = (words & set(load_json("role_scales.json")["roles"])) - set(required) - DERIVED_ROLES
    own = catalog["operating_status"]["own"] if "operating_status" in words else {"status": [], "command": []}
    proof = {*own["status"], *own["command"]} - set(required) - optional
    return required, tuple(sorted(optional)), tuple(sorted(proof))


@dataclass(frozen=True)
class RoleAlternativeGroup:
    """At least one role in ``roles`` must be bound on the equipment focus."""

    group_id: str
    roles: tuple[str, ...]


@dataclass(frozen=True)
class RoleContract:
    required: tuple[str, ...]
    any_of: tuple[RoleAlternativeGroup, ...]

    def all_roles(self) -> tuple[str, ...]:
        out: list[str] = list(self.required)
        for group in self.any_of:
            out.extend(group.roles)
        return tuple(dict.fromkeys(out))

    def is_individually_required(self, role: str) -> bool:
        return role in self.required


def _parse_role_contract(raw: Mapping[str, Any]) -> RoleContract | None:
    if not raw:
        return None
    required = tuple(raw.get("required") or ())
    groups: list[RoleAlternativeGroup] = []
    for entry in raw.get("any_of") or []:
        if not isinstance(entry, dict):
            continue
        gid = str(entry.get("id") or "")
        roles = tuple(str(r) for r in (entry.get("roles") or ()))
        if gid and roles:
            groups.append(RoleAlternativeGroup(gid, roles))
    if not required and not groups:
        return None
    return RoleContract(required=required, any_of=tuple(groups))


def role_contract_for_computation(
    computation_id: str, *, catalog_analytics: bool
) -> RoleContract | None:
    """Gate 0 role contract for an analytics computation, if declared."""
    if not catalog_analytics:
        return None
    mapping = json.loads(_GATE0_SCHEMA.read_text(encoding="utf-8")).get("computation_ids") or {}
    entry = mapping.get(computation_id) or {}
    contract = _parse_role_contract(entry.get("role_contract") or {})
    if contract:
        return contract
    flat = entry.get("required_roles")
    if flat:
        return RoleContract(required=tuple(flat), any_of=())
    return None


def fallback_flat_required(
    computation_id: str, *, catalog_analytics: bool, catalog_rule_id: str | None
) -> tuple[str, ...]:
    """Catalog flat required roles when no Gate 0 contract exists."""
    from pathlib import Path

    if catalog_analytics:
        manifest_path = Path(__file__).resolve().parents[2] / "sql" / "analytics" / "roles.json"
        roles_doc = json.loads(manifest_path.read_text(encoding="utf-8"))
        return tuple(roles_doc["files"][computation_id]["roles"])
    from open_fdd.binding.model import load_catalog

    rule = next(r for r in load_catalog()["rules"] if r["id"] == catalog_rule_id)
    return tuple(rule.get("required_roles") or ())


def slot_roles_for_contract(
    contract: RoleContract | None,
    *,
    flat_required: Sequence[str],
    optional: Sequence[str],
    shape_cols: set[str],
) -> list[str]:
    """Roles to read from the Shifty shape table for this computation."""
    if contract:
        roles = list(contract.all_roles())
    else:
        roles = list(dict.fromkeys([*flat_required, *optional]))  # the catalog may name a role twice
    return [r for r in roles if r in shape_cols or r in flat_required or (contract and r in contract.all_roles())]


def _role_bound(point_uri: str | None) -> bool:
    return bool(point_uri)


def evaluate_role_contract(
    contract: RoleContract,
    role_points: Mapping[str, str | None],
    *,
    role_unit_ok: Mapping[str, bool] | None = None,
    role_unit_reasons: Mapping[str, str | None] | None = None,
) -> tuple[bool, list[str], str | None]:
    """Return (satisfied, missing tokens, preferred unit-failure reason)."""
    unit_ok = role_unit_ok or {}
    reasons = role_unit_reasons or {}
    missing: list[str] = []
    unit_reason: str | None = None
    for role in contract.required:
        if not _role_bound(role_points.get(role)):
            missing.append(role)
        elif not unit_ok.get(role, True):
            missing.append(role)
            unit_reason = unit_reason or reasons.get(role) or rc.UNIT_MISSING_OR_INVALID
    for group in contract.any_of:
        satisfied = False
        for role in group.roles:
            if _role_bound(role_points.get(role)) and unit_ok.get(role, True):
                satisfied = True
                break
        if not satisfied:
            missing.append(group.group_id)
            if unit_reason is None:
                for role in group.roles:
                    if _role_bound(role_points.get(role)) and not unit_ok.get(role, True):
                        unit_reason = reasons.get(role) or rc.UNIT_MISSING_OR_INVALID
                        break
    return not missing, sorted(missing), unit_reason


def excluded_or_group_alternative_roles(
    contract: RoleContract | None,
    by_role: Mapping[str, Mapping[str, Any]],
) -> set[str]:
    """Roles in satisfied ``any_of`` groups that lost to a valid alternative."""
    if not contract:
        return set()
    excluded: set[str] = set()
    for group in contract.any_of:
        valid_roles = [
            role
            for role in group.roles
            if role in by_role and binding_row_unit_valid(by_role[role])
        ]
        for role in group.roles:
            if role in by_role and role not in valid_roles:
                excluded.add(role)
    return excluded


def filter_eligible_point_bindings(
    computation_id: str,
    bindings: Sequence[Mapping[str, Any]],
    validation_keys: set[tuple[str, str, str, str]],
    *,
    catalog_analytics: bool,
) -> list[dict[str, Any]]:
    """Drop ineligible rows: invalid unit evidence and losing OR-group alternatives."""
    contract = role_contract_for_computation(computation_id, catalog_analytics=catalog_analytics)
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in bindings:
        if row.get("computation_id") != computation_id:
            continue
        vkey = (
            row["site_id"],
            row["equipment_uri"],
            row["computation_id"],
            row["subject_id"],
        )
        if vkey not in validation_keys:
            continue
        if not row.get("external_ref_id"):
            continue
        gkey = (row["site_id"], row["equipment_uri"], row["computation_id"])
        grouped.setdefault(gkey, []).append(dict(row))

    out: list[dict[str, Any]] = []
    for _gkey, rows in grouped.items():
        by_role = {r["role"]: r for r in rows}
        excluded = excluded_or_group_alternative_roles(contract, by_role)
        for row in rows:
            if row["role"] in excluded:
                continue
            if row.get("point_uri") and not binding_row_unit_valid(row):
                continue
            out.append(row)
    return out


def flatten_required_for_shape_miss(contract: RoleContract | None, flat_required: Sequence[str]) -> set[str]:
    """Roles SHACL ``missing_required`` may mention for this computation."""
    if contract:
        return set(contract.required)
    return set(flat_required)
