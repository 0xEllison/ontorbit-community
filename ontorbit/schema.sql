CREATE TABLE IF NOT EXISTS workspace (
    id integer PRIMARY KEY CHECK (id = 1),
    base_url text NOT NULL DEFAULT '',
    model text NOT NULL DEFAULT '',
    secret text NOT NULL DEFAULT '',
    auto_extract boolean NOT NULL DEFAULT true
);
INSERT INTO workspace(id) VALUES (1) ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS ontology (
    version integer PRIMARY KEY,
    definition jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS documents (
    id text PRIMARY KEY,
    name text NOT NULL,
    active text,
    latest text,
    archived boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS revisions (
    id text PRIMARY KEY,
    document_id text NOT NULL REFERENCES documents,
    number integer NOT NULL,
    filename text NOT NULL,
    original bytea,
    size integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(document_id, number)
);
ALTER TABLE revisions ALTER COLUMN original DROP NOT NULL;
ALTER TABLE revisions ADD COLUMN IF NOT EXISTS object_key text;
ALTER TABLE revisions ADD COLUMN IF NOT EXISTS index_key text;
CREATE TABLE IF NOT EXISTS passages (
    id text PRIMARY KEY,
    revision_id text NOT NULL REFERENCES revisions,
    page integer NOT NULL,
    section text NOT NULL,
    label text NOT NULL,
    body text NOT NULL,
    sha256 text NOT NULL,
    UNIQUE(revision_id, page)
);
CREATE TABLE IF NOT EXISTS jobs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    revision_id text NOT NULL REFERENCES revisions,
    kind text NOT NULL CHECK(kind IN ('index', 'facts', 'cleanup')),
    version integer NOT NULL DEFAULT 0,
    status text NOT NULL DEFAULT 'queued',
    rerun boolean NOT NULL DEFAULT false,
    detail text NOT NULL DEFAULT '',
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(revision_id, kind, version)
);
CREATE INDEX IF NOT EXISTS jobs_pending ON jobs(id) WHERE status='queued';

CREATE TABLE IF NOT EXISTS facts (
    id text PRIMARY KEY,
    version integer NOT NULL REFERENCES ontology,
    unit_id text NOT NULL REFERENCES passages,
    kind text NOT NULL CHECK(kind IN ('property','relation')),
    object_type text NOT NULL,
    subject text NOT NULL,
    field text NOT NULL,
    value jsonb NOT NULL,
    quote text NOT NULL,
    origin text NOT NULL,
    status text NOT NULL DEFAULT 'candidate',
    replaced_by text REFERENCES facts,
    created_at timestamptz NOT NULL DEFAULT now(),
    reviewed_at timestamptz
);
CREATE INDEX IF NOT EXISTS facts_subject ON facts(object_type, subject, field, status);
-- A monotonic watermark lets a missing or interrupted graph be rebuilt from reviewed facts.
CREATE TABLE IF NOT EXISTS graph_state (
    id integer PRIMARY KEY CHECK(id=1),
    generation bigint NOT NULL DEFAULT 1
);
INSERT INTO graph_state(id) VALUES(1) ON CONFLICT DO NOTHING;
ALTER TABLE graph_state ADD COLUMN IF NOT EXISTS synced bigint NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS graph_dirty (fact_id text PRIMARY KEY REFERENCES facts);
CREATE TABLE IF NOT EXISTS conversations (
    id text PRIMARY KEY,
    title text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS turns (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id text NOT NULL REFERENCES conversations,
    question text NOT NULL,
    answer jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE workspace ADD COLUMN IF NOT EXISTS services jsonb NOT NULL DEFAULT '{}';
ALTER TABLE revisions ADD COLUMN IF NOT EXISTS processing jsonb NOT NULL DEFAULT '{}';
ALTER TABLE revisions ADD COLUMN IF NOT EXISTS ocr_cache jsonb NOT NULL DEFAULT '{}';
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS trigger_kind text NOT NULL DEFAULT '';
ALTER TABLE documents ADD COLUMN IF NOT EXISTS origin text NOT NULL DEFAULT 'upload';
ALTER TABLE documents ADD COLUMN IF NOT EXISTS delivery_key text UNIQUE;
CREATE TABLE IF NOT EXISTS maintenance_clock (
    id integer PRIMARY KEY CHECK(id=1),
    next_check timestamptz NOT NULL DEFAULT now(),
    last_check jsonb NOT NULL DEFAULT '{}'
);
INSERT INTO maintenance_clock(id) VALUES(1) ON CONFLICT DO NOTHING;
ALTER TABLE maintenance_clock ADD COLUMN IF NOT EXISTS checked_at timestamptz;
CREATE TABLE IF NOT EXISTS ontology_suggestions (
    document_id text PRIMARY KEY REFERENCES documents,
    revision_id text NOT NULL REFERENCES revisions,
    base_version integer NOT NULL REFERENCES ontology,
    basis text NOT NULL,
    instruction text NOT NULL,
    proposal jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS event_cascades (
    evidence_key text PRIMARY KEY,
    event_type text NOT NULL,
    event_subject text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
