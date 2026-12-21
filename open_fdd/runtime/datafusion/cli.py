"""``open-fdd-datafusion``: production DataFusion FDD runtime CLI (#1835)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from open_fdd.parity import Policy, compare, generate, reference
from open_fdd.runtime.datafusion.benchmark import run_benchmark, write_report
from open_fdd.runtime.datafusion.contract import PILOT_RULE_IDS, RUNTIME_CONTRACT_VERSION
from open_fdd.runtime.datafusion.engine import DataFusionFddRuntime
from open_fdd.runtime.datafusion.determinism import DEFAULT_REPEAT_RULE_IDS, repeated_run_report
from open_fdd.runtime.datafusion.workloads import DEFAULT_BENCH_WORKLOADS, WORKLOADS


def _parse_size(text: str) -> tuple[int, int, str]:
    part, _, profile = text.partition("@")
    equips, _, days = part.lower().partition("x")
    if not (equips.isdigit() and days.isdigit()):
        raise argparse.ArgumentTypeError("size is EQUIPSxDAYS[@profile], e.g. 2x3@basic")
    prof = profile or "basic"
    if prof not in ("basic", "edge"):
        raise argparse.ArgumentTypeError("profile must be basic or edge")
    return int(equips), int(days), prof


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="open-fdd-datafusion",
        description=(
            "Run the shipped Open-FDD SQL fault pack in Apache DataFusion (SI, unchanged Postgres SQL). "
            "Parity tests live in open_fdd.parity; this CLI is the supported production runtime surface (#1835)."
        ),
    )
    ap.add_argument("--version", action="version", version=f"{RUNTIME_CONTRACT_VERSION}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    prove = sub.add_parser("prove", help="Plan/execute all pack rules on an empty schema (92/92 gate)")
    prove.add_argument("--json", action="store_true", help="Emit machine-readable result")

    bench = sub.add_parser("bench", help="Wall-clock benchmark vs DuckDB on synthetic workloads")
    bench.add_argument(
        "--workloads",
        default=",".join(DEFAULT_BENCH_WORKLOADS),
        help=f"Comma-separated workload ids ({', '.join(sorted(WORKLOADS))})",
    )
    bench.add_argument("--engines", default="datafusion,duckdb-py", help="Engines to time")
    bench.add_argument("--seed", type=int, default=0)
    bench.add_argument("--out", type=Path, help="Write JSON report path")

    run = sub.add_parser("run", help="Run rules on a synthetic parity dataset")
    run.add_argument("--size", type=_parse_size, default=_parse_size("2x3@basic"))
    run.add_argument("--seed", type=int, default=0)
    run.add_argument("--rules", help=f"Comma-separated rule ids (default pilot: {','.join(PILOT_RULE_IDS)})")
    run.add_argument("--compare-pandas", action="store_true", help="Compare against the pandas oracle")
    run.add_argument("--json", action="store_true")

    repeat = sub.add_parser(
        "repeat",
        help="Repeated-run numerical drift on synthetic data (Track B FP stability)",
    )
    repeat.add_argument("--size", type=_parse_size, default=_parse_size("8x7@basic"))
    repeat.add_argument("--seed", type=int, default=0)
    repeat.add_argument("--repeats", type=int, default=5)
    repeat.add_argument(
        "--rules",
        help=f"Comma-separated rules (default: {','.join(DEFAULT_REPEAT_RULE_IDS)})",
    )
    repeat.add_argument("--json", action="store_true")

    return ap


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = build_parser()
    args = ap.parse_args(argv)

    if args.cmd == "prove":
        rt = DataFusionFddRuntime()
        try:
            failed = rt.prove_pack_executes()
        finally:
            rt.close()
        ok = not failed
        payload = {"ok": ok, "failed_rules": failed, "contract": RUNTIME_CONTRACT_VERSION}
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            if ok:
                print(f"prove: 92/92 pack statements executed ({RUNTIME_CONTRACT_VERSION})")
            else:
                print(f"prove: failed rules: {', '.join(failed)}", file=sys.stderr)
        return 0 if ok else 1

    if args.cmd == "bench":
        wids = [w.strip() for w in args.workloads.split(",") if w.strip()]
        engines = [e.strip() for e in args.engines.split(",") if e.strip()]
        report = run_benchmark(wids, engines=engines, seed=args.seed)
        if args.out:
            write_report(report, args.out)
        print(json.dumps(report, indent=2))
        for row in report["reports"]:
            for eng in row["engines"]:
                if eng["error_count"]:
                    print(
                        f"{row['workload']}: {eng['engine']} had {eng['error_count']} errors",
                        file=sys.stderr,
                    )
                    return 1
        return 0

    if args.cmd == "run":
        equips, days, profile = args.size
        rule_text = args.rules or ",".join(PILOT_RULE_IDS)
        rule_ids = [r.strip() for r in rule_text.split(",") if r.strip()]
        ds = generate(args.seed, equips, days, profile)
        rt = DataFusionFddRuntime()
        try:
            rt.load_dataset(ds)
            rows = rt.run_fdd(rule_ids)
        finally:
            rt.close()
        errs = rt.stats.get("errors") or {}
        if errs:
            for k, v in sorted(errs.items()):
                print(f"{k}: {v}", file=sys.stderr)
            return 1
        if args.compare_pandas:
            ref = reference(ds)
            shaped = {rid: rows.get(rid, []) for rid in rule_ids}
            verdict = compare(shaped, ref, Policy.default(profile))
            if args.json:
                print(json.dumps({"rules": rule_ids, "verdict": verdict.summary(), "ok": verdict.ok}, indent=2))
            else:
                print(verdict.summary())
            return 0 if verdict.ok else 1
        if args.json:
            print(json.dumps({rid: rows.get(rid, []) for rid in rule_ids}, indent=2, default=str))
        else:
            for rid in rule_ids:
                print(f"{rid}: {len(rows.get(rid, []))} rows")
        return 0

    if args.cmd == "repeat":
        equips, days, profile = args.size
        rule_text = args.rules or ",".join(DEFAULT_REPEAT_RULE_IDS)
        rule_ids = [r.strip() for r in rule_text.split(",") if r.strip()]
        ds = generate(args.seed, equips, days, profile)
        rep = repeated_run_report(ds, rule_ids, repeats=args.repeats)
        if args.json:
            print(json.dumps(rep.to_dict(), indent=2))
        else:
            print(json.dumps(rep.to_dict(), indent=2))
        return 0 if rep.ok else 1

    ap.error(args.cmd)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
