"""Synthetic MET-349 cases in the production console, including pre-MET-314 input."""

import os

from src.vorming import human_annotation_v1 as annotation
from tests.browser_postgres_support import browser_application
from tests.test_annotation_document_context_build import card, span
from tests.test_annotation_sharing_postgres import (
    CONDITION,
    EXCEPTION,
    WHY,
    action,
    prepare_document,
)
from tests.test_human_annotation_build_postgres import open_document_check
from tests.test_human_annotation_postgres import anchor, command, prior_guideline_card

app = browser_application("guideline-selection")
console = app.state.operations_kernel
long = "Controleer bij iedere observatie de kleur en de temperatuur van de huid en noteer de uitkomst."
end = "Bespreek veranderingen met de patiënt."
statements = [f"Observeer de huid op dag {i:02}." for i in range(43)]
statements[0] = long
statements[2] = "Observatieperiode is een tijdvak voor onderzoek."
statements[3] = "De huid jeukt mogelijk."
boundary = "Uitsluitend de eerste drie dagen."
_, scope, view = prepare_document(
    lambda **_: console,
    None,
    [
        long,
        end,
        *statements[1:],
        CONDITION,
        EXCEPTION,
        WHY,
        boundary,
        "Losse tekst.",
        "Teruggenomen tekst.",
    ],
)
actor = scope["actor_id"]
ids = {}
# Write the first two in source order for sharing, then deliberately reverse the remaining pages.
for index in [0, 1, *range(42, 1, -1), 43]:
    core = anchor(view, statements[index] if index < 43 else "Teruggenomen tekst.")
    request = command(view, ranges=[core])
    selection = request["selection"]
    ids[index] = request["annotation_id"]
    if index == 0:
        request = card(view, long, None, {})
        ids[index] = request["annotation_id"]
        selection = request["selection"]
        selection["ranges"] += [
            anchor(view, end),
            dict(anchor(view, CONDITION, role="condition"), tasks=["K04"]),
            dict(
                anchor(view, WHY, role="evidence", function="explains"), tasks=["K08"]
            ),
        ]
        selection["field_evidence"]["condition_span"] = {
            "span": span(selection["ranges"][2]),
            "quote": CONDITION,
            "missing_reason": None,
        }
    elif index == 1:
        selection["ranges"].append(
            dict(anchor(view, EXCEPTION, role="exception"), tasks=["K05"])
        )
    elif index == 2:
        selection["object_type"] = "definition"
        selection["ranges"].append(
            dict(anchor(view, boundary, role="condition"), tasks=["K11"])
        )
    elif index in (3, 41):
        selection["object_type"] = "factual_finding"
    elif index == 39:
        selection.update(object_type=None, pending_range=core, ranges=[])
    elif index == 40:
        selection["object_type"] = "explanation"
    elif index == 43:
        selection["status"] = "withdrawn"
    if index in (39, 40):
        receipt = prior_guideline_card(console, actor, request)
    else:
        receipt = annotation.save(console, actor_id=actor, **request)
    view["generation"] = receipt["generation"]

if os.environ.get("METIS_TEST_OVERVIEW"):
    from src.vorming import confirmed_document_structure_v1 as structure
    structure.confirm(console, **scope, extraction_hash=view["extraction_hash"], entries=structure.proposed(view["blocks"]))
    # Edit the very last card after all other cards have been saved.
    request = card(view, statements[42], None, {})
    request.update(annotation_id=ids[42], expected_revision=1)
    request["selection"]["status"] = "draft"
    annotation.save(console, actor_id=actor, **request)
else:
    annotation.share(console, actor_id=actor, request=action(console, scope))
    open_document_check(console, actor, scope["snapshot_id"])


@app.get("/browser-manifest")
def manifest():
    return {
        "document": scope["snapshot_id"],
        "ids": ids,
        "statements": [long + " " + end, *statements[1:]],
        "condition": CONDITION,
        "exception": EXCEPTION,
        "why": WHY,
        "boundary": boundary,
    }
