"""Read the recorded prose retirement for one working revision."""

from src.console_error import ConsoleError

KEY = 'prose_transitions'
VERSION = 'prose-transition-v1'
STOPPED = 'processing_prose_transition_required'


def current(envelope):
    records = envelope.get(KEY, [])
    if not isinstance(records, list):
        raise ConsoleError('prose_transition_corrupt')
    for record in reversed(records):
        if not isinstance(record, dict):
            raise ConsoleError('prose_transition_corrupt')
        if record.get('working_revision_id') == envelope.get('working_revision_id'):
            if (record.get('version') != VERSION or record.get('snapshot_id') != envelope.get('snapshot_id')
                    or record.get('source_hash') != envelope.get('sha256')
                    or record.get('source_version') != envelope.get('version')):
                raise ConsoleError('prose_transition_corrupt')
            return record
    return None


def assert_execution(envelope, *, kind=None):
    if kind not in {'human_annotation_build', 'human_annotation_source'} and current(envelope) is not None:
        raise ConsoleError(STOPPED)
