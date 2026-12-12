from __future__ import annotations

from dataclasses import dataclass
from contextlib import contextmanager
from copy import deepcopy
from threading import get_ident
from typing import Any, Iterable

from src.console_error import ConsoleError, SNAPSHOT_OBJECT_WRITE_CONFLICT
from src.knowledge_relations_v1 import (
    SEMANTIC_RELATION_TYPES, confirmed_knowledge_relations_of, validate_knowledge_relation_set,
)
from src.review.knowledge_object_state_v1 import (
    KO_STATES, GEPUBLICEERD, INGETROKKEN, VERVANGEN, AFGEWEZEN,
    GOEDGEKEURD, TWEEDE_REVIEW, derive_ko_state, is_knowledge_object,
    EVIDENCE_RELATION_TYPES,
)

from src.review.review_submission_contract_v1 import ALLOWED_FINAL_BY_SUITABILITY, require_allowed_review_disposition
from src.review.review_support_evidence_v1 import (
    EVIDENCE_VERSION, recorded_not_applicable,
)

EVENTS = ('approve', 'approve_second', 'reject', 'later', 'confirm_type',
          'correct', 'link_support', 'confirm_relations', 'supersede_merge')
APPROVAL_ONLY_FIELDS = (
    'confirmed_object_type', 'recommendation_strength', 'recommendation_direction',
    'recommendation_strength_level', 'documentpositie_action', 'parent_choice', 'type_action',
)


@dataclass(frozen=True)
class Transition:
    event: str
    targets: frozenset[str]

    def target(self, prepared, *, review_path, bindings=(), fragments=None):
        state = derive_ko_state(prepared, review_path=review_path, bindings=bindings,
                                fragments=fragments)['state']
        if state not in self.targets:
            _refuse('ko_transition_result_invalid',
                    f'De handeling {self.event} levert geen toegestane toestand op: {state}.')
        return state


_MUTABLE = frozenset(KO_STATES) - {GEPUBLICEERD, INGETROKKEN, VERVANGEN}
_OPEN = _MUTABLE - {GOEDGEKEURD, TWEEDE_REVIEW, AFGEWEZEN}
_TARGETS = {
    'approve': frozenset({GOEDGEKEURD, TWEEDE_REVIEW}),
    'approve_second': frozenset({GOEDGEKEURD, TWEEDE_REVIEW}),
    'reject': frozenset({AFGEWEZEN}),
    'supersede_merge': frozenset({VERVANGEN}),
    'confirm_type': _OPEN, 'correct': _OPEN, 'link_support': _OPEN,
    'confirm_relations': _OPEN, 'later': _OPEN,
}
TRANSITIONS = {
    (state, event): Transition(event, _TARGETS[event])
    for state in _MUTABLE for event in EVENTS
    if (event != 'approve_second' or state == TWEEDE_REVIEW)
    and (event != 'approve' or state in {'Kandidaat', 'Bewijs open', 'In review', 'Samengesteld'})
    and (event != 'later' or state not in {GOEDGEKEURD, AFGEWEZEN, TWEEDE_REVIEW})
    # #1064: the independent second reviewer may reject; the first-review command still cannot.
    and (event != 'reject' or state not in {GOEDGEKEURD, AFGEWEZEN})
}


def _refuse(code: str, message: str = ''):
    raise ConsoleError(code, message or None)


def require_assessment(value: Any) -> dict[str, Any]:
    from src.review.review_assessment_v1 import ReviewAssessment
    if isinstance(value, ReviewAssessment):
        parsed = value
    else:
        parsed = ReviewAssessment.from_evidence(value)
    if parsed is None:
        _refuse('review_assessment_required', 'Beantwoord de drie vragen voordat je goedkeurt.')
    if not parsed.all_yes:
        _refuse('review_assessment_requires_three_yes',
                'Voor goedkeuren moeten de drie antwoorden Ja zijn.')
    return parsed.as_evidence()


def command_assessment(assessment, interaction_evidence):
    interaction = (interaction_evidence or {}).get('assessment')
    if assessment is not None and interaction is not None and assessment != interaction:
        _refuse('review_assessment_conflict')
    value = assessment if assessment is not None else interaction
    return require_assessment(value) if value is not None else None


def confirmed_support(obj: dict[str, Any], objects: Iterable[dict[str, Any]]) -> bool:
    from src.vorming.knowledge_relation_proposal_v1 import relation_endpoint_compatible
    relations = confirmed_knowledge_relations_of(obj)
    if validate_knowledge_relation_set(relations, source_object_id=str(obj.get('object_id') or ''),
                                       source_object_version=str(obj.get('object_version') or '')):
        _refuse('knowledge_relation_source_version_stale')
    peers = {str(row.get('object_id') or ''): row for row in objects}
    source_type = str(obj.get('confirmed_object_type') or obj.get('proposed_object_type') or obj.get('object_type') or '')
    linked = False
    for relation in relations:
        if relation.get('relation_type') not in SEMANTIC_RELATION_TYPES:
            continue
        peer = peers.get(str(relation.get('target_object_id') or ''))
        if peer is None:
            _refuse('knowledge_relation_target_missing')
        if str(peer.get('object_version') or '') != str(relation.get('target_object_version') or ''):
            _refuse('knowledge_relation_target_stale')
        target_type = str(peer.get('confirmed_object_type') or peer.get('proposed_object_type') or peer.get('object_type') or '')
        if not relation_endpoint_compatible(relation['relation_type'], source_type=source_type, target_type=target_type):
            _refuse('knowledge_relation_endpoint_type_invalid')
        if (relation['relation_type'] in EVIDENCE_RELATION_TYPES
                and peer.get('object_id') != obj.get('object_id')
                and (peer.get('content') or {}).get('clean_text')
                and (peer.get('governance') or {}).get('validation_status') not in {'rejected', 'superseded'}):
            linked = True
    return linked


def supporting_evidence(obj, objects, *, not_applicable=False, fragments=None):
    if type(not_applicable) is not bool:
        _refuse('supporting_evidence_choice_invalid')
    from src.vorming.human_annotation_projection_v1 import has_literal_support
    linked = confirmed_support(obj, objects) or has_literal_support(obj, fragments)
    if not_applicable:
        if linked:
            _refuse('supporting_evidence_choice_conflict',
                    'Er is onderbouwing gekoppeld. Beoordeel of corrigeer de koppeling voordat je goedkeurt.')
        return {'version': EVIDENCE_VERSION, 'applicability': 'not_applicable'}
    if not linked:
        _refuse('knowledge_evidence_required', 'Dit kennisobject heeft nog geen onderbouwing.')
    return {'version': EVIDENCE_VERSION, 'applicability': 'linked'}


def apply_ko_event(*, current, event, review_path, bindings=(), fragments=None,
                   prepared=None, objects=(), assessment=None, evidence_not_applicable=False,
                   after_bindings=()):
    if event not in EVENTS:
        _refuse('ko_event_unknown')
    current_is_ko = is_knowledge_object(current, review_path)
    prepared_is_ko = is_knowledge_object(prepared, review_path) if prepared is not None else current_is_ko
    if not current_is_ko and not prepared_is_ko:
        return {}
    state = (derive_ko_state(current, review_path=review_path, bindings=bindings,
                            fragments=fragments)['state'] if current_is_ko else 'Kandidaat')
    transition = TRANSITIONS.get((state, event))
    if transition is None or (state == 'Kandidaat' and event == 'approve' and prepared_is_ko
            and (review_path != 'boom' or current_is_ko)):
        _refuse('ko_transition_refused', f'De handeling {event} is niet toegestaan bij {state}.')
    if not prepared_is_ko:
        return {}
    evidence = {}
    if event in {'approve', 'approve_second'}:
        evidence = {'assessment': require_assessment(assessment),
                    'supporting_evidence': supporting_evidence(prepared or current, objects,
                        not_applicable=evidence_not_applicable, fragments=fragments)}
    if prepared is not None:
        transition.target(prepared, review_path=review_path, bindings=after_bindings,
                          fragments=fragments)
    return evidence


def without_closed_follow_up(submission):
    allowed = ALLOWED_FINAL_BY_SUITABILITY.get(str(submission.get('suitability') or '').strip())
    if allowed is None:
        return dict(submission)
    kept = dict(submission)
    if 'approve' not in allowed:
        kept.update(dict.fromkeys(APPROVAL_ONLY_FIELDS))
        kept['relation_choices'] = None
        kept['relation_review_ack'] = False
    if 'revise' not in allowed:
        kept['source_discrepancy'] = None
    return kept


class _RepairCommand:
    """A single revision and its matching follow-up inside one synchronous repair."""

    def __init__(self, console, submission, target, *, blocked):
        self._owner = console
        self._thread = get_ident()
        self._submission = deepcopy(submission)
        self._blocked = blocked
        self._version = target["object_version"]
        self._phase = "ready"

    def _require(self, console, phase):
        if self._phase != phase or self._owner is not console or self._thread != get_ident():
            raise ConsoleError("structured_repair_required")

    def review_input(self, console):
        self._require(console, "ready")
        self._phase = "revise"
        fields = deepcopy(self._submission)
        fields.pop("repair_kind")
        fields.pop("claim_object_id", None)
        fields["decision"] = "revise"
        for key in ("confirmed_object_type", "recommendation_strength", "documentpositie_action",
                    "found_under", "parent_choice", "type_action"):
            fields[key] = fields[key] or None
        if self._blocked:
            fields.update(confirmed_object_type=None, type_action=None)
        return fields

    def evidence(self):
        keys = ("repair_kind", "claim_object_id") if "claim_object_id" in self._submission else (
            "repair_kind", "confirmed_object_type", "recommendation_strength", "parent_choice",
        )
        return {key: self._submission[key] for key in keys}

    def recorded(self, console, revision):
        self._require(console, "writing")
        self._revision = revision
        self._phase = "follow_up"

    def finish(self, console, kind):
        self._require(console, "follow_up")
        if self._submission["repair_kind"] != kind:
            raise ConsoleError("repair_kind_mismatch")
        self._phase = "closed"
        if console.objects_revision(self._submission["snapshot_id"]) != self._revision:
            raise ConsoleError(SNAPSHOT_OBJECT_WRITE_CONFLICT)
        return deepcopy(self._submission), self.evidence()


def consume_revision(repair, console, actor_id, snapshot_id, target, revision, comment):
    if type(repair) is not _RepairCommand:
        raise ConsoleError("structured_repair_required")
    repair._require(console, "revise")
    request = repair._submission
    if (actor_id != request["actor_id"] or snapshot_id != request["snapshot_id"]
            or target["object_id"] != request["object_id"] or target["object_version"] != repair._version
            or revision != request["expected_revision"] or comment != request["comment"]):
        raise ConsoleError("structured_repair_required")
    repair._phase = "writing"


@contextmanager
def validated_repair(console, submission, target, *, blocked):
    command = _RepairCommand(console, submission, target, blocked=blocked)
    try:
        yield command
        command._require(console, "closed")
    finally:
        command._phase = "closed"
