"""A PDF tree whose question spans two lines is built from its annotation (#1191)."""
from tests.decision_tree_test_support import install_fragment_proposer, pdf_data
from tests.test_decision_graph_chain import _accounts, _ingest_boom, policy


def test_split_question_lines_build_from_the_annotation(tmp_path, production_console):
    console = production_console(root=tmp_path, processing_binder=install_fragment_proposer)
    accounts = _accounts(console)
    sid = _ingest_boom(console, accounts, data=pdf_data(), filename="tree.pdf", content_type="application/pdf",
                       named_reviewers=[], review_policy=policy(accounts))["snapshot_id"]
    texts = {o["content"]["clean_text"] for o in console.snapshot_objects(sid) if o["object_type"] != "document"}
    assert {"Is er sprake van een", "mantelzorger?"} <= texts
    envelope = console._tree_envelope(sid, envelope=console._envelope(sid))
    assert envelope["decision_tree_formation"]["route"] == "decision-tree-annotation-v1"
