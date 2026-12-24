-- Portable DDL for fdd.rca_fault_link (Open-FDD 5.2.0 graph RCA pilot, #2032).
-- Additive overlay only: underlying rule_result / fault timelines stay authoritative.

CREATE TABLE IF NOT EXISTS fdd.rca_fault_link (
    site_id TEXT NOT NULL,
    link_id TEXT NOT NULL,
    symptom_equipment_uri TEXT NOT NULL,
    symptom_equipment_id TEXT NOT NULL,
    symptom_rule_id TEXT NOT NULL,
    symptom_window_start TIMESTAMPTZ,
    symptom_window_end TIMESTAMPTZ,
    root_equipment_uri TEXT NOT NULL,
    root_equipment_id TEXT NOT NULL,
    root_rule_id TEXT NOT NULL,
    candidate_rank INTEGER NOT NULL,
    confidence DOUBLE PRECISION,
    share DOUBLE PRECISION,
    precedence TEXT,
    topology_source TEXT NOT NULL,
    inferred BOOLEAN NOT NULL DEFAULT FALSE,
    cause_chain_json TEXT NOT NULL,
    relations_json TEXT,
    model_hash TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (site_id, link_id)
);

CREATE INDEX IF NOT EXISTS idx_rca_fault_link_symptom
    ON fdd.rca_fault_link (site_id, symptom_equipment_uri, symptom_rule_id);

CREATE INDEX IF NOT EXISTS idx_rca_fault_link_root
    ON fdd.rca_fault_link (site_id, root_equipment_uri, root_rule_id);
