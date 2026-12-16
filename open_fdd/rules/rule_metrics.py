"""Explicit sidecar dict for pandas rule twins (notebooks must not show DataFrame.attrs)."""


def metrics_out(params: dict) -> dict:
    """Mutable metrics bag the runner passes in ``params['metrics_out']``."""
    return params.setdefault("metrics_out", {})
