"""MET-303. Observe the public response on both sides of a committed mutation.

# release-control-evidence: toegang
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event

import pytest
from starlette.responses import JSONResponse

from src.integrity_kernel import stamp_canonical_hashes
from src.product_api_v1 import ProductCorpusError, ProductState
from tests.test_product_api_postgres_authority_v1 import LOCATOR, SOURCE_SHA, _object
from tests.test_publication_references_v1 import SCOPES, Scenario

pytestmark = [
    pytest.mark.release_control_toegang,
    pytest.mark.release_control_opslag,
    pytest.mark.release_control_scope_belofte,
    pytest.mark.release_control_releasebewijs,
]


def publish(scenario, version):
    objects = []
    for name in ("child", "parent"):
        obj = _object()
        obj.update(object_id=name, object_version=str(version), document_id="x")
        if name == "child":
            obj["parent_object_id"] = "parent"
        elif version == 2:
            obj["document_id"] = "context"
        obj["content"]["clean_text"] += f" {name} revision {version}."
        obj["source"]["source_checksum"] = SOURCE_SHA
        obj["provenance"]["source_fragments"] = [
            {"source_locator": {"locator_type": "page", "locator_value": "1"}}
        ]
        objects.append(stamp_canonical_hashes(obj))
    scenario.store.persist_published_release(
        logical_document_id="x", working_revision_id=f"work-{version}",
        snapshot_id="snap-x", source_sha256=SOURCE_SHA, source_locator=LOCATOR,
        release_id=f"r{version}", release_version=str(version), release_owner="test",
        published_at=(scenario.start + timedelta(days=version)).isoformat(), objects=objects,
    )


def request(scenario, endpoint, user):
    headers = scenario.headers(user)
    if endpoint == "retrieve":
        return scenario.client.post(
            "/v1/retrieve", headers=headers,
            json={"query": "PostgreSQL publication registry", "top_k": 5},
        )
    path = "knowledge/child" if endpoint == "knowledge" else endpoint
    return scenario.client.get(f"/v1/{path}", headers=headers)


def read(scenario, endpoint, user):
    response = request(scenario, endpoint, user)
    if endpoint == "knowledge" and response.status_code == 404:
        assert response.json()["detail"]["code"] == "knowledge_object_not_found"
        return []
    assert response.status_code == 200
    data = response.json()
    if endpoint == "knowledge":
        return [data]
    assert data["status"] == ("retrieve" if data["results"] else "abstain")
    return data["results"]


def blocked(response, code="publication_authority_changed"):
    assert response.status_code == (401 if code == "invalid_api_key" else 503)
    assert response.json() == {"detail": {"code": code}}


def check(rows, version):
    if version is None:
        assert rows == []
        return
    assert {row["knowledge_object_id"] for row in rows} >= {"child"}
    for row in rows:
        assert row["release"]["release_id"] == f"r{version}"
        assert row["object_version"] == str(version)
        assert f"parent revision {version}." in row["content"]
        if row["knowledge_object_id"] == "child":
            assert f"child revision {version}." in row["content"]


@pytest.mark.parametrize("endpoint", ["knowledge", "retrieve"])
@pytest.mark.parametrize("mutation", ["withdraw", "replace", "restricted"])
def test_completed_second_read_and_fresh_reads(complete_postgres, tmp_path, monkeypatch, endpoint, mutation):
    s = Scenario(complete_postgres, tmp_path)
    publish(s, 1)
    user = s.issue(docs=("x",)) if mutation == "restricted" else s.user
    expected = 2 if mutation == "replace" else None
    observed, resume = Event(), Event()
    load = s.blob.load_verified

    def pause_first_read(locator):
        data = load(locator)
        if not observed.is_set():
            observed.set()
            assert resume.wait(20)
        return data

    monkeypatch.setattr(s.blob, "load_verified", pause_first_read)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(request, s, endpoint, user)
        try:
            assert observed.wait(20)
            if mutation == "withdraw":
                s.withdraw("x", "r1")
            else:
                publish(s, 2)
            check(read(s, endpoint, user), expected)
        finally:
            resume.set()
        blocked(first.result(timeout=20))
    check(read(s, endpoint, user), expected)
    if mutation == "restricted":
        check(read(s, endpoint, s.user), 2)
    s.client = s.open()
    check(read(s, endpoint, user), expected)


@pytest.mark.parametrize("endpoint", ["knowledge", "retrieve"])
@pytest.mark.parametrize("failure", ["product_source_readback_failed", "canonical_publication_store_unavailable"])
@pytest.mark.release_control_slop
def test_warm_projection_cannot_replace_missing_proof(complete_postgres, tmp_path, monkeypatch, endpoint, failure):
    s = Scenario(complete_postgres, tmp_path)
    publish(s, 1)
    check(read(s, endpoint, s.user), 1)
    publish(s, 2)

    def unavailable():
        raise ConnectionError("synthetic outage")

    with monkeypatch.context() as patch:
        if failure == "product_source_readback_failed":
            patch.setattr(s.blob, "fail", True)
        else:
            patch.setattr(s.store, "active_publication_rows", unavailable)
        with pytest.raises(ProductCorpusError, match=failure):
            read(s, endpoint, s.user)
    check(read(s, endpoint, s.user), 2)


@pytest.mark.parametrize(("endpoint", "mutation"), [
    (endpoint, mutation)
    for endpoint in ("knowledge", "retrieve")
    for mutation in ("withdraw", "replace", "restricted")
] + [("retrieve", "index")])
def test_second_reader_keeps_its_context_and_version(complete_postgres, tmp_path, monkeypatch, endpoint, mutation):
    """A pauses before installing r1, B sees the commit, A finishes before B."""
    s = Scenario(complete_postgres, tmp_path)
    publish(s, 1)
    user = s.issue(docs=("x",)) if mutation == "restricted" else s.user
    expected = 2 if mutation in ("replace", "index") else None
    a_seen, a_resume, b_seen, b_resume = (Event() for _ in range(4))
    install = ProductState._install_records
    entitled = ProductState._record_is_entitled
    index = ProductState._safe_index

    def pause_second():
        b_seen.set()
        assert b_resume.wait(20)

    def observe(state, records, **kwargs):
        releases = {row["metadata"]["release_id"] for row in records}
        if not a_seen.is_set():
            assert releases == {"r1"}
            a_seen.set()
            assert a_resume.wait(20)
            return install(state, records, **kwargs)
        result = install(state, records, **kwargs)
        if not b_seen.is_set():
            assert releases == (set() if mutation == "withdraw" else {"r2"})
            if mutation in ("withdraw", "replace"):
                pause_second()
        return result

    def authorize(state, tenant, record, *args, **kwargs):
        if not b_seen.is_set() and record["metadata"]["object_id"] == "child":
            assert record["metadata"]["release_id"] == "r2"
            pause_second()
        return entitled(state, tenant, record, *args, **kwargs)

    def pause_index(state, records):
        if not b_seen.is_set():
            assert {r["metadata"]["release_id"] for r in records} == {"r2"}
            pause_second()
        return index(state, records)

    monkeypatch.setattr(ProductState, "_install_records", observe)
    if mutation == "restricted":
        monkeypatch.setattr(ProductState, "_record_is_entitled", authorize)
    if mutation == "index":
        monkeypatch.setattr(ProductState, "_safe_index", pause_index)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(request, s, endpoint, user)
        try:
            assert a_seen.wait(20)
            if mutation == "withdraw":
                s.withdraw("x", "r1")
            else:
                publish(s, 2)
            b = pool.submit(read, s, endpoint, user)
            assert b_seen.wait(20)
            a_resume.set()
            first = a.result(timeout=20)
        finally:
            a_resume.set()
            b_resume.set()
        check(b.result(timeout=20), expected)
    blocked(first)
    check(read(s, endpoint, user), expected)


@pytest.mark.parametrize(("endpoint", "mutation", "code"), [
    (endpoint, mutation, code)
    for endpoint in ("knowledge", "retrieve")
    for mutation, code in (
        ("withdraw", "publication_authority_changed"),
        ("replace", "publication_authority_changed"),
        ("restrict", "publication_authority_changed"),
        ("revoke", "invalid_api_key"),
        ("source", "publication_authority_unavailable"),
        ("store", "publication_authority_unavailable"),
        ("withdraw_during_proof", "publication_authority_changed"),
    )
] + [(endpoint, "withdraw", "publication_authority_changed")
     for endpoint in ("documents", "documents/x", "updates")])
def test_final_proof_after_serialization(complete_postgres, tmp_path, monkeypatch, endpoint, mutation, code):
    s = Scenario(complete_postgres, tmp_path)
    publish(s, 1)
    user = s.user
    if endpoint.startswith("documents"):
        user = s.access.provision_consumer(
            actor_id="test-publisher", tenant_name="Documents", tenant_content_scope="RESOURCE_SET",
            tenant_document_ids=("x", "context"), tenant_scopes=("documents:read",),
            tenant_requests_per_minute=200, tenant_max_top_k=10, application_name="Reader",
            environment="TEST", application_content_scope="RESOURCE_SET",
            application_document_ids=("x", "context"), application_scopes=("documents:read",),
            application_requests_per_minute=100, application_max_top_k=5,
        )
    render = JSONResponse.render
    rendered = Event()
    withdrawn = Event()
    load = s.blob.load_verified

    def unavailable(*args, **kwargs):
        raise ConnectionError("synthetic outage")

    def late_withdrawal(locator):
        data = load(locator)
        if not withdrawn.is_set():
            s.withdraw("x", "r1")
            withdrawn.set()
        return data

    def change_after_render(response, content):
        body = render(response, content)
        if response.status_code != 200 or rendered.is_set():
            return body
        rendered.set()
        if mutation == "withdraw":
            s.withdraw("x", "r1")
        elif mutation == "replace":
            publish(s, 2)
        elif mutation == "restrict":
            s.access.set_application_grant(
                actor_id="test", tenant_id=user.tenant_id, application_id=user.application_id,
                expected_version=1, content_scope="RESOURCE_SET", document_ids=["z"],
                scopes=SCOPES, requests_per_minute=100, max_top_k=5,
            )
        elif mutation == "revoke":
            s.access.revoke_credential(
                actor_id="test", tenant_id=user.tenant_id, application_id=user.application_id,
                credential_id=user.credential_id,
            )
        elif mutation == "source":
            monkeypatch.setattr(s.blob, "fail", True)
        elif mutation == "store":
            monkeypatch.setattr(s.store, "active_publication_rows", unavailable)
        elif mutation == "withdraw_during_proof":
            monkeypatch.setattr(s.blob, "load_verified", late_withdrawal)
        return body

    monkeypatch.setattr(JSONResponse, "render", change_after_render)
    response = request(s, endpoint, user)
    assert rendered.is_set()
    blocked(response, code)
    if mutation == "withdraw_during_proof":
        assert withdrawn.is_set()
    assert s.client.app.state.product.ledger.summary(user.tenant_id)["results_returned"] == 0


@pytest.mark.parametrize("endpoint", ["knowledge", "retrieve"])
@pytest.mark.parametrize(("mutation", "code"), [
    ("withdraw_at_usage", "publication_authority_changed"),
    ("revoke_at_registry", "invalid_api_key"),
    ("skip_confirmation", "publication_authority_unavailable"),
])
def test_delivery_rejects_late_change_without_success_entry(
    complete_postgres, tmp_path, monkeypatch, endpoint, mutation, code,
):
    s = Scenario(complete_postgres, tmp_path)
    publish(s, 1)
    ledger = s.client.app.state.product.ledger
    first = read(s, endpoint, s.user)
    check(first, 1)
    before = ledger.summary(s.user.tenant_id)
    assert before["requests"] == 1 and before["results_returned"] > 0
    record = ledger.record
    rows = s.store.active_publication_rows
    selected, triggered = Event(), Event()

    def intercept_usage(**kwargs):
        triggered.set()
        if mutation == "skip_confirmation":
            return
        s.withdraw("x", "r1")
        record(**kwargs)

    def intercept_registry():
        if selected.is_set() and not triggered.is_set():
            triggered.set()
            s.access.revoke_credential(
                actor_id="test", tenant_id=s.user.tenant_id, application_id=s.user.application_id,
                credential_id=s.user.credential_id,
            )
        selected.set()
        return rows()

    if mutation == "revoke_at_registry":
        monkeypatch.setattr(s.store, "active_publication_rows", intercept_registry)
    else:
        monkeypatch.setattr(ledger, "record", intercept_usage)
    response = request(s, endpoint, s.user)
    assert triggered.is_set()
    blocked(response, code)
    after = ledger.summary(s.user.tenant_id)
    assert after == before
    # release-control-evidence: metrics teller noemer score-must-drop
    # Compare delivered objects per attempt with the client observation.
    assert before["results_returned"] == len(first)
    attempts = [first, []]  # blocked() checked the second reply for leaks
    per_attempt = after["results_returned"] / len(attempts)
    assert per_attempt == sum(map(len, attempts)) / len(attempts)
    assert per_attempt < before["results_returned"]
