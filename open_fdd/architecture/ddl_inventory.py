"""Parse permanent Open-FDD DDL from canonical SQL sources (stdlib only)."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_CREATE_TABLE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:(\w+)\.)?(\w+)\s*\(",
    re.IGNORECASE,
)
_FORBIDDEN_DDL_IN_RULES = re.compile(r"\bCREATE\s+TABLE\b", re.IGNORECASE)


def lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def mirror_file_bytes(path: Path) -> bytes:
    """Bytes used for canonical vs wheel mirror comparison (resolves git symlinks)."""
    raw = path.read_bytes()
    if path.is_symlink():
        return lf(path.resolve().read_bytes())
    if len(raw) > 512:
        return lf(raw)
    try:
        text = raw.decode("utf-8").strip()
    except UnicodeDecodeError:
        return lf(raw)
    if not text or "\n" in text or text.startswith(("{", "[", "--", "CREATE")):
        return lf(raw)
    if not (text.endswith(".json") or text.endswith(".sql")):
        return lf(raw)
    candidate = (path.parent / text).resolve()
    if candidate.is_file() and candidate != path.resolve():
        return lf(candidate.read_bytes())
    return lf(raw)


def sha256_path(path: Path) -> str:
    return hashlib.sha256(mirror_file_bytes(path)).hexdigest()


def permanent_tables_in_sql(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    out: list[str] = []
    for schema, name in _CREATE_TABLE.findall(text):
        qual = f"{schema}.{name}" if schema else name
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
    if mirror_file_bytes(src) != mirror_file_bytes(dst):
        problems.append(f"stale wheel mirror {mirror_rel} (run scripts/nf/build_rdf_projection_schema.py)")
    return problems
