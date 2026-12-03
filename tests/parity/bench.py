#!/usr/bin/env python3
"""Per-rule SQL benchmark: run the shipped SQL pack at several data sizes on several engines.

    python tests/parity/bench.py                                   # duckdb-py and duckdb-parquet, 3 sizes
    python tests/parity/bench.py --engines duckdb-py,postgres --sizes 4x7,16x7,16x30 --out bench.json --md bench.md

The output has one row per rule and engine: the time at each size, the result rows, and the growth from the smallest
to the largest size compared with the data growth. A rule whose time grows much faster than its data (``scaling``
above 1.5) or that dominates the run is a bottleneck candidate. Errors are reported per rule, and any error exits 1.
This measures speed only; pandas == SQL agreement is ``stress.py`` and ``test_parity.py``.

``postgres`` needs ``POSTGRES_TEST_URL`` and ``OPENFDD_PG_TEST_DISPOSABLE=1`` (see adapters.py). Times are wall
clock on the machine that runs it, so compare runs from one machine; the shape (which rules are slow, how they scale)
is what transfers.
"""
from __future__ import annotations

import argparse
import json
import math
import platform
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from adapters import ADAPTERS  # noqa: E402
from open_fdd.parity import generate  # noqa: E402

DEFAULT_ENGINES = "duckdb-py,duckdb-parquet"
DEFAULT_SIZES = "4x7,16x7,16x28"
TIMED_ENGINES = ("duckdb-py", "duckdb-parquet", "postgres")
SCALING_FLAG = 1.5


def parse_sizes(text: str) -> list[tuple[int, int]]:
    """``"4x7,16x30"`` -> ``[(4, 7), (16, 30)]`` (equipment x days), sorted by data volume."""
    sizes = []
    for part in text.split(","):
        part = part.strip().lower()
        if not part:
            continue
        equips, _, days = part.partition("x")
        if not (equips.isdigit() and days.isdigit()) or int(equips) < 1 or int(days) < 1:
            raise ValueError(f"size {part!r} is not EQUIPSxDAYS, e.g. 16x7")
        sizes.append((int(equips), int(days)))
    if not sizes:
        raise ValueError("no sizes given")
    return sorted(set(sizes), key=lambda s: (s[0] * s[1], s))


def scaling(t_small: float, t_large: float, rows_small: int, rows_large: int) -> float | None:
    """log(time growth) / log(data growth): about 1 is linear, 2 is quadratic. None when it cannot be measured."""
    if rows_large <= rows_small or t_small <= 0 or t_large <= 0:
        return None
    return round(math.log(t_large / t_small) / math.log(rows_large / rows_small), 2)


def run_engine(kind: str, ds, repeat: int) -> dict:
    """Best-of-``repeat`` time per rule (ms), result row counts and errors for one engine on one dataset."""
    best: dict[str, float] = {}
    rows: dict[str, int] = {}
    errors: dict[str, str] = {}
    load_ms = None
    for _ in range(repeat):
        ad = ADAPTERS[kind]()
        t0 = time.perf_counter()
        ad.load(ds)
        load = (time.perf_counter() - t0) * 1000
        try:
            results = ad.run()
        finally:
            ad.close()
        load_ms = load if load_ms is None else min(load_ms, load)
        errors.update(ad.stats.get("errors", {}))
        for rid, ms in ad.stats.get("rule_ms", {}).items():
            best[rid] = ms if rid not in best else min(best[rid], ms)
        rows = {rid: len(r) for rid, r in results.items()}
    return {"load_ms": round(load_ms or 0.0, 1), "rule_ms": best, "rows": rows, "errors": errors}


def summarize(report: dict) -> list[dict]:
    """One row per (engine, rule): times per size, share of the largest run, and scaling smallest -> largest."""
    sizes = report["sizes"]
    small, large = sizes[0]["label"], sizes[-1]["label"]
    out = []
    for engine in report["engines"]:
        per_size = {s["label"]: s["engines"][engine] for s in sizes}
        total_large = sum(per_size[large]["rule_ms"].values()) or 1.0
        rules = sorted(set().union(*(set(v["rule_ms"]) for v in per_size.values())))
        for rid in rules:
            times = {label: per_size[label]["rule_ms"].get(rid) for label in per_size}
            t_s, t_l = times.get(small), times.get(large)
            row = {
                "engine": engine, "rule": rid, "ms": times,
                "share_pct": round(100.0 * (t_l or 0.0) / total_large, 1),
                "scaling": (scaling(t_s, t_l, sizes[0]["history_rows"], sizes[-1]["history_rows"])
                            if t_s is not None and t_l is not None else None),
                "error": next((e for k, e in per_size[large]["errors"].items() if k.endswith(f" {rid}")), None),
            }
            out.append(row)
    out.sort(key=lambda r: (r["engine"], -(r["ms"].get(large) or 0.0)))
    return out


def markdown(report: dict, rows: list[dict], top: int) -> str:
    labels = [s["label"] for s in report["sizes"]]
    lines = [f"# SQL rule benchmark ({report['generated']})", "",
             f"Machine: {report['machine']}. Profile `{report['profile']}`, seed {report['seed']}, "
             f"best of {report['repeat']}. Sizes are equipment x days (5-minute samples).", "",
             "| Size | History rows | " + " | ".join(f"{e} load ms | {e} rules ms" for e in report["engines"]) + " |",
             "|---|---|" + "---|---|" * len(report["engines"])]
    for s in report["sizes"]:
        cells = []
        for e in report["engines"]:
            v = s["engines"][e]
            cells += [f"{v['load_ms']:.0f}", f"{sum(v['rule_ms'].values()):.0f}"]
        lines.append(f"| {s['label']} | {s['history_rows']} | " + " | ".join(cells) + " |")
    for e in report["engines"]:
        er = [r for r in rows if r["engine"] == e]
        lines += ["", f"## {e}: slowest {min(top, len(er))} rules at {labels[-1]}", "",
                  "| Rule | " + " | ".join(f"ms {lb}" for lb in labels) + " | Share % | Scaling |",
                  "|---|" + "---|" * len(labels) + "---|---|"]
        for r in er[:top]:
            ms = " | ".join("" if r["ms"].get(lb) is None else f"{r['ms'][lb]:.1f}" for lb in labels)
            sc = "" if r["scaling"] is None else f"{r['scaling']:.2f}" + (" **flag**" if r["scaling"] > SCALING_FLAG else "")
            lines.append(f"| {r['rule']} | {ms} | {r['share_pct']:.1f} | {sc} |")
        flagged = [r["rule"] for r in er if r["scaling"] is not None and r["scaling"] > SCALING_FLAG]
        errs = [f"{r['rule']}: {r['error']}" for r in er if r["error"]]
        lines += ["", f"Scaling above {SCALING_FLAG}: {', '.join(flagged) if flagged else 'none'}."]
        if errs:
            lines += ["", "Errors:", *[f"- {x}" for x in errs]]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engines", default=DEFAULT_ENGINES, help=f"subset of {', '.join(TIMED_ENGINES)}")
    ap.add_argument("--sizes", default=DEFAULT_SIZES, help="comma list of EQUIPSxDAYS")
    ap.add_argument("--profile", default="basic", choices=("basic", "edge"))
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--repeat", type=int, default=1, help="runs per size and engine; the best time per rule is kept")
    ap.add_argument("--top", type=int, default=15, help="rules listed per engine in the markdown")
    ap.add_argument("--out", type=Path, help="write the JSON report here")
    ap.add_argument("--md", type=Path, help="write the markdown summary here (default: stdout)")
    args = ap.parse_args(argv)

    engines = [e.strip() for e in args.engines.split(",") if e.strip()]
    bad = [e for e in engines if e not in TIMED_ENGINES]
    if bad or not engines:
        ap.error(f"--engines must be a subset of {list(TIMED_ENGINES)} (got {engines})")
    try:
        sizes = parse_sizes(args.sizes)
    except ValueError as exc:
        ap.error(str(exc))
    if args.repeat < 1:
        ap.error("--repeat must be at least 1")

    report = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "machine": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}",
        "profile": args.profile, "seed": args.seed, "repeat": args.repeat, "engines": engines, "sizes": [],
    }
    failed = False
    for equips, days in sizes:
        ds = generate(args.seed, equips, days, args.profile)
        entry = {"label": f"{equips}x{days}", "equips": equips, "days": days,
                 "history_rows": len(ds.history), "dataset_hash": ds.content_hash(), "engines": {}}
        for kind in engines:
            res = run_engine(kind, ds, args.repeat)
            failed = failed or bool(res["errors"])
            entry["engines"][kind] = res
            print(f"{entry['label']} {kind}: load {res['load_ms']:.0f} ms, rules {sum(res['rule_ms'].values()):.0f} ms,"
                  f" {len(res['errors'])} errors", file=sys.stderr)
        report["sizes"].append(entry)
    rows = summarize(report)
    report["rules"] = rows
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md = markdown(report, rows, args.top)
    if args.md:
        args.md.parent.mkdir(parents=True, exist_ok=True)
        args.md.write_text(md, encoding="utf-8")
    else:
        sys.stdout.write(md)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
