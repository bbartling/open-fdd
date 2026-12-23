#!/usr/bin/env python3
"""Stress / report mode of the SI parity suite: a thin CLI over open_fdd.parity.

    python tests/parity/stress.py --equips 20 --days 14 [--profile basic|edge|inject] [--seed N] [--no-pandas]
                                  [--engines duckdb[,duckdb-parquet][,datafusion][,postgres][,timescale]] [--out report.json] [--analytics]

generate (open_fdd.parity, alternating healthy / fault-injected equipment, 5-minute grid) -> SQL adapters (DuckDB,
DataFusion, PostgreSQL, TimescaleDB) -> reference (pandas twins via open_fdd.rules) -> compare (shipped Policy
and known-difference list; on a canonical dataset each known difference must also stay inside its pinned delta band,
see parity_known_differences.json). Exit code 1 if an SQL engine errors, any two SQL engines disagree, a rule diverges
from pandas without being in the known-difference list or leaves its pinned delta band, or fewer rules were compared
than have a pandas twin. With --no-pandas no pandas verdict is made.

``--analytics`` adds the analytics leg (analytics_leg.py, #1957): every ``sql/analytics/*.sql`` query on the same dataset
on DuckDB (any duckdb engine in ``--engines``) and PostgreSQL (when listed), SQL == pandas twin, with per-query verdicts and
wall times in the report (``analytics``) and the job summary. ``--analytics-only`` runs just that leg.

``--engines ...,timescale`` stores the SI fixture and reads it back through ``fdd.point`` / ``fdd.input_sample`` /
``fdd.rule_result``, so it must agree with DuckDB row for row.
"""
from __future__ import annotations

import argparse
from decimal import Decimal
import json
import math
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import harness as h  # noqa: E402
from adapters import ADAPTERS  # noqa: E402
from open_fdd.parity import Policy, compare, expected_identities_from_dataset, generate, known_differences, reference  # noqa: E402
from open_fdd.parity.analytics_leg import analytics_engines_from_stress_cli  # noqa: E402
from open_fdd.parity.pandas_ref import twin_rule_ids  # noqa: E402
from open_fdd.parity.three_engine_coverage import fault_rule_ids  # noqa: E402
from open_fdd.parity.three_engine_gate import gate_summary_lines, missing_rule_ids  # noqa: E402
from open_fdd.parity.policy import sql_rows_by_equipment  # noqa: E402


BASELINE = HERE / "baseline.json"


def _total_fault_hours(rows: list[dict] | None) -> float | None:
    """Sum equipment-level fault hours for SQL-only rule reporting (sweeps use max per equip)."""
    if not rows:
        return None
    by_eq = sql_rows_by_equipment(rows)
    vals = [v.get("fault_hours") for v in by_eq.values() if v.get("fault_hours") is not None]
    if not vals:
        return None
    return round(sum(float(x) for x in vals), 4)


def baseline_applies(args) -> dict | None:
    """The pinned verdict when this run uses the baseline's dataset arguments, else None."""
    for p in json.loads(BASELINE.read_text(encoding="utf-8"))["datasets"]:
        if (args.equips, args.days, args.profile, args.seed) == (p["equips"], p["days"], p["profile"], p["seed"]):
            return p["verdict"]
    return None


def _index_rows(rows: list[dict], engine: str, rule: str, bad: list[str]) -> dict[str, dict]:
    indexed: dict[str, dict] = {}
    for row in rows:
        key = h.sql_result_key(row, rule)
        if key in indexed:
            bad.append(f"{rule}.{key}: duplicate key in {engine}")
        else:
            indexed[key] = row
    return indexed


def engines_disagree(results: dict, other: str = "timescale", ref_engine: str = "duckdb") -> list[str]:
    """Row-level differences between ``ref_engine`` and ``other``; empty list means exact SI agreement."""
    bad: list[str] = []
    left_rules = results.get(ref_engine, {})
    right_rules = results.get(other, {})
    if set(left_rules) != set(right_rules):
        missing = sorted(set(left_rules) - set(right_rules))
        extra = sorted(set(right_rules) - set(left_rules))
        bad.append(f"rule sets differ ({ref_engine}-only={missing[:5]}, {other}-only={extra[:5]})")

    for rule in sorted(set(left_rules) & set(right_rules)):
        left = _index_rows(left_rules[rule], ref_engine, rule, bad)
        right = _index_rows(right_rules[rule], other, rule, bad)
        if left.keys() != right.keys():
            bad.append(
                f"{rule}: row keys differ ({ref_engine}-only={sorted(left.keys() - right.keys())[:3]}, "
                f"{other}-only={sorted(right.keys() - left.keys())[:3]})"
            )
        for key in sorted(left.keys() & right.keys()):
            r, o = left[key], right[key]
            if set(r) != set(o):
                bad.append(f"{rule}.{key}: columns differ ({sorted(set(r) - set(o))}, {sorted(set(o) - set(r))})")
            for k in sorted(set(r) & set(o)):
                v, w = r.get(k), o.get(k)
                # psycopg returns NUMERIC as Decimal; compare it as the SI float the other engines return
                v = float(v) if isinstance(v, Decimal) else v
                w = float(w) if isinstance(w, Decimal) else w
                if isinstance(v, float) and not math.isfinite(v):
                    bad.append(f"{rule}.{key}.{k}: nonfinite in {ref_engine} ({v})")
                    continue
                if isinstance(w, float) and not math.isfinite(w):
                    bad.append(f"{rule}.{key}.{k}: nonfinite in {other} ({w})")
                    continue
                if (v is None) != (w is None):
                    bad.append(f"{rule}.{key}.{k}: null vs value ({v!r} vs {w!r})")
                elif isinstance(v, (int, float)) and isinstance(w, (int, float)) and not isinstance(v, bool) and not isinstance(w, bool):
                    if abs(v - w) > 1e-9 + 1e-6 * max(abs(v), abs(w)):
                        bad.append(f"{rule}.{key}.{k}: {v} vs {w}")
                elif v != w:
                    bad.append(f"{rule}.{key}.{k}: {v!r} vs {w!r}")
    return bad


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--equips", type=int, default=4)
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--profile", default="basic", choices=("basic", "edge", "inject"))
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--engines", default="duckdb")
    ap.add_argument("--no-pandas", action="store_true", help="SQL engines only (fast; for large --equips/--days)")
    ap.add_argument("--out", type=Path, default=None, help="write the JSON report here")
    ap.add_argument("--analytics", action="store_true",
                    help="add the analytics leg: every sql/analytics query, SQL == pandas twin, with per-query timing")
    ap.add_argument("--analytics-only", action="store_true", help="run only the analytics leg (no rule-pack engines)")
    args = ap.parse_args()

    engine_list = [e.strip() for e in args.engines.split(",") if e.strip()]
    unknown = [e for e in engine_list if e not in ADAPTERS]
    if unknown:
        ap.error(f"unknown engine(s) {unknown}; expected subset of {sorted(ADAPTERS)}")
    if not engine_list:
        ap.error("--engines cannot be empty")
    policy = Policy.default(args.profile, stress=True, dataset=f"{args.profile}/{args.seed}/{args.equips}/{args.days}")
    ds = generate(args.seed, args.equips, args.days, args.profile)

    arep = None
    if args.analytics or args.analytics_only:
        from open_fdd.parity import analytics_leg as al

        problems = al.coverage_problems()
        if problems:
            ap.error("analytics coverage: " + "; ".join(problems))
        a_engines = analytics_engines_from_stress_cli(engine_list)
        if not a_engines:
            ap.error(
                "no analytics-capable engine in --engines "
                f"{engine_list}; need duckdb*, postgres, sqlite, or datafusion"
            )
        if "datafusion" in engine_list and "datafusion" not in a_engines:
            ap.error("datafusion listed in --engines but was not selected for the analytics leg")
        arep = al.run_analytics(ds, a_engines)
        arep["cli_engines"] = list(engine_list)
        text = al.summary(arep)
        print(text, file=sys.stderr)
        summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_file:
            with open(summary_file, "a", encoding="utf-8") as fh:
                fh.write(f"\n#### {args.profile} seed {args.seed} {args.equips}x{args.days}\n\n{text}\n")
        if args.analytics_only:
            rep = {"profile": args.profile, "seed": args.seed, "equips": args.equips, "days": args.days, "analytics": arep}
            if args.out:
                args.out.write_text(json.dumps(rep, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
            return 0 if arep["ok"] else 1

    results, errors, timing, memory = {}, {}, {}, {}
    t0 = time.time()
    ts_raw = None
    for kind in engine_list:
        ad = ADAPTERS[kind]()
        ad.load(ds)
        try:
            results[kind] = ad.run()
        finally:
            ad.close()
        errors.update(ad.stats["errors"])
        if kind == "timescale":
            ts_raw = ad.raw
        timing.update(ad.stats["timing"])
        memory.update(ad.stats["memory"])
    sql_wall = time.time() - t0
    rep = {
        "profile": args.profile, "seed": args.seed, "dataset_hash": ds.content_hash(),
        "equips": args.equips, "days": args.days, "rows": len(ds.history),
        "engines": engine_list,
        "rules_executed_by_engine": {kind: len(results[kind]) for kind in engine_list},
        "sql_wall_s": round(sql_wall, 2), "sql_timing_ms": timing, "sql_memory_mb": memory, "sql_errors": errors,
    }
    ok = not errors
    if arep is not None:
        rep["analytics"] = arep
        ok = ok and arep["ok"]

    duck_engine = next((e for e in h.DUCKDB_ENGINES if e in results), None)
    ref_sql_engine = duck_engine or engine_list[0]
    expected_rules = fault_rule_ids()
    rep["missing_rules_by_engine"] = {kind: missing_rule_ids(results[kind], expected_rules) for kind in engine_list}
    engine_mismatches = {}
    sql_cross_engine_mismatches = {}
    for kind in engine_list:
        if kind == ref_sql_engine:
            continue
        bad = engines_disagree(results, kind, ref_engine=ref_sql_engine)
        engine_mismatches[f"{ref_sql_engine}_vs_{kind}"] = bad
        sql_cross_engine_mismatches[f"{ref_sql_engine}_vs_{kind}"] = bad
        ok = ok and not bad
    rep["engine_mismatches"] = engine_mismatches
    rep["sql_cross_engine_mismatches"] = sql_cross_engine_mismatches
    strict_three = os.environ.get("OPENFDD_THREE_ENGINE_STRICT") == "1"
    rep["three_engine_strict"] = strict_three
    if strict_three:
        for eng, miss in rep["missing_rules_by_engine"].items():
            if miss:
                ok = False
                errors[f"missing_rules_{eng}"] = miss
        for label, bad in sql_cross_engine_mismatches.items():
            if bad:
                ok = False
    if ts_raw is not None:
        checks = {
            "timescale_vs_duckdb_mismatches": engine_mismatches.get(f"{ref_sql_engine}_vs_timescale", []),
            "history_cell_mismatches": ts_raw["history_mismatches"],
            "rerun_added_rows": ts_raw["stored"]["second_write"] - ts_raw["stored"]["first_write"],
            "sample_index_scans": ts_raw["index_plan"],
        }
        rep["timescale"] = checks
        ok = ok and not (checks["timescale_vs_duckdb_mismatches"] or checks["history_cell_mismatches"] or checks["rerun_added_rows"])

    if not args.no_pandas:
        t1 = time.time()
        ref = reference(ds)
        expected_ids = expected_identities_from_dataset(ds)
        v = compare(results[ref_sql_engine], ref, policy, expected_identities=expected_ids)
        twins, no_twin = twin_rule_ids()
        rep["pandas_s"] = round(time.time() - t1, 2)
        listed_all = set(known_differences("all"))
        rep.update({
            "python_peak_rss_mb": round(h.peak_rss_mb(), 1),
            "rules_total": len(twins) + len(no_twin), "rules_with_pandas_twin": v.twins,
            "rules_compared": v.compared, "rules_match": v.matched,
            "rules_diverge": v.diverged, "unexpected_divergence": v.unexpected_rules,
            "now_matching_but_listed": sorted(listed_all - set(v.diverged)),
            "rules_without_pandas_twin": no_twin,
        })
        rep["sql_only_rule_fault_hours"] = {
            rid: {kind: _total_fault_hours(results[kind].get(rid)) for kind in engine_list}
            for rid in no_twin
        }
        rep["verdict"] = v.to_dict()
        rep["pandas_compared_rule_ids"] = list(v.compared_rule_ids)
        rep["pandas_per_rule_status"] = {
            rid: ("known_divergent" if rid in v.diverged and rid in policy.known else
                  "diverged" if rid in v.diverged else "matched")
            for rid in v.compared_rule_ids
        }
        rep["known_difference_deltas_h"] = {r: round(d, 4) for r, d in sorted(v.deltas.items())}
        ok = ok and v.ok
        pinned = baseline_applies(args)
        if pinned is not None:
            got = {k: v.to_dict()[k] for k in pinned}
            rep["baseline"] = {"pinned": pinned, "got": got, "ok": got == pinned}
            ok = ok and got == pinned

        verdict_by_engine = {ref_sql_engine: v.to_dict()}
        for kind in engine_list:
            if kind == ref_sql_engine:
                continue
            ve = compare(results[kind], ref, policy, expected_identities=expected_ids)
            ved = ve.to_dict()
            verdict_by_engine[kind] = ved
            keys = ("compared", "matched", "known_divergent", "unexpected", "unexpected_rules")
            ok = ok and ve.ok and all(ved[k] == v.to_dict()[k] for k in keys)
        rep["verdict_by_engine"] = verdict_by_engine
        rep["three_way_pandas_verified"] = {
            "engines_compared_to_pandas": list(verdict_by_engine),
            "per_engine": {
                kind: {
                    "compared": ved["compared"],
                    "matched": ved["matched"],
                    "known_divergent": ved["known_divergent"],
                    "unexpected": ved["unexpected"],
                    "ok": ved["ok"],
                }
                for kind, ved in verdict_by_engine.items()
            },
        }
        if "datafusion" in engine_list:
            dfv = verdict_by_engine.get("datafusion")
            rep["datafusion_pandas_parity"] = dfv
            ok = ok and dfv is not None and dfv["ok"] and dfv["unexpected"] == 0
        if "timescale" in verdict_by_engine:
            rep["verdict_timescale"] = verdict_by_engine["timescale"]
    else:
        rep["python_peak_rss_mb"] = round(h.peak_rss_mb(), 1)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write("\n### Three-engine gate\n\n")
            fh.write("\n".join(gate_summary_lines(rep)) + "\n")
    print(json.dumps(rep, indent=2, ensure_ascii=False, default=str))
    if not args.no_pandas:
        for line in v.pin_violations:
            print(f"pinned delta out of band: {line}")
        for line in v.active_hours_mismatches:   # #1723: a failure (pandas and SQL share the proven-on denominator)
            print(f"fault_pct denominator differs: {line}")
        print(v.summary(ok))
    if args.out:
        args.out.write_text(json.dumps(rep, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
