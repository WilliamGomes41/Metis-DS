"""Role and binding checks must survive an intervening console layer.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.console_error import ConsoleError
from src.integrity_kernel import exact_review_snapshot_hash
from src.operations_console_v1 import OperationsConsole
from src.publication.publish_authorization_v1 import tuple_record
from src.review.review_command_state_v1 import ACTIVE_REVIEW_COMMAND
from src.workflows.workflow_badge_counts_postgres_v1 import (
    FastBadgePostgresCompleteWorkflowAzureAuthoritativePublicationConsole,
    FastBadgePostgresCompleteWorkflowDurablePublicationConsole,
)


class _UncheckedLayer(OperationsConsole):
    """Simulate a layer that only forwards raw inputs, skipping both checks."""

    def _require_role(self, account_id, role, **kwargs):
        return self._account(account_id, **kwargs)

    def object_review_bindings(self, snapshot_id, *, objects, bindings):
        return bindings


@pytest.fixture(params=[
    FastBadgePostgresCompleteWorkflowDurablePublicationConsole,
    FastBadgePostgresCompleteWorkflowAzureAuthoritativePublicationConsole,
], ids=["durable", "azure"])
def console(request):
    probe = type("Probe", (request.param, _UncheckedLayer), {})
    return object.__new__(probe)


@pytest.mark.parametrize("roles, retired, error", [
    (["publisher"], False, None),
    (["reviewer"], False, "publisher_role_required"),
    (["publisher"], True, "not_authenticated"),
])
def test_role_and_retirement_checks_survive_interception(console, roles, retired, error):
    account = dict(account_id="actor", roles=roles, retirement=retired)
    read = Mock(return_value=deepcopy(account))
    console.workflow_identity_store = SimpleNamespace(account_by_id=read)
    if error:
        with pytest.raises(ConsoleError) as caught:
            console._require_role("actor", "publisher", current=True, key_share=True)
        assert caught.value.code == error
    else:
        assert console._require_role("actor", "publisher", current=True, key_share=True) == account
    read.assert_called_once_with("actor", for_share=False, for_key_share=True)


@pytest.mark.parametrize("source", ["store", "scope", "command"])
def test_binding_validity_survives_interception_without_mutating_inputs(console, source):
    obj = dict(object_id="current", object_version="1", confirmed_object_type="recommendation")
    approval = tuple_record(**obj, canonical_object_hash=exact_review_snapshot_hash(obj),
                            reviewer="Reviewer", reviewer_id="reviewer", decision="approve")
    bindings = [approval, dict(approval, object_id="missing"), dict(approval, object_version="0")]
    objects = [obj]
    before = deepcopy((objects, bindings))
    read = Mock(return_value={"sid": bindings if source == "store" else []})
    console.workflow_review_store = SimpleNamespace(read_bindings=read)
    scope = SimpleNamespace(bindings={"sid": bindings if source == "scope" else []})
    console._document_reads = lambda: None if source == "store" else scope
    console._envelope = Mock(return_value={"snapshot_id": "sid"})

    command = SimpleNamespace(inputs=SimpleNamespace(owner=console), snapshot_id="sid", bindings=bindings)
    token = ACTIVE_REVIEW_COMMAND.set(command if source == "command" else None)
    try:
        result = console.object_review_bindings("sid", objects=objects)
    finally:
        ACTIVE_REVIEW_COMMAND.reset(token)

    assert [row["valid"] for row in result] == [True, False, False]
    assert (objects, bindings) == before
    if source != "store":
        read.assert_not_called()
    else:
        read.assert_called_once_with()
