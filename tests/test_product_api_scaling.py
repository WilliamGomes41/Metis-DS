"""MET-304. Synthetic Product API probe. See docs/met304.md for the full run."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from math import ceil
import os
from threading import Barrier, Lock
from time import perf_counter

from fastapi.testclient import TestClient
import pytest

from src import product_api_v1 as api
from src.console_performance_v1 import performance_scope
from src.integrity_kernel import sha256_bytes, stamp_canonical_hashes
from src.publication.canonical_publication_postgres_v1 import PostgresCanonicalPublicationStore
from src.usage_ledger_v1 import UsageLedger
from tests.test_product_api_postgres_authority_v1 import KEY, _object, _paths, _registry

pytestmark = [
    pytest.mark.release_control_scope_belofte,
    pytest.mark.release_control_slop,
    pytest.mark.release_control_releasebewijs,
]

FULL = os.getenv("METIS_SCALE_PROBE") == "1"
CASES = [(1, 1), (1, 100), (100, 1), (25, 40)] if FULL else [(2, 2)]
SIZE = 65536
QUERY = "Wanneer gebruik je de risicofactorenscore?"


def seed(store, documents, per_doc):
    sources = {}
    for d in range(documents):
        data = str(d).encode().ljust(SIZE, b".")
        checksum = sha256_bytes(data)
        locator = f"azure://aidataservice/canonical-sources/{checksum}/source.pdf"
        sources[locator] = data
        objects = []
        for i in range(per_doc):
            obj = _object()
            obj.update(object_id=f"ko-{d}-{i}", document_id=f"doc-{d}")
            obj["source"]["source_checksum"] = checksum
            obj["provenance"]["source_fragments"] = [
                {"source_locator": {"locator_type": "pdf_page_bbox", "locator_value": f"p1#ko-{d}-{i}"}}
            ]
            obj["content"]["clean_text"] = (
                f"{QUERY} Gebruik de risicofactorenscore bij een verhoogd fractuurrisico."
                if not (i or d) else f"Voorbeeldtekst over dienstverlening nummer {d} onderdeel {i}."
            )
            objects.append(stamp_canonical_hashes(obj))
        store.persist_published_release(
            logical_document_id=f"logical-{d}", working_revision_id=f"work-{d}",
            snapshot_id=f"snap-{d}", source_sha256=checksum, source_locator=locator,
            release_id=f"release-{d}", release_version=f"1.{d}", release_owner="fixture",
            published_at="2026-11-01T12:00:00+00:00", objects=objects,
        )
    return sources


class Probe:
    def __init__(self, sources):
        self.sources = sources
        self.counts = Counter()
        self.lock = Lock()

    def load_verified(self, locator):
        data = self.sources[locator]
        with self.lock:
            self.counts.update(reads=1, bytes=len(data))
        return data

    def track(self, patch, owner, name, key):
        original = getattr(owner, name)

        def measured(*args, **kwargs):
            start = perf_counter()
            with performance_scope() as metrics:
                result = original(*args, **kwargs)
            elapsed = (perf_counter() - start) * 1000
            with self.lock:
                self.counts.update(sql=metrics.queries, connections=metrics.connections)
                self.counts.update({key: 1, key + "_ms": elapsed})
            return result

        patch.setattr(owner, name, measured)


def request(client, route, barrier=None):
    if barrier:
        barrier.wait(timeout=30)
    start = perf_counter()
    if route == "retrieve":
        response = client.post("/v1/retrieve", json={"query": QUERY})
    else:
        response = client.get("/v1/health" if route == "health" else "/v1/knowledge/ko-0-0")
    elapsed = (perf_counter() - start) * 1000
    assert response.status_code == 200, response.text
    result = response.json()
    if route == "health":
        assert result["published_corpus_ready"]
    elif route == "knowledge":
        assert result["knowledge_object_id"] == "ko-0-0"
    else:
        assert result["results"] and result["results"][0]["knowledge_object_id"] == "ko-0-0", result
    return elapsed


def report(route, phase, times, counts, documents, per_doc):
    n = len(times)
    assert counts["bytes"] == counts["reads"] * SIZE
    if phase == "startup":
        assert counts["reads"] and counts["sql"] and counts["connections"]
    if route == "retrieve" and phase == "cold":
        assert counts["index"]
    times.sort()
    percentiles = [times[ceil(p * n / 100) - 1] for p in (50, 95)]
    keys = ("sql", "connections", "reads", "bytes", "index", "rows_ms", "proofs_ms", "verify_ms",
            "projection_ms", "revision_ms", "index_ms")
    print("SCALE", documents, per_doc, route, phase, n,
          *(round(x, 2) for x in [*percentiles, *(counts[k] / n for k in keys)]),
          round(os.getloadavg()[0], 2) if hasattr(os, "getloadavg") else "-", flush=True)


@pytest.mark.parametrize("documents,per_doc", CASES)
def test_product_api_scaling(complete_postgres, tmp_path, monkeypatch, documents, per_doc):
    store = PostgresCanonicalPublicationStore(complete_postgres)
    probe = Probe(seed(store, documents, per_doc))
    probe.track(monkeypatch, store, "active_publication_rows", "rows")
    probe.track(monkeypatch, store, "publication_source_proofs", "proofs")
    probe.track(monkeypatch, api, "verify_active_publication_sources", "verify")
    probe.track(monkeypatch, api, "build_projection", "projection")
    probe.track(monkeypatch, api, "_corpus_revision", "revision")
    probe.track(monkeypatch, api, "SafeRetrievalIndex", "index")
    paths = _paths(tmp_path)
    ledger = UsageLedger(paths.usage_db)
    registry = _registry()
    n = 20 if FULL else 1
    for route in ("health", "retrieve", "knowledge"):
        startup, cold = [], []
        boot_counts, cold_counts = Counter(), Counter()
        for _ in range(n):
            probe.counts.clear()
            start = perf_counter()
            app = api.create_product_app("real", paths=paths, tenant_registry=registry,
                                         canonical_publication_store=store,
                                         immutable_source_store=probe, usage_ledger=ledger)
            startup.append((perf_counter() - start) * 1000)
            boot_counts.update(probe.counts)
            assert len(app.state.product.records) == documents * per_doc
            probe.counts.clear()
            with TestClient(app, headers={"Authorization": f"Bearer {KEY}"}) as client:
                cold.append(request(client, route))
                cold_counts.update(probe.counts)
                if len(cold) < n:
                    continue
                report(route, "startup", startup, boot_counts, documents, per_doc)
                report(route, "cold", cold, cold_counts, documents, per_doc)
                probe.counts.clear()
                warm = [request(client, route) for _ in range(n)]
                report(route, "warm", warm, probe.counts, documents, per_doc)
                probe.counts.clear()
                parallel = []
                with ThreadPoolExecutor(max_workers=4) as pool:
                    for _ in range(max(1, n // 4)):
                        barrier = Barrier(4)
                        jobs = [pool.submit(request, client, route, barrier) for _ in range(4)]
                        parallel.extend(job.result() for job in jobs)
                report(route, "parallel", parallel, probe.counts, documents, per_doc)
