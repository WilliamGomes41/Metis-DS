"""Identity and integrity checks for a stored, prepared source extraction."""
from copy import deepcopy
from dataclasses import asdict, dataclass

from src.console_error import ConsoleError
from src.integrity_kernel import stable_hash

KEY = 'prepared_source_extraction'
VERSION = 'prepared-source-extraction-v1'


class ExtractedFragments(list):
    """Transient prepared value. The existing envelope commit owns persistence."""
    def __init__(self, rows, record):
        super().__init__(rows)
        self.extraction_record = record


@dataclass(frozen=True)
class SourceIdentity:
    snapshot_id: str
    source_id: str
    document_id: str
    sha256: str
    version: str
    content_kind: str

    @classmethod
    def from_envelope(cls, envelope):
        try:
            values = {key: envelope[key] for key in cls.__dataclass_fields__}
        except KeyError as exc:
            raise ConsoleError('source_preparation_context_required') from exc
        if any(not isinstance(value, str) or not value for value in values.values()):
            raise ConsoleError('source_preparation_context_required')
        return cls(**values)


def extraction_record(envelope, fragments, contract):
    rows = deepcopy(list(fragments))
    record = {'version': VERSION, 'source': asdict(SourceIdentity.from_envelope(envelope)),
              'extractor_contract': contract, 'fragments': rows, 'fragments_hash': stable_hash(rows)}
    docling = getattr(fragments, 'extraction_record', None)
    if docling is not None:
        record['docling_record'] = deepcopy(docling)
    record['record_hash'] = stable_hash(record)
    return record


def stored_extraction(envelope, *, required_contract=None):
    """Corruption is an error; legacy absence and changed extractor are distinct."""
    if KEY not in envelope:
        return None
    record = envelope[KEY]
    if (not isinstance(record, dict) or record.get('version') != VERSION
            or record.get('record_hash') != stable_hash({k: v for k, v in record.items() if k != 'record_hash'})
            or not isinstance(record.get('fragments'), list)
            or any(not isinstance(row, dict) for row in record['fragments'])
            or record.get('fragments_hash') != stable_hash(record['fragments'])
            or not isinstance(record.get('extractor_contract'), str) or not record['extractor_contract']):
        raise ConsoleError('source_extraction_integrity_failed')
    if record.get('source') != asdict(SourceIdentity.from_envelope(envelope)):
        raise ConsoleError('source_extraction_identity_mismatch')
    if required_contract is not None and record['extractor_contract'] != required_contract:
        raise ConsoleError('source_extraction_contract_mismatch')
    rows = deepcopy(record['fragments'])
    if 'docling_record' in record:
        return ExtractedFragments(rows, deepcopy(record['docling_record']))
    return rows
