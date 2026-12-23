"""The release rules zip on an empty PostgreSQL database, with nothing but a driver (#2119)."""
from __future__ import annotations

from open_fdd.architecture import sql_only_consumer as consumer
from pg_disposable import database


def test_bundle_runs_on_plain_postgres_without_permanent_tables(tmp_path):
    with database() as con:
        rows, problems = consumer.run_bundle_on_postgres(consumer.build_rules_bundle_unpacked(tmp_path), con)
    assert problems == []
    assert sorted(rows) == consumer.expected_fdd_rule_ids()
    assert len(rows) == 92
    assert min(rows.values()) > 0
