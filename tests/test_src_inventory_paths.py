"""Keep the src location review aligned with the historical inventory.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import json
import re
from pathlib import Path


def test_storage_prepare_operator_inventory():
    root = Path(__file__).resolve().parents[1]
    inventory = json.loads((root / "config/code_lifecycle_inventory.v1.json").read_text())
    entry, = (row for row in inventory["entries"] if row["path"] == "src/storage_prepare.py")
    assert entry["status"] == "ACTIVE-OPERATOR"
    assert entry["direct_cli"] is True
    for path in ("tests/test_jsonl_readers.py", "tests/test_operator_cli_contracts.py"):
        assert path in entry["repository_callers"]
        assert (root / path).is_file()


def test_every_historical_src_path_resolves_to_a_file_or_a_recorded_deletion():
    root = Path(__file__).resolve().parents[1]
    inventory = json.loads((root / "config/code_lifecycle_inventory.v1.json").read_text())
    historical = {row["path"] for row in inventory["entries"] if row["path"].startswith("src/")}
    changes = inventory["src_path_review"]["changes"]
    assert changes.keys() == {path for path in historical if not (root / path).is_file()}
    for path, history in changes.items():
        assert history, path
        for i, event in enumerate(history):
            assert re.fullmatch("[0-9a-f]{40}", event["commit"]), path
            target = event["path"]
            if target is None:
                assert i == len(history) - 1, path
            else:
                assert target.startswith("src/") and ".." not in Path(target).parts, path
                if i == len(history) - 1:
                    assert (root / target).is_file(), (path, target)
