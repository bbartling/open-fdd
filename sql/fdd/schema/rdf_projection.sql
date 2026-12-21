-- Optional Gate 0 RDF projection (core_version 6 companion, #2118). Portable DDL only: five shared fdd.rdf_* tables.
-- Shifty SQLite shape tables are sync-time intermediates; runtime SQL reads these relations, never RDF or SQLite.
-- Install after sql/fdd/schema/core.sql when a host opts into 223P + SHACL bindings materialization.
CREATE SCHEMA IF NOT EXISTS fdd;

CREATE TABLE IF NOT EXISTS fdd.rdf_equipment (
  site_id        text NOT NULL,
  equipment_uri  text NOT NULL,
  equipment_id   text NOT NULL,
  equipment_class text NOT NULL,
  label          text,
  model_hash     text NOT NULL,
  synced_at      timestamptz NOT NULL,
  PRIMARY KEY (site_id, equipment_uri),
  UNIQUE (site_id, equipment_id)
);

CREATE TABLE IF NOT EXISTS fdd.rdf_point_bindings (
  site_id          text NOT NULL,
  equipment_uri    text NOT NULL,
  computation_id   text NOT NULL,
  role             text NOT NULL,
  is_required      boolean NOT NULL,
  point_uri        text,
  external_ref_id  text,
  binding_scope    text NOT NULL,
  source_unit_uri  text,
  target_si_unit   text NOT NULL,
  si_scale         double precision NOT NULL DEFAULT 1.0 CHECK (si_scale > 0 AND si_scale < 'Infinity'),
  si_offset        double precision NOT NULL DEFAULT 0.0 CHECK (abs(si_offset) < 'Infinity'),
  value_count      integer NOT NULL DEFAULT 0,
  PRIMARY KEY (site_id, equipment_uri, computation_id, role),
  FOREIGN KEY (site_id, equipment_uri) REFERENCES fdd.rdf_equipment (site_id, equipment_uri)
);
CREATE INDEX IF NOT EXISTS rdf_point_bindings_ext_idx ON fdd.rdf_point_bindings (site_id, external_ref_id);

CREATE TABLE IF NOT EXISTS fdd.rdf_topology_edges (
  site_id        text NOT NULL,
  upstream_uri   text NOT NULL,
  downstream_uri text NOT NULL,
  relation       text NOT NULL,
  medium         text,
  hop_source     text NOT NULL,
  PRIMARY KEY (site_id, upstream_uri, downstream_uri, relation, medium)
);
CREATE INDEX IF NOT EXISTS rdf_topology_down_idx ON fdd.rdf_topology_edges (site_id, downstream_uri);
CREATE INDEX IF NOT EXISTS rdf_topology_up_idx ON fdd.rdf_topology_edges (site_id, upstream_uri);

CREATE TABLE IF NOT EXISTS fdd.rdf_design_params (
  site_id        text NOT NULL,
  equipment_uri  text NOT NULL,
  param_name     text NOT NULL,
  value_si       double precision,
  value_text     text,
  source_unit_uri text,
  target_si_unit text,
  provenance     text NOT NULL,
  PRIMARY KEY (site_id, equipment_uri, param_name),
  FOREIGN KEY (site_id, equipment_uri) REFERENCES fdd.rdf_equipment (site_id, equipment_uri)
);

CREATE TABLE IF NOT EXISTS fdd.rdf_validation_status (
  site_id             text NOT NULL,
  equipment_uri       text NOT NULL,
  computation_id      text NOT NULL,
  shape_uri           text NOT NULL,
  shape_version       text NOT NULL,
  conforms            boolean NOT NULL,
  assessment_status   text NOT NULL CHECK (assessment_status IN ('ELIGIBLE', 'NOT_ASSESSED')),
  reason_code         text,
  missing_roles       text,
  diagnostic_detail   text,
  model_hash          text NOT NULL,
  validated_at        timestamptz NOT NULL,
  PRIMARY KEY (site_id, equipment_uri, computation_id),
  FOREIGN KEY (site_id, equipment_uri) REFERENCES fdd.rdf_equipment (site_id, equipment_uri)
);
CREATE INDEX IF NOT EXISTS rdf_validation_status_rule_idx
  ON fdd.rdf_validation_status (site_id, computation_id, assessment_status);
