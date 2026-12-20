"""Richtlijnselectie met gedeelde context, versieconflicten en herstel.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from uuid import uuid4

import pytest
from starlette.testclient import TestClient

from src.vorming import annotation_editor_read_v1 as reader
from src.vorming import human_annotation_build_v1 as build
from src.vorming import human_annotation_v1 as annotations
from tests.production_support import restart_production
from tests.test_annotation_sharing_postgres import (
    action,
    card,
    history,
    prepare_document,
    role,
)
from tests.test_annotation_sharing_postgres import guideline as guideline  # noqa: PLC0414 - pytest fixture
from tests.test_human_annotation_build_postgres import (
    closing,
    open_document_check,
    saved_source,
)
from tests.test_human_annotation_postgres import anchor, command, source
from tests.test_human_annotation_review_postgres import execute_build, save_second_claim


def test_selection_pages_keep_source_positions_and_exact_ranges(
    production_console, tmp_path
):
    console, actor, _, sid, view, _ = source(production_console, tmp_path)
    later = command(view, ranges=[anchor(view, "Onderzoek")])
    first = annotations.save(console, actor_id=actor, **later)
    earlier = command(
        view,
        ranges=[
            anchor(view, "Controleer"),
            anchor(view, "Gelijke"),
            anchor(view, "Alleen", role="condition"),
        ],
    )
    earlier["expected_generation"] = first["generation"]
    last = annotations.save(console, actor_id=actor, **earlier)
    resumed = restart_production(console)

    def page(offset):
        return reader.cards(
            resumed,
            actor_id=actor,
            snapshot_id=sid,
            selection=True,
            offset=offset,
            limit=1,
        )

    a, b = page(0), page(1)
    assert a["total"] == b["total"] == 2
    assert a["basis"] == b["basis"]
    assert a["basis"]["generation"] == last["generation"]
    rows = sorted(a["entries"] + b["entries"], key=lambda row: row["source_order"])
    assert [row["annotation_id"] for row in rows] == [
        earlier["annotation_id"],
        later["annotation_id"],
    ]
    assert rows[0]["selection"]["object_type"] == "recommendation"
    assert [(r["role"], r["quote"]) for r in rows[0]["selection"]["ranges"]] == [
        (r["role"], r["quote"]) for r in earlier["selection"]["ranges"]
    ]
    assert "excerpt" not in rows[0]
    assert page(2)["entries"] == []
    restored = annotations.overview(
        restart_production(resumed), actor_id=actor, snapshot_id=sid
    )
    assert restored["generation"] == last["generation"]
    assert [entry["revision"] for entry in restored["entries"]] == [1, 1]


def test_selection_does_not_use_truncated_card_excerpts(production_console, tmp_path):
    text = (
        "Een lange uitspraak met herkenbare woorden. " * 4 + "Einde van de uitspraak."
    )
    console, actor, sid, _ = saved_source(
        production_console, tmp_path, heading=f"<p>{text}</p>", for_build=False
    )
    view = annotations.overview(console, actor_id=actor, snapshot_id=sid)
    long_card = command(
        view, ranges=[anchor(view, "Een lange"), anchor(view, "De kwetsbare", end=6)]
    )
    annotations.save(console, actor_id=actor, **long_card)
    page = reader.cards(console, actor_id=actor, snapshot_id=sid, selection=True)
    row = next(
        item
        for item in page["entries"]
        if item["annotation_id"] == long_card["annotation_id"]
    )
    assert [a["quote"] for a in row["selection"]["ranges"]] == [text, "De kwe"]
    assert all("excerpt" not in item for item in page["entries"])


def login(app, user="builder", password="human-build-secret"):
    client = TestClient(app, base_url="https://testserver")
    assert (
        client.post(
            "/login",
            data={"username": user, "password": password},
            follow_redirects=False,
        ).status_code
        == 303
    )
    return client


def withdraw(page, index):
    basis, row = page["basis"], page["entries"][index]
    return {
        "snapshot_id": basis["snapshot_id"],
        "command_id": str(uuid4()),
        "annotation_id": row["annotation_id"],
        "expected_revision": row["revision"],
        "expected_generation": basis["generation"],
        "extraction_hash": basis["extraction_hash"],
        "normalization": basis["normalization"],
        "expected_objects_revision": basis["objects_revision"],
        "selection": dict(row["selection"], status="withdrawn"),
    }


def attempts(console, sid):
    with console.workflow_document_store._connect() as con:
        return con.execute(
            "SELECT attempt_id FROM workflow.processing_attempts WHERE snapshot_id=%s",
            (sid,),
        ).fetchall()


def test_withdraw_only_selected_card(guideline, production_app):
    console, scope, _ = guideline
    actor, sid = scope["actor_id"], scope["snapshot_id"]
    annotations.share(console, actor_id=actor, request=action(console, scope))
    open_document_check(console, actor, sid)
    client = login(production_app(console), "annotator", "fixture-only")
    before = history(console, sid)
    page = reader.cards(console, **scope, selection=True)
    for remaining, index in [(2, 1), (1, 0), (0, 0)]:
        body = withdraw(page, index)
        response = client.post("/annotations/api", json=body)
        assert response.status_code == 200, response.text
        assert client.post("/annotations/api", json=body).json() == response.json()
        console = restart_production(console)
        after = reader.cards(console, **scope, selection=True)
        assert after["total"] == remaining
        assert (
            after["entries"] == page["entries"][:index] + page["entries"][index + 1 :]
        )
        assert after["basis"]["generation"] == page["basis"]["generation"] + 1
        if remaining == 2:
            assert role(after["entries"][0]["selection"], "condition")["shared"]
            assert history(console, sid)[:-1] == before
        page = after
    assert not build.overview(console, **scope)["can_finalize"]
    assert not attempts(console, sid)


def test_protect_bound_cards_and_read_only_access(
    production_console, production_app, tmp_path
):
    console, actor, sid, _ = saved_source(production_console, tmp_path)
    scope = {"actor_id": actor, "snapshot_id": sid}
    app = production_app(console)
    console.create_account(
        username="outside", password="outside-secret", roles=("reviewer",)
    )
    outsider = login(app, "outside", "outside-secret")
    before = annotations.overview(console, **scope)
    rejected = outsider.post(
        "/annotations/api",
        json=withdraw(reader.cards(console, **scope, selection=True), 0),
    )
    assert rejected.status_code == 403
    form = closing(build.overview(console, **scope))
    form["document"] = form.pop("snapshot_id")
    assert (
        outsider.post(
            "/annotations/finalize", data=form, follow_redirects=False
        ).status_code
        == 403
    )
    assert not attempts(console, sid)
    assert annotations.overview(restart_production(console), **scope) == before
    execute_build(console, actor, sid)
    page = reader.cards(console, **scope, selection=True)
    body = withdraw(page, 0)
    assert body["annotation_id"] in page["object_bindings"]
    refused = login(app).post("/annotations/api", json=body)
    assert (
        refused.status_code == 422
        and refused.json()["error"] == "annotation_replacement_required"
    )
    resumed = restart_production(console)
    assert reader.cards(resumed, **scope, selection=True) == page
    assert len(attempts(resumed, sid)) == 1


def test_preserve_newer_revision_on_conflict(
    production_console, production_app, tmp_path
):
    console, actor, sid, _ = saved_source(
        production_console, tmp_path, context_function="supported_by", for_build=False
    )
    save_second_claim(console, actor, sid)
    open_document_check(console, actor, sid)
    scope = {"actor_id": actor, "snapshot_id": sid}
    app = production_app(console)
    first, second = login(app), login(app)
    stale = withdraw(reader.cards(console, **scope, selection=True), 1)
    form = closing(build.overview(console, **scope))
    form["document"] = form.pop("snapshot_id")
    change = dict(
        stale,
        command_id=str(uuid4()),
        selection=dict(stale["selection"], status="draft"),
    )
    result = second.post("/annotations/api", json=change)
    assert result.status_code == 200, result.text
    latest = annotations.overview(console, **scope)
    assert latest["entries"][1]["revision"] == result.json()["revision"] == 2
    assert first.post("/annotations/api", json=stale).status_code == 409
    rejected = first.post("/annotations/finalize", data=form, follow_redirects=False)
    assert rejected.status_code == 409 and "Open de actuele selectie" in rejected.text
    resumed = restart_production(console)
    assert annotations.overview(resumed, **scope) == latest
    assert not attempts(resumed, sid)


def test_return_or_build_exact_selection_once(production_console, tmp_path):
    statements = [f"Controleer de huid op dag {i:02}." for i in range(41)]
    console, scope, view = prepare_document(production_console, tmp_path, statements)
    actor, sid = scope["actor_id"], scope["snapshot_id"]
    for statement in reversed(statements):
        result = annotations.save(
            console, actor_id=actor, **card(view, statement, None, {})
        )
        view["generation"] = result["generation"]
    open_document_check(console, actor, sid)
    pages = [reader.cards(console, **scope, selection=True, offset=n) for n in (0, 40)]
    selected = {
        row["annotation_id"]: row["revision"]
        for page in pages
        for row in page["entries"]
    }
    assert len(selected) == 41 and not attempts(console, sid)
    body = closing(build.overview(console, **scope))
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(
            lambda _: build.finalize(console, actor_id=actor, **body), range(2)
        )
    assert a == b
    resumed = restart_production(console)
    assert len(attempts(resumed, sid)) == 1
    with resumed.workflow_document_store._connect() as con:
        seal = con.execute(
            "SELECT payload FROM workflow.annotation_seals WHERE seal_id=%s",
            (a["seal_id"],),
        ).fetchone()["payload"]
        assert {
            row["annotation_id"]: row["revision"] for row in seal["entries"]
        } == selected


def test_keep_coverage_and_recovery_without_extra_page(
    tmp_path, monkeypatch, production_console, production_app
):
    from tests.test_annotation_document_check_postgres import (
        test_same_workspace_check_build_review_and_publication,
    )

    for scope in ("selection", "full"):
        with monkeypatch.context() as environment:
            test_same_workspace_check_build_review_and_publication(
                tmp_path / scope,
                environment,
                partial(production_console, isolated=True),
                production_app,
                scope,
            )


def test_preserve_history_review_and_other_profiles(
    production_console, production_app, tmp_path, monkeypatch
):
    from tests.test_rebuild_from_card_1064 import (
        test_named_reviewer_uses_documentcontrole_and_preserves_the_other_approval,
    )

    test_named_reviewer_uses_documentcontrole_and_preserves_the_other_approval(
        production_console,
        production_app,
        tmp_path / "history",
        monkeypatch,
        "v1",
        "annotation",
    )
    console, actor, _, sid, view, _ = source(
        production_console, tmp_path / "article", profile="artikel"
    )
    annotations.save(
        console, actor_id=actor, **command(view, ranges=[anchor(view, "Controleer")])
    )
    open_document_check(console, actor, sid)
    client = login(production_app(console), "annotator", "annotation-secret")
    response = client.get("/annotations", params={"document": sid, "overview": "true"})
    assert response.status_code == 200 and ">Documentcontrole</h2>" in response.text
    assert "selection_types" not in response.text
    assert (
        client.get(
            "/annotations/saved-cards", params={"document": sid, "selection": True}
        ).status_code
        == 409
    )


@pytest.fixture(scope="module")
def browser_selection(tmp_path_factory):
    from tests.test_browser_knowledge_context import (
        test_desktop_mobile_review_context_exact_revision_and_separate_paths,
    )

    # The suite shard uses Playwright's own Chromium. The browser job also
    # supplies an explicit executable for the other browser scenarios.
    if not (os.environ.get("METIS_BROWSER_EXECUTABLE") or os.environ.get("METIS_PLAYWRIGHT_MODULE")):
        pytest.skip("Requires the Chromium job")
    output = tmp_path_factory.mktemp("selection")
    test_desktop_mobile_review_context_exact_revision_and_separate_paths(
        output,
        "tests.browser_guideline_selection_fixture",
        "browser_guideline_selection_check.cjs",
    )
    return json.loads((output / "selection.json").read_text())


def test_show_all_selected_cards_in_source_order(browser_selection):
    observed = browser_selection
    assert observed["sourceOrder"] == observed["expected"]
    assert len(set(observed["sourceOrder"])) == 43
    first = observed["statements"][0]
    assert len(first) > 100 and first.endswith("Bespreek veranderingen met de patiënt.")
    assert not any(
        "Teruggenomen tekst" in s or "Losse tekst" in s for s in observed["statements"]
    )


def test_expand_multiple_cards_without_side_effects(browser_selection):
    assert (
        browser_selection["expanded"] == 2 and browser_selection["openAfterClose"] == 1
    )
    assert browser_selection["reads"] == []
    assert browser_selection["unchanged"] == browser_selection["generation"]


def test_read_type_specific_fields_and_shared_context(browser_selection):
    a, b, definition, finding = browser_selection["descriptions"]
    assert "Voorwaarde (gedeeld)" in a and "Voorwaarde (gedeeld)" in b
    assert "Uitzondering" in b and "Uitzondering" not in a
    assert "Afbakening" in definition and "Rationale" in a
    assert "De huid jeukt mogelijk." in finding
    assert "Voorwaarde" not in definition + finding


def test_edit_original_card_and_return_to_position(browser_selection):
    assert browser_selection["updated"].endswith(
        "Observeer de huid op dag 04. Losse tekst."
    )
    assert browser_selection["errors"] == []


def test_group_both_lists_by_ko_type_across_pages(browser_selection):
    assert browser_selection["headings"] == [
        "Aanbeveling (38)",
        "Begripsomschrijving (1)",
        "Kennisbevinding (2)",
        "Nog geen type (1)",
        "Toelichting (1)",
    ]


def test_grouping_preserves_work_and_tracks_card_changes(browser_selection):
    assert browser_selection["after"] == browser_selection["generation"] + 1
    assert browser_selection["remaining"] == 42
    assert browser_selection["savedHeadings"] == [
        "Aanbeveling (36)",
        "Begripsomschrijving (1)",
        "Kennisbevinding (3)",
        "Nog geen type (1)",
        "Toelichting (1)",
    ]
