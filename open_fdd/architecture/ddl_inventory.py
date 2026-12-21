"""Parse permanent Open-FDD DDL from canonical SQL sources (stdlib only)."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_CREATE_TABLE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:(\w+)\.)?(\w+)\s*(?:\(|(?=\s+AS\s+))",
    re.IGNORECASE,
)
_CREATE_TABLE_AS = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:(\w+)\.)?(\w+)\s+AS\s+",
    re.IGNORECASE,
)
# Git symlink checked out as a one-line relative path on Windows (roles wheel mirror only).
_KNOWN_POINTER_MIRRORS: dict[str, str] = {
    "open_fdd/data/openfdd-roles.json": "roles/openfdd-roles.json",
}
_FORBIDDEN_DDL_IN_RULES = re.compile(r"\bCREATE\s+TABLE\b", re.IGNORECASE)


def lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def mirror_file_bytes(path: Path, *, canonical_target: Path | None = None) -> bytes:
    """Bytes used for canonical vs wheel mirror comparison (resolves known git symlink pointers)."""
    raw = path.read_bytes()
    if path.is_symlink():
        return lf(path.resolve().read_bytes())
    rel = path.relative_to(ROOT).as_posix()
    expected = _KNOWN_POINTER_MIRRORS.get(rel)
    if expected and canonical_target is not None:
        if canonical_target.resolve() == (ROOT / expected).resolve():
            try:
                text = raw.decode("utf-8").strip()
            except UnicodeDecodeError:
                return lf(raw)
            if text == expected or text.endswith(expected):
                return lf(canonical_target.read_bytes())
    return lf(raw)


def sha256_path(path: Path) -> str:
    return hashlib.sha256(mirror_file_bytes(path)).hexdigest()


def permanent_tables_in_sql(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    out: list[str] = []
    for schema, name in _CREATE_TABLE.findall(text) + _CREATE_TABLE_AS.findall(text):
        qual = f"{schema}.{name}" if schema else name
        if qual.lower().startswith("temp") or name.lower().startswith("temp"):
            continue
        out.append(qual.lower())
    return sorted(set(out))


def count_create_table_in_tree(root: Path, glob: str) -> list[tuple[str, int]]:
    hits: list[tuple[str, int]] = []
    for path in sorted(root.glob(glob)):
        if not path.is_file():
            continue
        n = len(_FORBIDDEN_DDL_IN_RULES.findall(path.read_text(encoding="utf-8", errors="replace")))
        if n:
            hits.append((str(path.relative_to(ROOT)), n))
    return hits


def load_scorecard_manifest() -> dict:
    path = ROOT / "open_fdd" / "data" / "architecture_scorecard.json"
    return json.loads(path.read_text(encoding="utf-8"))


def mirror_bytes_match(canonical_rel: str, mirror_rel: str) -> list[str]:
    problems: list[str] = []
    src = ROOT / canonical_rel
    dst = ROOT / mirror_rel
    if not src.is_file():
        problems.append(f"missing canonical DDL {canonical_rel}")
        return problems
    if not dst.is_file():
        problems.append(f"missing wheel mirror {mirror_rel}")
        return problems
    if mirror_file_bytes(src) != mirror_file_bytes(dst, canonical_target=src):
        problems.append(f"stale wheel mirror {mirror_rel} (run scripts/nf/build_rdf_projection_schema.py)")
    return problems
