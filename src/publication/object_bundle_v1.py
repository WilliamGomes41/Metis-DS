"""One publisher decision over independently managed knowledge-object releases."""
from datetime import datetime, timezone
from graphlib import CycleError, TopologicalSorter
from uuid import UUID, uuid4, uuid5

from psycopg import Error as PostgresError

from src.integrity_kernel import compute_canonical_object_hash
from src.operations_console_v1 import ConsoleError
from src.publication import object_release_v1 as objects
from src.publication.canonical_publication_postgres_v1 import CanonicalPublicationStoreError
from src.publication.publication_evidence_v1 import MAX_ITEMS
from src.publication.publication_readiness_v1 import PublicationReadinessMixin
from src.vorming.knowledge_materialisation_v1 import source_reconstruction_scope
from src.workflows.workflow_transaction_v1 import workflow_transaction

_MEMBER_FIELDS = ("object_id", "object_version", "content_hash", "package_hash")
_BUNDLE_FIELDS = {"confirmation_id", "snapshot_id", "working_revision_id", "channel", "members"}


class BundleMemberError(ConsoleError):
    def __init__(self, object_id: str, code: str):
        super().__init__(code)
        self.object_id = object_id


def _identifier(value):
    return isinstance(value, str) and 0 < len(value) <= 160


def _require_enabled(console):
    if not getattr(console, "object_release_sources", None):
        raise ConsoleError("object_release_disabled")


def _member_ids(object_ids):
    if (not isinstance(object_ids, list) or not 1 <= len(object_ids) <= MAX_ITEMS
            or not all(_identifier(oid) for oid in object_ids) or len(set(object_ids)) != len(object_ids)):
        raise ConsoleError("object_bundle_selection_invalid")
    return sorted(object_ids)


def _identity(selection, channel):
    if (not isinstance(selection, dict) or selection.keys() != _BUNDLE_FIELDS
            or any(not _identifier(selection[key]) for key in _BUNDLE_FIELDS - {"members"})
            or selection["channel"] != channel):
        raise ConsoleError("object_bundle_selection_invalid")
    members = selection["members"]
    if (not isinstance(members, list) or not 1 <= len(members) <= MAX_ITEMS
            or any(not isinstance(member, dict) or set(member) != set(_MEMBER_FIELDS)
                   or not all(_identifier(value) for value in member.values())
                   or not objects._HEX.fullmatch(member["content_hash"])
                   or not objects._HEX.fullmatch(member["package_hash"]) for member in members)):
        raise ConsoleError("object_bundle_selection_invalid")
    if _member_ids([member["object_id"] for member in members]) != [member["object_id"] for member in members]:
        raise ConsoleError("object_bundle_selection_invalid")
    try:
        identity = UUID(selection["confirmation_id"])
    except ValueError as exc:
        raise ConsoleError("object_bundle_selection_invalid") from exc
    if identity.version != 4 or str(identity) != selection["confirmation_id"]:
        raise ConsoleError("object_bundle_selection_invalid")
    return identity


@source_reconstruction_scope(reuse_existing=True)
def _prepare(console, snapshot_id, object_ids, identity, *, expected=None):
    store = console.canonical_publication_store
    inputs = PublicationReadinessMixin._publication_readiness_inputs(console, snapshot_id)
    env = inputs["envelope"]
    known = {obj["object_id"]: obj for obj in inputs["objects"]}
    channel = console.object_release_channel
    if expected and expected["working_revision_id"] != env.get("working_revision_id"):
        raise ConsoleError("object_release_selection_changed")
    prior = {row["object_id"]: row for row in expected["members"]} if expected else {}
    conflicts = store.object_release_conflicts(object_ids)
    selected_versions = {}
    for oid in object_ids:
        obj = known.get(oid)
        if not obj:
            raise BundleMemberError(oid, "object_release_package_incomplete")
        if oid in conflicts:
            raise BundleMemberError(oid, "canonical_object_release_already_exists")
        if expected and (obj["object_version"] != prior[oid]["object_version"]
                         or compute_canonical_object_hash(obj) != prior[oid]["content_hash"]):
            raise BundleMemberError(oid, "object_release_selection_changed")
        selected_versions[oid] = obj["object_version"]
    graph = TopologicalSorter({
        oid: sorted(target for target, version in objects._dependency_selectors(known[oid])
                    if selected_versions.get(target) == version)
        for oid in object_ids
    })
    try:
        order = tuple(graph.static_order())
    except CycleError as exc:
        raise BundleMemberError(exc.args[1][0], "object_release_projection_failed") from exc

    prepared, planned = {}, {}
    for oid in order:
        try:
            _, obj, package, _ = objects._prepare(console, snapshot_id, oid, inputs=inputs, planned=planned)
        except ConsoleError as exc:
            raise BundleMemberError(oid, exc.code) from exc
        except CanonicalPublicationStoreError as exc:
            raise BundleMemberError(oid, str(exc)) from exc
        member_identity = uuid5(identity, oid)
        release_id = "release-ko-" + member_identity.hex
        release_version = f"{env['version']}-ko-{member_identity.hex}"
        selection = {**objects._selection(env, obj, package, channel=channel),
                     "confirmation_id": str(member_identity)}
        item = {key: selection[key] for key in _MEMBER_FIELDS}
        if expected and item != prior[oid]:
            raise BundleMemberError(oid, "object_release_selection_changed")
        prepared[oid] = {"object": obj, "item": item, "selection": selection, "package": package,
                         "release_id": release_id, "release_version": release_version}
        planned[(oid, obj["object_version"])] = {
            "binding": {"object_id": oid, "object_version": obj["object_version"], "release_id": release_id,
                        "content_hash": item["content_hash"], "source_checksum": env["sha256"],
                        "snapshot_id": snapshot_id},
            "envelope": {"knowledge_object": obj, "publication": {
                "release_id": release_id, "release_version": release_version,
                "published_at": "2000-01-01T00:00:00+00:00",
            }},
        }
    selection = {"confirmation_id": str(identity), "snapshot_id": snapshot_id,
                 "working_revision_id": env["working_revision_id"], "channel": channel,
                 "members": [prepared[oid]["item"] for oid in object_ids]}
    return env, selection, prepared


def preview(console, *, actor_id, snapshot_id, object_ids):
    _require_enabled(console)
    console._require_role(actor_id, "publisher", current=True)
    identity = uuid4()
    try:
        env, selection, prepared = _prepare(console, snapshot_id, _member_ids(object_ids), identity)
    except CanonicalPublicationStoreError as exc:
        raise ConsoleError(str(exc)) from exc
    return {"selection": selection, "title": env["title"], "source_version": env["version"],
            "items": [{**row["item"], "text": row["object"]["content"]["clean_text"],
                       "dependencies": row["package"]["dependencies"]}
                      for row in prepared.values()]}


def publish(console, *, actor_id, selection):
    _require_enabled(console)
    identity = _identity(selection, console.object_release_channel)
    snapshot_id = selection["snapshot_id"]
    object_ids = [member["object_id"] for member in selection["members"]]
    bundle_id = "bundle-ko-" + identity.hex
    evidence = {**selection, "actor_id": actor_id}
    store, reviews = console.canonical_publication_store, console.workflow_review_store
    try:
        with console._store_write_lock(), workflow_transaction(reviews) as con:
            reviews._lock_authorizations(con)
            account = console._require_role(actor_id, "publisher", current=True, key_share=True)
            con.execute("SELECT pg_advisory_xact_lock(2110024, hashtext(%s))", (bundle_id,))
            existing = store.object_bundle_receipt(bundle_id, connection=con)
            if existing:
                if existing["selection"] != evidence:
                    raise ConsoleError("canonical_confirmation_conflict")
                return bundle_id
            row = con.execute(
                "SELECT snapshot_id FROM workflow.documents WHERE snapshot_id=%s FOR UPDATE", (snapshot_id,),
            ).fetchone()
            if not row:
                raise ConsoleError("object_release_selection_changed")
            console._reload_store_locked()
            env, _, prepared = _prepare(console, snapshot_id, object_ids, identity, expected=selection)
            published_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
            for oid, member in prepared.items():
                try:
                    store.persist_published_release(
                        logical_document_id=env["logical_document_id"],
                        working_revision_id=env["working_revision_id"], snapshot_id=snapshot_id,
                        release_id=member["release_id"], release_version=member["release_version"],
                        release_owner=account["username"], objects=[member["object"]], published_at=published_at,
                        source_sha256=env["sha256"], source_locator=env["immutable_storage_locator"],
                        connection=con,
                        object_release={"selection": {**member["selection"], "actor_id": actor_id},
                                        "package": member["package"], "object_lineage_id": oid,
                                        "bundle_id": bundle_id},
                    )
                except CanonicalPublicationStoreError as exc:
                    raise BundleMemberError(oid, str(exc)) from exc
            store.record_object_bundle(con, bundle_id=bundle_id, actor=account["username"],
                                       published_at=published_at, details={
                                           "selection": evidence, "source_sha256": env["sha256"],
                                           "releases": {oid: prepared[oid]["release_id"] for oid in object_ids},
                                       })
    except CanonicalPublicationStoreError as exc:
        raise ConsoleError(str(exc)) from exc
    except PostgresError as exc:
        raise ConsoleError("canonical_postgres_write_failed") from exc
    return bundle_id
