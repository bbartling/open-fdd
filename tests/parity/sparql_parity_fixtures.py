"""Shared fixtures for the SPARQL-client parity pytest modules (#1618, #2079)."""
from __future__ import annotations

import shutil

import pytest

pd = pytest.importorskip("pandas")


def _require_node() -> None:
    if shutil.which("node") is None:  # pragma: no cover
        pytest.skip("node is required for the hook runner")

from adapters import ADAPTERS  # noqa: E402
from open_fdd.parity import Policy, generate, reference  # noqa: E402

import sparql_leg as leg  # noqa: E402

PR_CASES = [(0, 2, 1, "basic")]
SLOW_CASES = [(0, 2, 1, "edge"), (0, 2, 2, "basic")]


def nanosecond_index(frame):
    """Compare timestamp values independently of pandas 3's inferred resolution (#1730)."""
    return frame.set_axis(frame.index.as_unit("ns"), axis="index")


def _case_bundle(request):
    _require_node()
    seed, equips, days, profile = request.param
    ds = generate(seed, equips, days, profile)
    ad = ADAPTERS["duckdb"]()
    ad.load(ds)
    try:
        sql = ad.run()
    finally:
        ad.close()
    assert not ad.stats["errors"], ad.stats["errors"]
    oracle = reference(ds)
    sparql, info = leg.sparql_reference(ds)
    policy = Policy.default(profile, stress=True, dataset=f"{profile}/{seed}/{equips}/{days}")
    return {"ds": ds, "sql": sql, "oracle": oracle, "sparql": sparql, "info": info, "policy": policy}


@pytest.fixture(scope="module", params=PR_CASES, ids=lambda c: f"{c[3]}-{c[1]}x{c[2]}")
def sparql_case(request):
    return _case_bundle(request)


@pytest.fixture(scope="module", params=SLOW_CASES, ids=lambda c: f"{c[3]}-{c[1]}x{c[2]}")
def sparql_case_slow(request):
    return _case_bundle(request)
