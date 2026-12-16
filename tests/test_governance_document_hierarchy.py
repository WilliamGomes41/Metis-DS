import re
from pathlib import Path

import pytest


pytestmark = [
    pytest.mark.release_control_scope_belofte,
    pytest.mark.release_control_slop,
    pytest.mark.release_control_releasebewijs,
]

ROOT = Path(__file__).resolve().parents[1]


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_current_documentation_points_to_linear_intake_without_a_root_roadmap() -> None:
    assert not (ROOT / "ROADMAP.md").exists()
    for path in ("AGENTS.md", "CONTRIBUTING.md", "README.md", "PROTOCOL.md", "docs/GOVERNANCE.md",
                 "docs/DEVELOPMENT_WORKFLOW.md", "docs/REPOSITORY_CONVENTIONS.md"):
        document = _read(path)
        issue_tracker = "agents/issue-tracker.md" if path.startswith("docs/") else "docs/agents/issue-tracker.md"
        assert "Linear" in document and f"]({issue_tracker})" in document, path
        assert "ROADMAP.md" not in document, path
    assert "actual **Project** field" in _read("docs/agents/issue-tracker.md")


def test_governance_documents_exist() -> None:
    required = (
        "PROTOCOL.md",
        "docs/DEVELOPMENT_WORKFLOW.md",
        "docs/GOVERNANCE.md",
        "docs/history/protocol-v2/PROTOCOL_ROOT_FINAL_2026-09-10.md",
        "docs/history/protocol-v2/ROADMAP_PRE_V3_2026-09-10.md",
        "data/assurance/gd_03_c3_c6_reviewer_matrix.json",
    )
    missing = [path for path in required if not (ROOT / path).is_file()]
    assert not missing, f"missing governance documents: {missing}"


def test_protocol_has_one_current_v4_norm_and_required_hierarchy() -> None:
    protocol = _read("PROTOCOL.md")
    assert protocol.count("# V&VN Data Services — Protocol v4") == 1
    assert protocol.count("**Versie:** 4.5.0") == 1
    assert "PROTOCOL.md → acceptatietests → code" in protocol
    assert "De geldende normatieve baseline is Protocol v2." not in protocol
    assert "## 16. Eerdere protocolversies zijn historie" in protocol
    assert "Om te bepalen wat Metis nu moet doen, hoeft de V2-deltaketen niet meer te worden gelezen." in protocol


def test_v2_chain_is_preserved_in_history_not_current_protocol() -> None:
    protocol = _read("PROTOCOL.md")
    historical_protocol = _read("docs/history/protocol-v2/PROTOCOL_ROOT_FINAL_2026-09-10.md")

    assert "docs/PROTOCOL_V2_34" not in protocol
    assert "Protocol v2.34.0" in historical_protocol
    assert "Protocol v2.33.0" in historical_protocol
    assert "docs/PROTOCOL_V2_2.md" in historical_protocol


def test_operational_governance_record_has_the_same_protocol_hierarchy() -> None:
    governance = _read("docs/GOVERNANCE.md")
    protocol = _read("PROTOCOL.md")
    assert "Het licht de toepassing van het protocol toe." in governance
    assert "PROTOCOL.md → acceptatietests → code" in governance
    assert "PROTOCOL.md → acceptatietests → code" in protocol


def test_workflow_requires_tests_before_code_and_main_as_progress_record() -> None:
    workflow = _read("docs/DEVELOPMENT_WORKFLOW.md")
    tests_step = workflow.index("Leg vóór implementatie")
    code_step = workflow.index("Implementeer de kleinste wijziging")
    validation_step = workflow.index("Voer repository-preflight")
    progress_step = workflow.index("voortgangsbewijs op `main`")
    assert tests_step < code_step < validation_step < progress_step


def test_repository_root_is_operating_surface_not_historical_reports() -> None:
    operating = {
        "PROTOCOL.md",
        "README.md",
        "CONTRIBUTING.md",
        "CHANGELOG.md",
        "SECURITY.md",
    }
    root_mds = {path.name for path in ROOT.glob("*.md")}
    missing = sorted(operating - root_mds)
    assert not missing, f"missing operating-surface documents at repository root: {missing}"

    clutter = sorted(
        name
        for name in root_mds
        if name.startswith("STEP") or name.endswith("_REPORT.md") or "AUDIT" in name
    )
    assert not clutter, f"historical reports belong under docs/history/: {clutter}"

    history_readme = _read("docs/history/README.md")
    assert "not steering documents" in history_readme.lower()
    assert "PROTOCOL.md → acceptatietests → code" in history_readme
    assert "docs/history/" in _read("docs/REPOSITORY_CONVENTIONS.md")
    assert (ROOT / "docs/history/STEP2_README.md").is_file()
    assert (ROOT / "docs/history/FULL_TECHNICAL_AUDIT_2026-08-19.md").is_file()


def test_audit_ids_still_resolve_to_their_registered_github_issues() -> None:
    """Retiring the status UI must retain the identity lookup promised by active docs."""
    index = _read("docs/audit/README.md")
    rows = re.findall(
        r"\|\s*(A\d{2})\s*\|\s*\[#(\d+)\]"
        r"\(https://github.com/WilliamGomes41/Metis-DS/issues/(\d+)\)\s*\|",
        index,
    )
    expected = {f"A{i:02}": 550 + i for i in range(1, 28)}
    assert len(rows) == len(expected)
    assert {audit_id: int(issue) for audit_id, issue, _ in rows} == expected
    assert all(label == target for _, label, target in rows)
    assert "](docs/audit/README.md)" in _read("README.md")


def test_documentation_guide_connects_readers_to_existing_sources() -> None:
    assert "](docs/README.md)" in _read("README.md")
    guide = _read("docs/README.md")
    targets = set(re.findall(r"\]\(([^)#]+)", guide))
    assert {
        "../PROTOCOL.md",
        "architecture/doelarchitectuur.md",
        "STACK_SETUP_BASELINE.md",
        "audit/README.md",
        "history/README.md",
        "../examples/product_api_client.py",
        "../examples/publication_reference_consumer.py",
    } <= targets
    for target in targets:
        if "://" not in target:
            assert (ROOT / "docs" / target).exists(), target
