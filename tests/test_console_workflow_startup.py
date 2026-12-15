"""Both production compositions check all workflow schemas before runtime setup.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag recovery restart
# release-control-evidence: beschikbaarheid
# release-control-evidence: toegang
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from functools import wraps

import pytest

from src.workflows.workflow_identity_postgres_v1 import PostgresWorkflowIdentityStore
from src.workflows.workflow_documents_cutover_v1 import PostgresWorkflowDocumentRuntimeStore
from src.workflows.workflow_review_postgres_v1 import PostgresWorkflowReviewStore
from src.workflows.workflow_remaining_postgres_v1 import PostgresWorkflowRemainingStore
from tests.test_publication_chain_recovery_v1 import FakeBlobStore


SCHEMAS = (
    (PostgresWorkflowIdentityStore, "verify_schema"),
    (PostgresWorkflowDocumentRuntimeStore, "verify_cutover_schema"),
    (PostgresWorkflowReviewStore, "verify_review_schema"),
    (PostgresWorkflowRemainingStore, "verify_remaining_schema"),
)


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
@pytest.mark.parametrize("failure", [None, *[name for _, name in SCHEMAS]])
def test_workflow_schema_order_and_refusal(production_console, tmp_path, monkeypatch, azure, failure):
    runtime = tmp_path / "console-runtime"
    calls = []

    def observe(name, original):
        @wraps(original)
        def verify(store):
            calls.append(name)
            if name == failure:
                raise RuntimeError("schema failure: " + name)
            return original(store)
        return verify

    for cls, name in SCHEMAS:
        monkeypatch.setattr(cls, name, observe(name, getattr(cls, name)))

    def start():
        return production_console(
            azure=azure, immutable_source_store=FakeBlobStore() if azure else None, runtime=runtime,
        )

    expected = [name for _, name in SCHEMAS]
    if failure:
        with pytest.raises(RuntimeError, match="schema failure: " + failure):
            start()
        assert calls == expected[:expected.index(failure) + 1]
        assert not runtime.exists()
    else:
        console = start()
        assert console.runtime == runtime
        assert calls == expected


@pytest.mark.parametrize("azure", [False, True], ids=["durable", "azure"])
def test_direct_console_requires_audit_store(production_console, tmp_path, azure):
    console = production_console(azure=azure, immutable_source_store=FakeBlobStore() if azure else None)
    runtime = tmp_path / "incomplete"
    inputs = dict(
        root=tmp_path, runtime=runtime, workflow_document_store=console.workflow_document_store,
        workflow_identity_store=console.workflow_identity_store, workflow_review_store=console.workflow_review_store,
        canonical_publication_store=console.canonical_publication_store,
    )
    with pytest.raises(TypeError, match="workflow_remaining_store"):
        type(console)(**inputs)
    with pytest.raises(RuntimeError, match="postgres_workflow_authority_required"):
        type(console)(**inputs, workflow_remaining_store=None)
    assert not runtime.exists()
