"""Shared projections and inputs for persisted formation evidence."""

from dataclasses import dataclass
import json


@dataclass(frozen=True)
class PreparedOperationalWrite:
    before_refs_text: str
    next_refs_text: str
    extraction_text: str
    notice_text: str
    records_text: str


def replay_reference(envelope):
    prepared=envelope.get('_prepared_document_write')
    refs=json.loads(prepared.next_refs_text) if isinstance(prepared,PreparedOperationalWrite) else envelope.get('_document_inputs')
    return (refs or {}).get('replay')


def activation_replay(replay):
    """Existing task-store projection; progress is derived, original stays archived."""
    result = dict(replay)
    if isinstance(result.get('provider_evidence'), dict):
        result['provider_evidence'] = {k:v for k,v in result['provider_evidence'].items() if k != 'formation_progress'}
    return result
