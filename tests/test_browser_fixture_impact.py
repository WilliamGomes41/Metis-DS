"""Local fixture selection and its boundary with CI.

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale recovery
# release-control-evidence: toegang
# release-control-evidence: beschikbaarheid
# release-control-evidence: kwaliteit
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from copy import deepcopy

from scripts import check_move_tests as move


MATRIX = "tests/test_browser_launch.py"
FIXTURE = "tests/browser_one_fixture.py"
SOURCE = b"""
@pytest.mark.browser(requires="executable")
@pytest.mark.parametrize('fixture,script', [
    ('tests.browser_one_fixture', 'first.cjs'),
    ('tests.browser_other_fixture', 'other.cjs'),
    ('tests.browser_one_fixture', 'second.cjs'),
])
def test_launch(fixture, script):
    launch(fixture + ':app', script)
"""
EXPECTED = [MATRIX + "::test_launch[tests.browser_one_fixture-" + s + ".cjs]" for s in ("first", "second")]


def test_matrix_selects_every_matching_script():
    assert move.browser_nodes(MATRIX, SOURCE, SOURCE, {FIXTURE}, {}, [FIXTURE], {}) == EXPECTED


def test_uncertain_dependencies_keep_full_selection():
    for src, reasons in (
        (SOURCE, {FIXTURE, "tests/helper.py"}),
        (SOURCE, {"tests/browser_unknown_fixture.py"}),
        (SOURCE + b"import tests.browser_one_fixture", {FIXTURE}),
        (SOURCE.replace(b"fixture + ':app'", b"resolve(fixture)"), {FIXTURE}),
    ):
        assert move.browser_nodes(MATRIX, src, src, reasons, {}, list(reasons), {}) == [MATRIX]
    for override in ({"risk": " "}, {"mapped": []}, {"extra": ""}, {"extra": CASE + "_missing"},
                     {"required": {FIXTURE, "src.writer.other"}}):
        assert move.contract_plan(**dict(scope(), **override)) is None
    data = scope()
    data["selected"][MATRIX].add(HELPER)
    assert move.contract_plan(**data) is None
    data = scope()
    data["tests"][CLIENT] = b"from tests.support import seed\ndef test_call(): seed = lambda: None; seed()"
    assert move.contract_plan(**data) is None
    data = scope()
    data["tests"][CLIENT] = (b"from tests.support import seed\n"
                             b"def test_call(): from unittest.mock import Mock as seed; seed()")
    assert move.contract_plan(**data) is None
    data = scope()
    data["tests"][CLIENT] = b"from tests.support import seed\ndef test_call():\n    def unused(): seed()"
    assert move.contract_plan(**data) is None
    data = scope()
    data["tests"][HELPER] = b"def seed(arg): pass"
    data["tests"][CLIENT] = b"from tests.support import seed\ndef test_call(): seed(1)\ndef test_legacy(): seed()"
    assert move.contract_plan(**data) is None
    assert not move.uniform_new_calls(HELPER, "seed", data["tests"], [CLIENT])
    data = scope()
    data = scope()
    data["tests"][CLIENT] = b"from tests.support import seed\ndef test_call(): return; seed()"
    assert move.contract_plan(**data) is None
    for replacement in [
        "@patch('tests.support.seed', new=lambda: None)\ndef test_call(): from tests.support import seed; seed()",
        "def test_call(monkeypatch): monkeypatch.setattr('tests.support.seed', lambda: None); seed()",
        "def test_call():\n    with patch.object(support, 'seed'): pass\n    seed()",
        "support.seed = fake\ndef test_call(): from tests.support import seed; seed()",
    ]:
        data = scope()
        data["tests"][ROOT] = b"from tests.support import seed"
        data["tests"][HELPER] = b"def seed(): raise RuntimeError()"
        data["tests"][CLIENT] = ("from tests import support\nfrom tests.support import seed\n" +
                                 replacement + "\ndef test_real(): seed()").encode()
        data["selected"] = move.select(data["changes"], data["tests"], data["changed"], browser={}, local_helpers=True)
        assert move.contract_plan(**data) is None
    for statement in ("yield 1", "yield from [1]"):
        data = scope()
        data["tests"][ROOT] = b"from tests.support import seed"
        data["tests"][HELPER] = f"def seed(): raise RuntimeError(); {statement}".encode()
        data["tests"][CLIENT] = b"from tests.support import seed\ndef test_call(): seed()\ndef test_iterates(): list(seed())"
        data["selected"] = move.select(data["changes"], data["tests"], data["changed"], browser={}, local_helpers=True)
        data["previous"] = {MATRIX: SOURCE, FIXTURE: b"app = old()", HELPER: b"def seed(): yield 1"}.get
        assert move.contract_plan(**data) is None
    for old, new in [(b"@contextmanager\ndef seed(): yield 1", b"def seed(): yield 1"),
                     (b"def seed(): yield 1", b"@contextmanager\ndef seed(): yield 1")]:
        data = scope()
        data["previous"] = {MATRIX: SOURCE, FIXTURE: b"app = old()", HELPER: old}.get
        data["tests"][HELPER] = new
        assert move.contract_plan(**data) is None
    for signature, values, first, pair in [("*args", "args", "1", "1, 2"),
                                            ("**kwargs", "kwargs.values()", "a=1", "a=1, b=2")]:
        data = scope()
        data["tests"][ROOT] = b"from tests.support import seed"
        data["tests"][HELPER] = f"def seed({signature}): value, = {values}".encode()
        data["tests"][CLIENT] = (f"from tests.support import seed\ndef test_call(): seed({first})\n"
                                 f"def test_pair(): seed({pair})").encode()
        data["selected"] = move.select(data["changes"], data["tests"], data["changed"], browser={}, local_helpers=True)
        data["previous"] = {MATRIX: SOURCE, FIXTURE: b"app = old()",
                            HELPER: f"def seed({signature}): return len({values})".encode()}.get
        assert move.contract_plan(**data) is None
    data = scope()
    data["tests"][HELPER] += b"\ndef unseen(): pass"
    assert move.contract_plan(**data) is None


HELPER = "tests/support.py"
NEW = "tests/test_new.py"
CLIENT = "tests/test_client.py"
CASE = CLIENT + "::test_call"
ROOT = "tests/conftest.py"


def scope():
    tests = {MATRIX: SOURCE, FIXTURE: b"app = create()", HELPER: b"def seed(): pass",
             CLIENT: b"from tests.support import seed\ndef test_call(): seed()",
             NEW: b"from src.writer import save\ndef test_new(): save(1)"}
    tests.update({f"tests/test_indirect_{i}.py": b"def test_indirect(): pass" for i in range(301)})
    paths = [p for p in tests if p.startswith("tests/test_")]
    selected = {p: {ROOT} for p in paths}
    selected[ROOT] = {HELPER}
    selected[MATRIX].add(FIXTURE)
    selected[CLIENT].add(HELPER)
    selected[NEW].add("src.writer.save")
    previous = {MATRIX: SOURCE, FIXTURE: b"app = old()", HELPER: b"def seed(): return 1"}
    return dict(paths=paths, tests=tests, selected=selected, changed=[FIXTURE, HELPER, NEW, "src/writer.py"],
                changes={"src/writer.py": ("def save(): pass", "def save(arg): pass")},
                previous=previous.get, required={FIXTURE, "src.writer.save"}, mapped=[NEW + "::test_new"],
                risk="Indirect callers covered in CI", browser={}, extra=CASE)


def test_combined_contract_evidence():
    data = scope()
    assert move.contract_plan(**data) == [NEW, CASE, *EXPECTED]
    legacy = "tests/test_indirect_0.py"
    data["tests"][legacy] = b"from src.writer import legacy\ndef test_old(): legacy()"
    data["changes"]["src/writer.py"] = ("def save(): pass\ndef legacy(): pass", "def save(arg): pass")
    data["selected"][legacy].add("src.writer.legacy")
    assert legacy in move.contract_plan(**data)
    data = scope()
    data["tests"][ROOT] = b"from tests.support import seed"
    data["tests"]["tests/writer_support.py"] = b"from src.writer import save\ndef upload(): save()"
    data["tests"]["tests/adapter.py"] = b"from tests.writer_support import upload"
    data["tests"][legacy] = b"from tests.adapter import upload\ndef test_upload(): upload()"
    data["selected"] = move.select(data["changes"], data["tests"], data["changed"], browser={}, local_helpers=True)
    assert legacy in move.contract_plan(**data)
    data = scope()
    for adapter in (CLIENT, HELPER):
        data["selected"][adapter] = {"src.writer.save", "unchanged adapter src.adapter.upload"}
        assert move.contract_plan(**data) is None
        data = scope()
    data["selected"][NEW].clear()
    data["selected"][ROOT].add("src.writer.save")
    assert move.contract_plan(**data) is None


def test_local_plan_does_not_change_ci(monkeypatch):
    data = scope()
    original = deepcopy(data)
    assert move.contract_plan(**data)
    assert data["selected"] == original["selected"]
    assert data["paths"] == original["paths"]
    args = ({}, data["tests"], [FIXTURE])
    baseline = move.select(*args)
    monkeypatch.setenv("METIS_LOCAL_CONTRACT_CASES", CASE)
    monkeypatch.setenv("METIS_LOCAL_RISK", "local only")
    assert move.select(*args) == baseline
    assert MATRIX in baseline
