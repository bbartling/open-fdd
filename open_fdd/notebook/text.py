"""The text of one rule for a notebook: description, fault condition (equation, symbols with SI defaults), confirmation and gating.

The wording is in ``rule_math_a.py`` / ``rule_math_b.py`` / ``rule_math_c.py`` (description, equation, symbols) and
``rule_math_gate.py`` (what the SQL checks before a sample counts). The default and the unit of each symbol that names a tuning
parameter are read from the tuning catalog (``open_fdd/data/tuning_catalog.json``), so they cannot drift from the SQL.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from open_fdd.notebook import _data
from open_fdd.notebook.rule_math import GATE, MATH, NAMES
from open_fdd.notebook.style import fmt_duration

# tuning-catalog parameter unit -> label (SI), with the quantity "kind" deciding temperature differences.
# Same table as scripts/nf/docs_units.PARAM_UNIT (tests/test_notebooks.py checks they agree).
PARAM_UNIT = {
    "degC": "°C", "degC_delta": "Δ°C", "degC_delta_per_h": "Δ°C/h", "pct": "%", "%": "%", "frac": "fraction (0-1)",
    "min": "min", "sec": "s", "h": "h", "L_per_s": "L/s", "Pa": "Pa", "kWh": "kWh", "ppm": "ppm", "bool": "0/1",
    "count": "count", "x": "x (ratio)", "unit": "signal units",
    "PERCENT": "%", "DEG_C": "°C", "K": "K", "L-PER-SEC": "L/s", "MIN": "min", "HR": "h", "PA": "Pa",
    "KiloW-HR": "kWh", "KiloW": "kW", "PPM": "ppm", "PERCENT_RH": "%RH", "NUM": "count", "boolean": "0/1", "SEC": "s",
    "K-PER-HR": "K/h", "A": "A",
}

RUN_PROOF = ("Run proof (`require_run_proof`, default on): a sample counts only while the resolved run proof is on, and equipment with no "
             "run proof at all is skipped (not assessed), never reported healthy.")


def param_unit(p: dict) -> str:
    """The SI unit label of one tuning-catalog parameter (``Δ°C`` for a temperature difference)."""
    unit = p.get("unit", "")
    label = PARAM_UNIT.get(unit)
    if label is None:
        raise KeyError(f"parameter unit {unit!r} has no label (add it to open_fdd.notebook.text.PARAM_UNIT)")
    delta = p.get("kind") == "temperature_difference" or unit in ("degC_delta", "degC_delta_per_h")
    return "Δ°C" if delta and unit in ("degC", "DEG_C") else label


def title(rid: str) -> str:
    """The short rule name: the notebook name, else the pandas rule title, else the catalog description."""
    if NAMES.get(rid):
        return NAMES[rid]
    from open_fdd.parity.pandas_ref import PANDAS_ID
    from open_fdd.rules import RULES_BY_ID

    rule = RULES_BY_ID.get(PANDAS_ID.get(rid, rid))
    return rule.title if rule else _data.catalog()[rid]["description"]


_HOLDOFF_MIN = re.compile(r"Startup holdoff of (\d+(?:\.\d+)?)")
_MODE_MIN = re.compile(r"Guideline 36 mode delay\D*?\((\d+(?:\.\d+)?) min\)")
_OPERATING_MODE = re.compile(r"operating[-_ ]mode", re.IGNORECASE)


def _internal_defaults(rid: str) -> dict:
    """The startup and mode delays (minutes) the rule runs with by default: the runtime defaults, the rule's internal constants,
    and the mode delay never below the startup delay (the same rule ``render_sql`` applies)."""
    tpl = _data.pack()["rule_tuning_templates"]
    values = dict(tpl["runtime_defaults"])
    values.update(tpl["rules"][rid].get("internal") or {})
    values["MODE_DELAY_MIN"] = max(values.get("MODE_DELAY_MIN", 0), values.get("STARTUP_DELAY_MIN", 0))
    return values


def gate_problems() -> list[str]:
    """Every fault rule needs SQL gating text, and a SQL startup holdoff or Guideline 36 mode delay must be named in it."""
    out = []
    for rid, rule in _data.pack()["rules"].items():
        if rid not in MATH or MATH[rid]["kind"] == "metric":     # a missing text is reported by text_problems
            continue
        g = GATE.get(rid)
        if g is None:
            out.append(f"rule_math_gate.py: no gating text for {rid}")
            continue
        sql = rule["sql"]
        gate = g["gate"]
        if not gate.strip():
            out.append(f"rule_math_gate.py: {rid} has an empty gating text")
            continue
        if ("startup_ok" in sql) != ("Startup holdoff of" in gate) or ("mode_stable" in sql) != ("Guideline 36 mode delay" in gate):
            out.append(f"rule_math_gate.py: {rid} gating text does not match the SQL holdoff / mode delay")
        defaults = _internal_defaults(rid)
        for phrase, pattern, key in (("Startup holdoff", _HOLDOFF_MIN, "STARTUP_DELAY_MIN"), ("Guideline 36 mode delay", _MODE_MIN, "MODE_DELAY_MIN")):
            m = pattern.search(gate)
            if m and float(m.group(1)) != float(defaults[key]):
                out.append(f"rule_math_gate.py: {rid} says {phrase} {m.group(1)} min, the rule default ({key}) is {defaults[key]:g} min")
        if "operating_mode_status" in sql and not _OPERATING_MODE.search(gate):
            out.append(f"rule_math_gate.py: {rid} SQL gates on the operating mode status, the gating text does not name the operating-mode gate")
    return out


def text_problems() -> list[str]:
    """Rules of the pack without notebook text, and symbols that name a parameter the tuning catalog does not have."""
    out = [f"no text in open_fdd/notebook/rule_math_*.py for {rid}" for rid in sorted(set(_data.rule_ids()) - set(MATH))]
    tun = _data.tuning()
    for rid, m in MATH.items():
        for w in m["where"]:
            if len(w) > 2 and w[2] not in tun.get(rid, {}).get("parameters", {}):
                out.append(f"{rid}: parameter {w[2]!r} is not in the tuning catalog")
    return out


@dataclass
class Symbol:
    symbol: str          # LaTeX
    meaning: str
    key: str | None = None        # tuning parameter
    default: float | None = None
    unit: str | None = None

    def line(self) -> str:
        out = f"- ${self.symbol}$: {self.meaning}"
        if self.key:
            v = self.default
            shown = f"{v:.4g}" if isinstance(v, float) else str(v)
            out += f"; default **{shown} {self.unit}** (`{self.key}`)"
        return out


@dataclass
class Math:
    """What a rule detects and how: ``eq`` is LaTeX, ``symbols`` carry the SI unit and the tuning default."""

    rule_id: str
    kind: str                        # "fault" or "metric"
    why: str
    eq: str
    symbols: list[Symbol] = field(default_factory=list)
    confirmation: str = ""
    gating: str = ""
    note: str = ""
    piecewise: bool = False

    def markdown(self) -> str:
        metric = self.kind == "metric"
        out = [f"**{'Definition' if metric else 'Fault condition, per sample'}**", f"$$\n{self.eq}\n$$", "where",
               "\n".join(s.line() for s in self.symbols)]
        if not metric:
            out += [f"**Confirmation.** {self.confirmation}", f"**Gating (SQL).** {self.gating}"]
        if self.note:
            out.append(f"**Note.** {self.note}")
        return "\n\n".join(out)

    def _repr_markdown_(self) -> str:
        return self.markdown()

    __str__ = markdown


def _confirm_text(rid: str) -> str:
    gate = GATE.get(rid, {})
    if gate.get("confirm"):
        return gate["confirm"]
    secs = _data.catalog()[rid].get("confirm_seconds") or 0
    if secs <= 0:
        return "No confirmation delay: a sample that meets the condition counts at once."
    tunable = "confirm_min" in _data.tuning().get(rid, {}).get("parameters", {})
    src = "the default `confirm_min`" if tunable else "fixed, not a tuning parameter"
    return (f"A fault is reported only after $c(t)$ has held without interruption for **{fmt_duration(secs / 3600.0)}** ({src}); "
            "a data gap longer than one hour restarts the count.")


def _gating_text(rid: str) -> str:
    g = GATE[rid]
    parts = [g["gate"]]
    if _data.catalog()[rid].get("operating_status") == "gated":
        parts.append(RUN_PROOF)
    out = " ".join(parts)
    return out + (f"\n\n**pandas differs.** {g['pdiff']}" if g["pdiff"] else "")


def math_for(rid: str) -> Math:
    """The :class:`Math` of one rule (KeyError for an id the notebooks have no text for)."""
    m = MATH[rid]
    tun = _data.tuning().get(rid, {}).get("parameters", {})
    syms = []
    for w in m["where"]:
        s = Symbol(w[0], w[1])
        if len(w) > 2:
            p = tun[w[2]]
            s.key, s.default, s.unit = w[2], p["default"], param_unit(p)
        syms.append(s)
    metric = m["kind"] == "metric"
    return Math(rid, m["kind"], m["why"], m["eq"], syms, "" if metric else _confirm_text(rid), "" if metric else _gating_text(rid),
                m["note"], bool(m["piecewise"]))
