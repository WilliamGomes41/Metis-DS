"""Herstel als onderdeel van het bestaande bouwpogingsbewijs."""
import os
from contextlib import contextmanager
from urllib.parse import quote, urlencode

from src.console_error import ConsoleError


from src.vorming.human_annotation_contract_v1 import AnnotationBuildBlocked


@contextmanager
def build_step(number):
    """Keep the original failure and the phase that actually raised it."""
    try:
        yield
    except Exception as error:
        error.annotation_build_step = number
        raise


BUDGET_CODES = {'processing_attempt_expired', 'source_task_budget_exhausted',
                'processing_document_call_budget_exhausted', 'processing_timeout'}
ACCESS_CODES = {'not_authenticated', 'researcher_role_required', 'reviewer_not_named_on_snapshot'}
STALE_CODES = {'annotation_seal_stale', 'annotation_representation_stale', 'snapshot_object_write_conflict'}
TECHNICAL_REASONS = {
    'source': 'Metis kon de vastgelegde bron of het bronbewijs niet verifiëren.',
    'formation': 'Metis kon de kennisobjecten of het bouwbewijs niet samenstellen.',
    'activation': 'Metis kon het bouwresultaat niet definitief opslaan.',
    'deadline': 'De beschikbare tijd voor deze bouwopdracht is verstreken.',
    'access': 'De behandelaar heeft geen toegang meer tot deze bouwopdracht.',
    'stale': 'De vastgelegde invoer is verouderd. Controleer de actuele invoer.',
    'unknown': 'Metis kon de oorzaak van de bouwstop niet bevestigen.',
}


def operator_ids():
    return tuple(dict.fromkeys(value for key in ('METIS_BUILD_RECOVERY_PRIMARY_ACCOUNT_ID',
                                                 'METIS_BUILD_RECOVERY_BACKUP_ACCOUNT_ID')
                               if (value := os.environ.get(key, '').strip())))


def _operators(con):
    configured = operator_ids()
    if not configured:
        return []
    rows = con.execute('SELECT account_id, display_name FROM workflow.accounts '
                       'WHERE account_id = ANY(%s) AND retirement IS NULL', (list(configured),)).fetchall()
    accounts = {row['account_id']: row for row in rows}
    return [accounts[account_id] for account_id in configured if account_id in accounts]


def operational_ready(console):
    import psycopg
    from src.workflows.workflow_documents_postgres_v1 import WorkflowDocumentStoreError
    from src.workflows.workflow_transaction_v1 import workflow_read_transaction

    try:
        with workflow_read_transaction(console.workflow_document_store) as con:
            con.execute("SET LOCAL statement_timeout = '2s'")
            return len(_operators(con)) == 2
    except (psycopg.Error, WorkflowDocumentStoreError):
        return False


def _eligible_accounts(con, snapshot_id, account_ids):
    return con.execute('''
        SELECT a.account_id, a.display_name, a.roles, EXISTS (
            SELECT 1 FROM workflow.document_reviewers r
             WHERE r.snapshot_id = %s AND r.account_id = a.account_id
        ) AS named FROM workflow.accounts a WHERE a.account_id = ANY(%s) AND a.retirement IS NULL
        FOR SHARE OF a
        ''', (snapshot_id, list(account_ids))).fetchall()


def _content_findings(con, snapshot_id, attempt, error):
    from src.workflows.formation_evidence_v1 import human_capture

    _, seal, entries, _ = human_capture(con, snapshot_id, attempt['attempt_id'])
    if 'document_check' not in seal:
        return []
    researcher = seal['document_check']['round']['actor_id']
    by_annotation = {entry['annotation_id']: entry for entry in entries}
    previous = {ref['annotation_id']: (obj['object_id'], ref['revision'])
                for obj in seal.get('revision_basis', {}).get('objects', [])
                if (ref := obj.get('metadata', {}).get('human_annotation'))}
    authors = list({researcher, *(entry['author_id'] for entry in entries)})
    accounts = {row['account_id']: row for row in _eligible_accounts(con, snapshot_id, authors)}
    researcher_roles = accounts.get(researcher, {}).get('roles', ())
    recoveries = {}
    for finding in error.findings:
        annotation_id = finding.get('annotation_id')
        section = finding.get('section')
        entry = by_annotation.get(annotation_id)
        if entry is None and not section:
            continue
        stored = previous.get(annotation_id)
        assignee = researcher if 'researcher' in researcher_roles else None
        role = 'researcher'
        if entry and stored and stored[1] != entry['revision']:
            author = accounts.get(entry['author_id'], {})
            if author.get('named') and 'reviewer' in author['roles']:
                assignee, role = entry['author_id'], 'reviewer'
            elif 'researcher' not in author.get('roles', ()):
                assignee = None
        target = ('annotation', annotation_id) if entry else ('section', section)
        recovery = recoveries.setdefault(target, {
            'kind': target[0], 'target': target[1], 'codes': [], 'assignee_id': assignee,
            'role': role, 'object_id': stored[0] if stored else None, 'step': 2,
        })
        if finding['code'] not in recovery['codes']:
            recovery['codes'].append(finding['code'])
    return list(recoveries.values())


def _stale_target(con, snapshot_id, attempt, finding):
    """Keep the live card when exactly one sealed entry changed."""
    seal = con.execute('''
        SELECT s.payload FROM workflow.annotation_seals s
          JOIN workflow.annotation_sets a USING (snapshot_id)
         WHERE s.snapshot_id = %s AND s.seal_id = %s
           AND a.working_revision_id = s.payload->>'working_revision_id'
        ''', (snapshot_id, attempt['annotation_seal_id'])).fetchone()
    if not seal:
        return
    content = seal['payload']
    revisions = {entry['annotation_id']: entry['revision'] for entry in content['entries']}
    heads = con.execute('''
        SELECT h.annotation_id, h.revision, v.author_id
          FROM workflow.annotation_heads h JOIN workflow.annotation_versions v
          USING (snapshot_id, annotation_id, revision)
         WHERE h.snapshot_id = %s AND v.payload->>'status' != 'withdrawn'
        ''', (snapshot_id,)).fetchall()
    live = {head['annotation_id']: head for head in heads}
    changed = [head for aid, head in live.items() if revisions.get(aid) != head['revision']]
    if len(changed) == 1 and set(revisions) <= live.keys():
        head = changed[0]
        annotation_id = head['annotation_id']
        objects = content.get('revision_basis', {}).get('objects', [])
        obj = next((row for row in objects if row.get('metadata', {}).get('human_annotation', {}).get(
            'annotation_id') == annotation_id), None)
        finding.update(kind='annotation', target=annotation_id, role='researcher',
                       object_id=obj['object_id'] if obj else None)
        accounts = _eligible_accounts(con, snapshot_id, [head['author_id']])
        if obj and accounts and accounts[0]['named'] and 'reviewer' in accounts[0]['roles']:
            finding.update(role='reviewer', assignee_id=head['author_id'])
            return
    from src.vorming.annotation_document_check_v1 import read
    if current_round := read(con, snapshot_id):
        accounts = _eligible_accounts(con, snapshot_id, [current_round['actor_id']])
        if accounts and 'researcher' in accounts[0]['roles']:
            finding.update(role='researcher', assignee_id=accounts[0]['account_id'])


def record(con, snapshot_id, attempt, error):
    if attempt.get('kind') != 'human_annotation_build':
        return
    diagnostic = attempt.setdefault('diagnostic', {})
    if isinstance(error, AnnotationBuildBlocked):
        findings = _content_findings(con, snapshot_id, attempt, error)
        if findings:
            if any(not finding['assignee_id'] for finding in findings):
                operators = _operators(con)
                if operators:
                    for finding in findings:
                        if not finding['assignee_id']:
                            finding['operator_id'] = operators[-1]['account_id']
            diagnostic['annotation_recoveries'] = findings
            return
    code = attempt.get('error_code')
    step = getattr(error, 'annotation_build_step', None)
    if code in BUDGET_CODES:
        category, step = 'deadline', None
    elif code in ACCESS_CODES:
        category, step = 'access', None
    elif code in STALE_CODES:
        category, step = 'stale', None
    else:
        category = {2: 'source', 3: 'formation', 4: 'activation'}.get(step, 'unknown')
    finding = {'kind': 'technical', 'target': snapshot_id, 'codes': [code], 'object_id': None,
               'role': 'technical', 'assignee_id': None, 'category': category, 'step': step}
    if category == 'stale':
        finding['role'] = 'researcher'
        _stale_target(con, snapshot_id, attempt, finding)
    if finding['assignee_id'] is None:
        operators = _operators(con)
        if category == 'access':
            operators.reverse()
        if operators:
            finding['assignee_id'] = operators[0]['account_id']
    diagnostic['annotation_recoveries'] = [finding]


def pending(con, snapshot_ids, *, before=None, for_management=False):
    """One latest finding per target since the last successful build of this revision."""
    if snapshot_ids is not None and not snapshot_ids:
        return []
    rows = con.execute('''
        WITH attempts AS (
            SELECT c.snapshot_id, a.attempt_id, a.started_at, a.payload->>'finished_at' AS finished_at,
                   a.payload->>'state' AS state,
                   a.payload#>'{diagnostic,annotation_recoveries}' AS recoveries
              FROM workflow.annotation_build_commands c
              JOIN workflow.annotation_sets heads USING (snapshot_id)
              JOIN workflow.annotation_seals s USING (snapshot_id, seal_id)
              JOIN workflow.processing_attempts a USING (snapshot_id, attempt_id)
             WHERE (%(snapshots)s::text[] IS NULL OR c.snapshot_id = ANY(%(snapshots)s))
               AND heads.working_revision_id = s.payload->>'working_revision_id'
               AND (%(started)s::timestamptz IS NULL OR (a.started_at, a.attempt_id) < (%(started)s, %(attempt)s))
        ), latest AS (
            SELECT DISTINCT ON (f.snapshot_id, finding->>'kind', finding->>'target')
                   f.snapshot_id, f.attempt_id, f.finished_at, finding
              FROM attempts f CROSS JOIN LATERAL jsonb_array_elements(f.recoveries) finding
             WHERE f.state IN ('failed', 'incomplete_budget', 'interrupted') AND NOT EXISTS (
                 SELECT 1 FROM attempts success WHERE success.snapshot_id = f.snapshot_id
                   AND (success.state = 'succeeded' OR (%(management)s AND success.state = 'running'))
                   AND (success.started_at, success.attempt_id) > (f.started_at, f.attempt_id)
             )
             ORDER BY f.snapshot_id, finding->>'kind', finding->>'target', f.started_at DESC, f.attempt_id DESC
        )
        SELECT latest.snapshot_id, latest.attempt_id, latest.finished_at, finding,
               a.account_id AS assignee_id, a.display_name
          FROM latest
          LEFT JOIN workflow.accounts a ON a.account_id = finding->>'assignee_id' AND a.retirement IS NULL
             AND finding->>'role' = ANY(a.roles)
             AND (finding->>'role' = 'researcher' OR EXISTS (
                 SELECT 1 FROM workflow.document_reviewers r WHERE r.snapshot_id = latest.snapshot_id
                   AND r.account_id = a.account_id
             ))
        ''', {'snapshots': list(snapshot_ids) if snapshot_ids is not None else None,
              'started': before['started_at'] if before else None,
              'attempt': before['attempt_id'] if before else None, 'management': for_management}).fetchall()
    if before or not rows:
        return rows
    operators = _operators(con)
    for row in rows:
        row['operator_role'] = None
        if row['assignee_id'] is not None:
            continue
        finding = row['finding']
        primary = finding['role'] == 'technical' and finding['category'] != 'access'
        preferred = operators if primary else list(reversed(operators))
        recorded = finding['assignee_id'] if finding['role'] == 'technical' else finding.get('operator_id')
        selected = next((account for account in preferred if account['account_id'] == recorded),
                        next(iter(preferred), None))
        if selected:
            row.update(assignee_id=selected['account_id'], display_name=selected['display_name'],
                       operator_role='Technisch beheer' if primary else 'Beheerachtervang')
    return rows


def action(row):
    finding = row['finding']
    params = {'document': row['snapshot_id'], 'recovery': row['attempt_id']}
    if row.get('operator_role'):
        params.update(kind=finding['kind'], target=finding['target'])
        label = 'Open herstelactie' if row['operator_role'] == 'Technisch beheer' else 'Wijs een bevoegde behandelaar toe'
        return {'label': label, 'href': '/annotations/build/recovery?' + urlencode(params)}
    if finding['kind'] == 'annotation':
        params['annotation'] = finding['target']
        label, anchor = 'Open dezelfde kaart in Vorming', 'annotation-controls'
    elif finding['kind'] == 'section':
        params.update(overview='true', block=finding['target'])
        label, anchor = 'Open Documentcontrole', finding['target']
    else:
        params['overview'] = 'true'
        label, anchor = 'Open actuele Documentcontrole', 'annotation-document-check-title'
    return {'label': label, 'href': '/annotations?' + urlencode(params) + '#' + quote(anchor, safe='')}


def _management_rows(con, snapshot_ids, actor_id):
    if actor_id not in operator_ids():
        return []
    return [row for row in pending(con, snapshot_ids, for_management=True)
            if row['operator_role'] and row['assignee_id'] == actor_id]


def dashboard_actions(console, actor_id):
    if actor_id not in operator_ids():
        return []
    from src.workflows.workflow_transaction_v1 import workflow_read_transaction
    with workflow_read_transaction(console.workflow_document_store) as con:
        rows = _management_rows(con, None, actor_id)
    published = console.published_snapshot_ids(list({row['snapshot_id'] for row in rows})) if rows else set()
    return [{'title': 'Technisch bouwherstel', 'version': row['attempt_id'], **action(row)}
            for row in rows if row['snapshot_id'] not in published]


def _managed_action(con, actor_id, snapshot_id, attempt_id, kind, target):
    return next((row for row in _management_rows(con, [snapshot_id], actor_id)
                 if row['attempt_id'] == attempt_id and row['finding']['kind'] == kind
                 and row['finding']['target'] == target), None)


def current_build_stop(con, snapshot_id, attempt_id):
    from src.vorming.human_annotation_records_v1 import latest_build

    active = latest_build(con, snapshot_id)
    return bool(active and active['attempt_id'] == attempt_id and active['state'] in {'failed', 'incomplete_budget', 'interrupted'}
                and any(row['attempt_id'] == attempt_id for row in pending(con, [snapshot_id], for_management=True)))


def management_detail(console, actor_id, snapshot_id, attempt_id, kind, target):
    if actor_id not in operator_ids():
        return None, []
    from src.workflows.workflow_transaction_v1 import workflow_read_transaction
    with workflow_read_transaction(console.workflow_document_store) as con:
        row = _managed_action(con, actor_id, snapshot_id, attempt_id, kind, target)
        if not row:
            return None, []
        targets = con.execute('''
            SELECT a.account_id, a.display_name FROM workflow.accounts a
             WHERE a.retirement IS NULL AND (a.roles @> ARRAY['researcher'] OR (
                   a.roles @> ARRAY['reviewer'] AND EXISTS (
                       SELECT 1 FROM workflow.document_reviewers r
                        WHERE r.snapshot_id = %s AND r.account_id = a.account_id)))
             ORDER BY a.display_name, a.account_id
            ''', (snapshot_id,)).fetchall()
    return (None, []) if console.snapshot_is_published(snapshot_id) else (row, targets)


def handoff(console, *, actor_id, snapshot_id, attempt_id, kind, target, recipient):
    """Revalidate both parties under the existing document and account locks."""
    if actor_id not in operator_ids():
        return False
    from src.vorming.processing_retry_v1 import now
    from src.workflows.processing_attempt_lock_v1 import locked
    try:
        with locked(console, snapshot_id, attempt_id) as (con, _, _, active):
            accounts = {row['account_id']: row for row in
                        _eligible_accounts(con, snapshot_id, [actor_id, recipient])}
            new = accounts.get(recipient, {})
            if actor_id not in accounts or not new:
                return False
            if not _managed_action(con, actor_id, snapshot_id, attempt_id, kind, target):
                return False
            if console.workflow_document_store._release_history_locked(con, snapshot_id, include_objects=True):
                return False
            role = 'researcher' if 'researcher' in new['roles'] else 'reviewer'
            if role == 'reviewer' and ('reviewer' not in new['roles'] or not new['named']):
                return False
            finding = next(item for item in active['diagnostic']['annotation_recoveries']
                           if item['kind'] == kind and item['target'] == target)
            finding.setdefault('handoffs', []).append({
                'at': now().isoformat(), 'by': actor_id, 'from': finding['assignee_id'], 'to': recipient,
            })
            finding.update(assignee_id=recipient, role=role)
            return True
    except ConsoleError as error:
        if error.code in {'processing_attempt_not_active', 'processing_storage_compatible_writer_required'}:
            return False
        raise


def finish_task_failure(con, snapshot_id, active, error):
    """One stop classification and retry-accounting rule for native attempts."""
    from src.vorming.processing_retry_v1 import finish
    budget = getattr(error, "code", None) in {"source_task_budget_exhausted", "processing_document_call_budget_exhausted"}
    finish({"processing_attempts":[active]}, active["attempt_id"],
           state="incomplete_budget" if budget else "failed", error=error)
    if budget:
        active["stop_reason"] = "budget_exhausted"
        active["formation_progress_made"] = con.execute(
            "SELECT EXISTS(SELECT 1 FROM workflow.formation_task_results WHERE attempt_id=%s) AS made",
            (active["attempt_id"],)).fetchone()["made"]
    record(con, snapshot_id, active, error)
