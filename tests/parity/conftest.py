import os
import sys
from pathlib import Path

# make `import harness` and `import open_fdd` work however pytest is launched
HERE = Path(__file__).resolve().parent
for p in (str(HERE), str(HERE.parents[1])):
    if p not in sys.path:
        sys.path.insert(0, p)


def pytest_ignore_collect(collection_path, config):
    """#2079: slow SPARQL pytest cases are opt-in (parity-stress sets OPENFDD_SPARQL_PARITY_SLOW=1)."""
    if Path(collection_path).name == "test_sparql_parity_slow.py":
        return os.environ.get("OPENFDD_SPARQL_PARITY_SLOW") != "1"
    return False
