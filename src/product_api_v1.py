#!/usr/bin/env python3
"""External Product API v1 for V&VN Data Services.

REAL mode reads the active publication registry from PostgreSQL and proves every
referenced source snapshot against Azure Blob before building the retrieval
projection. Local JSONL files are never a REAL-mode corpus source or fallback.
Fixture mode remains file-backed and explicitly synthetic.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from copy import copy, deepcopy
from functools import partial
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, Security
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.openapi.utils import get_openapi
from pydantic import BaseModel, ConfigDict, Field

from src.jsonl_input import read_optional_jsonl as _read_jsonl
from .abstain_catalog_v1 import sentence_for
from .settings.api_access_v1 import CHECK_SCOPE, ApiAccessPrincipal, ApiAccessStoreError, PostgresApiAccessStore
from .retrieval.answerability_gate_v1 import AnswerabilityConfig
from .publication.canonical_publication_postgres_v1 import CanonicalPublicationStoreError, PostgresCanonicalPublicationStore
from .g2_source_store import AzureBlobSourceStore, G2SourceStoreError
from .product_api_config_v1 import ProductPaths, _read_json
from .product_api_projection_v1 import (
    FactualFinding, _applicability_context, _attach_advice_bounds, _confirmed_knowledge_relations,
    _confirmed_recommendation_semantics, _corpus_revision, attach_finding, knowledge_payload,
)
from .retrieval.hybrid_retrieval_v1 import HybridConfig
from .retrieval.lexical_retrieval_v1 import RetrievalConfig
from .object_taxonomy_v1 import serving_block_reason
from .product_publication_references_v1 import ReferenceBatch, ReferenceCheckResponse, evaluate
from .product_security_v1 import SlidingWindowRateLimiter, TenantPolicy, TenantRegistry
from .product_source_authority_v1 import ProductSourceAuthorityError, verify_active_publication_sources
from .retrieval.retrieval_projection_v2 import build_projection
from .retrieval.safe_retrieval_v1 import SafeRetrievalIndex
from .retrieval.semantic_vector_retrieval_v1 import VectorConfig
from .serving_relations_v1 import historical_type_must_not_serve
from .usage_ledger_v1 import UsageLedger

API_VERSION = "v1"
SERVICE_VERSION = "product-api-v1.6.0"

ProductAccessPrincipal = TenantPolicy | ApiAccessPrincipal


class ProductCorpusError(RuntimeError):
    """Fail-closed error for the REAL published corpus."""


class RetrieveFilters(BaseModel):
    document_ids: list[str] = Field(default_factory=list, max_length=50)
    topics: list[str] = Field(default_factory=list, max_length=50)


class RetrieveRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)
    filters: RetrieveFilters = Field(default_factory=RetrieveFilters)


class ProductContractModel(BaseModel):
    """Schema-only base for public v1 responses.

    Runtime payloads remain ordinary dictionaries. Extra fields are allowed so
    additive response evolution stays compatible inside the v1 major contract.
    """

    model_config = ConfigDict(extra="allow")


class ProductErrorDetail(ProductContractModel):
    code: str
    required_scope: str | None = None
    document_id: str | None = None
    max_top_k: int | None = None
    reason: str | None = None
    status: str | None = None
    answerability: str | None = None
    abstain_sentence: str | None = None


class ProductErrorResponse(ProductContractModel):
    detail: ProductErrorDetail


class SourcePayload(ProductContractModel):
    title: str | None = None
    url: str | None = None
    page: int | None = None
    version: str | None = None
    locator: dict[str, Any] | str | None = None
    publication_date: str | None = None


class ReleasePayload(ProductContractModel):
    release_id: str | None = None
    release_version: str | None = None
    published_at: str | None = None


class ScorePayload(ProductContractModel):
    hybrid_rrf: float | None = None
    lexical: float | None = None
    vector: float | None = None


class AdviceBoundPayload(ProductContractModel):
    knowledge_object_id: str | None = None
    object_version: str | None = None
    object_type: str | None = None
    content: str | None = None
    advice_weight: bool = False
    labels: list[str] = Field(default_factory=list)


class RetrieveResultPayload(ProductContractModel):
    knowledge_object_id: str
    object_version: str | None = None
    document_id: str | None = None
    object_type: str | None = None
    content: str | None = None
    structured_logic: dict[str, Any] | None = None
    source: SourcePayload
    target_group: list[str] = Field(default_factory=list)
    care_setting: list[str] = Field(default_factory=list)
    release: ReleasePayload
    scores: ScorePayload
    content_hash: str | None = None
    projection_hash: str | None = None
    chunk_readiness: dict[str, Any] | None = None
    advice_weight: bool
    labels: list[str]
    factual_finding: FactualFinding | None = None
    recommendation_semantics: dict[str, Any] | None = None
    knowledge_relations: list[dict[str, Any]] | None = None
    applies_if: list[AdviceBoundPayload] = Field(default_factory=list)
    except_if: list[AdviceBoundPayload] = Field(default_factory=list)


class RetrieveResponse(ProductContractModel):
    api_version: str
    service_version: str
    synthetic_fixture: bool
    status: str | None = None
    answerability: str | None = None
    reason: str | None = None
    false_positive_class: str | None = None
    labels: list[str]
    advice_weight: bool
    abstain_sentence: str | None = None
    results: list[RetrieveResultPayload]
    result_count: int
    request_id: str
    tenant_id: str


class DecisionGraphResponse(ProductContractModel):
    api_version: str
    request_id: str
    snapshot_id: str
    release_id: str
    release_version: str
    graph: dict[str, Any]
    graph_hash: str
    source_sha256: str
    evidence: dict[str, Any]
    objects: list[dict[str, Any]]
    applicability: Literal["not_evaluated"]
    generation_enabled: bool


class KnowledgeResponse(ProductContractModel):
    api_version: str
    synthetic_fixture: bool
    knowledge_object_id: str
    object_version: str | None = None
    document_id: str | None = None
    object_type: str | None = None
    content: str | None = None
    structured_logic: dict[str, Any] | None = None
    source: SourcePayload
    target_group: list[str] = Field(default_factory=list)
    care_setting: list[str] = Field(default_factory=list)
    release: ReleasePayload
    content_hash: str | None = None
    projection_hash: str | None = None
    chunk_readiness: dict[str, Any] | None = None
    factual_finding: FactualFinding | None = None
    recommendation_semantics: dict[str, Any] | None = None
    knowledge_relations: list[dict[str, Any]] | None = None
    request_id: str


class DocumentPayload(ProductContractModel):
    document_id: str
    title: str | None = None
    version: str | None = None
    source_url: str | None = None
    published_at: str | None = None
    knowledge_object_count: int


class DocumentsResponse(ProductContractModel):
    api_version: str
    request_id: str
    tenant_id: str
    documents: list[DocumentPayload]


class DocumentResponse(DocumentPayload):
    api_version: str
    request_id: str
    tenant_id: str


class UpdatePayload(ProductContractModel):
    release_id: str
    release_version: str | None = None
    published_at: str | None = None
    documents: list[str]
    knowledge_object_count: int


class UpdatesResponse(ProductContractModel):
    api_version: str
    request_id: str
    tenant_id: str
    updates: list[UpdatePayload]


class UsageEndpointCount(ProductContractModel):
    endpoint: str
    requests: int


class UsageResponse(ProductContractModel):
    api_version: str
    request_id: str
    tenant_id: str
    requests: int
    retrieves: int
    abstains: int
    results_returned: int
    by_endpoint: list[UsageEndpointCount]


class HealthResponse(ProductContractModel):
    status: str
    api_version: str
    service_version: str
    mode: str
    synthetic_fixture: bool
    published_retrieval_records: int | None = None
    published_corpus_ready: bool
    corpus_reload_policy: str
    published_corpus_authority: str
    generation_enabled: bool
    deployed_commit: str | None = None


def _product_responses(
    success_model: type[BaseModel],
    *error_status_codes: int,
) -> dict[int, dict[str, Any]]:
    responses: dict[int, dict[str, Any]] = {
        200: {
            "model": success_model,
            "description": "Successful Product API response.",
        }
    }
    for status_code in error_status_codes:
        response: dict[str, Any] = {
            "model": ProductErrorResponse,
            "description": "Product API error with stable detail.code semantics.",
        }
        if int(status_code) == 401:
            response["headers"] = {
                "WWW-Authenticate": {
                    "description": "Bearer authentication challenge.",
                    "schema": {"type": "string"},
                }
            }
        if int(status_code) == 429:
            response["headers"] = {
                "Retry-After": {
                    "description": "Seconds until the application rate-limit window allows retry.",
                    "schema": {"type": "string"},
                }
            }
        responses[int(status_code)] = response
    return responses


def _read_presented_credential(authorization: str | None, header_credential: str | None) -> str | None:
    if authorization:
        prefix = "Bearer "
        if authorization.startswith(prefix) and authorization[len(prefix):].strip():
            return authorization[len(prefix):].strip()
    if header_credential and header_credential.strip():
        return header_credential.strip()
    return None


class ProductState:
    def __init__(
        self,
        mode: Literal["real", "fixture"],
        paths: ProductPaths,
        tenant_registry: TenantRegistry,
        *,
        access_authenticator: Any | None = None,
        canonical_publication_store: Any | None = None,
        immutable_source_store: Any | None = None,
        usage_ledger: UsageLedger | None = None,
        rate_limiter: SlidingWindowRateLimiter | None = None,
    ):
        self.mode = mode
        self.synthetic = mode == "fixture"
        self.paths = paths
        self.canonical_publication_store = canonical_publication_store
        self.immutable_source_store = immutable_source_store
        self.records_path = paths.fixture_records if mode == "fixture" else None
        self._records_mtime_ns: int | None = None
        self._corpus_revision: str | None = None
        self.records: list[dict[str, Any]] = []
        self.record_by_object: dict[str, dict[str, Any]] = {}
        self._object_document_ids: dict[str, str] = {}
        self.tenant_registry = tenant_registry
        self.access_authenticator = access_authenticator or tenant_registry
        self.ledger = usage_ledger or UsageLedger(paths.usage_db)
        self.rate_limiter = rate_limiter or SlidingWindowRateLimiter()
        self.lexical_config = RetrievalConfig.from_dict(_read_json(paths.lexical_config, {}))
        self.vector_config = VectorConfig.from_dict(_read_json(paths.vector_config, {}))
        self.hybrid_config = HybridConfig.from_dict(_read_json(paths.hybrid_config, {}))
        self.answerability_config = AnswerabilityConfig.from_dict(_read_json(paths.hybrid_config.parent / "answerability_gate_v1.json", {}))
        self._index_cache: dict[tuple[Any, ...], SafeRetrievalIndex] = {}
        self._active_rows: list[dict[str, Any]] | None = None
        self._source_proofs: dict[tuple[str, str], dict[str, Any]] | None = None
        self._graph: dict[str, Any] | None = None
        self._reload_records(force=True)

    def for_request(self) -> ProductState:
        """Share adapters and configuration, never a REAL projection or index."""
        if self.synthetic:
            return self
        view = copy(self)
        view._corpus_revision = None
        view.records = []
        view.record_by_object = {}
        view._object_document_ids = {}
        view._index_cache = {}
        view._active_rows = None
        view._source_proofs = None
        view._graph = None
        view._delivery_confirmed = False
        return view

    def _install_records(
        self,
        records: list[dict[str, Any]],
        *,
        revision: str,
        object_document_ids: dict[str, str] | None = None,
    ) -> bool:
        records = [row for row in records if not historical_type_must_not_serve((row.get("metadata") or {}).get("object_type"))]
        if revision == self._corpus_revision:
            return False
        self.records = records
        self.record_by_object = {r.get("metadata", {}).get("object_id"): r for r in records if (r.get("metadata") or {}).get("object_id")}
        if object_document_ids is None:
            object_document_ids = {
                str((row.get("metadata") or {}).get("object_id") or ""):
                    str((row.get("metadata") or {}).get("document_id") or "")
                for row in records
                if (row.get("metadata") or {}).get("object_id")
                and (row.get("metadata") or {}).get("document_id")
            }
        self._object_document_ids = dict(object_document_ids)
        self._corpus_revision = revision
        self._index_cache = {}
        return True

    def _reload_fixture_records(self, *, force: bool = False) -> bool:
        assert self.records_path is not None
        try:
            mtime = self.records_path.stat().st_mtime_ns
        except FileNotFoundError:
            mtime = None
        if not force and mtime == self._records_mtime_ns:
            return False
        records = _read_jsonl(self.records_path)
        revision = "fixture:" + str(mtime) + ":" + _corpus_revision(records)
        changed = self._install_records(records, revision=revision)
        self._records_mtime_ns = mtime
        return changed

    def _active_publications(self) -> list[dict[str, Any]]:
        store = self.canonical_publication_store
        if store is None:
            raise ProductCorpusError("canonical_publication_store_required")
        try:
            return store.active_publication_rows()
        except CanonicalPublicationStoreError as exc:
            raise ProductCorpusError("canonical_publication_store_unavailable") from exc
        except Exception as exc:
            raise ProductCorpusError("canonical_publication_store_unavailable") from exc

    def _verified_proofs(
        self, authority_rows: list[dict[str, Any]]
    ) -> dict[tuple[str, str], dict[str, Any]]:
        store = self.canonical_publication_store
        selectors = {(row["publication"]["release_id"], row["snapshot_id"]) for row in authority_rows}
        try:
            proofs = store.publication_source_proofs(selectors) if selectors else {}
        except Exception as exc:
            raise ProductCorpusError("product_source_lineage_unavailable") from exc
        try:
            verify_active_publication_sources(
                authority_rows,
                canonical_store=store,
                source_store=self.immutable_source_store,
                release_proofs=proofs,
            )
        except ProductSourceAuthorityError as exc:
            raise ProductCorpusError(str(exc)) from exc

        return proofs

    def _reload_real_records(self) -> bool:
        authority_rows = self._active_publications()
        proofs = self._verified_proofs(authority_rows)
        self._active_rows = deepcopy(authority_rows)
        self._source_proofs = deepcopy(proofs)
        envelopes = []
        for row in authority_rows:
            publication = dict(row["publication"])
            proof = proofs[(publication["release_id"], row["snapshot_id"])]
            if proof.get("release_scope") == "knowledge_object":
                package = proof["object_release"]["package"]
                publication["object_release"] = {
                    "channel": proof["object_release"]["selection"]["channel"],
                    "source": package["source"],
                    "supporting_evidence_not_applicable": package["context"]["supporting_evidence_not_applicable"],
                }
            envelopes.append({"knowledge_object": row["knowledge_object"], "publication": publication})
        object_document_ids = {
            str(envelope["knowledge_object"].get("object_id") or ""):
                str(envelope["knowledge_object"].get("document_id") or "")
            for envelope in envelopes
            if envelope["knowledge_object"].get("object_id")
            and envelope["knowledge_object"].get("document_id")
        }
        records, blocked = build_projection(envelopes)
        if blocked:
            raise ProductCorpusError("canonical_publication_projection_invalid:" + json.dumps(blocked, ensure_ascii=False, sort_keys=True))
        if len({str((row.get("metadata") or {}).get("object_id") or "") for row in records}) != len(records):
            raise ProductCorpusError("canonical_publication_projection_duplicate_object")
        return self._install_records(
            records,
            revision="postgres+blob:" + _corpus_revision(records),
            object_document_ids=object_document_ids,
        )

    def _verify_delivery(self, tenant: ProductAccessPrincipal, credential: str) -> None:
        """Recheck after rendering. Read the registry last, after source I/O."""
        unavailable = HTTPException(503, detail={"code": "publication_authority_unavailable"})
        changed = HTTPException(503, detail={"code": "publication_authority_changed"})
        if self._active_rows is None:
            raise unavailable
        try:
            if self._graph is not None:
                # The graph has its own immutable evidence and release reader.
                try:
                    current_graph = self.decision_graph(tenant, self._graph["snapshot_id"])
                except HTTPException as exc:
                    if exc.status_code == 404:
                        raise changed from exc
                    raise
                if current_graph != self._graph:
                    raise changed
            elif self._verified_proofs(self._active_rows) != self._source_proofs:
                raise changed
        except ProductCorpusError as exc:
            raise unavailable from exc

    def _check_access(self, tenant: ProductAccessPrincipal, credential: str) -> None:
        try:
            current = self.access_authenticator.authenticate(credential)
        except ApiAccessStoreError as exc:
            raise HTTPException(503, detail={"code": "publication_authority_unavailable"}) from exc
        if current is None:
            raise HTTPException(401, detail={"code": "invalid_api_key"},
                                headers={"WWW-Authenticate": "Bearer"})
        if current != tenant:
            raise HTTPException(503, detail={"code": "publication_authority_changed"})

    def _confirm_active(self, tenant: ProductAccessPrincipal, credential: str) -> None:
        # Bracket the registry observation with the same versioned policy.
        self._check_access(tenant, credential)
        try:
            if self._active_publications() != self._active_rows:
                raise HTTPException(503, detail={"code": "publication_authority_changed"})
        except ProductCorpusError as exc:
            raise HTTPException(503, detail={"code": "publication_authority_unavailable"}) from exc
        self._check_access(tenant, credential)
        self._delivery_confirmed = True

    def _reload_records(self, *, force: bool = False) -> bool:
        if self.mode == "real":
            return self._reload_real_records()
        return self._reload_fixture_records(force=force)

    def refresh(self) -> bool:
        return self._reload_records(force=False)

    def auth(self, credential: str | None) -> ProductAccessPrincipal:
        if not credential:
            raise HTTPException(status_code=401, detail={"code": "missing_api_key"}, headers={"WWW-Authenticate": "Bearer"})
        try:
            tenant = self.access_authenticator.authenticate(credential)
        except ApiAccessStoreError as exc:
            raise HTTPException(status_code=503, detail={"code": "access_store_unavailable"}) from exc
        if tenant is None:
            raise HTTPException(status_code=401, detail={"code": "invalid_api_key"}, headers={"WWW-Authenticate": "Bearer"})
        limiter_identity = getattr(tenant, "application_id", None) or tenant.tenant_id
        allowed, retry_after = self.rate_limiter.allow(limiter_identity, tenant.requests_per_minute)
        if not allowed:
            raise HTTPException(status_code=429, detail={"code": "rate_limit_exceeded"}, headers={"Retry-After": str(retry_after)})
        return tenant

    def check_references(self, principal, credential, batch, request_id):
        store = self.canonical_publication_store
        for _ in range(2):
            if (not isinstance(principal, ApiAccessPrincipal) or not principal.policy_versions
                    or CHECK_SCOPE not in principal.scopes):
                raise HTTPException(403, detail={"code": "scope_denied", "required_scope": CHECK_SCOPE})
            if self.mode != "real" or store is None:
                raise HTTPException(503, detail={"code": "publication_reference_authority_unavailable"})
            try:
                selectors = list(dict.fromkeys(ref.selector() for ref in batch.references))
                observation = store.publication_reference_observation(selectors)
                verify_active_publication_sources(observation.active, canonical_store=store,
                                                  source_store=self.immutable_source_store,
                                                  release_proofs=observation.sources)
                results = evaluate(observation, batch, principal,
                                   lambda record, docs: self._record_is_entitled(principal, record, docs))
                current = self.access_authenticator.authenticate(credential)
            except (CanonicalPublicationStoreError, ProductSourceAuthorityError, ApiAccessStoreError, ValueError) as exc:
                raise HTTPException(503, detail={"code": "publication_reference_authority_unavailable"}) from exc
            if current is None:
                raise HTTPException(401, detail={"code": "invalid_api_key"}, headers={"WWW-Authenticate": "Bearer"})
            if current == principal:
                return ReferenceCheckResponse(api_version=API_VERSION, request_id=request_id,
                                              observed_at=observation.observed_at, results=results)
            principal = current
        raise HTTPException(503, detail={"code": "publication_reference_access_unstable"})

    def require_scope(self, tenant: ProductAccessPrincipal, scope: str) -> None:
        if not tenant.has_scope(scope):
            raise HTTPException(status_code=403, detail={"code": "scope_denied", "required_scope": scope})

    def _record_is_entitled(self, tenant: ProductAccessPrincipal, record: dict[str, Any],
                            object_documents: dict[str, str] | None = None) -> bool:
        """Authorize all published evidence represented inside one derived record.

        Retrieval text may embed reviewed context from related canonical
        objects. REAL mode therefore authorizes each context object's canonical
        document identity before the record enters retrieval or direct reads.
        """
        md = record.get("metadata") or {}
        document_id = md.get("document_id")
        if not tenant.allows_document(document_id) or not tenant.allows_topics(md.get("topic") or []):
            return False
        for context_object_id in md.get("context_object_ids") or []:
            documents = self._object_document_ids if object_documents is None else object_documents
            context_document_id = documents.get(str(context_object_id))
            if not context_document_id:
                # REAL mode builds this map from every active canonical object,
                # including non-searchable context. Synthetic fixture files may
                # omit those non-searchable rows; preserve fixture-only behavior
                # without weakening production authorization.
                if self.mode == "real":
                    return False
                continue
            if not tenant.allows_document(context_document_id):
                return False
        return True

    def _tenant_records(self, tenant: ProductAccessPrincipal, filters: RetrieveFilters | None = None) -> list[dict[str, Any]]:
        self.refresh()
        requested_docs = set(filters.document_ids) if filters else set()
        requested_topics = set(filters.topics) if filters else set()
        for did in requested_docs:
            if not tenant.allows_document(did):
                raise HTTPException(status_code=403, detail={"code": "document_not_entitled", "document_id": did})
        if requested_topics and "*" not in tenant.allowed_topics:
            denied = sorted(t for t in requested_topics if t not in tenant.allowed_topics)
            if denied:
                raise HTTPException(status_code=403, detail={"code": "topic_not_entitled", "topics": denied})
        rows: list[dict[str, Any]] = []
        for r in self.records:
            md = r.get("metadata") or {}
            if not self._record_is_entitled(tenant, r):
                continue
            if requested_docs and md.get("document_id") not in requested_docs:
                continue
            if requested_topics and not requested_topics.intersection(set(md.get("topic") or [])):
                continue
            rows.append(r)
        return rows

    def _safe_index(self, records: list[dict[str, Any]]) -> SafeRetrievalIndex:
        key = (self._corpus_revision, tuple((r.get("metadata") or {}).get("object_id") for r in records))
        engine = self._index_cache.get(key)
        if engine is None:
            engine = SafeRetrievalIndex(records, self.hybrid_config, self.lexical_config, self.vector_config, self.answerability_config)
            self._index_cache = {key: engine}
        return engine

    _attach_advice_bounds = staticmethod(_attach_advice_bounds)

    def retrieve(self, tenant: ProductAccessPrincipal, req: RetrieveRequest) -> dict[str, Any]:
        self.require_scope(tenant, "retrieve")
        if req.top_k > tenant.max_top_k:
            raise HTTPException(status_code=400, detail={"code": "top_k_exceeds_tenant_limit", "max_top_k": tenant.max_top_k})
        records = self._tenant_records(tenant, req.filters)
        raw = self._safe_index(records).search(req.query, req.top_k)
        results: list[dict[str, Any]] = []
        for item in raw.get("results", []):
            record = next((r for r in records if (r.get("metadata") or {}).get("object_id") == item.get("object_id")), None)
            if not record:
                continue
            md = record.get("metadata") or {}
            result = {"knowledge_object_id": item["object_id"], "object_version": item.get("object_version"), "document_id": md.get("document_id"), "object_type": item.get("object_type") or md.get("object_type"), "content": record.get("retrieval_text"), "structured_logic": record.get("structured_logic"), "source": {"title": md.get("source_title"), "url": md.get("source_url"), "page": md.get("source_page"), "version": md.get("source_version"), "locator": md.get("source_locator"), "publication_date": md.get("source_publication_date")}, **_applicability_context(md), "release": {"release_id": md.get("release_id"), "release_version": md.get("release_version"), "published_at": md.get("published_at")}, "scores": {"hybrid_rrf": item.get("rrf_score"), "lexical": item.get("lexical_score"), "vector": item.get("vector_score")}, "content_hash": md.get("content_hash"), "projection_hash": record.get("projection_hash"), "chunk_readiness": md.get("chunk_readiness"), "advice_weight": bool(item.get("advice_weight")), "labels": item.get("labels") or (["V", "VN"] if raw.get("answerability") == "supported" else [])}
            attach_finding(result, md)
            semantics = _confirmed_recommendation_semantics(record)
            if semantics is not None:
                result["recommendation_semantics"] = semantics
            relations = _confirmed_knowledge_relations(record)
            if relations:
                result["knowledge_relations"] = relations
            results.append(result)
        results = self._attach_advice_bounds(results, records)
        if raw.get("answerability") == "supported" and not results:
            return {"api_version": API_VERSION, "service_version": SERVICE_VERSION, "synthetic_fixture": self.synthetic, "status": "abstain", "answerability": "insufficient_evidence", "reason": "advice_bounds_missing", "false_positive_class": "relation_mismatch", "labels": [], "advice_weight": False, "abstain_sentence": sentence_for("advice_bounds_missing"), "results": [], "result_count": 0}
        return {"api_version": API_VERSION, "service_version": SERVICE_VERSION, "synthetic_fixture": self.synthetic, "status": raw.get("behavior"), "answerability": raw.get("answerability"), "reason": raw.get("reason"), "false_positive_class": raw.get("false_positive_class"), "labels": raw.get("labels") or [], "advice_weight": bool(raw.get("advice_weight")), "abstain_sentence": raw.get("abstain_sentence"), "results": results, "result_count": len(results)}

    def decision_graph(self, tenant: ProductAccessPrincipal, snapshot_id: str) -> dict[str, Any]:
        self.require_scope(tenant, "knowledge:read")
        store = self.canonical_publication_store
        if store is None:
            raise HTTPException(status_code=404, detail={"code": "decision_graph_not_found"})
        from src.vorming.decision_graph_v1 import read_active_graph
        try:
            result = read_active_graph(store, self.immutable_source_store, snapshot_id)
        except (ValueError, CanonicalPublicationStoreError, G2SourceStoreError) as exc:
            raise ProductCorpusError("decision_graph_unavailable") from exc
        if result is None or any(
            not tenant.allows_document(o.get("document_id")) or not tenant.allows_topics((o.get("content") or {}).get("topic") or [])
            for o in result["objects"]
        ):
            raise HTTPException(status_code=404, detail={"code": "decision_graph_not_found"})
        # The public read carries source/route context, not reviewer identities.
        return {"api_version": API_VERSION, "snapshot_id": snapshot_id,
                "release_id": result["release_id"], "release_version": result["release_version"],
                "graph": result["graph"], "graph_hash": result["graph_hash"],
                "source_sha256": result["source_sha256"], "evidence": result["evidence"],
                "applicability": "not_evaluated", "generation_enabled": False,
                "objects": [{"object_id": o["object_id"], "object_version": o["object_version"],
                             "content": o["content"], "source": o["source"],
                             "result_bundle": (o.get("metadata") or {}).get("result_bundle"),
                             "source_fragments": o["provenance"]["source_fragments"]} for o in result["objects"]]}

    def knowledge(self, tenant: ProductAccessPrincipal, object_id: str) -> dict[str, Any]:
        self.require_scope(tenant, "knowledge:read")
        self.refresh()
        record = self.record_by_object.get(object_id)
        if not record:
            raise HTTPException(status_code=404, detail={"code": "knowledge_object_not_found"})
        md = record.get("metadata") or {}
        if not self._record_is_entitled(tenant, record):
            raise HTTPException(status_code=404, detail={"code": "knowledge_object_not_found"})
        blocked = serving_block_reason(record)
        if blocked:
            raise HTTPException(status_code=404, detail={"code": "knowledge_object_not_servable", "reason": blocked, "status": "abstain", "answerability": "insufficient_evidence", "abstain_sentence": sentence_for(blocked)})
        return knowledge_payload(record, object_id, API_VERSION, self.synthetic)

    def documents(self, tenant: ProductAccessPrincipal) -> list[dict[str, Any]]:
        self.require_scope(tenant, "documents:read")
        rows = self._tenant_records(tenant)
        grouped: dict[str, dict[str, Any]] = {}
        for r in rows:
            md = r.get("metadata") or {}
            did = md.get("document_id")
            if not did:
                continue
            bucket = grouped.setdefault(did, {"document_id": did, "title": md.get("source_title"), "version": md.get("source_version"), "source_url": md.get("source_url"), "published_at": md.get("published_at"), "knowledge_object_count": 0})
            bucket["knowledge_object_count"] += 1
        return sorted(grouped.values(), key=lambda x: x["document_id"])

    def updates(self, tenant: ProductAccessPrincipal) -> list[dict[str, Any]]:
        self.require_scope(tenant, "updates:read")
        rows = self._tenant_records(tenant)
        releases: dict[tuple[str, str], dict[str, Any]] = {}
        for r in rows:
            md = r.get("metadata") or {}
            rid, rv = md.get("release_id"), md.get("release_version")
            if not rid:
                continue
            key = (str(rid), str(rv or ""))
            bucket = releases.setdefault(key, {"release_id": rid, "release_version": rv, "published_at": md.get("published_at"), "documents": set(), "knowledge_object_count": 0})
            if md.get("document_id"):
                bucket["documents"].add(md["document_id"])
            bucket["knowledge_object_count"] += 1
        return sorted(({**x, "documents": sorted(x["documents"])} for x in releases.values()), key=lambda x: (x.get("published_at") or "", x["release_id"]), reverse=True)


def _default_real_store() -> PostgresCanonicalPublicationStore:
    store = PostgresCanonicalPublicationStore()
    store.verify_schema()
    return store


def create_product_app(
    mode: Literal["real", "fixture"] = "real",
    *,
    paths: ProductPaths | None = None,
    tenant_registry: TenantRegistry | None = None,
    api_access_store: Any | None = None,
    api_access_mode: Literal["legacy", "postgres"] | None = None,
    canonical_publication_store: Any | None = None,
    immutable_source_store: Any | None = None,
    usage_ledger: UsageLedger | None = None,
    rate_limiter: SlidingWindowRateLimiter | None = None,
    allow_fixture: bool = False,
) -> FastAPI:
    if mode == "fixture" and not allow_fixture:
        raise ValueError("fixture mode is disabled for Product API unless allow_fixture=True")
    p = paths or ProductPaths.defaults()
    selected_access_mode = str(api_access_mode or os.getenv("METIS_API_ACCESS_STORE", "legacy")).strip().lower()
    if selected_access_mode not in {"legacy", "postgres"}:
        raise ValueError("METIS_API_ACCESS_STORE must be legacy or postgres")
    if selected_access_mode == "postgres":
        # In PostgreSQL mode the legacy JSON registry is not read at all. This
        # prevents stale or malformed legacy state from becoming a hidden
        # availability dependency or fallback authority.
        registry = tenant_registry or TenantRegistry([])
        access_authenticator: Any = api_access_store or PostgresApiAccessStore()
        verify_access_schema = getattr(access_authenticator, "verify_schema", None)
        if callable(verify_access_schema):
            verify_access_schema()
    else:
        if api_access_store is not None:
            raise ValueError("api_access_store requires api_access_mode='postgres'")
        registry = tenant_registry or TenantRegistry.from_path(p.tenant_config)
        access_authenticator = registry
    store = canonical_publication_store
    source_store = immutable_source_store
    if mode == "real":
        if store is None:
            store = _default_real_store()
        if source_store is None and canonical_publication_store is None:
            source_store = AzureBlobSourceStore()
    state = ProductState(mode, p, registry, access_authenticator=access_authenticator, canonical_publication_store=store, immutable_source_store=source_store, usage_ledger=usage_ledger, rate_limiter=rate_limiter)
    app = FastAPI(
        title="V&VN Data Services API",
        version=SERVICE_VERSION,
        description=(
            "Machine-to-machine access to published V&VN knowledge. "
            "This API does not generate clinical answers. "
            "The /v1 major contract is stable independently of knowledge and release versions."
        ),
        contact={"name": "V&VN Data Services"},
    )
    app.state.product = state

    def product_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
            contact=app.contact,
        )
        schema["x-metis-api-version"] = API_VERSION
        request_id_parameter = {
            "name": "X-Request-ID",
            "in": "header",
            "required": False,
            "description": (
                "Optional consumer correlation id. Metis echoes it in the response; "
                "otherwise Metis generates one."
            ),
            "schema": {"type": "string"},
        }
        common_headers = {
            "X-Request-ID": {
                "description": "Correlation id for this Product API request.",
                "schema": {"type": "string"},
            },
            "X-VVN-API-Version": {
                "description": "Stable Product API major contract version.",
                "schema": {"type": "string", "example": API_VERSION},
            },
        }
        for path, path_item in (schema.get("paths") or {}).items():
            if not str(path).startswith("/v1/"):
                continue
            for method, operation in path_item.items():
                if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                    continue
                params = operation.setdefault("parameters", [])
                if not any(
                    item.get("in") == "header" and item.get("name") == "X-Request-ID"
                    for item in params
                ):
                    params.append(dict(request_id_parameter))
                for response in (operation.get("responses") or {}).values():
                    headers = response.setdefault("headers", {})
                    for name, definition in common_headers.items():
                        headers.setdefault(name, dict(definition))
        app.openapi_schema = schema
        return schema

    app.openapi = product_openapi
    bearer = HTTPBearer(auto_error=False, scheme_name="VVNApiKeyBearer", description="Tenant API key as Bearer token")

    def presented_credential(credentials: HTTPAuthorizationCredentials | None = Security(bearer), header_credential: str | None = Header(default=None, alias="X-API-Key", include_in_schema=False)) -> str | None:
        authorization = f"Bearer {credentials.credentials}" if credentials else None
        return _read_presented_credential(authorization, header_credential)

    def current_tenant(credential: str | None = Depends(presented_credential)) -> ProductAccessPrincipal:
        return state.auth(credential)

    def logged_response(*, request_id: str, tenant: ProductAccessPrincipal, endpoint: str, started: float, status_code: int, behavior: str | None = None, query: str | None = None, object_ids: list[str] | None = None, before_commit=None) -> None:
        state.ledger.record(request_id=request_id, tenant_id=tenant.tenant_id, endpoint=endpoint, status_code=status_code, behavior=behavior, result_count=len(object_ids or []), query=query, result_object_ids=object_ids, latency_ms=(time.perf_counter() - started) * 1000.0, synthetic_fixture=state.synthetic, before_commit=before_commit)

    def deliver(view: ProductState, tenant: ProductAccessPrincipal, credential: str,
                payload: dict[str, Any], **usage) -> JSONResponse:
        response = JSONResponse(jsonable_encoder(payload), headers={"Cache-Control": "no-store"})
        if not view.synthetic:
            view._verify_delivery(tenant, credential)
            usage["before_commit"] = partial(view._confirm_active, tenant, credential)
        logged_response(tenant=tenant, status_code=200, **usage)
        if not view.synthetic and not view._delivery_confirmed:
            raise HTTPException(503, detail={"code": "publication_authority_unavailable"})
        return response

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        response: Response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-VVN-API-Version"] = API_VERSION
        return response

    from src.request_diagnostics_v1 import deployed_commit as _deployed_commit

    @app.get("/v1/health", response_model=None, responses=_product_responses(HealthResponse))
    def health() -> dict[str, Any]:
        view = state.for_request()
        view.refresh()
        return {"status": "ok", "api_version": API_VERSION, "service_version": SERVICE_VERSION, "mode": state.mode, "synthetic_fixture": state.synthetic, "published_retrieval_records": len(view.records) if state.synthetic else None, "published_corpus_ready": bool(view.records), "corpus_reload_policy": "postgres_active_registry_plus_blob_readback" if state.mode == "real" else "reload_fixture_on_file_change", "published_corpus_authority": "postgres+azure_blob" if state.mode == "real" else "fixture_jsonl", "generation_enabled": False, "deployed_commit": _deployed_commit() or "not_recorded"}

    @app.post(
        "/v1/retrieve",
        response_model=None,
        responses=_product_responses(RetrieveResponse, 400, 401, 403, 429, 503),
        openapi_extra={"x-metis-required-scope": "retrieve"},
    )
    def retrieve(req: RetrieveRequest, request: Request, tenant: ProductAccessPrincipal = Depends(current_tenant),
            credential: str = Depends(presented_credential)) -> JSONResponse:
        started = time.perf_counter()
        view = state.for_request()
        request_id = request.state.request_id
        result = view.retrieve(tenant, req)
        result.update(request_id=request_id, tenant_id=tenant.tenant_id)
        return deliver(view, tenant, credential, result, request_id=request_id, endpoint="/v1/retrieve",
                       started=started, behavior=result["status"], query=req.query,
                       object_ids=[x["knowledge_object_id"] for x in result["results"]])

    @app.post("/v1/publication-references/check", response_model=ReferenceCheckResponse,
              responses=_product_responses(ReferenceCheckResponse, 401, 403, 429, 503),
              openapi_extra={"x-metis-required-scope": CHECK_SCOPE})
    def check_references(batch: ReferenceBatch, request: Request, response: Response,
                         tenant: ProductAccessPrincipal = Depends(current_tenant),
                         credential: str | None = Depends(presented_credential)):
        started = time.perf_counter()
        result = state.check_references(tenant, credential, batch, request.state.request_id)
        response.headers["Cache-Control"] = "no-store"
        logged_response(request_id=request.state.request_id, tenant=tenant,
                        endpoint="/v1/publication-references/check", started=started, status_code=200)
        return result

    @app.get("/v1/decision-graphs/{snapshot_id}", response_model=None,
             responses=_product_responses(DecisionGraphResponse, 401, 403, 404, 429, 503),
             openapi_extra={"x-metis-required-scope": "knowledge:read"})
    def decision_graph(snapshot_id: str, request: Request, tenant: ProductAccessPrincipal = Depends(current_tenant),
            credential: str = Depends(presented_credential)) -> JSONResponse:
        started = time.perf_counter()
        view = state.for_request()
        request_id = request.state.request_id
        if not view.synthetic:
            view._active_rows = deepcopy(view._active_publications())
        result = view.decision_graph(tenant, snapshot_id)
        if not view.synthetic:
            view._graph = deepcopy(result)
        result["request_id"] = request_id
        return deliver(view, tenant, credential, result, request_id=request_id,
                       endpoint="/v1/decision-graphs/{snapshot_id}", started=started, behavior="read",
                       object_ids=[o["object_id"] for o in result["objects"]])

    @app.get(
        "/v1/knowledge/{object_id}",
        response_model=None,
        responses=_product_responses(KnowledgeResponse, 401, 403, 404, 429, 503),
        openapi_extra={"x-metis-required-scope": "knowledge:read"},
    )
    def knowledge(object_id: str, request: Request, tenant: ProductAccessPrincipal = Depends(current_tenant),
            credential: str = Depends(presented_credential)) -> JSONResponse:
        started = time.perf_counter()
        view = state.for_request()
        request_id = request.state.request_id
        result = view.knowledge(tenant, object_id)
        result["request_id"] = request_id
        return deliver(view, tenant, credential, result, request_id=request_id, endpoint="/v1/knowledge/{id}",
                       started=started, behavior="read", object_ids=[object_id])

    @app.get(
        "/v1/documents",
        response_model=None,
        responses=_product_responses(DocumentsResponse, 401, 403, 429, 503),
        openapi_extra={"x-metis-required-scope": "documents:read"},
    )
    def documents(request: Request, tenant: ProductAccessPrincipal = Depends(current_tenant),
            credential: str = Depends(presented_credential)) -> JSONResponse:
        started = time.perf_counter()
        view = state.for_request()
        request_id = request.state.request_id
        result = {"api_version": API_VERSION, "request_id": request_id, "tenant_id": tenant.tenant_id,
                  "documents": view.documents(tenant)}
        return deliver(view, tenant, credential, result, request_id=request_id,
                       endpoint="/v1/documents", started=started, behavior="read")

    @app.get(
        "/v1/documents/{document_id}",
        response_model=None,
        responses=_product_responses(DocumentResponse, 401, 403, 404, 429, 503),
        openapi_extra={"x-metis-required-scope": "documents:read"},
    )
    def document(document_id: str, request: Request, tenant: ProductAccessPrincipal = Depends(current_tenant),
            credential: str = Depends(presented_credential)) -> JSONResponse:
        started = time.perf_counter()
        view = state.for_request()
        request_id = request.state.request_id
        docs = [d for d in view.documents(tenant) if d["document_id"] == document_id]
        if not docs:
            raise HTTPException(status_code=404, detail={"code": "document_not_found"})
        result = {"api_version": API_VERSION, "request_id": request_id, "tenant_id": tenant.tenant_id, **docs[0]}
        return deliver(view, tenant, credential, result, request_id=request_id,
                       endpoint="/v1/documents/{id}", started=started, behavior="read")

    @app.get(
        "/v1/updates",
        response_model=None,
        responses=_product_responses(UpdatesResponse, 401, 403, 429, 503),
        openapi_extra={"x-metis-required-scope": "updates:read"},
    )
    def updates(request: Request, tenant: ProductAccessPrincipal = Depends(current_tenant),
            credential: str = Depends(presented_credential)) -> JSONResponse:
        started = time.perf_counter()
        view = state.for_request()
        request_id = request.state.request_id
        result = {"api_version": API_VERSION, "request_id": request_id, "tenant_id": tenant.tenant_id,
                  "updates": view.updates(tenant)}
        return deliver(view, tenant, credential, result, request_id=request_id,
                       endpoint="/v1/updates", started=started, behavior="read")

    @app.get(
        "/v1/usage",
        response_model=None,
        responses=_product_responses(UsageResponse, 401, 403, 429, 503),
        openapi_extra={"x-metis-required-scope": "usage:read"},
    )
    def usage(request: Request, tenant: ProductAccessPrincipal = Depends(current_tenant)) -> dict[str, Any]:
        started = time.perf_counter(); state.require_scope(tenant, "usage:read"); summary = state.ledger.summary(tenant.tenant_id); logged_response(request_id=request.state.request_id, tenant=tenant, endpoint="/v1/usage", started=started, status_code=200, behavior="read", object_ids=[]); return {"api_version": API_VERSION, "request_id": request.state.request_id, **summary}

    return app
