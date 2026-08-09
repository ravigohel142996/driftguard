-- =============================================================
-- DriftGuard – Core PostgreSQL Schema
-- Run via:  python services/api/init_db.py
-- =============================================================

-- ----------------------------------------------------------------
-- incidents
-- Central record for every detected service incident.
-- ----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS incidents (
    id           SERIAL PRIMARY KEY,
    service_name TEXT        NOT NULL,
    status       TEXT        NOT NULL DEFAULT 'open'
                             CHECK (status IN ('open', 'detected', 'diagnosing', 'proposed', 'approved', 'rejected', 'verified', 'diagnosis_failed', 'investigating', 'resolved', 'closed')),
    detected_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at  TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_incidents_service_name ON incidents (service_name);
CREATE INDEX IF NOT EXISTS idx_incidents_status       ON incidents (status);

-- ----------------------------------------------------------------
-- evidence
-- Raw signals (logs, metrics, traces, alerts) attached to an incident.
-- ----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS evidence (
    id          SERIAL PRIMARY KEY,
    incident_id INTEGER     NOT NULL REFERENCES incidents (id) ON DELETE CASCADE,
    source      TEXT        NOT NULL,   -- e.g. "prometheus", "loki", "k8s-events"
    content     TEXT        NOT NULL,
    timestamp   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_evidence_incident_id ON evidence (incident_id);

-- ----------------------------------------------------------------
-- diagnoses
-- AI-generated root-cause analysis linked to an incident.
-- ----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS diagnoses (
    id          SERIAL PRIMARY KEY,
    incident_id INTEGER        NOT NULL REFERENCES incidents (id) ON DELETE CASCADE,
    root_cause  TEXT           NOT NULL,
    confidence  NUMERIC(5, 2)  NOT NULL CHECK (confidence BETWEEN 0 AND 100),
    reasoning   TEXT           NOT NULL,
    created_at  TIMESTAMPTZ    NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_diagnoses_incident_id ON diagnoses (incident_id);

-- ----------------------------------------------------------------
-- proposed_fixes
-- Suggested remediations with a diff and estimated blast radius.
-- ----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS proposed_fixes (
    id           SERIAL PRIMARY KEY,
    incident_id  INTEGER NOT NULL REFERENCES incidents (id) ON DELETE CASCADE,
    fix_type     TEXT    NOT NULL,   -- e.g. "config-patch", "rollback", "scale-up"
    diff         TEXT    NOT NULL,   -- unified-diff or structured patch
    blast_radius TEXT    NOT NULL,   -- e.g. "low", "medium", "high"
                                     -- or a JSON description of affected services
    status       TEXT    NOT NULL DEFAULT 'pending'
                         CHECK (status IN ('pending', 'approved', 'applied', 'rejected'))
);

CREATE INDEX IF NOT EXISTS idx_proposed_fixes_incident_id ON proposed_fixes (incident_id);

-- ----------------------------------------------------------------
-- verifications
-- Post-fix health-check results confirming whether the fix worked.
-- ----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS verifications (
    id          SERIAL PRIMARY KEY,
    incident_id INTEGER     NOT NULL REFERENCES incidents (id) ON DELETE CASCADE,
    passed      BOOLEAN     NOT NULL,
    checked_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    notes       TEXT
);

CREATE INDEX IF NOT EXISTS idx_verifications_incident_id ON verifications (incident_id);

-- ----------------------------------------------------------------
-- settings
-- Global configuration options (e.g., auto_approve, webhook_url)
-- ----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
