"""Inhoudelijk herstel als onderdeel van het bestaande bouwpogingsbewijs."""
from urllib.parse import quote, urlencode


class AnnotationBuildBlocked(ValueError):
    """Preserve the proven target when an input inspection refuses a build."""

    def __init__(self, code, findings):
        super().__init__(code)
        self.code = code
        self.findings = tuple(findings)


def record(con, snapshot_id, attempt, error):
    if attempt.get('kind') != 'human_annotation_build' or not isinstance(error, AnnotationBuildBlocked):
        return
    from src.workflows.formation_evidence_v1 import human_capture

    _, seal, entries, _ = human_capture(con, snapshot_id, attempt['attempt_id'])
    if 'document_check' not in seal:
        return
    researcher = seal['document_check']['round']['actor_id']
    by_annotation = {entry['annotation_id']: entry for entry in entries}
    previous = {ref['annotation_id']: (obj['object_id'], ref['revision'])
                for obj in seal.get('revision_basis', {}).get('objects', [])
                if (ref := obj.get('metadata', {}).get('human_annotation'))}
    authors = list({researcher, *(entry['author_id'] for entry in entries)})
    accounts = {row['account_id']: row for row in con.execute('''
        SELECT a.account_id, a.roles, EXISTS (
            SELECT 1 FROM workflow.document_reviewers r
             WHERE r.snapshot_id = %s AND r.account_id = a.account_id
        ) AS named FROM workflow.accounts a WHERE a.account_id = ANY(%s) AND a.retirement IS NULL
        FOR SHARE OF a
        ''', (snapshot_id, authors)).fetchall()}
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
            'role': role, 'object_id': stored[0] if stored else None,
        })
        if finding['code'] not in recovery['codes']:
            recovery['codes'].append(finding['code'])
    if recoveries:
        attempt.setdefault('diagnostic', {})['annotation_recoveries'] = list(recoveries.values())


def pending(con, snapshot_ids, *, before=None):
    """One latest finding per target since the last successful build of this revision."""
    if not snapshot_ids:
        return []
    return con.execute('''
        WITH attempts AS (
            SELECT c.snapshot_id, a.attempt_id, a.started_at, a.payload->>'state' AS state,
                   a.payload#>'{diagnostic,annotation_recoveries}' AS recoveries
              FROM workflow.annotation_build_commands c
              JOIN workflow.annotation_sets heads USING (snapshot_id)
              JOIN workflow.annotation_seals s USING (snapshot_id, seal_id)
              JOIN workflow.processing_attempts a USING (snapshot_id, attempt_id)
             WHERE c.snapshot_id = ANY(%(snapshots)s)
               AND heads.working_revision_id = s.payload->>'working_revision_id'
               AND (%(started)s::timestamptz IS NULL OR (a.started_at, a.attempt_id) < (%(started)s, %(attempt)s))
        ), latest AS (
            SELECT DISTINCT ON (f.snapshot_id, finding->>'kind', finding->>'target')
                   f.snapshot_id, f.attempt_id, finding
              FROM attempts f CROSS JOIN LATERAL jsonb_array_elements(f.recoveries) finding
             WHERE f.state = 'failed' AND NOT EXISTS (
                 SELECT 1 FROM attempts success WHERE success.snapshot_id = f.snapshot_id
                   AND success.state = 'succeeded'
                   AND (success.started_at, success.attempt_id) > (f.started_at, f.attempt_id)
             )
             ORDER BY f.snapshot_id, finding->>'kind', finding->>'target', f.started_at DESC, f.attempt_id DESC
        )
        SELECT latest.snapshot_id, latest.attempt_id, finding, a.account_id AS assignee_id, a.display_name
          FROM latest
          LEFT JOIN workflow.accounts a ON a.account_id = finding->>'assignee_id' AND a.retirement IS NULL
             AND finding->>'role' = ANY(a.roles)
             AND (finding->>'role' = 'researcher' OR EXISTS (
                 SELECT 1 FROM workflow.document_reviewers r WHERE r.snapshot_id = latest.snapshot_id
                   AND r.account_id = a.account_id
             ))
        ''', {'snapshots': list(snapshot_ids), 'started': before['started_at'] if before else None,
              'attempt': before['attempt_id'] if before else None}).fetchall()


def action(row):
    finding = row['finding']
    params = {'document': row['snapshot_id'], 'recovery': row['attempt_id']}
    if finding['kind'] == 'annotation':
        params['annotation'] = finding['target']
        label, anchor = 'Open dezelfde kaart in Vorming', 'annotation-controls'
    else:
        params.update(overview='true', block=finding['target'])
        label, anchor = 'Open Documentcontrole', finding['target']
    return {'label': label, 'href': '/annotations?' + urlencode(params) + '#' + quote(anchor, safe='')}
