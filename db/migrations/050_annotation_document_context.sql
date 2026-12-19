-- Confirmed guideline passages are proposals. Only explicit card links enter a build.
CREATE TABLE IF NOT EXISTS workflow.annotation_document_context (
    snapshot_id TEXT NOT NULL REFERENCES workflow.annotation_sets(snapshot_id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('population','scope','exception')),
    revision BIGINT NOT NULL CHECK (revision > 0),
    command_id TEXT NOT NULL CHECK (length(command_id) BETWEEN 1 AND 128),
    actor_id TEXT NOT NULL REFERENCES workflow.accounts(account_id),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    basis JSONB NOT NULL CHECK (jsonb_typeof(basis) = 'object'),
    ranges JSONB NOT NULL CHECK (jsonb_typeof(ranges) = 'array' AND jsonb_array_length(ranges) <= 256),
    request_hash TEXT NOT NULL CHECK (length(request_hash) = 64),
    PRIMARY KEY (snapshot_id, role, revision),
    UNIQUE (snapshot_id, command_id)
);

CREATE OR REPLACE FUNCTION workflow.guard_document_context_source() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $body$
BEGIN
    PERFORM 1 FROM workflow.annotation_sets s
    JOIN workflow.documents d USING (snapshot_id)
    WHERE s.snapshot_id=NEW.snapshot_id AND d.class='richtlijn'
      AND NEW.basis->>'snapshot_id'=s.snapshot_id
      AND NEW.basis->>'working_revision_id'=s.working_revision_id
      AND NEW.basis->>'extraction_hash'=s.extraction_hash
      AND NEW.basis->>'normalization'=s.normalization
      AND (NEW.basis->>'generation')::bigint BETWEEN 0 AND s.generation
    FOR UPDATE OF s;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'annotation_document_context_stale';
    END IF;
    RETURN NEW;
END
$body$;

DROP TRIGGER IF EXISTS guard_document_context_insert ON workflow.annotation_document_context;
CREATE TRIGGER guard_document_context_insert BEFORE INSERT ON workflow.annotation_document_context
    FOR EACH ROW EXECUTE FUNCTION workflow.guard_document_context_source();
DROP TRIGGER IF EXISTS guard_document_context_history ON workflow.annotation_document_context;
CREATE TRIGGER guard_document_context_history BEFORE UPDATE OR DELETE ON workflow.annotation_document_context
    FOR EACH ROW EXECUTE FUNCTION workflow.guard_annotation_history();
