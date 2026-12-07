-- Expand only. Existing rows are filled by backfill_source_selection_summary.py.
CREATE OR REPLACE FUNCTION workflow.refresh_source_selection_summary()
RETURNS TRIGGER LANGUAGE plpgsql AS $body$
BEGIN
    IF NEW.document_storage_version=1 THEN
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
    ELSE
        NEW.source_selection_summary := workflow.source_selection_summary_for(NEW.envelope_payload)
            || jsonb_build_object('has_semantic_replay',
                COALESCE(NEW.envelope_payload->'semantic_replay' NOT IN ('{}'::jsonb,'null'::jsonb),false));
    END IF;
    RETURN NEW;
END
$body$;
