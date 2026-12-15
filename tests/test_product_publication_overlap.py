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

from src.integrity_kernel import stamp_canonical_hashes
from src.product_api_v1 import ProductCorpusError
from tests.test_product_api_postgres_authority_v1 import LOCATOR, SOURCE_SHA, _object
from tests.test_publication_references_v1 import Scenario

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


def read(scenario, endpoint, user):
    headers = scenario.headers(user)
    if endpoint == "knowledge":
        response = scenario.client.get("/v1/knowledge/child", headers=headers)
        if response.status_code == 404:
            assert response.json()["detail"]["code"] == "knowledge_object_not_found"
            return []
        assert response.status_code == 200
        return [response.json()]
    response = scenario.client.post(
        "/v1/retrieve", headers=headers,
        json={"query": "PostgreSQL publication registry", "top_k": 5},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == ("retrieve" if data["results"] else "abstain")
    return data["results"]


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
        first = pool.submit(read, s, endpoint, user)
        try:
            assert observed.wait(20)
            if mutation == "withdraw":
                s.withdraw("x", "r1")
            else:
                publish(s, 2)
            check(read(s, endpoint, user), expected)
        finally:
            resume.set()
        check(first.result(timeout=20), 1)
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
