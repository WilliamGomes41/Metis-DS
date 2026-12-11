"""Exact Review-card proof carriers and comparisons shared with source readers."""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from types import MappingProxyType
from src.verified_source_facts import VerifiedSourceFacts
from src.vorming.prepared_source_views_v1 import freeze


CONTRACT = 'review-card-facts-v1'


def producer_contract():
    from src.vorming.prepared_source_views_v1 import contract
    from src.vorming.source_reference_primitives_v1 import CONTRACT as context
    from src.vorming.source_accounting_rules_v1 import VERSION as containers
    from src.vorming.source_bound_fields_v2 import VERSION as bound_context
    from src.vorming.decision_unit_construction_v1 import CONTRACT as unit
    from src.vorming.human_annotation_contract_v1 import CONTEXT_VERSION as human_context
    return {'version': CONTRACT, 'source_views': contract(), 'context': context,
            'containers': containers, 'bound_context': bound_context, 'unit': unit, 'human_context':human_context}


class ReviewObjectFacts(VerifiedSourceFacts):
    """An immutable, non-JSON-serializable projection, not a KnowledgeObject."""

    def __init__(self, record):
        if (not isinstance(record, dict) or record.get('contract') != CONTRACT
                or not isinstance(record.get('fields'), dict)
                or not isinstance(record.get('proof'), dict)
                or record['proof'].get('producer') != producer_contract()
                or not record.get('exact_hash')):
            raise ValueError('review_card_facts_invalid')
        self._record = freeze(deepcopy(record))

    def __getitem__(self, key):
        return self._record['fields'][key]

    def __iter__(self):
        return iter(self._record['fields'])

    def __len__(self):
        return len(self._record['fields'])

    def __deepcopy__(self, memo):
        return self

    @property
    def exact_hash(self):
        return self._record['exact_hash']

    @property
    def proof(self):
        return self._record['proof']


@dataclass(frozen=True)
class ReviewFactSources:
    """Checked source primitives for one exact captured object set; no bytes."""
    objects: tuple
    _by_id: Mapping = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        rows = {obj['object_id']: obj for obj in self.objects}
        if len(rows) != len(self.objects) or any(not isinstance(obj, ReviewObjectFacts) for obj in self.objects):
            raise ValueError('review_card_facts_invalid')
        object.__setattr__(self, '_by_id', MappingProxyType(rows))

    def proof_for(self, obj):
        if self._by_id.get(obj.get('object_id')) is not obj:
            raise ValueError('review_card_source_capture_mismatch')
        return obj.proof


def literal_link_matches(target, link, source):
    if isinstance(target, ReviewObjectFacts) and isinstance(source, ReviewObjectFacts):
        return link.get('literal_text_hash') == source.proof['literal_text_hash']
    return link.get('text') == str((source.get('content') or {}).get('clean_text') or '')


def literal_refs_match(target, link, source):
    if isinstance(target, ReviewObjectFacts) and isinstance(source, ReviewObjectFacts):
        return link.get('source_refs_hash') == source.proof['source_refs_hash']
    return link.get('source_fragments') == (source.get('provenance') or {}).get('source_fragments')
