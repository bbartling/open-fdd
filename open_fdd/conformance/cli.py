"""``open-fdd-conformance validate`` — pilot bundle multi-engine check."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from open_fdd.conformance.validate import ValidationReport, validate_bundle


def _format_report(report: ValidationReport) -> str:
    lines = [report.summary()]
    if report.integrity_errors:
        lines.append("integrity: " + "; ".join(report.integrity_errors))
    if report.generic_guard_errors:
        lines.append("generic_guard: " + "; ".join(report.generic_guard_errors[:8]))
    if report.rdf_errors:
        lines.append("rdf: " + "; ".join(report.rdf_errors))
    for case_id, probs in sorted(report.consumer_case_failures.items()):
        if probs:
            lines.append(f"  consumer {case_id}: " + "; ".join(probs[:5]))
    for eng, status in sorted(report.engines.items()):
        lines.append(f"  {eng}: {status}")
        mism = report.rule_mismatches.get(eng, {})
        for rid, probs in sorted(mism.items()):
            for p in probs[:8]:
                lines.append(f"    {rid}: {p}")
            if len(probs) > 8:
                lines.append(f"    {rid}: ... {len(probs) - 8} more")
    for eng, why in sorted(report.skipped_engines.items()):
        lines.append(f"  {eng}: skipped ({why})")
    for msg in report.unexplained_skips:
        lines.append(f"skip: {msg}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="open-fdd-conformance", description="Validate Open-FDD conformance bundles.")
    sub = parser.add_subparsers(dest="command", required=True)
    val = sub.add_parser("validate", help="Run pilot computations against engineering_oracle_v1.")
    val.add_argument(
        "--bundle",
        type=Path,
        default=None,
        help="Path to pilot bundle directory (default: wheel open_fdd/data/conformance_bundle/pilot).",
    )
    val.add_argument(
        "--engines",
        default="duckdb,datafusion",
        help="Comma-separated engines to run (duckdb, datafusion). Missing optional engines are skipped.",
    )
    val.add_argument(
        "--require",
        action="append",
        default=[],
        help="Engine names that must match (repeatable). Default: all requested engines that loaded.",
    )
    val.add_argument(
        "--negative-control",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args(argv)
    if args.command != "validate":
        return 2
    requested = [e.strip() for e in args.engines.split(",") if e.strip()]

    def _split_names(values: list[str]) -> list[str]:
        out: list[str] = []
        for item in values:
            out.extend(p.strip() for p in item.split(",") if p.strip())
        return out

    require = _split_names(args.require) if args.require else requested
    report = validate_bundle(
        bundle_dir=args.bundle,
        engines=requested,
        require_engines=require,
        negative_control=args.negative_control,
    )
    print(_format_report(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
