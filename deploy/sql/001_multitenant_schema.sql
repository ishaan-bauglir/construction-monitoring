-- Multi-Tenant Enterprise Construction Monitoring Schema (PostgreSQL 16 + PostGIS)
-- Enforces tenant isolation via Row-Level Security (RLS) and spatial indexing.

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE SCHEMA IF NOT EXISTS enterprise;

CREATE TABLE IF NOT EXISTS enterprise.tenants (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    slug        TEXT UNIQUE NOT NULL,
    name        TEXT NOT NULL,
    tier        TEXT NOT NULL DEFAULT 'enterprise',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS enterprise.users (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id     UUID NOT NULL REFERENCES enterprise.tenants(id) ON DELETE CASCADE,
    email         TEXT UNIQUE NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('admin', 'engineer', 'viewer')),
    password_hash TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS enterprise.projects (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES enterprise.tenants(id) ON DELETE CASCADE,
    slug            TEXT UNIQUE NOT NULL,
    name            TEXT NOT NULL,
    site_type       TEXT NOT NULL,
    taxonomy        JSONB NOT NULL DEFAULT '[]'::jsonb,
    milestones      JSONB NOT NULL DEFAULT '[]'::jsonb,
    corridor_geom   GEOMETRY(LineString, 4326),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS enterprise.captures (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES enterprise.tenants(id) ON DELETE CASCADE,
    project_id      UUID NOT NULL REFERENCES enterprise.projects(id) ON DELETE CASCADE,
    stem            TEXT NOT NULL,
    s3_raw_key      TEXT NOT NULL,
    s3_annotated_key TEXT,
    chainage        TEXT,
    gps_point       GEOMETRY(Point, 4326),
    uploaded_by     UUID REFERENCES enterprise.users(id),
    captured_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (project_id, stem)
);

CREATE TABLE IF NOT EXISTS enterprise.detections (
    id              BIGSERIAL PRIMARY KEY,
    tenant_id       UUID NOT NULL REFERENCES enterprise.tenants(id) ON DELETE CASCADE,
    project_id      UUID NOT NULL REFERENCES enterprise.projects(id) ON DELETE CASCADE,
    capture_id      UUID NOT NULL REFERENCES enterprise.captures(id) ON DELETE CASCADE,
    class_name      TEXT NOT NULL,
    ifc_type        TEXT,
    confidence      REAL NOT NULL,
    box_xywh        REAL[] NOT NULL,
    centroid_px     REAL[] NOT NULL,
    tier            TEXT NOT NULL DEFAULT 'confirmed',
    dedup_anchor_id BIGINT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Spatial & Multi-Tenant Indexes
CREATE INDEX IF NOT EXISTS idx_projects_corridor_gist ON enterprise.projects USING GIST (corridor_geom);
CREATE INDEX IF NOT EXISTS idx_captures_gps_gist ON enterprise.captures USING GIST (gps_point);
CREATE INDEX IF NOT EXISTS idx_detections_proj_cls ON enterprise.detections (tenant_id, project_id, class_name);

-- Row-Level Security (RLS) Isolation
ALTER TABLE enterprise.projects   ENABLE ROW LEVEL SECURITY;
ALTER TABLE enterprise.captures   ENABLE ROW LEVEL SECURITY;
ALTER TABLE enterprise.detections ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenant_isolation_projects   ON enterprise.projects;
DROP POLICY IF EXISTS tenant_isolation_captures   ON enterprise.captures;
DROP POLICY IF EXISTS tenant_isolation_detections ON enterprise.detections;

CREATE POLICY tenant_isolation_projects ON enterprise.projects
    USING (tenant_id::text = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_isolation_captures ON enterprise.captures
    USING (tenant_id::text = current_setting('app.current_tenant_id', true));

CREATE POLICY tenant_isolation_detections ON enterprise.detections
    USING (tenant_id::text = current_setting('app.current_tenant_id', true));
