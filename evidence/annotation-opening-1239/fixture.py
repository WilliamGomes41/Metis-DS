from src.vorming import (
    confirmed_document_structure_v1 as structure,
)
from src.vorming import (
    human_annotation_build_v1 as build,
)
from src.vorming import (
    human_annotation_v1 as annotations,
)
from src.vorming.source_bound_fields_v3 import FIELDS
from src.vorming.worker_handover_v1 import native_attempt
from tests.test_human_annotation_build_postgres import closing, open_document_check
from tests.test_human_annotation_postgres import anchor, command

TARGET = "Volg de proef"
START = "Volg"
BUSY_SIZE = 3200


def make_source(sections, paragraphs, *, target=False):
    items = ["<html><body>"]
    for section in range(sections):
        items.append(f"<h2>Hoofdstuk {section + 1}</h2>")
        for row in range(paragraphs):
            index = section * paragraphs + row
            line = f"De kwetsbare huid verklaart de pijn bij groep {index:04d}."
            if target and index == 0:
                line = TARGET + " 👩🏽‍⚕️ van begin tot eind met dezelfde bronpositie."
            if target:
                line += (
                    " Dit is synthetische brontekst voor een reproduceerbare browserproef."
                    * 5
                )
            items.append("<p>" + line + "</p>")
    items.append("</body></html>")
    return "".join(items).encode()


def receive(c, owner, peer, bytes_, name):
    return c.receive_source(
        actor_id=owner,
        filename="proef.html",
        content_type="text/html",
        data=bytes_,
        ingest_kind="new",
        title=name,
        version="1.0",
        date="2026-11-08",
        live_url="",
        class_="richtlijn",
        family="synthetische proef",
        named_reviewers=[peer],
    )["snapshot_id"]


def form(c, sid, actor, *, target):
    scope = {"actor_id": actor, "snapshot_id": sid}
    view = annotations.prepare(c, **scope, expected_revision=c.objects_revision(sid))
    headers = structure.proposed(view["blocks"])
    structure.confirm(
        c, **scope, extraction_hash=view["extraction_hash"], entries=headers
    )
    saved = []
    for index in (1, 254, 511) if target else (0, 1, 2):
        core = anchor(view, f"groep {index:04d}.")
        fields = {k: {"span": None, "missing_reason": "not_applicable"} for k in FIELDS}
        for field, word in [
            ("subject_span", "De kwetsbare huid"),
            ("predicate_span", "verklaart"),
            ("supported_object", "de pijn"),
        ]:
            start = core["quote"].index(word)
            fields[field] = {
                "span": {
                    "block_id": core["block_id"],
                    "start": start,
                    "end": start + len(word),
                },
                "quote": word,
                "missing_reason": None,
            }
        fields.update(type_evidence_spans={"core": True}, support_span={"core": True})
        req = command(view, ranges=[core], status="ready")
        req["selection"].update(
            object_type="explanation",
            evidence_not_applicable=True,
            field_evidence=fields,
        )
        result = annotations.save(c, actor_id=actor, **req)
        view["generation"] = result["generation"]
        saved.append({"id": req["annotation_id"], "block": core["block_id"]})
    objects = 0
    if not target:
        open_document_check(c, actor, sid)
        receipt = build.finalize(
            c, actor_id=actor, **closing(build.overview(c, **scope))
        )
        c.execute_source_selection(
            **scope, attempt=native_attempt(c, sid, receipt["attempt_id"])
        )
        objects = len(c.snapshot_objects(sid))
        assert objects >= len(saved)
    if target:
        import hashlib

        spot = anchor(view, TARGET, end=len(START))
        assert spot["quote"] == START
        return {
            "saved": saved,
            "anchor": spot["block_id"],
            "begin": spot["start"],
            "end": spot["end"],
            "quote_hash": hashlib.sha256(spot["quote"].encode()).hexdigest(),
            "blocks": len(view["blocks"]),
            "sections": len(headers),
            "objects": objects,
            "extraction_hash": view["extraction_hash"],
        }
    return objects
