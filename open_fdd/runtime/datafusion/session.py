"""Prepare a DataFusion :class:`datafusion.SessionContext` for unchanged pack SQL."""
from __future__ import annotations

from typing import TYPE_CHECKING

from open_fdd.parity.datafusion_dialect import prepare_datafusion_session
from open_fdd.parity.datafusion_helpers import register_fdd_helpers

if TYPE_CHECKING:
    from datafusion import SessionContext


def prepare_runtime_context(ctx: SessionContext) -> None:
    """Register dialect UDFs and ``fdd.*`` helpers (same order as the parity adapter)."""
    prepare_datafusion_session(ctx)
    register_fdd_helpers(ctx)
    prepare_datafusion_session(ctx)
