-- Gate 0 fdd.rdf_* tables (core_version 6 analytics consumer). Test / pilot bootstrap only.
CREATE TABLE IF NOT EXISTS fdd.rdf_equipment (
  site_id TEXT NOT NULL,
  equipment_uri TEXT NOT NULL,
  equipment_id TEXT NOT NULL,
  equipment_class TEXT NOT NULL,
  label TEXT,
  model_hash TEXT NOT NULL,
  synced_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (site_id, equipment_uri)
);

CREATE TABLE IF NOT EXISTS fdd.rdf_design_params (
  site_id TEXT NOT NULL,
  equipment_uri TEXT NOT NULL,
  param_name TEXT NOT NULL,
  value_si DOUBLE PRECISION,
  value_text TEXT,
  source_unit_uri TEXT,
  target_si_unit TEXT,
  provenance TEXT NOT NULL,
  PRIMARY KEY (site_id, equipment_uri, param_name)
);

CREATE TABLE IF NOT EXISTS fdd.rdf_topology_edges (
  site_id TEXT NOT NULL,
  upstream_uri TEXT NOT NULL,
  downstream_uri TEXT NOT NULL,
  relation TEXT NOT NULL,
  medium TEXT NOT NULL DEFAULT 'other',
  hop_source TEXT NOT NULL,
  PRIMARY KEY (site_id, upstream_uri, downstream_uri, relation, medium)
);

CREATE TABLE IF NOT EXISTS fdd.rdf_validation_status (
  site_id TEXT NOT NULL,
  equipment_uri TEXT NOT NULL,
  computation_id TEXT NOT NULL,
  shape_uri TEXT NOT NULL,
  shape_version TEXT NOT NULL,
  conforms BOOLEAN NOT NULL,
  assessment_status TEXT NOT NULL,
  reason_code TEXT,
  missing_roles TEXT,
  diagnostic_detail TEXT,
  model_hash TEXT NOT NULL,
  validated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (site_id, equipment_uri, computation_id)
);
