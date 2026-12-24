"""The optional platform client reads every page or fails loudly. In-memory servers only."""
from __future__ import annotations

import pytest

from open_fdd.nf.client import NFClient, NFError, page_all

# ---------------------------------------------------------------- fake NF point/query (offset paging, like NF 3.10.x)

def rec(uuid: str, **extra) -> dict:
    return {"uuid": uuid, "name": uuid, "layer": "model", "pointType": "POINT", "attrs": {"markers": "point"}, **extra}


def filler(prefix: str, n: int) -> list[dict]:
    return [rec(f"{prefix}-{i:04d}") for i in range(n)]


SITE = rec("m-site", pointType="SITE", name="site-a", attrs={"id": "site-a", "markers": "site", "latitude": 43.07, "longitude": -89.4})
MODEL_994 = [*filler("a", 900), SITE, rec("m-equip", pointType="EQUIPMENT"), *filler("z", 92)]


def offset_server(all_: list[dict], max_size: int = 10**9, log: list | None = None):
    def serve(body: dict) -> dict:
        if log is not None:
            log.append(dict(body))
        off = int(body.get("pageOffset") or 0)
        size = min(int(body.get("pageSize") or 100), max_size)
        return {"points": all_[off:off + size], "totalCount": str(len(all_))}
    return serve


def token_server(all_: list[dict], size: int = 500):
    def serve(body: dict) -> dict:
        at = int(body["pageToken"][1:]) if body.get("pageToken") else 0
        return {"points": all_[at:at + size], **({"nextPageToken": f"t{at + size}"} if at + size < len(all_) else {})}
    return serve


def old_query(serve, body: dict) -> list[dict]:
    """The 5.0.5 loops, in behaviour: follow ONLY nextPageToken."""
    out, token = [], ""
    while True:
        r = serve({"pageSize": 500, **body, **({"pageToken": token} if token else {})})
        out.extend(r.get("points") or [])
        token = r.get("nextPageToken") or ""
        if not token:
            return out


# ---------------------------------------------------------------- the pagers

def test_pagers_read_a_994_record_model_by_offset():
    serve = offset_server(MODEL_994)
    assert [r["pointType"] for r in old_query(serve, {"layer": "model"}) if r["pointType"] != "POINT"] == [], "old loop: 0 sites"
    got = page_all(lambda p: serve({"layer": "model", **p}), "points")
    assert len(got) == 994 and any(r["pointType"] == "SITE" for r in got)


def test_pagers_tokens_caps_size_caps_and_loud_failures():
    f = lambda serve: (lambda p: serve(p))  # noqa: E731
    assert len(page_all(f(token_server(filler("t", 1234))), "points")) == 1234                 # token, no totalCount
    assert len(page_all(f(offset_server(MODEL_994, max_size=100)), "points")) == 994           # server caps pageSize
    assert len(page_all(f(offset_server(filler("k", 1000))), "points")) == 1000                # exact multiple
    assert page_all(f(offset_server([])), "points") == []
    with pytest.raises(NFError, match=r"paging cap reached after 1000 records.*totalCount 2500.*partial result"):
        page_all(f(offset_server(filler("c", 2500))), "points", max_records=1000)
    with pytest.raises(NFError, match="repeated records already read"):
        page_all(lambda p: {"points": filler("i", 500), "totalCount": "994"}, "points")        # ignores pageOffset
    with pytest.raises(NFError, match="read 500 of totalCount 994"):
        page_all(lambda p: {"points": [] if p.get("pageOffset") else filler("e", 500), "totalCount": "994"}, "points")
    with pytest.raises(NFError, match="nextPageToken repeated|repeated records"):
        page_all(lambda p: {"points": [rec(f"r{p.get('pageToken', '')}x")], "nextPageToken": "same"}, "points")


def test_client_query_all_and_sites_page_by_offset():
    c = NFClient.__new__(NFClient)
    log: list = []
    serve = offset_server(MODEL_994, log=log)
    c.post = lambda path, body: serve(body)
    got = c.query_all("model", {"field": {"property": "siteRef", "text": "x"}})
    assert len(got) == 994 and [b.get("pageOffset", 0) for b in log] == [0, 500]
    assert log[0]["structuredQuery"]["field"]["text"] == "x" and log[0]["layer"] == "model"
    sites = [{"id": f"s{i}", "latitude": 1, "longitude": 2} for i in range(1100)]
    urls: list[str] = []

    def get(path: str) -> dict:
        urls.append(path)
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(path).query)
        off = int(q.get("pageOffset", ["0"])[0])
        return {"sites": sites[off:off + int(q["pageSize"][0])], "totalCount": str(len(sites))}

    c.get = get
    assert len(c.sites()) == 1100 and urls[1].endswith("pageSize=500&pageOffset=500")
