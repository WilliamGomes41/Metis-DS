"""Read exact saved supporting evidence from approval bindings."""
from __future__ import annotations




EVIDENCE_VERSION = 'ko-supporting-evidence-v1'


def recorded_not_applicable(obj, bindings):
    from src.publication.publish_authorization_v1 import still_matches
    return any(row.get('decision') == 'approve' and still_matches(row, obj)
        and row.get('supporting_evidence') == {
            'version': EVIDENCE_VERSION, 'applicability': 'not_applicable'} for row in bindings)
