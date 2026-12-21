"""Migration helpers for the NF host split (#2073). Non-destructive shims only."""

from open_fdd.migration.nf_host import (
    compat_gate,
    load_host_artifact_contract,
    nf_removal_is_blocked,
    nf_removal_is_blocked_for_status,
)

__all__ = [
    "compat_gate",
    "load_host_artifact_contract",
    "nf_removal_is_blocked",
    "nf_removal_is_blocked_for_status",
]
