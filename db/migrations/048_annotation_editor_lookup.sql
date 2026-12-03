-- A selected human annotation opens its own activated object and current head.
CREATE INDEX IF NOT EXISTS annotation_editor_object_lookup
    ON workflow.document_objects(snapshot_id, (payload #>> '{metadata,human_annotation,annotation_id}'), position DESC)
    WHERE payload #>> '{metadata,human_annotation,annotation_id}' IS NOT NULL;

-- Match only annotations that have ranges in the requested source window.
CREATE INDEX IF NOT EXISTS annotation_editor_range_lookup
    ON workflow.annotation_versions USING gin ((jsonb_path_query_array(payload, '$.ranges[*].block_id')))
    WHERE status<>'withdrawn';
