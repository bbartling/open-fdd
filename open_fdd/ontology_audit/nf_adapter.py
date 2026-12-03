"""Optional: a read-only Turtle snapshot of the site model from an NF box (needs ``open-fdd[nf]`` and NF credentials).

The audit and doctor never import this module unless ``--from-nf`` is used. It only reads the app's ``rdf`` hook.
"""
from __future__ import annotations

import os


def fetch_turtle(*, url: str | None = None, env_file: str | None = None, via: str | None = None,
                 app: str = "open-fdd") -> tuple[str, str]:
    """``(turtle, base)`` from the Open-FDD app's ``rdf`` hook (``app`` is the NF app id; ``open-fdd`` falls back to a
    retired DuckDB app id on a box that has not upgraded; the old edition names ``full`` / ``lite`` / ``duckdb`` map to ``open-fdd``).

    Credentials and ``NF_CA_FILE`` always come from the environment / ``env_file``; ``url`` only overrides the URL.
    Connection or auth errors are raised as ``OSError``.
    """
    from open_fdd.nf.client import NFClient, NFError
    from open_fdd.nf.sparql_data import APP_ID, hook_transport, installed_app, normalize_app_id, rdf_turtle

    app = normalize_app_id(app)
    env = dict(os.environ)
    if url:
        env["NF_URL"] = url
        via = None  # NF_URL comes first without a ``via``
    try:
        client = NFClient.from_env(via=via, env_file=env_file, env=env)
        if app == APP_ID:
            apps = {a.get("id") for a in (client.get("/api/v1/apps").get("applications") or [])}
            hook_app = installed_app(apps)
        else:
            hook_app = app
        return rdf_turtle(hook_transport(client, hook_app))
    except NFError as exc:
        raise OSError(f"NF: {exc}") from exc
