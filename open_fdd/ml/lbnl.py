"""LBNL FDD data library: download a small subset into a cache and map it to Open-FDD roles (SI).

Source: Lawrence Berkeley National Laboratory, *LBNL FDD Data Sets* (single-duct AHU, simulated),
https://faultdetection.lbl.gov/data/ , DOI https://doi.org/10.25984/1881324 , licensed CC BY 4.0
(https://creativecommons.org/licenses/by/4.0/). Granderson, Lin, Chen, Casillas, Huang, Vrabie (2022).

The archive is about 580 MB. :func:`download` reads only the members it needs with HTTP range requests
(about 30 MB compressed per file), so a subset costs a few hundred MB, not the whole zip. Files land in
:func:`default_cache_dir` (``$OPENFDD_ML_CACHE`` or ``~/.cache/open-fdd/lbnl``). Never commit them.

Units in the CSVs: temperatures °F, dampers / valves / fan commands 0-1. Duct static is not consistent
across files: in the fault-free file ``SA_SP`` is near 400 (Pa) and ``SA_SPSPT`` is 1.607 (inches of water); in
the faulted files ``SA_SP`` is in inches of water and ``SA_SPSPT`` is -400.25 (Pa, negated). :func:`to_roles` with the
``rules`` profile uses the units declared per file (:func:`static_units`); the ``basic`` profile (the published ML table)
detects the unit from the magnitude (see :func:`static_to_pa`).
"""

from __future__ import annotations

import io
import os
import shutil
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

SDAHU_ZIP_URL = (
    "https://fdddata.lbl.gov/data/Simulated_LBNL_FDD_Data_Sets_SDAHU/LBNL_FDD_Data_Sets_SDAHU.zip"
)
SDAHU_MEMBER_DIR = "LBNL_FDD_Dataset_SDAHU/"
ATTRIBUTION = (
    "Data: Lawrence Berkeley National Laboratory, LBNL FDD Data Sets, single-duct AHU (simulated), "
    "https://faultdetection.lbl.gov/data/ , DOI 10.25984/1881324, CC BY 4.0. "
    "Resampled to 5 minutes and converted to SI by open-fdd."
)

INH2O_TO_PA = 249.0889


@dataclass(frozen=True)
class LbnlFile:
    name: str
    fault: str  # "none" for the fault-free file
    intensity: str
    note: str = ""


#: The SDAHU files used by the default benchmark subset (fault-free first).
SDAHU_SUBSET: tuple[LbnlFile, ...] = (
    LbnlFile("AHU_annual.csv", "none", "fault-free"),
    LbnlFile("coi_bias_4_annual.csv", "SAT sensor bias", "+4 °C",
             "coi_bias_* in the zip = sa_bias_* in the data sheet"),
    LbnlFile("coi_bias_-4_annual.csv", "SAT sensor bias", "-4 °C",
             "coi_bias_* in the zip = sa_bias_* in the data sheet"),
    LbnlFile("oa_bias_4_annual.csv", "OAT sensor bias", "±2/±4 °C (files identical)",
             "the four oa_bias_* members are byte-identical in the published zip (same CRC-32)"),
    LbnlFile("damper_stuck_010_annual.csv", "OA damper stuck", "10 % (= minimum position)"),
    LbnlFile("damper_stuck_075_annual.csv", "OA damper stuck", "75 %"),
    LbnlFile("coi_stuck_050_annual.csv", "Cooling valve stuck", "50 %"),
    LbnlFile("coi_leakage_050_annual.csv", "Cooling valve leaking", "10-50 % (files identical)",
             "the four coi_leakage_* members are byte-identical in the published zip (same CRC-32)"),
)

FAULT_FREE = SDAHU_SUBSET[0].name

#: Harness-only (#2004): LBNL has no weather service; ``local_oat_weather_frame`` copies ``OA_TEMP`` (BAS OAT) into the
#: site weather role so economizer / mechanical-OAT rules and OAT-METEO can be scored. Not for production NF sites.
LOCAL_OAT_AS_WEATHER_LABEL = "local OAT as weather"

#: LBNL column -> (Open-FDD Haystack role, converter name). Only the data sheet's "basic" BAS points.
SDAHU_ROLE_MAP: dict[str, tuple[str, str]] = {
    "SA_TEMP": ("discharge_air_temperature", "degF"),
    "SA_TEMPSPT": ("discharge_air_temperature_setpoint", "degF"),
    "MA_TEMP": ("mixed_air_temperature", "degF"),
    "RA_TEMP": ("return_air_temperature", "degF"),
    "OA_TEMP": ("outdoor_air_intake_temperature", "degF"),
    "OA_DMPR_DM": ("outdoor_air_intake_damper_position_command", "percent"),
    "CHWC_VLV_DM": ("cooling_valve_position_command", "percent"),
    "SF_CS": ("supply_fan_command", "fraction"),
    "RF_CS": ("return_fan_command", "fraction"),
    "SF_SPD_DM": ("supply_fan_operating_status", "boolean"),
    "SA_SP": ("discharge_air_static_pressure", "static"),
    "SA_SPSPT": ("discharge_air_static_pressure_setpoint", "static_sp"),
    "SYS_CTL": ("occupancy_status", "boolean"),
}


#: What each fault type is expected to disturb, as the rules see it (#1993). A rule is *expected* for a fault type
#: when its catalog equation compares the faulted signal with another signal, or acts on the faulted actuator. The
#: scorecard credits a detection only when an expected rule fires more than on the fault-free file. Rule ids are the
#: AHU rules of :func:`open_fdd.ml.baseline.ahu_rule_ids`; rules that skip for missing roles score nothing.
FAULT_RULES: dict[str, tuple[tuple[str, ...], str]] = {
    "SAT sensor bias": (
        ("FC8", "FC12", "FC14", "VLV-1", "FC13", "AHU-SATDEV"),
        "SAT is cross-checked with MAT: FC8 (SAT - fan rise vs MAT in the economizer state), FC12 (SAT above the blend "
        "while cooling), FC14 and VLV-1 (coil delta-T with the valve shut); FC13 / AHU-SATDEV compare SAT with its "
        "setpoint (the controller holds the biased reading on setpoint, so these show a true SAT that moved)"),
    "OAT sensor bias": (
        ("FC2", "FC3", "FC9", "FC10", "FC11", "XS-MIX", "ECON-1", "ECON-2", "ECON-4", "OA-1", "DMP-1"),
        "OAT feeds the mixing envelope (FC2, FC3, XS-MIX), the economizer lockouts and OAT-vs-SAT-setpoint checks "
        "(FC9-FC11, ECON-1, ECON-2) and the OA-fraction estimate (ECON-4, OA-1) and DMP-1"),
    "OA damper stuck": (
        ("AHU-OA-DMP-POS", "ECON-1", "ECON-2", "DMP-1", "FC10"),
        "command versus feedback when both are bound (AHU-OA-DMP-POS), plus economizer behavior (ECON-1 stuck closed, "
        "ECON-2 open when unfavorable), leakage (DMP-1) and MAT vs OAT at full economizer (FC10). ECON-4 / OA-1 skip "
        "min-OA damper mode unless a design OA fraction is bound (#1999)"),
    "Cooling valve stuck": (
        ("AHU-CLG-VLV-POS", "VLV-1", "FC14", "COIL-PERF", "FC12", "FC13", "AHU-SATDEV", "FC8"),
        "command versus feedback when both are bound (AHU-CLG-VLV-POS), plus a valve held open (or part open) changing "
        "coil delta-T against its command: VLV-1, FC14, COIL-PERF, SAT against the blend (FC8, FC12) and setpoint "
        "(FC13, AHU-SATDEV)"),
    "Cooling valve leaking": (
        ("VLV-1", "FC14", "FC8"),
        "water through a closed valve cools the air with the command at 0: VLV-1 and FC14 (coil delta-T with the "
        "valve shut), FC8 (SAT below MAT in the economizer state)"),
}


def default_cache_dir() -> Path:
    env = os.environ.get("OPENFDD_ML_CACHE")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".cache" / "open-fdd" / "lbnl"


class _HttpRangeFile(io.RawIOBase):
    """Seekable read-only view of a remote file through HTTP ``Range`` requests (for :mod:`zipfile`)."""

    def __init__(self, url: str, timeout: float = 120.0):
        super().__init__()
        self.url = url
        self.timeout = timeout
        self.pos = 0
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https URL
            length = resp.headers.get("Content-Length")
            ranges = (resp.headers.get("Accept-Ranges") or "").lower()
        if not length or not length.isdigit():
            raise OSError(f"{url}: no Content-Length, cannot read the zip by ranges")
        if ranges and ranges != "bytes":
            raise OSError(f"{url}: server does not accept byte ranges")
        self.size = int(length)

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = 0) -> int:
        if whence == 0:
            self.pos = offset
        elif whence == 1:
            self.pos += offset
        else:
            self.pos = self.size + offset
        return self.pos

    def readinto(self, buffer) -> int:  # type: ignore[override]
        want = len(buffer)
        if want == 0 or self.pos >= self.size:
            return 0
        end = min(self.pos + want, self.size) - 1
        req = urllib.request.Request(self.url, headers={"Range": f"bytes={self.pos}-{end}"})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
            if resp.status != 206:
                raise OSError(f"{self.url}: expected HTTP 206 for a byte range, got {resp.status}")
            data = resp.read(end - self.pos + 2)
        if len(data) != end - self.pos + 1:
            raise OSError(f"{self.url}: range {self.pos}-{end} returned {len(data)} bytes")
        buffer[: len(data)] = data
        self.pos += len(data)
        return len(data)


def download(
    names: Iterable[str] | None = None,
    cache_dir: Path | str | None = None,
    *,
    url: str = SDAHU_ZIP_URL,
    force: bool = False,
    log=print,
) -> list[Path]:
    """Fetch the named SDAHU CSVs (default: :data:`SDAHU_SUBSET`) into ``cache_dir``; return their paths.

    Files already in the cache are kept unless ``force``. Only the requested zip members are transferred.
    """
    wanted = list(names) if names is not None else [f.name for f in SDAHU_SUBSET]
    cache = Path(cache_dir) if cache_dir is not None else default_cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    out: list[Path] = []
    todo = [n for n in wanted if force or not (cache / n).is_file()]
    if todo:
        archive = zipfile.ZipFile(io.BufferedReader(_HttpRangeFile(url), buffer_size=8 << 20))
        for name in todo:
            target = cache / name
            tmp = target.with_suffix(target.suffix + ".part")
            if log:
                log(f"downloading {name} -> {target}")
            with archive.open(SDAHU_MEMBER_DIR + name) as src, open(tmp, "wb") as dst:
                shutil.copyfileobj(src, dst, 8 << 20)
            tmp.replace(target)
    for name in wanted:
        out.append(cache / name)
    return out


def static_units(name: str | None) -> dict[str, str]:
    """Duct-static units declared per file by the dataset documentation (see the module docstring): the fault-free file
    stores ``SA_SP`` in Pa and ``SA_SPSPT`` in inches of water; every faulted file the other way round. ``{}`` for a
    file the documentation does not cover (the caller then guesses from the magnitude)."""
    if not name:
        return {}
    name = Path(name).name
    if name == FAULT_FREE:
        return {"SA_SP": "Pa", "SA_SPSPT": "inH2O"}
    if name in {f.name for f in SDAHU_SUBSET} or name.endswith("_annual.csv"):
        return {"SA_SP": "inH2O", "SA_SPSPT": "Pa"}
    return {}


def static_to_pa(values, *, setpoint: bool = False, unit: str | None = None):
    """Duct static to Pa. ``unit`` (``"Pa"`` or ``"inH2O"``) is the declared unit of the column (:func:`static_units`).
    Without it the unit is guessed from the magnitude: median above 50 = Pa, else inches of water.

    A setpoint is taken as its magnitude (the faulted files store it negated).
    """
    import numpy as np

    if unit is not None and unit not in ("Pa", "inH2O"):
        raise ValueError("unit must be 'Pa' or 'inH2O'")
    if unit is None:
        finite = values[np.isfinite(values)]
        magnitude = float(np.median(np.abs(finite))) if len(finite) else 0.0
        unit = "Pa" if magnitude > 50.0 else "inH2O"
    out = values if unit == "Pa" else values * INH2O_TO_PA
    return out.abs() if setpoint else out


def _convert(values, kind: str, unit: str | None = None):
    if kind == "degF":
        return (values - 32.0) / 1.8
    if kind == "static":
        return static_to_pa(values, unit=unit)
    if kind == "static_sp":
        return static_to_pa(values, setpoint=True, unit=unit)
    if kind == "percent":
        import numpy as np

        finite = values[np.isfinite(values)]
        if len(finite) and float(np.nanmax(np.abs(finite))) <= 1.5:
            return values * 100.0
        return values
    return values


#: The ``rules`` profile of :func:`to_roles` (the scorecard) against ``SDAHU_ROLE_MAP``. ``SYS_CTL`` = ``SF_SPD_DM`` is the
#: 0/1 occupied schedule (the fan also runs at full speed for ~490 h a year while it reads 0). ``SF_CS`` is the fan speed
#: signal, 0-1, which tracks fan power and airflow; it was mapped to the fan *command* and the 0/1 schedule to the fan
#: *speed*, so FC1 saw 100 % whenever scheduled. ``MA_TEMP`` enters and ``SA_TEMP`` leaves the one (cooling) coil.
#: ``OA_DMPR`` and ``CHWC_VLV`` are the actuator positions (the ``*_DM`` columns are the commands).
SDAHU_RULES_COLUMNS = ("SF_CS", "OA_DMPR", "CHWC_VLV")
PROFILES = ("basic", "rules")


def _apply_rules_profile(frame, out) -> None:
    import pandas as pd

    def num(col):
        return pd.to_numeric(frame[col], errors="coerce").astype(float) if col in frame.columns else None

    speed = num("SF_CS")
    if speed is not None:
        out["supply_fan_speed_command"] = speed * 100.0
    if "mixed_air_temperature" in out:
        out["cooling_coil_inlet_air_temperature"] = out["mixed_air_temperature"]
    if "discharge_air_temperature" in out:
        out["cooling_coil_outlet_air_temperature"] = out["discharge_air_temperature"]
    for col, role in (("OA_DMPR", "outdoor_air_intake_damper_position"), ("CHWC_VLV", "cooling_valve_position")):
        values = num(col)
        if values is not None:
            out[role] = values * 100.0


def _role_units(frame) -> dict[str, str]:
    units = {c: "°C" for c in frame.columns if c.endswith("_temperature")}
    if "discharge_air_static_pressure" in frame:
        units["discharge_air_static_pressure"] = "Pa"
    return units


def to_roles(raw, step_minutes: int = 5, profile: str = "basic", source: str | None = None):
    """Map an LBNL SDAHU frame (``Datetime`` column or index, 1-minute rows) to SI Open-FDD roles.

    Rows are subsampled every ``step_minutes`` (a poll, not an average) onto a UTC index. The data are
    simulated with TMY weather and carry no time zone; UTC is a label only.

    ``profile="basic"`` (default) is the map the ML benchmark was published with. ``"rules"`` is the scorecard's map
    (see :data:`SDAHU_RULES_COLUMNS`): fan speed = ``SF_CS`` (not the 0/1 schedule), the coil inlet / outlet
    temperatures, and the actuator position feedback. In ``"rules"`` the duct-static units are the ones the dataset
    documentation declares for the file named by ``source`` (:func:`static_units`); ``"basic"`` keeps the magnitude
    guess the published table used.
    """
    import pandas as pd

    if profile not in PROFILES:
        raise ValueError(f"profile must be one of {PROFILES}")
    frame = raw.copy()
    if "Datetime" in frame.columns:
        frame.index = pd.to_datetime(frame.pop("Datetime"))
    frame.index = pd.DatetimeIndex(frame.index)
    if frame.index.tz is None:
        frame.index = frame.index.tz_localize("UTC")
    frame = frame.sort_index()
    if step_minutes and step_minutes > 1:
        on_grid = (frame.index.minute % int(step_minutes)) == 0
        frame = frame[on_grid]
    out = pd.DataFrame(index=frame.index)
    out.index.name = "timestamp_utc"
    declared = static_units(source) if profile == "rules" else {}
    for column, (role, kind) in SDAHU_ROLE_MAP.items():
        if column in frame.columns:
            values = pd.to_numeric(frame[column], errors="coerce").astype(float)
            out[role] = _convert(values, kind, declared.get(column))
            if column == "SF_SPD_DM":
                out["supply_fan_speed_command"] = _convert(values, "percent")
    if profile == "rules":
        _apply_rules_profile(frame, out)
    out.attrs["equipment_id"] = "AHU-1"
    out.attrs["equipment_type"] = "AHU"
    # the pandas sensor sweeps (SV-RANGE, -FLATLINE, -SPIKE, -STALE) only assess roles that declare a unit; with none they
    # PASS without assessing anything, so the ``basic`` profile (as published) never ran them
    out.attrs["role_units"] = _role_units(out) if profile == "rules" else {}
    return out


def load_sdahu_csv(path: Path | str, step_minutes: int = 5, profile: str = "basic"):
    """Read one SDAHU CSV and return :func:`to_roles` of it."""
    import pandas as pd

    extra = set(SDAHU_RULES_COLUMNS) if profile == "rules" else set()
    raw = pd.read_csv(path, usecols=lambda c: c == "Datetime" or c in SDAHU_ROLE_MAP or c in extra)
    return to_roles(raw, step_minutes=step_minutes, profile=profile, source=Path(path).name)


def _weather_oat_role() -> str:
    from open_fdd.rules.runner import _WEB_OAT_ROLE

    return _WEB_OAT_ROLE


def local_oat_weather_frame(frame):
    """Return a weather sidecar DataFrame from the frame's BAS outdoor air (``OA_TEMP`` → ``outdoor_air_intake_temperature``).

    The series is labeled :data:`LOCAL_OAT_AS_WEATHER_LABEL` in ``attrs[\"source\"]``. Returns ``None`` when BAS OAT is
    missing or all NaN.
    """
    import pandas as pd

    bas_role = SDAHU_ROLE_MAP["OA_TEMP"][0]
    wx_role = _weather_oat_role()
    if bas_role not in frame.columns:
        return None
    oat = pd.to_numeric(frame[bas_role], errors="coerce")
    if not oat.notna().any():
        return None
    out = pd.DataFrame({wx_role: oat}, index=frame.index)
    out = out[~out.index.duplicated(keep="last")].sort_index()
    out.attrs["source"] = LOCAL_OAT_AS_WEATHER_LABEL
    return out


def local_oat_weather_rows(frame) -> list[dict]:
    """Parity ``Dataset.weather`` rows (epoch ms, SI) from :func:`local_oat_weather_frame`."""
    import pandas as pd

    wx = local_oat_weather_frame(frame)
    if wx is None:
        return []
    role = _weather_oat_role()
    idx = wx.index.tz_convert("UTC") if wx.index.tz is not None else wx.index.tz_localize("UTC")
    ms = (idx - pd.Timestamp("1970-01-01", tz="UTC")) // pd.Timedelta(milliseconds=1)
    rows = []
    for i, t in enumerate(ms):
        v = float(wx[role].iloc[i])
        if v == v:
            rows.append({"ts": int(t), role: v})
    return rows


def export_long(paths: Iterable[Path | str], out_dir: Path | str, step_minutes: int = 5,
                prefix: str = "lbnl-sdahu") -> dict[str, Path]:
    """Write cached SDAHU CSVs as Open-FDD long-format SI history plus a labels table, for any SQL database.

    ``history_long.csv``: ``ts, equipment_id, role, value`` (UTC, SI). ``labels.csv``: one row per file,
    ``equipment_id, start_ts, end_ts, label, rule_id, fault_type, source`` (``label`` fault / normal, ``rule_id``
    empty = applies to every rule), the input of ``open-fdd-scorecard``. Each LBNL file becomes its own
    ``equipment_id`` (``<prefix>/<file stem>``) because every file covers the same simulated year.
    """
    import csv

    import pandas as pd

    by_name = {f.name: f for f in SDAHU_SUBSET}
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    hist_path, lab_path = out / "history_long.csv", out / "labels.csv"
    step = pd.Timedelta(minutes=step_minutes or 1)
    with open(hist_path, "w", newline="", encoding="utf-8") as hf, \
            open(lab_path, "w", newline="", encoding="utf-8") as lf:
        hw, lw = csv.writer(hf), csv.writer(lf)
        hw.writerow(["ts", "equipment_id", "role", "value"])
        lw.writerow(["equipment_id", "start_ts", "end_ts", "label", "rule_id", "fault_type", "source"])
        for path in paths:
            path = Path(path)
            meta = by_name.get(path.name) or next(
                (f for f in SDAHU_SUBSET if path.stem.startswith(Path(f.name).stem)), None)
            fault = meta.fault if meta else ("none" if path.stem.startswith(Path(FAULT_FREE).stem) else path.stem)
            equipment = f"{prefix}/{path.stem}"
            frame = load_sdahu_csv(path, step_minutes=step_minutes)
            long = frame.stack().dropna().reset_index()
            long.columns = ["ts", "role", "value"]
            long.insert(1, "equipment_id", equipment)
            long["ts"] = long["ts"].map(lambda t: t.isoformat())
            long.to_csv(hf, header=False, index=False, lineterminator="\n")
            lw.writerow([equipment, frame.index.min().isoformat(), (frame.index.max() + step).isoformat(),
                         "normal" if fault == "none" else "fault", "", fault, "lbnl"])
    return {"history": hist_path, "labels": lab_path}
