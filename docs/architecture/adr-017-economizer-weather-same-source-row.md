---
title: ADR — Economizer weather from one source row per sample
parent: Architecture
nav_order: 4
---

# ADR-017 — Economizer weather from one source row per sample

- **Status:** Accepted (2026-12-14), implements #1952 (part of #1854)
- **Touches:** `merge_weather` (`open_fdd/rules/runner.py`), ECON-3 and ECON-7 SQL (`wx_same_source_*` fragments), roles contract weather bindings

## Context

Economizer rules (ECON-3, ECON-7) compare web dry-bulb and dew point against cooling and damper behavior. Equipment may bind their own web weather points (`binding_scope: own`) or rely on the site weather equipment (`binding_scope: weather`). Through 5.1.0, SQL filled each weather variable with `COALESCE(equipment column, site as-of column)` independently, and pandas `merge_weather` did the same per role after #1988. A unit with its own dry-bulb but no dew-point binding could therefore mix the unit temperature with a site dew point on the same timestamp.

The pandas gap fill also used a `weather_service_` column-name prefix until #1988; weather roles are now driven from `roles/openfdd-roles.json` (`haystack.binding_scope == "weather"`).

## Decision

For each sample and each equipment, pick **one** web weather source:

1. When `weather_service_air_temperature` is present on the equipment `history` row, every weather role for that sample comes from that same equipment row (including NULL dew point or relative humidity — no back-fill from the site row).
2. Otherwise, every weather role for that sample comes from the **same** site weather row joined as-of the sample time (dry-bulb as-of timestamp within `WEB_ASOF_BOUND_SECONDS`; dew point and other weather columns read from that timestamp, not a separate per-variable as-of).

OAT-METEO, ECON-6, MECH-OAT-1, and effective-outdoor-air rules keep their existing single-variable or BAS-vs-web semantics; this ADR applies to economizer dry-bulb + dew-point pairing and the pandas weather merge that feeds those rules.

## Consequences

- Sites that relied on mixed own/site columns per sample may see different ECON-3 / ECON-7 hours when the unit binds only dry-bulb. The directed parity case is `tests/parity/test_econ_weather_same_source.py`.
- SQL shares `wx_oa_asof`, `wx_econ_dew_points`, and `wx_same_source_*` fragments so DuckDB and Timescale stay equal.
- Derived dew point or wet bulb in pandas still uses Magnus/Stull on the **resolved** dry-bulb and relative humidity after the same-source fill.
