-- A document formed by human annotation carries human_formation_ref. The compact
-- representation keeps it as the human formation pin, not as metadata, so the
-- exact metadata comparison must leave it out, like the other pinned inputs.
-- Without this a legacy-stored annotated document could never be admitted.
CREATE OR REPLACE FUNCTION workflow.guard_document_input_preparation() RETURNS TRIGGER LANGUAGE plpgsql AS $body$
DECLARE layout INTEGER; original JSONB; capture JSONB; fields JSONB; quality_count INTEGER; has_replay BOOLEAN;
BEGIN
    SELECT document_storage_version INTO layout FROM workflow.documents WHERE snapshot_id=NEW.snapshot_id;
    IF layout=1 OR EXISTS(SELECT 1 FROM pg_trigger WHERE tgrelid='workflow.documents'::regclass
        AND tgname='trg_workflow_documents_lifecycle_identity' AND tgenabled='D') THEN RETURN NEW; END IF;
    SELECT d.envelope_payload,jsonb_build_object('revision',d.revision,'object_generation',d.object_generation,
        'source_sha256',d.source_sha256,'source_version',d.source_version,'review_source_ref',d.review_source_ref,
        'formation_evidence_id',d.formation_evidence_id,'document_storage_version',d.document_storage_version,
        'processing_storage_version',d.processing_storage_version,
        'attempts_token',(SELECT md5(COALESCE(string_agg(a.attempt_id||':'||a.record_version,',' ORDER BY a.attempt_id),''))
            FROM workflow.processing_attempts a WHERE a.snapshot_id=d.snapshot_id))
        INTO original,capture FROM workflow.documents d WHERE d.snapshot_id=NEW.snapshot_id;
    IF NEW.prepared_capture IS DISTINCT FROM capture THEN RAISE EXCEPTION 'document_inputs_stale_preparation'; END IF;
    IF NEW.refs->'shapes' IS DISTINCT FROM (SELECT jsonb_object_agg(k,
        CASE WHEN k='processing_attempts' AND original->>'processing_storage'='task-v1' THEN 'value' WHEN NOT original ? k THEN 'absent' WHEN original->k='null'::jsonb THEN 'null' ELSE 'value' END)
        FROM unnest(ARRAY['semantic_replay','quality_processing_runs','processing_attempts','prepared_source_extraction',
            'decision_graph_evidence','decision_tree_formation','decision_tree_construction']) k)
       OR NEW.refs->'acquired_at_z' IS DISTINCT FROM to_jsonb(COALESCE(right(original->>'acquired_at',1)='Z',false)) THEN
        RAISE EXCEPTION 'document_inputs_preparation_shape_changed';
    END IF;
    IF NOT workflow.exact_archive_json((original - ARRAY['human_formation_ref','tree_source_route','processing_storage','decision_graph_evidence','decision_tree_formation','decision_tree_construction','_document_header_only','_document_inputs','_prepared_document_write','_processing_counts','_review_check_formation','_review_formation_notice','_review_has_replay','_review_source_ref','acquired_at','class','clinical_rereview_required','console_version','content_kind','date','document_id','family','immutable_storage_locator','ingest_kind','live_url','locator','logical_document_id','object_diff','prepared_source_extraction','processing_attempts','publication_eligibility','quality_processing_runs','replaces_snapshot_id','semantic_replay','sha256','snapshot_id','source_id','state','title','topic_id','uploader_account_id','version','working_revision_id','working_revision_number'])::text::json,NEW.metadata::text::json,true) THEN
        RAISE EXCEPTION 'document_inputs_preparation_changed';
    END IF;
    SELECT COALESCE(jsonb_agg(k ORDER BY k),'[]'::jsonb) INTO fields FROM jsonb_object_keys(original) k WHERE k=ANY(ARRAY['snapshot_id','source_id','document_id','title','family','topic_id','class','state','publication_eligibility','content_kind','ingest_kind','version','date','sha256','locator','immutable_storage_locator','live_url','uploader_account_id','replaces_snapshot_id','object_diff','clinical_rereview_required','acquired_at','console_version','logical_document_id','working_revision_id','working_revision_number']);
    IF NOT fields ? 'processing_storage' THEN fields:=fields || '["processing_storage"]'::jsonb; END IF;
    SELECT jsonb_agg(k ORDER BY k) INTO fields FROM jsonb_array_elements_text(fields) k;
    IF COALESCE(original->>'processing_storage','')<>'task-v1' AND NOT workflow.exact_archive_json(
        COALESCE(NULLIF(original->'processing_attempts','null'::jsonb),'[]'::jsonb)::text::json,
        (SELECT COALESCE(jsonb_agg(payload ORDER BY started_at,attempt_id),'[]'::jsonb)::text::json
            FROM workflow.processing_attempts WHERE snapshot_id=NEW.snapshot_id),true) THEN
        RAISE EXCEPTION 'document_inputs_legacy_attempts_changed';
    END IF;
    quality_count:=jsonb_array_length(COALESCE(NULLIF(original->'quality_processing_runs','null'::jsonb),'[]'::jsonb));
    has_replay:=COALESCE(original->'semantic_replay' NOT IN('null'::jsonb,'{}'::jsonb),false);
    IF NEW.refs->'fields' IS DISTINCT FROM fields OR NEW.prepared_quality_count IS DISTINCT FROM quality_count
       OR NEW.prepared_has_replay IS DISTINCT FROM has_replay
       OR (SELECT count(*) FROM workflow.document_processing_records WHERE snapshot_id=NEW.snapshot_id AND kind='quality_processing_run')<>quality_count
       OR (SELECT count(*) FROM workflow.document_processing_records WHERE snapshot_id=NEW.snapshot_id AND kind='semantic_replay')<>has_replay::integer
       OR NEW.prepared_has_tree IS DISTINCT FROM EXISTS(SELECT 1 FROM jsonb_object_keys(original) k WHERE k IN('decision_graph_evidence','decision_tree_formation','decision_tree_construction'))
       OR (SELECT count(*) FROM workflow.document_processing_records WHERE snapshot_id=NEW.snapshot_id AND kind='tree_formation')<>NEW.prepared_has_tree::integer
       OR COALESCE((SELECT reference FROM workflow.document_processing_records WHERE snapshot_id=NEW.snapshot_id AND kind='tree_formation' AND ordinal=0),'null'::jsonb) IS DISTINCT FROM NEW.refs->'tree'
       OR COALESCE((SELECT reference FROM workflow.document_processing_records WHERE snapshot_id=NEW.snapshot_id
            AND kind='quality_processing_run' AND ordinal=quality_count-1),'null'::jsonb) IS DISTINCT FROM NEW.refs->'quality'
       OR COALESCE((SELECT reference FROM workflow.document_processing_records WHERE snapshot_id=NEW.snapshot_id
            AND kind='semantic_replay' AND ordinal=0),'null'::jsonb) IS DISTINCT FROM NEW.refs->'replay'
       OR COALESCE((original->'prepared_source_extraction')-ARRAY['fragments','docling_record'],'null'::jsonb)
            IS DISTINCT FROM COALESCE(NEW.extraction_header,'null'::jsonb)
       OR NEW.refs->>'extraction_hash' IS DISTINCT FROM NEW.extraction_header->>'record_hash' THEN
        RAISE EXCEPTION 'document_inputs_preparation_changed';
    END IF;
    RETURN NEW;
END
$body$;
