-- The existing 1/1 rows need no conversion. Keep the physical column for
-- previous schema revisions, but reject writes to it, including on INSERT.

CREATE OR REPLACE FUNCTION workflow.guard_processing_storage() RETURNS TRIGGER LANGUAGE plpgsql AS $body$
BEGIN
    IF NEW.document_storage_version IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION 'document_inputs_incompatible_layout';
    END IF;
    IF NEW.processing_storage_version IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION 'processing_storage_compatible_writer_required';
    END IF;
    RETURN NEW;
END
$body$;

DROP TRIGGER IF EXISTS guard_processing_storage ON workflow.documents;
CREATE TRIGGER guard_processing_storage BEFORE INSERT OR UPDATE ON workflow.documents
    FOR EACH ROW EXECUTE FUNCTION workflow.guard_processing_storage();

CREATE OR REPLACE FUNCTION workflow.guard_operational_envelope_write() RETURNS TRIGGER LANGUAGE plpgsql AS $body$
BEGIN
    RAISE EXCEPTION 'document_inputs_compatible_writer_required';
END
$body$;

DROP TRIGGER IF EXISTS refuse_inline_document_insert ON workflow.documents;
CREATE TRIGGER refuse_inline_document_insert BEFORE INSERT ON workflow.documents
    FOR EACH ROW WHEN (NEW.envelope_payload IS NOT NULL)
    EXECUTE FUNCTION workflow.guard_operational_envelope_write();

CREATE OR REPLACE FUNCTION workflow.assign_lifecycle_identity() RETURNS TRIGGER LANGUAGE plpgsql AS $body$
DECLARE
    predecessor_logical_document_id TEXT;
    next_revision_number INTEGER;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.logical_document_id IS DISTINCT FROM OLD.logical_document_id
           OR NEW.working_revision_id IS DISTINCT FROM OLD.working_revision_id
           OR NEW.working_revision_number IS DISTINCT FROM OLD.working_revision_number
           OR NEW.replaces_snapshot_id IS DISTINCT FROM OLD.replaces_snapshot_id THEN
            RAISE EXCEPTION 'lifecycle_identity_immutable';
        END IF;
    ELSE
        IF NEW.ingest_kind = 'new_version' THEN
            IF NEW.replaces_snapshot_id IS NULL THEN
                RAISE EXCEPTION 'lifecycle_identity_predecessor_required';
            END IF;

            SELECT logical_document_id
              INTO predecessor_logical_document_id
              FROM workflow.documents
             WHERE snapshot_id = NEW.replaces_snapshot_id;

            IF predecessor_logical_document_id IS NULL THEN
                RAISE EXCEPTION 'lifecycle_identity_predecessor_missing';
            END IF;

            IF NEW.logical_document_id IS NOT NULL
               AND NEW.logical_document_id <> predecessor_logical_document_id THEN
                RAISE EXCEPTION 'lifecycle_identity_logical_document_mismatch';
            END IF;

            NEW.logical_document_id := predecessor_logical_document_id;
        ELSE
            IF NEW.logical_document_id IS NULL THEN
                NEW.logical_document_id := 'ldoc-' || NEW.snapshot_id;
            END IF;
        END IF;

        -- Serialize revision allocation per LogicalDocument. This keeps two
        -- concurrent successor captures from receiving the same work number.
        PERFORM pg_advisory_xact_lock(hashtextextended(NEW.logical_document_id, 0));

        SELECT COALESCE(MAX(working_revision_number), 0) + 1
          INTO next_revision_number
          FROM workflow.documents
         WHERE logical_document_id = NEW.logical_document_id;

        IF NEW.working_revision_number IS NOT NULL
           AND NEW.working_revision_number <> next_revision_number THEN
            RAISE EXCEPTION 'lifecycle_identity_working_revision_number_mismatch';
        END IF;

        NEW.working_revision_number := next_revision_number;

        IF NEW.working_revision_id IS NULL THEN
            NEW.working_revision_id := 'work-' || NEW.snapshot_id;
        END IF;
    END IF;
    RETURN NEW;
END
$body$;

CREATE OR REPLACE FUNCTION workflow.guard_document_input_preparation() RETURNS TRIGGER LANGUAGE plpgsql AS $body$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM workflow.documents WHERE snapshot_id=NEW.snapshot_id
                   AND document_storage_version=1 AND processing_storage_version=1) THEN
        RAISE EXCEPTION 'document_inputs_incompatible_layout';
    END IF;
    RETURN NEW;
END
$body$;

CREATE OR REPLACE FUNCTION workflow.guard_document_processing_record() RETURNS TRIGGER LANGUAGE plpgsql AS $body$
DECLARE layout INTEGER; archive workflow.processing_archives%ROWTYPE; sid TEXT;
BEGIN
    IF TG_OP='TRUNCATE' THEN RAISE EXCEPTION 'document_inputs_history_immutable'; END IF;
    sid:=CASE WHEN TG_OP='DELETE' THEN OLD.snapshot_id ELSE NEW.snapshot_id END;
    SELECT document_storage_version INTO layout FROM workflow.documents WHERE snapshot_id=sid;
    IF TG_OP='DELETE' AND layout IS NULL THEN RETURN OLD; END IF;
    IF TG_OP IN('DELETE','UPDATE') THEN RAISE EXCEPTION 'document_inputs_history_immutable'; END IF;
    SELECT a.snapshot_id,a.kind,a.layout,a.record_key,a.payload_hash INTO archive.snapshot_id,archive.kind,
        archive.layout,archive.record_key,archive.payload_hash FROM workflow.processing_archives a WHERE a.archive_id=NEW.archive_id;
    IF archive.snapshot_id IS DISTINCT FROM sid OR archive.kind IS DISTINCT FROM NEW.kind
       OR NEW.reference IS DISTINCT FROM jsonb_build_object('layout',archive.layout,'archive_id',NEW.archive_id,
            'kind',archive.kind,'record_key',archive.record_key,'payload_hash',archive.payload_hash) THEN
        RAISE EXCEPTION 'document_inputs_preparation_changed';
    END IF;
    IF layout IS DISTINCT FROM 1 OR current_setting('metis.document_storage_writer',true) IS DISTINCT FROM 'v1' THEN
        RAISE EXCEPTION 'document_inputs_stale_preparation';
    END IF;
    RETURN NEW;
END
$body$;

CREATE OR REPLACE FUNCTION workflow.guard_prose_transition_document() RETURNS TRIGGER LANGUAGE plpgsql AS $body$
DECLARE previous JSONB:='{}'::jsonb; submitted JSONB;
BEGIN
 IF TG_OP='UPDATE' THEN
   previous:=(SELECT metadata FROM workflow.document_inputs WHERE snapshot_id=OLD.snapshot_id);
 END IF;
 submitted:=(SELECT metadata FROM workflow.document_inputs WHERE snapshot_id=NEW.snapshot_id);
 PERFORM workflow.check_prose_transition_payload(NEW,previous,submitted);
 IF TG_OP='UPDATE' AND NEW.formation_evidence_id IS DISTINCT FROM OLD.formation_evidence_id
    AND NEW.formation_evidence_id IS NOT NULL
    AND EXISTS(SELECT 1 FROM jsonb_array_elements(COALESCE(submitted->'prose_transitions','[]'::jsonb)) p
               WHERE p->>'working_revision_id'=NEW.working_revision_id)
    AND NOT EXISTS(SELECT 1 FROM workflow.formation_evidence_roots r
                   WHERE r.proof_id=NEW.formation_evidence_id AND r.annotation_seal_id IS NOT NULL) THEN
   RAISE EXCEPTION 'processing_prose_transition_required';
 END IF;
 RETURN NEW;
END
$body$;

CREATE OR REPLACE FUNCTION workflow.guard_prose_transition_inputs() RETURNS TRIGGER LANGUAGE plpgsql AS $body$
DECLARE d workflow.documents%ROWTYPE; previous JSONB:='{}'::jsonb;
BEGIN
 SELECT * INTO d FROM workflow.documents WHERE snapshot_id=NEW.snapshot_id;
 IF TG_OP='UPDATE' THEN previous:=OLD.metadata; END IF;
 PERFORM workflow.check_prose_transition_payload(d,previous,NEW.metadata);
 RETURN NEW;
END
$body$;

CREATE OR REPLACE FUNCTION workflow.guard_annotated_document() RETURNS TRIGGER LANGUAGE plpgsql AS $body$
BEGIN
    IF EXISTS(SELECT 1 FROM workflow.annotation_sets WHERE snapshot_id=NEW.snapshot_id) AND (
        (NEW.source_id,NEW.document_id,NEW.source_sha256,NEW.source_version,NEW.content_kind,NEW.working_revision_id,NEW.logical_document_id)
            IS DISTINCT FROM (OLD.source_id,OLD.document_id,OLD.source_sha256,OLD.source_version,OLD.content_kind,OLD.working_revision_id,OLD.logical_document_id)
    ) THEN
        RAISE EXCEPTION 'annotation_source_immutable';
    END IF;
    RETURN NEW;
END
$body$;

CREATE OR REPLACE FUNCTION workflow.guard_annotation_legacy_attempt() RETURNS TRIGGER LANGUAGE plpgsql AS $body$
DECLARE input JSONB; seal workflow.annotation_seals%ROWTYPE; original JSONB;
BEGIN
    IF NOT EXISTS(SELECT 1 FROM workflow.annotation_sets WHERE snapshot_id=NEW.snapshot_id) THEN RETURN NEW; END IF;
    input:=NEW.payload;
    IF TG_TABLE_NAME='processing_attempt_inputs' THEN
        SELECT payload INTO original FROM workflow.processing_attempts WHERE attempt_id=NEW.attempt_id AND snapshot_id=NEW.snapshot_id;
        IF input IS DISTINCT FROM workflow.processing_attempt_input_for(original) THEN
            RAISE EXCEPTION 'annotation_attempt_input_changed';
        END IF;
        RETURN NEW;
    END IF;
    IF input->>'kind'='human_annotation_source' THEN
        IF input->>'state'='running' OR NOT workflow.annotation_source_attempt_valid(NEW.snapshot_id,input) THEN
            RAISE EXCEPTION 'annotation_source_owned';
        END IF;
        RETURN NEW;
    END IF;
    IF input->>'kind' IS DISTINCT FROM 'human_annotation_build' THEN
        IF TG_OP='UPDATE' AND input=OLD.payload AND input->>'state'<>'running' THEN RETURN NEW; END IF;
        RAISE EXCEPTION 'annotation_source_owned';
    END IF;
    SELECT * INTO seal FROM workflow.annotation_seals WHERE seal_id=input->>'annotation_seal_id' AND snapshot_id=NEW.snapshot_id;
    IF NOT FOUND OR input->>'producer_contract' IS DISTINCT FROM 'human-annotation-v1'
        OR input ? 'reserved_semantic_contract_version' OR input ? 'processing_configuration'
        OR input->>'expected_revision' IS DISTINCT FROM seal.payload->>'objects_revision'
        OR input->>'source_hash' IS DISTINCT FROM seal.payload#>>'{source_identity,sha256}'
        OR input->>'source_version' IS DISTINCT FROM seal.payload#>>'{source_identity,version}' THEN
        RAISE EXCEPTION 'annotation_attempt_input_changed';
    END IF;
    IF input->>'state'='running' AND NOT workflow.annotation_seal_current(NEW.snapshot_id,seal.seal_id)
        AND NOT EXISTS(SELECT 1 FROM workflow.annotation_build_commands c WHERE c.snapshot_id=NEW.snapshot_id
            AND c.attempt_id=NEW.attempt_id AND c.seal_id=seal.seal_id AND c.command_id=input->>'command_id'
            AND c.actor_id=input->>'actor_id') THEN
        RAISE EXCEPTION 'annotation_seal_stale';
    END IF;
    IF TG_OP='UPDATE' AND (
        (input->>'annotation_seal_id',input->>'producer_contract',input->>'actor_id',input->>'command_id')
        IS DISTINCT FROM
        (OLD.payload->>'annotation_seal_id',OLD.payload->>'producer_contract',OLD.payload->>'actor_id',OLD.payload->>'command_id')) THEN
        RAISE EXCEPTION 'annotation_attempt_input_changed';
    END IF;
    RETURN NEW;
END
$body$;

CREATE OR REPLACE FUNCTION workflow.guard_active_formation_evidence() RETURNS TRIGGER LANGUAGE plpgsql AS $body$
DECLARE document workflow.documents%ROWTYPE; proof workflow.formation_evidence_roots%ROWTYPE;
BEGIN
    SELECT * INTO document FROM workflow.documents WHERE snapshot_id=NEW.snapshot_id;
    IF FOUND AND document.formation_evidence_id IS NOT NULL THEN
        SELECT * INTO proof FROM workflow.formation_evidence_roots WHERE proof_id=document.formation_evidence_id;
        IF proof.header->>'layout'='2' THEN
            IF NOT proof.sealed OR proof.snapshot_id<>document.snapshot_id
              OR proof.header#>'{capture,source_ref}' IS DISTINCT FROM document.review_source_ref
              OR proof.header->'source' IS DISTINCT FROM jsonb_build_object('snapshot_id',document.snapshot_id,
                'source_id',document.source_id,'document_id',document.document_id,'sha256',document.source_sha256,
                'version',document.source_version,'content_kind',document.content_kind,
                'logical_document_id',document.logical_document_id,'working_revision_id',document.working_revision_id)
              OR NOT EXISTS(SELECT 1 FROM workflow.document_inputs i
                WHERE i.snapshot_id=document.snapshot_id AND i.refs->>'formation_variant'='human'
                  AND i.refs#>>'{human,proof_id}'=proof.proof_id AND i.refs->>'extraction_hash'=proof.extraction_hash)
              OR (SELECT COALESCE(jsonb_agg(DISTINCT object_id COLLATE "C" ORDER BY object_id COLLATE "C"),'[]'::jsonb)
                FROM workflow.document_objects WHERE snapshot_id=document.snapshot_id)
                IS DISTINCT FROM (SELECT COALESCE(jsonb_agg(member_key ORDER BY member_key COLLATE "C"),'[]'::jsonb)
                FROM workflow.formation_evidence_members WHERE proof_id=proof.proof_id AND role='result') THEN
                RAISE EXCEPTION 'formation_evidence_active_binding_changed';
            END IF;
            RETURN NULL;
        END IF;
        IF EXISTS(SELECT 1 FROM workflow.annotation_sets WHERE snapshot_id=NEW.snapshot_id) THEN
            RAISE EXCEPTION 'annotation_human_evidence_required';
        END IF;
    END IF;
    IF TG_OP='UPDATE' AND OLD.formation_evidence_id IS NOT NULL AND NEW.formation_evidence_id IS NULL THEN
        RAISE EXCEPTION 'formation_evidence_pin_required';
    END IF;
    IF document.formation_evidence_id IS NULL THEN RETURN NULL; END IF;
    IF proof.proof_id IS NULL OR NOT proof.sealed OR proof.snapshot_id<>document.snapshot_id
       OR proof.header#>'{capture,source_ref}' IS DISTINCT FROM document.review_source_ref
       OR proof.header->'source' IS DISTINCT FROM jsonb_build_object('snapshot_id',document.snapshot_id,
         'source_id',document.source_id,'document_id',document.document_id,'sha256',document.source_sha256,
         'version',document.source_version,'content_kind',document.content_kind,
         'logical_document_id',document.logical_document_id,'working_revision_id',document.working_revision_id)
       OR NOT EXISTS(SELECT 1 FROM workflow.document_inputs i WHERE i.snapshot_id=document.snapshot_id
            AND (i.refs->'replay'=proof.header#>'{capture,replay_ref}'
                OR i.refs#>>'{replay,payload_hash}'=proof.header->>'activation_replay_hash')
            AND i.refs->>'extraction_hash'=proof.extraction_hash) THEN
        RAISE EXCEPTION 'formation_evidence_active_binding_changed';
    END IF;
    RETURN NULL;
END
$body$;

CREATE OR REPLACE FUNCTION workflow.refresh_review_read_envelope() RETURNS TRIGGER LANGUAGE plpgsql AS $body$
BEGIN
    SELECT workflow.current_document_envelope(NEW)
        || jsonb_build_object('_review_formation_notice',i.notice,
            '_review_has_replay',i.refs->'replay'<>'null'::jsonb)
        INTO NEW.review_read_envelope FROM workflow.document_inputs i WHERE i.snapshot_id=NEW.snapshot_id;
    RETURN NEW;
END
$body$;

CREATE OR REPLACE FUNCTION workflow.refresh_source_selection_summary() RETURNS TRIGGER LANGUAGE plpgsql AS $body$
BEGIN
    SELECT workflow.source_selection_summary_for(i.metadata || jsonb_build_object(
        'semantic_replay',i.notice,'prepared_source_extraction',i.extraction_header,
        'processing_attempts',COALESCE(p.payload->'processing_attempts','[]'::jsonb)))
        || jsonb_build_object('has_semantic_replay',
            COALESCE(i.refs->'replay' NOT IN ('{}'::jsonb,'null'::jsonb),false),
            'pending_rejection_count',COALESCE(r.header->'pending_rejection_count','0'::jsonb),
            'source_fragment_count',q.header->'source_fragment_count') INTO NEW.source_selection_summary
    FROM workflow.document_inputs i LEFT JOIN workflow.processing_document_summaries p USING(snapshot_id)
    LEFT JOIN workflow.processing_archive_inputs r ON r.archive_id=i.refs#>>'{replay,archive_id}'
    LEFT JOIN workflow.processing_archive_inputs q ON q.archive_id=i.refs#>>'{quality,archive_id}'
    WHERE i.snapshot_id=NEW.snapshot_id;
    RETURN NEW;
END
$body$;

CREATE OR REPLACE FUNCTION workflow.refresh_review_card_envelope() RETURNS TRIGGER LANGUAGE plpgsql AS $body$
DECLARE tree_ref JSONB; inventory JSONB;
BEGIN
    NEW.review_card_envelope := workflow.review_card_envelope_for(NEW.review_read_envelope)
      || jsonb_build_object('snapshot_id',NEW.snapshot_id,'document_id',NEW.document_id,
        'source_id',NEW.source_id,'title',NEW.title,'class',NEW.class,'state',NEW.state,
        'date',to_char(NEW.source_date,'YYYY-MM-DD'),'version',NEW.source_version,
        'sha256',NEW.source_sha256,'content_kind',NEW.content_kind,
        'publication_eligibility',NEW.publication_eligibility)
      || jsonb_build_object('_source_identity',jsonb_build_object(
        'snapshot_id',NEW.snapshot_id,'source_id',NEW.source_id,'document_id',NEW.document_id,'sha256',NEW.source_sha256,
        'version',NEW.source_version,'content_kind',NEW.content_kind,
        'extraction',NEW.review_read_envelope#>'{prepared_source_extraction,record_hash}',
        'extraction_header',NEW.review_read_envelope->'prepared_source_extraction',
        'source_ref',NEW.review_source_ref));
    tree_ref:=NEW.review_read_envelope#>'{_document_inputs,tree}';
    IF tree_ref IS NOT NULL AND tree_ref<>'null'::jsonb THEN
        IF TG_OP='UPDATE'
           AND OLD.review_card_envelope#>'{_document_inputs,tree}'=tree_ref
           AND OLD.review_card_envelope ? 'decision_graph_evidence' THEN
            inventory:=OLD.review_card_envelope->'decision_graph_evidence';
        ELSE
            SELECT payload_text::jsonb INTO inventory FROM workflow.processing_archive_input_members
                WHERE archive_id=tree_ref->>'archive_id' AND role='tree_card' AND member_key='0';
        END IF;
        IF inventory IS NOT NULL THEN
            NEW.review_card_envelope:=NEW.review_card_envelope || jsonb_build_object('decision_graph_evidence',inventory);
        ELSIF NEW.review_read_envelope ? 'decision_graph' THEN
            RAISE EXCEPTION 'document_inputs_tree_source_missing';
        END IF;
    END IF;
    RETURN NEW;
END
$body$;
