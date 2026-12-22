"""Parse permanent Open-F-DD DDL from canonical SQL sources (stdlib only)."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_CREATE_TABLE = re.compile(
    r"""
    CREATE\s+
    (?:(?:OR\s+REPLACE|GLOBAL|LOCAL)\s+)*
    (?P<temp>(?:TEMP|TEMPORARY)\s+)?
    TABLE\s+
    (?:IF\s+NOT\s+EXISTS\s+)?
    (?:
        (?:(?P<schema>\w+)|"(?P<schema_q>[^"]+)")\s*\.\s*
    )?
    (?:(?P<name>\w+)|"(?P<name_q>[^"]+)")
    (?:\s*\(|\s+AS\s+)
    """,
    re.IGNORECASE | re.VERBOSE | re.MULTILINE,
)
# Git symlink checked out as a one-line relative path on Windows (roles wheel mirror only).
_KNOWN_POINTER_MIRRORS: dict[str, str] = {
    "open_fdd/data/openfdd-roles.json": "roles/openfdd-roles.json",
}
_FORBIDDEN_DDL_IN_RULES = re.compile(r"\bCREATE\s+TABLE\b", re.IGNORECASE)


def lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def strip_sql_comments(text: str) -> str:
    """Remove ``--`` and ``/* */`` comments (quote-aware so ``fdd.\"extra--table\"`` stays intact)."""
    out: list[str] = []
    i = 0
    n = len(text)
    in_single = in_double = False
    while i < n:
        ch = text[i]
        if in_single:
            out.append(ch)
            if ch == "'" and i + 1 < n and text[i + 1] == "'":
                out.append(text[i + 1])
                i += 2
                continue
            if ch == "'":
                in_single = False
            i += 1
            continue
        if in_double:
            out.append(ch)
            if ch == '"':
                in_double = False
            i += 1
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end < 0:
                break
            out.append(" ")
            i = end + 2
            continue
        if text.startswith("--", i):
            end = text.find("\n", i)
            out.append("\n")
            if end < 0:
                break
            i = end + 1
            continue
        if ch == "'":
            in_single = True
        elif ch == '"':
            in_double = True
        out.append(ch)
        i += 1
    return "".join(out)


def _mask_single_quoted_literals(text: str) -> str:
    """Replace bodies of single-quoted string literals so ``CREATE TABLE`` inside them is not inventoried."""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] != "'":
            out.append(text[i])
            i += 1
            continue
        out.append("'")
        i += 1
        while i < n:
            if text[i] == "'" and i + 1 < n and text[i + 1] == "'":
                out.append("''")
                i += 2
                continue
            if text[i] == "'":
                out.append("'")
                i += 1
                break
            out.append(" ")
            i += 1
    return "".join(out)


def mirror_file_bytes(path: Path, *, canonical_target: Path | None = None) -> bytes:
    """Bytes used for canonical vs wheel mirror comparison (resolves known git symlink pointers)."""
    raw = path.read_bytes()
    if path.is_symlink():
        return lf(path.resolve().read_bytes())
    rel = path.relative_to(ROOT).as_posix()
    expected = _KNOWN_POINTER_MIRRORS.get(rel)
    if expected and canonical_target is not None:
        if canonical_target.resolve() != (ROOT / expected).resolve():
            return lf(raw)
        try:
            text = raw.decode("utf-8").strip()
        except UnicodeDecodeError:
            return lf(raw)
        resolved = (path.parent / text).resolve()
        if resolved == canonical_target.resolve():
            return lf(canonical_target.read_bytes())
    return lf(raw)


def sha256_path(path: Path) -> str:
    return hashlib.sha256(mirror_file_bytes(path)).hexdigest()


def permanent_tables_in_sql(path: Path) -> list[str]:
    text = _mask_single_quoted_literals(strip_sql_comments(path.read_text(encoding="utf-8")))
    out: list[str] = []
    for match in _CREATE_TABLE.finditer(text):
        if match.group("temp"):
            continue
        schema = match.group("schema") or match.group("schema_q")
        name = match.group("name") or match.group("name_q")
        if not name:
            continue
        qual = f"{schema}.{name}" if schema else name
        out.append(qual.lower())
    return sorted(set(out))


def count_create_table_in_tree(root: Path, glob: str) -> list[tuple[str, int]]:
    hits: list[tuple[str, int]] = []
    for path in sorted(root.glob(glob)):
        if not path.is_file():
            continue
        body = strip_sql_comments(path.read_text(encoding="utf-8", errors="replace"))
        n = len(_FORBIDDEN_DDL_IN_RULES.findall(body))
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
