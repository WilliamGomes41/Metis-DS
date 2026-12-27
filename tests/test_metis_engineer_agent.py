import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs


def _contains_all(text: str, *terms: str) -> bool:
    lowered = text.lower()
    return all(term.lower() in lowered for term in terms)


def test_metis_engineer_agent_is_explicit_and_fail_closed() -> None:
    profile_path = ROOT / ".github/agents/metis-engineer.agent.md"
    execution_path = ROOT / "docs/agents/execution-contract.md"
    agents_path = ROOT / "AGENTS.md"

    assert profile_path.is_file()
    assert execution_path.is_file()

    profile = profile_path.read_text(encoding="utf-8")
    execution = execution_path.read_text(encoding="utf-8")
    agents = agents_path.read_text(encoding="utf-8")

    assert "name: Metis Engineer" in profile
    assert "target: github-copilot" in profile
    assert "disable-model-invocation: true" in profile
    assert "user-invocable: true" in profile
    assert "ready-for-agent" in profile
    assert "Work on exactly one issue per run" in profile
    assert "Do not deploy" in profile
    assert "merge your own pull request" in profile.lower()
    assert '[normal verification sequence](../../AGENTS.md#verify)' in profile
    assert '## Verify' in agents

    # Check the behavioral contract rather than one editorial sentence.
    assert "vertical slice" in profile.lower()
    assert _contains_all(profile, "user promise", "crosses layers")
    assert _contains_all(profile, "promise", "not complete", "end-to-end evidence")

    assert "does **not** start an agent by itself" in execution
    assert "explicitly assigns one Linear work item" in execution
    assert "has its Project field set" in execution
    assert "work item is open and has a project" in profile
    assert "must stop without modifying code" in execution
    assert "must not merge its own PR" in execution
    assert "## Vertical-slice completeness" in execution
    assert "trigger -> authorization -> validation -> domain transition" in execution
    assert "frontend-only, API-only, backend-only, or storage-only" in execution
    assert _contains_all(execution, "layers", "required by", "promise")

    assert ".github/agents/metis-engineer.agent.md" in agents
    assert "docs/agents/execution-contract.md" in agents


PROOF = "docs/change-contracts/1340-agent-control.md"


def _linked_section(target):
    entry = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", entry), target
    path, anchor = target.split("#")
    text = (ROOT / path).read_text(encoding="utf-8")
    for section in text.split("\n## ")[1:]:
        heading, _, body = section.partition("\n")
        if heading.lower().replace(" ", "-") == anchor:
            return body
    raise AssertionError(f"Missing section: {target}")


def test_agent_proof_entry_links_resolve():
    start = _linked_section("docs/agents/execution-contract.md#start-condition")
    assert _contains_all(start, "ready-for-agent", "Project", "In Progress", "explicitly assigns")
    assert "scripts.agent_proof map" in _linked_section(PROOF + "#toetslijst")
    assert "scripts.agent_proof prepare" in _linked_section(PROOF + "#voorbereiden")
    assert ".githooks/pre-push" in _linked_section(PROOF + "#push-hook")
    assert "GO <volledige-head-SHA>" in _linked_section(PROOF + "#beoordelen-en-besluiten")


def test_agent_proof_review_routes_remain_reachable():
    review = _linked_section(PROOF + "#beoordelen-en-besluiten")
    ordinary, sensitive = (next(line for line in review.splitlines() if line.startswith(prefix))
                           for prefix in ("- **Gewone", "- **Gevoelige"))
    assert _contains_all(ordinary, "CI", "GO", "geen", "REVIEW")
    assert _contains_all(sensitive, "AGENTS.md", "Class A", "tweede sessie", "tegenproef", "REVIEW")
    assert _contains_all(review, "William", "GO <volledige-head-SHA>", "REVIEW <volledige-head-SHA>",
                         "blokkerende reviewpunten", "nieuwe commit")
