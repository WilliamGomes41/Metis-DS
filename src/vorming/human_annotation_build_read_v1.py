"""Read the annotation build commands and the results they actually produced."""

from datetime import datetime, timezone

from src.console_error import ConsoleError
from src.vorming import human_annotation_recovery_v1 as recovery
from src.vorming.admission_gate_v1 import is_admission_blocked
from src.vorming.formation_problems_v1 import unverified_candidate
from src.vorming.human_annotation_v1 import authorize
from src.workflows.workflow_transaction_v1 import workflow_read_transaction


def _quality_candidates(con, snapshot_id, attempt):
    # In operational storage, only linked archives are activated results.
    # Read only the candidate identifiers, never their source text or replay.
    row = con.execute("""
        WITH runs AS (
            SELECT a.payload_text::jsonb AS run
              FROM workflow.document_processing_records r
              JOIN workflow.processing_archives a
                ON a.archive_id = r.archive_id AND a.snapshot_id = r.snapshot_id
             WHERE r.snapshot_id = %(snapshot)s AND r.kind = 'quality_processing_run'
            UNION ALL
            SELECT run
              FROM workflow.documents d
              CROSS JOIN LATERAL jsonb_array_elements(
                  COALESCE(NULLIF(d.envelope_payload->'quality_processing_runs', 'null'), '[]')
              ) AS legacy(run)
             WHERE d.snapshot_id = %(snapshot)s AND d.document_storage_version = 0
        )
        SELECT ARRAY(
            SELECT candidate->>'object_id'
              FROM jsonb_array_elements(run->'candidates') AS items(candidate)
             WHERE candidate->>'structural' IS DISTINCT FROM 'true'
               AND candidate->'origin'->>'route' IS DISTINCT FROM 'remainder'
        ) AS object_ids
          FROM runs
         WHERE run->>'attempt_id' = %(attempt)s
           AND run->>'annotation_seal_id' = %(seal)s
           AND run->>'outcome' = 'succeeded'
           AND jsonb_typeof(run->'candidates') = 'array'
         LIMIT 1
        """, {'snapshot': snapshot_id, 'attempt': attempt['attempt_id'], 'seal': attempt['seal_id']}).fetchone()
    return None if row is None else set(row['object_ids'])


def _review_result(console, actor, snapshot_id, object_ids, recovered_ids):
    from src.review.review_passage_read_v1 import read_review_navigation
    from src.review.review_duty_v1 import reviewer_route_for
    from src.review.beslisboom_path_v1 import review_path_for_klasse

    try:
        inputs = read_review_navigation(console, actor, snapshot_id)
    except ConsoleError as error:
        if error.code in {'reviewer_not_named_on_snapshot', 'workflow_document_unavailable',
                          'workflow_review_unavailable'}:
            return {}
        raise
    scope = {'review_path': review_path_for_klasse(inputs.envelope['class']),
             'bindings': inputs.bindings, 'fragments': inputs.fragments}
    candidates = {obj['object_id']: obj for obj in inputs.objects
                  if obj['object_id'] in object_ids and obj['object_id'] not in inputs.pending_object_ids}
    actionable = [(obj['object_id'], duty['canonical_task']) for obj in candidates.values()
                  if (duty := reviewer_route_for(obj, reviewer_id=actor['account_id'], **scope))
                  and duty['actionable']]
    targets = [target for target in actionable if target[0] in recovered_ids]
    return {
        'review_count': len(actionable),
        'review_target': targets[0] if len(targets) == 1 else None,
        'blocked_count': sum(is_admission_blocked(obj) for obj in candidates.values()),
        'unverified_count': sum(unverified_candidate(obj) for obj in candidates.values()),
    }


def status_overview(console, actor, snapshot_id, attempt_id, *, history):
    envelope = console._envelope(snapshot_id)
    authorize(console, actor['account_id'], envelope)
    published = history and console.snapshot_is_published(snapshot_id)
    store = console.workflow_document_store
    with workflow_read_transaction(store) as con:
        rows = con.execute("""
            SELECT a.attempt_id, a.started_at, a.payload->>'finished_at' AS finished_at,
                   a.payload->>'state' AS state, a.payload->>'error_code' AS error_code,
                   a.payload->'dispatch'->>'state' AS dispatch_state,
                   a.payload->'dispatch'->>'claimed_at' AS claimed_at,
                   a.payload->'dispatch'->>'claim_number' AS claim_number,
                   a.payload->'dispatch'->>'released_at' AS released_at,
                   a.payload#>'{diagnostic,annotation_recoveries}' AS recoveries,
                   COALESCE(a.payload#>>'{diagnostic,final_validation,stage}' = 'sealed'
                       AND a.payload#>'{diagnostic,final_validation,formation_evidence_ref}'
                           = a.payload#>'{diagnostic,formation_evidence_ref}'
                       AND NULLIF(a.payload#>>'{diagnostic,formation_evidence_ref,proof_id}', '') IS NOT NULL,
                       false) AS evidence_sealed,
                   s.seal_id, s.generation, s.payload ? 'document_check' AS document_check,
                   heads.generation = s.generation
                       AND heads.working_revision_id = s.payload->>'working_revision_id' AS current_generation
              FROM workflow.annotation_build_commands c
              JOIN workflow.annotation_sets heads ON heads.snapshot_id = c.snapshot_id
              JOIN workflow.processing_attempts a
                ON a.attempt_id = c.attempt_id AND a.snapshot_id = c.snapshot_id
              JOIN workflow.annotation_seals s
                ON s.seal_id = c.seal_id AND s.snapshot_id = c.snapshot_id
             WHERE c.snapshot_id = %(snapshot)s AND a.payload->>'kind' = 'human_annotation_build'
             ORDER BY a.started_at DESC, a.attempt_id DESC
            """, {'snapshot': snapshot_id}).fetchall()
        selected = next((row for row in rows if not attempt_id or row['attempt_id'] == attempt_id), None)
        if selected is None and attempt_id:
            raise ConsoleError('annotation_build_unknown')
        outline = None
        if history and selected:
            outline = con.execute(
                "SELECT payload->'confirmed_document_structure' AS definition "
                "FROM workflow.annotation_seals WHERE snapshot_id = %s AND seal_id = %s",
                (snapshot_id, selected['seal_id']),
            ).fetchone()['definition']
        object_ids = (_quality_candidates(con, snapshot_id, selected)
                      if history and selected and selected['state'] == 'succeeded' else None)
        recovered_ids = set()
        recovery_actions = []
        if selected:
            if history and selected['state'] == 'succeeded':
                recovered_ids = {row['finding']['object_id'] for row in recovery.pending(con, [snapshot_id], before=selected)}
            elif selected['recoveries']:
                open_rows = {} if not history or published else {
                    (row['finding']['kind'], row['finding']['target']): row
                    for row in recovery.pending(con, [snapshot_id], for_management=True)
                    if row['attempt_id'] == selected['attempt_id']
                }
                for finding in selected['recoveries']:
                    row = open_rows.get((finding['kind'], finding['target']), {})
                    recovery_actions.append({
                        'codes': finding['codes'], 'role': finding['role'], 'open': bool(row),
                        'step': finding.get('step', 2 if finding['kind'] != 'technical' else None),
                        'category': finding.get('category'),
                        'operator_role': row.get('operator_role'),
                        'display_name': row.get('display_name'),
                        'action': recovery.action(row) if row.get('assignee_id') == actor['account_id'] else None,
                    })

    if selected is None:
        return envelope, None, []

    latest = selected['attempt_id'] == rows[0]['attempt_id']
    current = latest and selected['current_generation']
    review = {}
    if (current and object_ids is not None and 'reviewer' in actor['roles']
            and actor['account_id'] in envelope.get('named_reviewers', [])):
        review = _review_result(console, actor, snapshot_id, object_ids, recovered_ids)
        # Review is captured by its own reader. A concurrent save or a new
        # attempt between both reads invalidates the proposed Review link.
        with workflow_read_transaction(store) as con:
            still_current = con.execute("""
                SELECT heads.generation = s.generation AND c.attempt_id = %(attempt)s
                    AND heads.working_revision_id = s.payload->>'working_revision_id' AS ok
                  FROM workflow.annotation_build_commands c
                  JOIN workflow.annotation_sets heads ON heads.snapshot_id = c.snapshot_id
                  JOIN workflow.annotation_seals s ON s.seal_id = c.seal_id
                  JOIN workflow.processing_attempts a ON a.attempt_id = c.attempt_id
                 WHERE c.snapshot_id = %(snapshot)s
                 ORDER BY a.started_at DESC, a.attempt_id DESC LIMIT 1
                """, {'snapshot': snapshot_id, 'attempt': selected['attempt_id']}).fetchone()
        if not still_current or not still_current['ok']:
            current = False
            review = {}

    finish = selected['finished_at']
    if finish:
        end = datetime.fromisoformat(finish)
    else:
        end = datetime.now(timezone.utc) if selected['state'] == 'running' else None
    completed_steps = 4 if selected['state'] == 'succeeded' else 3 if selected['evidence_sealed'] else 1
    working_steps = []
    if selected['state'] == 'running' and selected['dispatch_state'] == 'claimed':
        working_steps = [4] if selected['evidence_sealed'] else [2, 3]

    wait_seconds = active_seconds = None
    # claimed_at describes the latest claim. A handover makes it unsuitable
    # for measuring either wait before the first claim or total active time.
    if selected['claim_number'] == '1' and not selected['released_at'] and selected['claimed_at'] and end:
        claimed = datetime.fromisoformat(selected['claimed_at'])
        if selected['started_at'] <= claimed <= end:
            wait_seconds = int((claimed - selected['started_at']).total_seconds())
            active_seconds = int((end - claimed).total_seconds())
    return envelope, {
        **selected,
        'outline': outline,
        'latest': latest,
        'current': current,
        'duration_seconds': max(0, int((end - selected['started_at']).total_seconds())) if end else None,
        'wait_seconds': wait_seconds,
        'active_seconds': active_seconds,
        'completed_steps': completed_steps,
        'working_steps': working_steps,
        'built_count': len(object_ids) if object_ids is not None else None,
        'review_count': review.get('review_count'),
        'review_target': review.get('review_target'),
        'blocked_count': review.get('blocked_count'),
        'unverified_count': review.get('unverified_count'),
        'recovery_actions': recovery_actions,
        'can_recover': current and selected['state'] not in {'running', 'succeeded'}
                       and not (published if history else console.snapshot_is_published(snapshot_id)),
    }, rows if history else []
