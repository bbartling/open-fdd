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
WEEKLY_SIZES = "16x28,32x28"
TIMED_ENGINES = ("duckdb-py", "duckdb-parquet", "postgres")
SCALING_FLAG = 1.5
REGRESSION_TIME_RATIO = 1.15
REGRESSION_SCALING_DELTA = 0.15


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


def _size_index(report: dict) -> dict[str, dict]:
    return {s["label"]: s for s in report["sizes"]}


def _rule_rows(report: dict) -> list[dict]:
    if "rules" in report:
        return report["rules"]
    return summarize(report)


def regression_warnings(
    baseline: dict,
    current: dict,
    *,
    time_ratio: float = REGRESSION_TIME_RATIO,
    scaling_delta: float = REGRESSION_SCALING_DELTA,
) -> list[dict]:
    """Rules whose per-size time or end-to-end scaling rose beyond the thresholds (warnings only)."""
    if baseline.get("profile") != current.get("profile") or baseline.get("seed") != current.get("seed"):
        return [{
            "kind": "meta",
            "message": "baseline profile/seed differs from this run; times are not compared.",
        }]
    base_sizes = _size_index(baseline)
    cur_sizes = _size_index(current)
    warnings: list[dict] = []
    for label in sorted(set(base_sizes) & set(cur_sizes)):
        if base_sizes[label].get("dataset_hash") != cur_sizes[label].get("dataset_hash"):
            warnings.append({
                "kind": "meta",
                "message": f"size {label}: dataset hash changed; per-rule times skipped for this size.",
            })
            continue
        for engine in set(baseline.get("engines", [])) & set(current.get("engines", [])):
            b_eng = base_sizes[label]["engines"].get(engine, {})
            c_eng = cur_sizes[label]["engines"].get(engine, {})
            rules = set(b_eng.get("rule_ms", {})) & set(c_eng.get("rule_ms", {}))
            for rid in rules:
                prev_ms = b_eng["rule_ms"][rid]
                curr_ms = c_eng["rule_ms"][rid]
                if prev_ms <= 0 or curr_ms <= 0:
                    continue
                ratio = curr_ms / prev_ms
                if ratio >= time_ratio:
                    warnings.append({
                        "kind": "time",
                        "engine": engine,
                        "rule": rid,
                        "size": label,
                        "prev_ms": round(prev_ms, 1),
                        "curr_ms": round(curr_ms, 1),
                        "ratio": round(ratio, 3),
                    })
    base_rows = {(r["engine"], r["rule"]): r for r in _rule_rows(baseline)}
    for row in _rule_rows(current):
        key = (row["engine"], row["rule"])
        prev = base_rows.get(key)
        if not prev:
            continue
        p_sc, c_sc = prev.get("scaling"), row.get("scaling")
        if p_sc is None or c_sc is None:
            continue
        delta = c_sc - p_sc
        if delta >= scaling_delta:
            warnings.append({
                "kind": "scaling",
                "engine": row["engine"],
                "rule": row["rule"],
                "prev_scaling": p_sc,
                "curr_scaling": c_sc,
                "delta": round(delta, 2),
            })
    warnings.sort(key=lambda w: (w.get("kind", ""), w.get("engine", ""), w.get("rule", ""), w.get("size", "")))
    return warnings


def regression_markdown(baseline: dict, current: dict, warnings: list[dict]) -> str:
    lines = [
        "## Regression vs previous weekly run",
        "",
        f"Baseline generated {baseline.get('generated', '?')}. This run {current.get('generated', '?')}.",
        f"Time warning when ms ratio ≥ {REGRESSION_TIME_RATIO}; scaling when the smallest→largest ratio "
        f"rises by ≥ {REGRESSION_SCALING_DELTA}. Warnings do not fail the job.",
        "",
    ]
    meta = [w for w in warnings if w["kind"] == "meta"]
    time_w = [w for w in warnings if w["kind"] == "time"]
    scale_w = [w for w in warnings if w["kind"] == "scaling"]
    if meta:
        lines += ["**Notes**", *[f"- {w['message']}" for w in meta], ""]
    if not time_w and not scale_w:
        lines.append("No per-rule time or scaling regressions above the thresholds.")
        return "\n".join(lines) + "\n"
    if time_w:
        lines += [
            "### Slower rule times",
            "",
            "| Engine | Rule | Size | Prev ms | Curr ms | Ratio |",
            "|---|---|---|---|---|---|",
        ]
        for w in time_w:
            lines.append(
                f"| {w['engine']} | {w['rule']} | {w['size']} | {w['prev_ms']} | {w['curr_ms']} | {w['ratio']} |"
            )
        lines.append("")
    if scale_w:
        lines += [
            "### Worse scaling (smallest→largest size)",
            "",
            "| Engine | Rule | Prev | Curr | Δ |",
            "|---|---|---|---|---|",
        ]
        for w in scale_w:
            lines.append(
                f"| {w['engine']} | {w['rule']} | {w['prev_scaling']} | {w['curr_scaling']} | {w['delta']} |"
            )
        lines.append("")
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
    ap.add_argument("--baseline", type=Path, help="previous bench.json; append regression warnings to --md")
    ap.add_argument(
        "--regression-time-ratio",
        type=float,
        default=REGRESSION_TIME_RATIO,
        help="warn when rule ms grows by this factor vs baseline (default: %(default)s)",
    )
    ap.add_argument(
        "--regression-scaling-delta",
        type=float,
        default=REGRESSION_SCALING_DELTA,
        help="warn when scaling rises by at least this much vs baseline (default: %(default)s)",
    )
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
    if args.baseline and args.baseline.is_file():
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
        warns = regression_warnings(
            baseline,
            report,
            time_ratio=args.regression_time_ratio,
            scaling_delta=args.regression_scaling_delta,
        )
        reg = regression_markdown(baseline, report, warns)
        md += "\n" + reg
        for w in warns:
            if w["kind"] == "time":
                print(
                    f"REGRESSION time {w['engine']} {w['rule']} @{w['size']}: "
                    f"{w['prev_ms']} -> {w['curr_ms']} ms (x{w['ratio']})",
                    file=sys.stderr,
                )
            elif w["kind"] == "scaling":
                print(
                    f"REGRESSION scaling {w['engine']} {w['rule']}: "
                    f"{w['prev_scaling']} -> {w['curr_scaling']} (Δ{w['delta']})",
                    file=sys.stderr,
                )
    if args.md:
        args.md.parent.mkdir(parents=True, exist_ok=True)
        args.md.write_text(md, encoding="utf-8")
    else:
        sys.stdout.write(md)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
