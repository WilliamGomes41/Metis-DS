"""Contract tests for source-bound semantic passage proposals.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""

from inspect import signature

import pytest

from src.vorming.knowledge_materialisation_v1 import (
    materialise_knowledge_candidates,
    ordered_source_projection,
)
from src.vorming.semantic_passage_v1 import (
    SemanticPassageError,
    semantic_source_blocks,
    semantic_units_from_proposal,
    source_coverage_records,
)


def _fragment(fragment_id: str, text: str, *, section: str = "Behandeling") -> dict:
    return {
        "fragment_id": fragment_id,
        "raw_text": text,
        "clean_text": text,
        "section_path": [section],
    }


def _materialised(fragments: list[dict], **kwargs):
    decisions = semantic_units_from_proposal(fragments, **kwargs)
    return materialise_knowledge_candidates(
        decisions,
        document_id=kwargs["document_id"],
        fragments=fragments,
    )


def _projection(fragments: list[dict], **kwargs):
    decisions = semantic_units_from_proposal(fragments, **kwargs)
    candidates = materialise_knowledge_candidates(
        decisions,
        document_id=kwargs["document_id"],
        fragments=fragments,
    )
    coverage = source_coverage_records(fragments, **kwargs)
    return ordered_source_projection(candidates, decisions, coverage, fragments)


@pytest.mark.parametrize(("source_ids", "expected_ids", "expected_block"), [
    ([], ["f-1"], "semblock-28b969de6e54c9164e65"),
    (["f-2", "f-1"], ["f-2", "f-1"], "semblock-979a612d3b3e648d6853"),
    (["f-1", "f-2"], ["f-1", "f-2"], "semblock-eb3b3932472f68288c11"),
    ([None, "", 0, 17, "f-2", "f-2"], ["17", "f-2", "f-2", "f-1"],
     "semblock-5f9780443e2e15171acb"),
])
def test_existing_source_blocks_keep_their_identity(source_ids, expected_ids, expected_block):
    fragment = {**_fragment("f-1", "één"), "source_fragment_ids": source_ids}
    block, = semantic_source_blocks([fragment])
    assert block["source_fragment_ids"] == expected_ids
    assert block["block_id"] == expected_block


def test_semantic_proposal_reconstructs_only_selected_source_text() -> None:
    fragments = [
        _fragment(
            "frag-1",
            "Bespreek met de patiënt welke behandeling het beste past.",
        )
    ]
    blocks = semantic_source_blocks(fragments)
    text = blocks[0]["text"]

    units = _materialised(
        fragments,
        document_id="doc-1",
        proposal={
            "objects": [
                {
                    "spans": [
                        {
                            "block_id": blocks[0]["block_id"],
                            "start": 0,
                            "end": len(text),
                        }
                    ],
                    "proposed_object_type": "recommendation",
                }
            ]
        },
    )

    assert len(units) == 1
    assert units[0]["clean_text"] == text
    assert units[0]["source_fragment_ids"] == ["frag-1"]
    assert units[0]["proposed_object_type"] == "recommendation"
    assert units[0]["semantic_passage"]["source_bound"] is True


def test_model_authored_candidate_text_is_outside_the_contract() -> None:
    fragments = [_fragment("frag-1", "Bespreek de behandeling.")]
    block = semantic_source_blocks(fragments)[0]

    with pytest.raises(
        SemanticPassageError,
        match="semantic_object_contains_untrusted_fields",
    ):
        semantic_units_from_proposal(
            fragments,
            document_id="doc-1",
            proposal={
                "objects": [
                    {
                        "spans": [
                            {
                                "block_id": block["block_id"],
                                "start": 0,
                                "end": len(block["text"]),
                            }
                        ],
                        "proposed_object_type": "recommendation",
                        "candidate_text": "AI verzint deze tekst.",
                    }
                ]
            },
        )


def test_invalid_source_span_fails_closed() -> None:
    fragments = [_fragment("frag-1", "Bespreek de behandeling.")]
    block = semantic_source_blocks(fragments)[0]

    with pytest.raises(SemanticPassageError, match="semantic_span_bounds_invalid"):
        semantic_units_from_proposal(
            fragments,
            document_id="doc-1",
            proposal={
                "objects": [
                    {
                        "spans": [
                            {
                                "block_id": block["block_id"],
                                "start": 0,
                                "end": 9999,
                            }
                        ],
                        "proposed_object_type": "recommendation",
                    }
                ]
            },
        )


def test_unknown_source_block_fails_closed() -> None:
    fragments = [_fragment("frag-1", "Bespreek de behandeling.")]

    with pytest.raises(SemanticPassageError, match="semantic_span_unknown_block"):
        semantic_units_from_proposal(
            fragments,
            document_id="doc-1",
            proposal={
                "objects": [
                    {
                        "spans": [
                            {
                                "block_id": "semblock-does-not-exist",
                                "start": 0,
                                "end": 8,
                            }
                        ]
                    }
                ]
            },
        )


def test_abstain_creates_no_candidate() -> None:
    fragments = [_fragment("frag-1", "Een moeilijk interpreteerbare passage.")]
    proposal = {
        "objects": [],
        "abstain_reason": "insufficient_semantic_context",
    }

    decisions = semantic_units_from_proposal(
        fragments,
        document_id="doc-1",
        proposal=proposal,
    )
    coverage = source_coverage_records(
        fragments,
        document_id="doc-1",
        proposal=proposal,
    )

    assert decisions == []
    assert len(coverage) == 1
    assert coverage[0]["semantic_passage"]["selection_origin"] == "coverage_remainder"
    assert coverage[0]["review_track"] == "technical"
    assert "proposed_object_type" not in coverage[0]
    assert coverage[0]["object_id"].startswith("doc-1-semcov-")


def test_model_order_cannot_override_source_order() -> None:
    fragments = [
        _fragment("frag-1", "Eerste volledige passage."),
        _fragment("frag-2", "Tweede volledige passage."),
    ]
    blocks = semantic_source_blocks(fragments)

    units = _materialised(
        fragments,
        document_id="doc-1",
        proposal={
            "objects": [
                {
                    "spans": [
                        {
                            "block_id": blocks[1]["block_id"],
                            "start": 0,
                            "end": len(blocks[1]["text"]),
                        }
                    ]
                },
                {
                    "spans": [
                        {
                            "block_id": blocks[0]["block_id"],
                            "start": 0,
                            "end": len(blocks[0]["text"]),
                        }
                    ]
                },
            ]
        },
    )

    assert [unit["clean_text"] for unit in units] == [
        "Eerste volledige passage.",
        "Tweede volledige passage.",
    ]


def test_cross_section_merge_fails_closed() -> None:
    fragments = [
        _fragment("frag-1", "Eerste passage.", section="Diagnostiek"),
        _fragment("frag-2", "Tweede passage.", section="Behandeling"),
    ]
    blocks = semantic_source_blocks(fragments)

    with pytest.raises(SemanticPassageError, match="semantic_cross_section_merge"):
        semantic_units_from_proposal(
            fragments,
            document_id="doc-1",
            proposal={
                "objects": [
                    {
                        "spans": [
                            {
                                "block_id": blocks[0]["block_id"],
                                "start": 0,
                                "end": len(blocks[0]["text"]),
                            },
                            {
                                "block_id": blocks[1]["block_id"],
                                "start": 0,
                                "end": len(blocks[1]["text"]),
                            },
                        ]
                    }
                ]
            },
        )


def test_overlapping_spans_in_one_block_fail_closed() -> None:
    fragments = [_fragment("frag-1", "Bespreek samen de behandeling.")]
    block = semantic_source_blocks(fragments)[0]

    with pytest.raises(SemanticPassageError, match="semantic_span_overlap"):
        semantic_units_from_proposal(
            fragments,
            document_id="doc-1",
            proposal={
                "objects": [
                    {
                        "spans": [
                            {"block_id": block["block_id"], "start": 0, "end": 12},
                            {"block_id": block["block_id"], "start": 8, "end": 20},
                        ]
                    }
                ]
            },
        )


def test_invalid_proposed_type_fails_closed() -> None:
    fragments = [_fragment("frag-1", "Bespreek de behandeling.")]
    block = semantic_source_blocks(fragments)[0]

    with pytest.raises(SemanticPassageError, match="semantic_object_type_invalid"):
        semantic_units_from_proposal(
            fragments,
            document_id="doc-1",
            proposal={
                "objects": [
                    {
                        "spans": [
                            {
                                "block_id": block["block_id"],
                                "start": 0,
                                "end": len(block["text"]),
                            }
                        ],
                        "proposed_object_type": "diagnosis",
                    }
                ]
            },
        )


def test_unselected_source_block_remains_as_unclassified_coverage_passage() -> None:
    fragments = [
        _fragment("frag-a", "Gebruik behandeling X."),
        _fragment("frag-b", "Niet gebruiken bij patiënten met nierfalen."),
        _fragment("frag-c", "Controleer na vier weken."),
    ]
    blocks = semantic_source_blocks(fragments)

    units = _projection(
        fragments,
        document_id="doc-coverage",
        proposal={
            "objects": [
                {
                    "spans": [
                        {
                            "block_id": blocks[0]["block_id"],
                            "start": 0,
                            "end": len(blocks[0]["text"]),
                        }
                    ],
                    "proposed_object_type": "recommendation",
                },
                {
                    "spans": [
                        {
                            "block_id": blocks[2]["block_id"],
                            "start": 0,
                            "end": len(blocks[2]["text"]),
                        }
                    ],
                    "proposed_object_type": "recommendation",
                },
            ],
            "abstain_reason": None,
        },
    )

    assert [unit["clean_text"] for unit in units] == [
        "Gebruik behandeling X.",
        "Niet gebruiken bij patiënten met nierfalen.",
        "Controleer na vier weken.",
    ]
    omitted = units[1]
    assert omitted["object_type"] == "unclassified"
    assert "proposed_object_type" not in omitted
    assert omitted["source_fragment_ids"] == ["frag-b"]
    assert omitted["semantic_passage"]["source_bound"] is True


def test_selection_and_coverage_are_separate():
    assert "include_coverage" not in signature(semantic_units_from_proposal).parameters
    fragments = [_fragment("frag-1", "Vooraf. Gebruik behandeling X. Achteraf.")]
    block, = semantic_source_blocks(fragments)
    span = {"block_id": block["block_id"], "start": len("Vooraf. "), "end": len("Vooraf. Gebruik behandeling X.")}
    proposal = {"objects": [{"spans": [span], "proposed_object_type": "recommendation"}]}
    decision, = semantic_units_from_proposal(fragments, document_id="doc", proposal=proposal)
    coverage = source_coverage_records(fragments, document_id="doc", proposal=proposal)
    assert decision["decision_kind"] == "semantic_selection"
    assert decision["spans"] == [span]
    assert [row["clean_text"] for row in coverage] == ["Vooraf.", "Achteraf."]


def test_partial_source_selection_preserves_prefix_and_suffix_as_coverage() -> None:
    text = "Voorafgaande context. Gebruik behandeling X. Afrondende context."
    fragments = [_fragment("frag-1", text)]
    block = semantic_source_blocks(fragments)[0]
    selected = "Gebruik behandeling X."
    start = block["text"].index(selected)
    end = start + len(selected)

    units = _projection(
        fragments,
        document_id="doc-partial",
        proposal={
            "objects": [
                {
                    "spans": [
                        {
                            "block_id": block["block_id"],
                            "start": start,
                            "end": end,
                        }
                    ],
                    "proposed_object_type": "recommendation",
                }
            ],
            "abstain_reason": None,
        },
    )

    assert [unit["clean_text"] for unit in units] == [
        "Voorafgaande context.",
        "Gebruik behandeling X.",
        "Afrondende context.",
    ]
    assert "proposed_object_type" not in units[0]
    assert "proposed_object_type" not in units[2]


def test_full_source_selection_does_not_create_coverage_duplicate() -> None:
    fragments = [_fragment("frag-1", "Gebruik behandeling X.")]
    block = semantic_source_blocks(fragments)[0]

    units = _materialised(
        fragments,
        document_id="doc-full",
        proposal={
            "objects": [
                {
                    "spans": [
                        {
                            "block_id": block["block_id"],
                            "start": 0,
                            "end": len(block["text"]),
                        }
                    ],
                    "proposed_object_type": "recommendation",
                }
            ],
            "abstain_reason": None,
        },
    )

    assert len(units) == 1
    assert units[0]["clean_text"] == "Gebruik behandeling X."


def test_noncontiguous_spans_in_one_block_fail_closed() -> None:
    text = "Gebruik behandeling X. Niet gebruiken bij nierfalen. Controleer na vier weken."
    fragments = [_fragment("frag-1", text)]
    block = semantic_source_blocks(fragments)[0]
    first = "Gebruik behandeling X."
    third = "Controleer na vier weken."
    third_start = block["text"].index(third)

    with pytest.raises(SemanticPassageError, match="semantic_span_hidden_gap"):
        semantic_units_from_proposal(
            fragments,
            document_id="doc-gap",
            proposal={
                "objects": [
                    {
                        "spans": [
                            {
                                "block_id": block["block_id"],
                                "start": 0,
                                "end": len(first),
                            },
                            {
                                "block_id": block["block_id"],
                                "start": third_start,
                                "end": third_start + len(third),
                            },
                        ],
                        "proposed_object_type": "recommendation",
                    }
                ],
                "abstain_reason": None,
            },
        )


def test_skipping_source_block_in_one_candidate_fails_closed() -> None:
    fragments = [
        _fragment("frag-a", "Gebruik behandeling X."),
        _fragment("frag-b", "Niet gebruiken bij nierfalen."),
        _fragment("frag-c", "Controleer na vier weken."),
    ]
    blocks = semantic_source_blocks(fragments)

    with pytest.raises(SemanticPassageError, match="semantic_span_hidden_gap"):
        semantic_units_from_proposal(
            fragments,
            document_id="doc-block-gap",
            proposal={
                "objects": [
                    {
                        "spans": [
                            {
                                "block_id": blocks[0]["block_id"],
                                "start": 0,
                                "end": len(blocks[0]["text"]),
                            },
                            {
                                "block_id": blocks[2]["block_id"],
                                "start": 0,
                                "end": len(blocks[2]["text"]),
                            },
                        ],
                        "proposed_object_type": "recommendation",
                    }
                ],
                "abstain_reason": None,
            },
        )


def test_same_block_spans_separated_only_by_whitespace_are_allowed() -> None:
    text = "Gebruik behandeling X.   Controleer na vier weken."
    fragments = [_fragment("frag-1", text)]
    block = semantic_source_blocks(fragments)[0]
    first = "Gebruik behandeling X."
    second = "Controleer na vier weken."
    second_start = block["text"].index(second)

    units = _materialised(
        fragments,
        document_id="doc-whitespace",
        proposal={
            "objects": [
                {
                    "spans": [
                        {
                            "block_id": block["block_id"],
                            "start": 0,
                            "end": len(first),
                        },
                        {
                            "block_id": block["block_id"],
                            "start": second_start,
                            "end": second_start + len(second),
                        },
                    ],
                    "proposed_object_type": "recommendation",
                }
            ],
            "abstain_reason": None,
        },
    )

    assert [unit["clean_text"] for unit in units] == [
        "Gebruik behandeling X. Controleer na vier weken."
    ]


def test_full_adjacent_blocks_may_form_one_candidate() -> None:
    fragments = [
        _fragment("frag-a", "Gebruik behandeling X."),
        _fragment("frag-b", "Controleer na vier weken."),
    ]
    blocks = semantic_source_blocks(fragments)

    units = _materialised(
        fragments,
        document_id="doc-adjacent",
        proposal={
            "objects": [
                {
                    "spans": [
                        {
                            "block_id": blocks[0]["block_id"],
                            "start": 0,
                            "end": len(blocks[0]["text"]),
                        },
                        {
                            "block_id": blocks[1]["block_id"],
                            "start": 0,
                            "end": len(blocks[1]["text"]),
                        },
                    ],
                    "proposed_object_type": "recommendation",
                }
            ],
            "abstain_reason": None,
        },
    )

    assert [unit["clean_text"] for unit in units] == [
        "Gebruik behandeling X. Controleer na vier weken."
    ]


def test_empty_extracted_fragment_does_not_create_a_false_hidden_gap() -> None:
    fragments = [
        _fragment("frag-a", "Gebruik behandeling X."),
        _fragment("frag-empty", ""),
        _fragment("frag-b", "Controleer na vier weken."),
    ]
    blocks = semantic_source_blocks(fragments)
    assert len(blocks) == 2

    units = _materialised(
        fragments,
        document_id="doc-empty-gap",
        proposal={
            "objects": [
                {
                    "spans": [
                        {
                            "block_id": blocks[0]["block_id"],
                            "start": 0,
                            "end": len(blocks[0]["text"]),
                        },
                        {
                            "block_id": blocks[1]["block_id"],
                            "start": 0,
                            "end": len(blocks[1]["text"]),
                        },
                    ],
                    "proposed_object_type": "recommendation",
                }
            ],
            "abstain_reason": None,
        },
    )

    assert [unit["clean_text"] for unit in units] == [
        "Gebruik behandeling X. Controleer na vier weken."
    ]
