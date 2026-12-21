"""Shared Gate 0 constants (#2118 v2; aligned with #2141 / #2142)."""

# Primary key component when topology medium is unknown (never SQL NULL in PK).
TOPOLOGY_MEDIUM_UNSPECIFIED = "unspecified"

# Equipment-level computations and ambiguous singleton assessments (#2118 §4).
EQUIPMENT_SUBJECT_SENTINEL = ""

SUBJECT_ID_PREFIX = "subj:"

# Site-scoped wire id for ``fdd.rdf_equipment`` (distinct across sites for the same ``equipment_uri``).
EQUIPMENT_ID_PREFIX = "equip:"
