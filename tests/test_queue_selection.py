"""Queue visibility and question selection on both production consoles.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale interrupt retry version-compat
# release-control-evidence: beschikbaarheid
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""

import pytest

from src.console_error import ConsoleError
from src.operations_console_v1 import OperationsConsole
from tests.test_azure_source_processing import ImmutableBlobFixture
from tests.test_closed_review_loop_v1 import _system
from tests.ko_review_fixture_support import affirmative_assessment
from src.review.review_cockpit_v1 import confirmable_proposed_type


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
def test_review_controls_queue_and_selection_across_restart(tmp_path, production_console, azure):
    source = ImmutableBlobFixture()

    def start(**kwargs):
        return production_console(azure=azure, immutable_source_store=source, **kwargs)

    console, author, reviewer, sid, ids = _system(tmp_path, production_console=start)
    outsider = console.create_account(username="outside", password="fixture-only", roles=("reviewer",))
    query = dict(family="begrippen", asked_class="richtlijn")
    assert console.waiting_task_counts(outsider["account_id"])["review"] == 0
    assert console.waiting_task_counts(author["account_id"])["review"] == 0
    assert console.waiting_task_counts(reviewer["account_id"])["review"] == 1
    assert OperationsConsole.waiting_task_counts(console, reviewer["account_id"])["review"] == 1
    assert console.select_for_question(**query) == []
    with pytest.raises(ConsoleError, match="invalid_class"):
        console.select_for_question(family="begrippen", asked_class="unknown")
    console.review_object(
        actor_id=reviewer["account_id"], snapshot_id=sid, object_id=ids[0],
        decision="approve", evidence_not_applicable=True, assessment=affirmative_assessment(),
        confirmed_object_type=confirmable_proposed_type(console._current_object(sid, ids[0])),
        suitability="ja", eindoordeel="goedkeuren", type_action="dit_klopt",
    )
    events = console.workflow_review_store.read_events()
    revision = console.objects_revision(sid)
    fresh = start(root=tmp_path, source_store=tmp_path / "sources", runtime=tmp_path / "runtime")
    selected = fresh.select_for_question(**query)
    assert [row["object_id"] for row in selected] == [ids[0]]
    assert fresh.select_for_question(family="ander", asked_class="richtlijn") == []
    assert fresh.waiting_task_counts(reviewer["account_id"])["review"] == 1
    document = fresh.resolve_document(title=" Begrippen ", version="1.0", family="begrippen")
    assert document["snapshot_id"] == sid
    assert fresh.objects_revision(sid) == revision
    assert fresh.workflow_review_store.read_events() == events
