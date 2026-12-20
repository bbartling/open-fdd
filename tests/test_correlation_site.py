"""Layer-1 correlation stays site-agnostic when intervals carry ``site_id``."""

from __future__ import annotations


def _iv(equip, rule, start, end, *, series="", role="", site_id=""):
    row = {
        "equipment_id": equip,
        "rule_id": rule,
        "series_id": series,
        "sensor_role": role,
        "ts_start": float(start),
        "ts_end": float(end),
    }
    if site_id:
        row["site_id"] = site_id
    return row


def test_correlate_rows_does_not_duplicate_links_across_site_id():
    from open_fdd.correlation import correlate_rows

    rows = [
        _iv("vav-1", "SV-RANGE", 0, 100, series="z", role="zone_air_temperature", site_id="site-1"),
        _iv("vav-1", "SV-RANGE", 0, 100, series="z", role="zone_air_temperature", site_id="site-2"),
        _iv("vav-1", "ZONE-TEMP-SP", 50, 150, site_id="site-1"),
    ]
    links = correlate_rows(rows, [("ZONE-TEMP-SP", "zone_air_temperature")])
    assert len(links) == 1
    assert links[0]["cause_rule_id"] == "SV-RANGE"
