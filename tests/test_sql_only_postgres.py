"""The release rules zip on an empty PostgreSQL database, with nothing but a driver (#2119)."""
from __future__ import annotations

from bundle_readme import answered, promised, script
from open_fdd.architecture import sql_only_consumer as consumer
from pg_disposable import database


def test_bundle_runs_on_plain_postgres_without_permanent_tables(tmp_path):
    with database() as con:
        rows, problems = consumer.run_bundle_on_postgres(consumer.build_rules_bundle_unpacked(tmp_path), con)
    assert problems == []
    assert sorted(rows) == consumer.expected_fdd_rule_ids()
    assert len(rows) == 92
    assert min(rows.values()) > 0


def test_bundle_readme_example_gives_the_promised_answer(tmp_path):
    bundle = consumer.build_rules_bundle_unpacked(tmp_path)
    with database() as con:
        cur = con.execute(script(bundle, "helpers/postgres.sql"))
        while cur.nextset():
            pass                      # the rule is the last statement of the script
        got = answered(cur.fetchall(), [c.name for c in cur.description])
    assert got == promised(bundle) and len(got) == 3
