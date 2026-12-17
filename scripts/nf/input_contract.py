"""Load and validate the engine-independent SQL scratch input contract."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTRACT_PATH = ROOT / "sql/fdd/input_contract.json"
UNITS_PATH = ROOT / "open_fdd/data/units.json"

_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]*$")
_SCALES = {"fraction", "boolean", "enumeration", "percent_rh", "text"}
_SI_UNITS = {"degC", "Pa", "L/s", "kW", "kWh", "A", "ppm", "count"}
# QUDT local names from roles/openfdd-roles.json. The contract stores the local name itself.
_QUDT_UNITS = {"DEG_C", "PA", "L-PER-SEC", "PERCENT", "PERCENT_RH", "PPM", "KiloW", "KiloW-HR", "A", "NUM", "K"}
_TYPES = {"double", "text", "timestamp"}
_SQL_TYPES = {"double": "DOUBLE PRECISION", "text": "VARCHAR", "timestamp": "timestamp with time zone"}

# Contract scale -> units.json quantity key for alias lookup (matches scripts/nf/docs_units.py).
_SCALE_QUANTITY = {
    "si:degC": "temperature",
    "si:Pa": "pressure_air",
    "si:L/s": "flow_air",
    "si:kW": "power",
    "si:kWh": "energy",
    "si:ppm": "concentration",
    "si:A": None,
    "si:count": None,
    "DEG_C": "temperature",
    "PA": "pressure_air",
    "L-PER-SEC": "flow_air",
    "KiloW": "power",
    "KiloW-HR": "energy",
    "PPM": "concentration",
    "A": None,
    "NUM": None,
    "K": None,
    "PERCENT": None,
    "PERCENT_RH": "humidity",
    "percent_rh": "humidity",
    "fraction": None,
    "boolean": None,
    "enumeration": None,
    "text": None,
}

_STATIC_UNIT_TOKENS = {
    # PERCENT is 0-100 on the wire; fraction is 0-1 only ("% " is not an alias here).
    "fraction": ["fraction", "0-1", "ratio"],
    "boolean": ["boolean", "bool", "0/1"],
    "enumeration": ["enumeration", "text"],
    "text": ["text"],
    "K": ["K", "kelvin"],
    "PERCENT": ["PERCENT", "%", "percent", "pct"],
}

# units.json quantity key -> alias family (see scripts/nf/docs_units.py).
_ALIAS_QUANTITY = {
    "pressure_air": "pressure",
    "pressure_water": "pressure",
    "flow_air": "flow",
    "flow_water": "flow",
    "humidity": "percent",
}

# QUDT local names and spellings accepted on the scratch wire without unit conversion (rules never convert).
_EXTRA_WIRE_SPELLINGS = {
    "PA": ["pa"],
    "si:Pa": ["pa"],
    "L-PER-SEC": ["l-per-sec", "l/s"],
    "si:L/s": ["l-per-sec", "l/s"],
    "KiloW": ["kW"],
    "si:kW": ["kW"],
    "NUM": ["count"],
    "si:count": ["count"],
}

# Long-form sensor_history.unit gates (fdd.unit_declares_quantity in postgres_helpers.sql).
_SCALE_SWEEP_QUANTITY: dict[str, str] = {
    "DEG_C": "absolute_temperature",
    "si:degC": "absolute_temperature",
    "PA": "air_pressure",
    "si:Pa": "air_pressure",
    "L-PER-SEC": "volume_flow",
    "si:L/s": "volume_flow",
    "KiloW": "power",
    "si:kW": "power",
    "KiloW-HR": "energy",
    "si:kWh": "energy",
    "A": "electric_current",
    "si:A": "electric_current",
    "PPM": "concentration",
    "si:ppm": "concentration",
    "NUM": "count",
    "si:count": "count",
    "PERCENT": "relative_humidity",
    "PERCENT_RH": "relative_humidity",
    "percent_rh": "relative_humidity",
}


def _norm_unit(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]", "", (value or "").strip().lower())


def _sweep_accepts_unit(unit: str, quantity: str) -> bool:
    """Twin of fdd.unit_declares_quantity for published wire tokens."""
    if not (unit or "").strip():
        return False
    nu = _norm_unit(unit)
    if quantity == "absolute_temperature":
        return nu in ("c", "degc", "celsius")
    if quantity == "relative_humidity":
        return nu in ("pct", "percent", "percent0100", "rh", "percentrelativehumidity", "percentrh") or "%" in unit
    if quantity == "air_pressure":
        return nu in ("pa", "pascal")
    if quantity == "volume_flow":
        return nu in ("ls", "lpersec", "lsec")
    if quantity == "power":
        return nu == "kw"
    if quantity == "energy":
        return nu == "kwh"
    if quantity == "electric_current":
        return nu == "a"
    if quantity == "concentration":
        return nu == "ppm"
    if quantity == "count":
        return nu == "count"
    return False


def _identity_alias_names(units_doc: dict) -> dict[str, list[str]]:
    """Alias spellings whose units.json to_si is identity (mul 1, add 0) — SI on the wire only."""
    out: dict[str, set[str]] = {}
    for entry in units_doc.get("aliases", []):
        to_si = entry.get("to_si") or {}
        if to_si.get("mul") != 1 or to_si.get("add", 0) != 0:
            continue
        q = entry.get("quantity")
        if not q:
            continue
        out.setdefault(q, set()).update(entry.get("names") or [])
    return {q: sorted(names) for q, names in out.items()}


def _alias_family(qkey: str | None) -> str | None:
    if qkey is None:
        return None
    return _ALIAS_QUANTITY.get(qkey, qkey)


def expected_unit_tokens() -> dict[str, list[str]]:
    """Scale -> accepted wire unit tokens (QUDT local name first, then SI-scale spellings from units.json)."""
    units_doc = json.loads(UNITS_PATH.read_text(encoding="utf-8"))
    by_qty = _identity_alias_names(units_doc)
    tokens: dict[str, list[str]] = {}
    for scale in sorted(_SCALES | _QUDT_UNITS | {f"si:{u}" for u in _SI_UNITS}):
        if scale in _STATIC_UNIT_TOKENS:
            tokens[scale] = list(_STATIC_UNIT_TOKENS[scale])
            continue
        qkey = _SCALE_QUANTITY.get(scale)
        family = _alias_family(qkey)
        local = scale[3:] if scale.startswith("si:") else scale
        names: list[str] = [local]
        if family and family in by_qty:
            names.extend(by_qty[family])
        names.extend(_EXTRA_WIRE_SPELLINGS.get(scale, []))
        # Deduplicate, preserve order.
        seen: set[str] = set()
        uniq = []
        for n in names:
            if n not in seen:
                seen.add(n)
                uniq.append(n)
        sweep_q = _SCALE_SWEEP_QUANTITY.get(scale)
        if sweep_q:
            uniq = [n for n in uniq if _sweep_accepts_unit(n, sweep_q)]
        tokens[scale] = uniq
    return tokens


def load_source() -> dict:
    """Return the canonical contract after checking role and relation consistency."""
    contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    if contract.get("version") != 3:
        raise ValueError(f"unsupported input contract version: {contract.get('version')!r}")
    roles = contract.get("roles")
    tables = contract.get("tables")
    if not isinstance(roles, dict) or not isinstance(tables, dict):
        raise ValueError("input_contract.json must declare roles and tables objects")
    for role, spec in roles.items():
        if not _IDENTIFIER.fullmatch(role) or not isinstance(spec, dict):
            raise ValueError(f"invalid role declaration: {role!r}")
        scale, sql_type = spec.get("scale"), spec.get("type")
        if not (scale in _SCALES or scale in _QUDT_UNITS or (isinstance(scale, str) and scale.startswith("si:") and scale[3:] in _SI_UNITS)):
            raise ValueError(f"{role}: invalid scale {scale!r}")
        expected_type = "text" if scale in ("text", "enumeration") else "double"
        if sql_type != expected_type:
            raise ValueError(f"{role}: scale {scale!r} requires type {expected_type!r}, got {sql_type!r}")

    binding = contract.get("binding_precedence")
    if not isinstance(binding, dict):
        raise ValueError("input contract must declare binding_precedence object")
    for key in ("own_before_site", "weather_sidecar", "zone_satisfied_fraction_scope"):
        if not isinstance(binding.get(key), str) or not binding[key].strip():
            raise ValueError(f"binding_precedence.{key} must be a nonempty string")
    want_tokens = expected_unit_tokens()
    have = contract.get("unit_tokens")
    if have != want_tokens:
        raise ValueError("unit_tokens is stale or missing; run python3 scripts/nf/build_input_contract.py")

    sources = contract.get("sources")
    if not isinstance(sources, dict) or set(sources) != {"point", "input_sample"}:
        raise ValueError("input contract v3 must declare sources point and input_sample")
    view_columns = sources["input_sample"].get("columns")
    if not isinstance(view_columns, dict) or not view_columns:
        raise ValueError("sources.input_sample.columns must be a nonempty object")
    for name, spec in view_columns.items():
        if not _IDENTIFIER.fullmatch(name) or spec.get("type") not in _TYPES:
            raise ValueError(f"sources.input_sample.{name}: invalid column declaration")

    normalized = {}
    for table, declaration in tables.items():
        if not _IDENTIFIER.fullmatch(table) or not isinstance(declaration, dict):
            raise ValueError(f"invalid table declaration: {table!r}")
        columns = declaration.get("columns")
        if not isinstance(columns, dict) or not columns:
            raise ValueError(f"{table}: columns must be a nonempty object")
        normalized[table] = []
        seen = set()
        for name, spec in columns.items():
            if not _IDENTIFIER.fullmatch(name) or name in seen or not isinstance(spec, dict):
                raise ValueError(f"{table}: invalid column declaration: {name!r}")
            seen.add(name)
            sql_type = spec.get("type")
            if sql_type not in _TYPES:
                raise ValueError(f"{table}.{name}: invalid type {sql_type!r}")
            role = spec.get("role")
            if role is not None:
                if role not in roles:
                    raise ValueError(f"{table}.{name}: unknown role {role!r}")
                if roles[role]["type"] != sql_type:
                    raise ValueError(f"{table}.{name}: type differs from role {role!r}")
            normalized[table].append({"name": name, "type": sql_type, **({"role": role} if role else {})})

    history = {column["name"]: column for column in normalized.get("history", [])}
    missing = sorted(set(roles) - set(history))
    extra = sorted(set(history) - set(roles) - {"equipment_id", "timestamp_utc"})
    if missing or extra:
        raise ValueError(f"history role columns differ from roles: missing={missing}, extra={extra}")
    for role, spec in roles.items():
        if history[role].get("role") != role:
            raise ValueError(f"history.{role} must point to its declared role")
    required_tables = {"history", "weather", "utility_interval", "utility_monthly", "sensor_history"}
    if missing_tables := sorted(required_tables - set(normalized)):
        raise ValueError(f"input contract is missing required tables: {missing_tables}")
    return {**contract, "_normalized_tables": normalized}


def input_sample_signature() -> list[tuple[str, str]]:
    """The fdd.input_sample view signature every application must expose: [(column, format_type name), ...]."""
    columns = load_source()["sources"]["input_sample"]["columns"]
    names = {"double": "double precision", "text": "text", "timestamp": "timestamp with time zone"}
    return [(name, names[spec["type"]]) for name, spec in columns.items()]


def load_contract() -> dict[str, list[dict[str, str]]]:
    """Return the existing NF pack contract API: table -> typed column records."""
    return {
        table: [{"name": column["name"], "type": column["type"]} for column in columns]
        for table, columns in load_source()["_normalized_tables"].items()
    }


def postgres_type(sql_type: str) -> str:
    """Map the small contract type vocabulary to a PostgreSQL type."""
    try:
        return _SQL_TYPES[sql_type]
    except KeyError as exc:
        raise ValueError(f"unsupported scratch contract type {sql_type!r}") from exc
