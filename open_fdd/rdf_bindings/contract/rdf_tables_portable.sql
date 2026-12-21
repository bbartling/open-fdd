-- Gate 0 portable DDL for fdd.rdf_* tables (#2118 v2 / #2016 pilot).
-- contract_version: 5.2.0-gate0.2 (keep in sync with contract/gate0_schema.json)
CREATE SCHEMA IF NOT EXISTS fdd;

CREATE TABLE IF NOT EXISTS fdd.rdf_equipment (
  site_id         TEXT NOT NULL,
  equipment_uri   TEXT NOT NULL,
  equipment_id    TEXT NOT NULL,
  equipment_class TEXT NOT NULL,
  label           TEXT,
  model_hash      TEXT NOT NULL,
  synced_at       TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (site_id, equipment_uri),
  UNIQUE (site_id, equipment_id)
);

CREATE TABLE IF NOT EXISTS fdd.binding_subject_map (
  site_id           TEXT NOT NULL,
  subject_id        TEXT NOT NULL,
  external_ref_id   TEXT NOT NULL,
  point_key         TEXT,
  point_uri         TEXT,
  first_seen_at     TIMESTAMPTZ NOT NULL,
  bound_at          TIMESTAMPTZ,
  PRIMARY KEY (site_id, subject_id),
  UNIQUE (site_id, external_ref_id)
);

CREATE TABLE IF NOT EXISTS fdd.rdf_point_bindings (
  site_id          TEXT NOT NULL,
  equipment_uri    TEXT NOT NULL,
  computation_id   TEXT NOT NULL,
  role             TEXT NOT NULL,
  subject_id       TEXT NOT NULL DEFAULT '',
  is_required      BOOLEAN NOT NULL,
  point_uri        TEXT,
  external_ref_id  TEXT,
  binding_scope    TEXT NOT NULL,
  source_unit_uri  TEXT,
  target_si_unit   TEXT NOT NULL,
  si_scale         DOUBLE PRECISION NOT NULL DEFAULT 1.0,
  si_offset        DOUBLE PRECISION NOT NULL DEFAULT 0.0,
  value_count      INTEGER NOT NULL DEFAULT 0,
  unit_evidence_valid BOOLEAN NOT NULL DEFAULT TRUE,
  PRIMARY KEY (site_id, equipment_uri, computation_id, role, subject_id)
);
CREATE INDEX IF NOT EXISTS rdf_point_bindings_external_ref_idx
  ON fdd.rdf_point_bindings (site_id, external_ref_id);

CREATE TABLE IF NOT EXISTS fdd.rdf_topology_edges (
  site_id        TEXT NOT NULL,
  upstream_uri   TEXT NOT NULL,
  downstream_uri TEXT NOT NULL,
  relation       TEXT NOT NULL,
  medium         TEXT NOT NULL,
  hop_source     TEXT NOT NULL,
  PRIMARY KEY (site_id, upstream_uri, downstream_uri, relation, medium)
);
CREATE INDEX IF NOT EXISTS rdf_topology_downstream_idx ON fdd.rdf_topology_edges (site_id, downstream_uri);
CREATE INDEX IF NOT EXISTS rdf_topology_upstream_idx ON fdd.rdf_topology_edges (site_id, upstream_uri);

CREATE TABLE IF NOT EXISTS fdd.rdf_design_params (
  site_id          TEXT NOT NULL,
  equipment_uri    TEXT NOT NULL,
  param_name       TEXT NOT NULL,
  value_si         DOUBLE PRECISION,
  value_text       TEXT,
  source_unit_uri  TEXT,
  target_si_unit   TEXT,
  provenance       TEXT NOT NULL,
  PRIMARY KEY (site_id, equipment_uri, param_name)
);

CREATE TABLE IF NOT EXISTS fdd.rdf_validation_status (
  site_id           TEXT NOT NULL,
  equipment_uri     TEXT NOT NULL,
  computation_id    TEXT NOT NULL,
  subject_id        TEXT NOT NULL DEFAULT '',
  shape_uri         TEXT NOT NULL,
  shape_version     TEXT NOT NULL,
  conforms          BOOLEAN NOT NULL,
  assessment_status TEXT NOT NULL,
  reason_code       TEXT,
  missing_roles     TEXT,
  diagnostic_detail TEXT,
  model_hash        TEXT NOT NULL,
  validated_at      TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (site_id, equipment_uri, computation_id, subject_id)
);
CREATE INDEX IF NOT EXISTS rdf_validation_computation_idx
  ON fdd.rdf_validation_status (site_id, computation_id, assessment_status);
