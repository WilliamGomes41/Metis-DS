-- Reject historical layouts before reading metadata. No document data changes.
CREATE OR REPLACE FUNCTION workflow.current_document_envelope(d workflow.documents)
RETURNS JSONB LANGUAGE plpgsql STABLE AS $body$
DECLARE inputs workflow.document_inputs%ROWTYPE; scalar_values JSONB;
BEGIN
    IF d.document_storage_version IS DISTINCT FROM 1 OR d.processing_storage_version IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION 'document_inputs_incompatible_layout';
    END IF;
    SELECT * INTO inputs FROM workflow.document_inputs WHERE snapshot_id=d.snapshot_id;
    IF NOT FOUND THEN RAISE EXCEPTION 'document_inputs_required'; END IF;
    scalar_values:=workflow.document_scalar_envelope(d);
    IF inputs.refs->>'acquired_at_z'='true' THEN
        scalar_values:=scalar_values || jsonb_build_object('acquired_at',
            regexp_replace(scalar_values->>'acquired_at','[+]00:00$','Z'));
    END IF;
    RETURN inputs.metadata || COALESCE((SELECT jsonb_object_agg(e.key,e.value)
        FROM jsonb_each(scalar_values) e WHERE inputs.refs->'fields' ? e.key),'{}'::jsonb)
        || CASE WHEN inputs.extraction_header IS NOT NULL AND inputs.extraction_header<>'null'::jsonb
            THEN jsonb_build_object('prepared_source_extraction',inputs.extraction_header) ELSE '{}'::jsonb END
        || CASE WHEN inputs.refs->'tree_route'='true'::jsonb THEN jsonb_build_object('tree_source_route',true) ELSE '{}'::jsonb END
        || jsonb_build_object('_document_inputs',inputs.refs || jsonb_build_object('proof_id',d.formation_evidence_id));
END
$body$;
