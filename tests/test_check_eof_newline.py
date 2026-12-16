"""scripts/check_eof_newline.py: OAT-METEO .sql/.py sources must end with newline."""
import importlib.util
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_eof_newline", ROOT / "scripts" / "check_eof_newline.py")
chk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(chk)


def test_repo_tracked_sql_py_end_with_newline():
    assert chk.main() == 0


def test_a_file_without_final_newline_is_reported(tmp_path, monkeypatch):
    bad = tmp_path / "x.py"
    bad.write_bytes(b"no newline")
    good = tmp_path / "y.py"
    good.write_bytes(b"ok\n")
    monkeypatch.setattr(chk, "tracked_paths", lambda: [bad, good])
    monkeypatch.chdir(tmp_path)
    assert chk.main() == 1
