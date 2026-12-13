"""Identity checks shared by first and independent second review decisions."""
from src.console_error import ConsoleError
from src.publication.publish_authorization_v1 import ApproverIdentityError, record_authorization
from src.review.review_interaction_v1 import validate_review_interaction_identity
from src.review.review_ledger import read_events


def require_interaction(evidence, ledger_path):
    try:
        validate_review_interaction_identity(evidence, read_events(ledger_path))
    except ValueError as exc:
        raise ConsoleError(str(exc)) from exc


def recorded_authorization(bindings, binding, account):
    """D-SEC-1: elke goedkeuring loopt via de identiteitscontrole van het contract."""
    try:
        return record_authorization(bindings, binding, account=account)
    except ApproverIdentityError as exc:
        raise ConsoleError(str(exc)) from exc
