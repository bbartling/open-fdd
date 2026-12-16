"""CI guard: tracked .sql/.py/.md/.ipynb/.json/.yml files end with a newline."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_eof_newline():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts/check_eof_newline.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
