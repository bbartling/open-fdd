"""Optional: a read-only Turtle snapshot of the site model from an NF box (needs ``open-fdd[nf]`` and NF credentials).

The audit and doctor never import this module unless ``--from-nf`` is used. It only reads the app's ``rdf`` hook.
"""
from __future__ import annotations

import os


def fetch_turtle(*, url: str | None = None, env_file: str | None = None, via: str | None = None,
                 app: str = "full") -> tuple[str, str]:
    """``(turtle, base)`` from the Open-FDD app's ``rdf`` hook (``app="full"`` or ``"duckdb"``; ``"lite"`` is deprecated).

    Credentials and ``NF_CA_FILE`` always come from the environment / ``env_file``; ``url`` only overrides the URL.
    Connection or auth errors are raised as ``OSError``.
    """
    from open_fdd.nf.client import NFClient, NFError
    from open_fdd.nf.sparql_data import APP_DUCKDB, APP_FULL, hook_transport, installed_duckdb_app, rdf_turtle

    env = dict(os.environ)
    if url:
        env["NF_URL"] = url
        via = None  # NF_URL comes first without a ``via``
    try:
        client = NFClient.from_env(via=via, env_file=env_file, env=env)
        if app in ("lite", "duckdb"):
            apps = {a.get("id") for a in (client.get("/api/v1/apps").get("applications") or [])}
            hook_app = installed_duckdb_app(apps)
        else:
            hook_app = APP_FULL
        return rdf_turtle(hook_transport(client, hook_app))
    except NFError as exc:
        raise OSError(f"NF: {exc}") from exc
