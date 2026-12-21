"""Gate 0 shared RDF table contract (#2118 / #2138). Portable DDL lives under ``contract/``."""

from open_fdd.rdf_bindings.portable import GATE0_SCHEMA, PORTABLE_DDL, apply_portable_ddl, load_gate0_schema

__all__ = ["GATE0_SCHEMA", "PORTABLE_DDL", "apply_portable_ddl", "load_gate0_schema"]
