"""Local scope for an indirect root fixture dependency.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from scripts import check_move_tests as guard
from scripts import ci_move_proof

ROOT = "tests/conftest.py"
DIRECT = "tests/test_direct.py"
OTHER = "tests/test_other.py"
HELPER = "tests/input_support.py"
SOURCE = "src/upload.py"
BEFORE = """from tests.input_support import submit
def helper(): return 1
def test_upload(): submit()
def test_helper(): helper()
def test_stable(): pass
"""
AFTER = BEFORE.replace("return 1", "return 2").replace("submit()", "submit(1)") + "def test_added(): pass\n"


def example():
    changes = {SOURCE: ("def send(): pass", "def send(version): pass")}
    tests = {
        ROOT: "from tests.input_support import submit",
        HELPER: "from src.upload import send\ndef submit(version): send(version)",
        DIRECT: AFTER,
        OTHER: "def test_independent(): pass",
    }
    changed = [SOURCE, HELPER, DIRECT]
    required = set()
    selected = guard.select(changes, tests, changed, required=required)
    return dict(paths=[DIRECT, OTHER], tests=tests, selected=selected, changed=changed,
                changes=changes, previous=lambda path: BEFORE, required=required,
                mapped=[OTHER + "::test_independent"], risk="Upload changes shared fixture")


def test_shared_fixture_keeps_local_evidence():
    args = example()
    local = guard.shared_fixture_plan(**args)
    assert guard.include_mapped(local, args["mapped"]) == [
        DIRECT + "::test_added", DIRECT + "::test_helper", DIRECT + "::test_upload",
        OTHER + "::test_independent",
    ]
    assert guard.changed_cases(DIRECT, None, AFTER) == [DIRECT]
    assert guard.changed_cases(DIRECT, BEFORE, AFTER + "SETTING = True") == [DIRECT]


def test_uncertain_scope_keeps_full_selection():
    args = example()
    for extra in (ROOT, "tests/browser_support.py", "tests/check.js", "tests/deleted.py"):
        assert guard.shared_fixture_plan(**{**args, "changed": args["changed"] + [extra]}) is None
    for override in (dict(risk="  "), dict(mapped=[]), dict(required=set()),
                     dict(changes={SOURCE: ("", "@app.get('/upload')\ndef read(): pass")})):
        assert guard.shared_fixture_plan(**{**args, **override}) is None
    args["selected"][OTHER].remove(ROOT)
    assert guard.shared_fixture_plan(**args) is None


def test_ci_selection_and_missing_evidence_are_preserved():
    args = example()
    changes = {**args["changes"], DIRECT: (BEFORE, AFTER), HELPER: ("", args["tests"][HELPER])}
    assert ci_move_proof.selection(changes, args["tests"]) == {DIRECT, OTHER}
    args["tests"][DIRECT] = BEFORE + "def test_unrelated(): pass\n"
    assert DIRECT + "::test_upload" in guard.shared_fixture_plan(**args)
    args["selected"][DIRECT] = {ROOT, "changed"}
    assert guard.shared_fixture_plan(**args) is None
    assert guard.missing_evidence(args["selected"], args["paths"], args["tests"], {"missing"}) == {"missing"}


def test_unchanged_consumers_of_changed_support_are_not_lost():
    for statement, consumer in [
        ("from tests import input_support as support", "(): support.submit()"),
        ("import tests.input_support as support", "(): support.submit()"),
        ("import tests.input_support", "(): tests.input_support.submit()"),
        ("from tests.input_support import submit as fixture", "(fixture): assert True"),
        ("from .input_support import submit as fixture", "(*, fixture): assert True"),
        ("", "():\n    from tests.input_support import submit as run\n    run()"),
    ]:
        args = example()
        old = statement + "\ndef test_upload" + consumer + "\n"
        args["previous"] = lambda path: old
        args["tests"][DIRECT] = old + "def test_added(): pass\n"
        args["selected"] = guard.select(args["changes"], args["tests"], args["changed"],
                                        local_helpers=True)
        assert guard.shared_fixture_plan(**args) == [DIRECT + "::test_added", DIRECT + "::test_upload"], statement


def test_module_scope_and_class_consumers_keep_the_whole_file():
    for source in (
        "class TestDownloads:\n    def test_upload(self): support.submit()",
        "submit = support.submit\ndef test_upload(): submit()",
        "class Suite:\n    def test_upload(self): pass",
    ):
        before = "from tests import input_support as support\n" + source + "\n"
        after = before + "def test_added(): pass\n"
        assert guard.changed_cases(DIRECT, before, after, {"tests.input_support"}) == [DIRECT]


def test_variadic_helper_keeps_both_valid_and_broken_callers():
    before = """import tests.input_support as support
def wrap(*args): support.submit(*args)
def test_ok(): wrap(1)
def test_upload(): wrap()
"""
    after = before + "def test_added(): pass\n"
    assert guard.changed_cases(DIRECT, before, after, {"tests.input_support"}) == [
        DIRECT + "::test_added", DIRECT + "::test_ok", DIRECT + "::test_upload",
    ]


def test_direct_production_contract_keeps_changed_and_unchanged_files():
    args = example()
    args["tests"][OTHER] = "from src.upload import send\ndef test_original_contract(): send()"
    before = BEFORE + "def test_local():\n    from src.upload import send as transmit\n    transmit()\n"
    args["previous"] = lambda path: before
    args["tests"][DIRECT] = before + "def test_new(): pass\n"
    args["selected"] = guard.select(args["changes"], args["tests"], args["changed"],
                                    local_helpers=True)
    assert guard.shared_fixture_plan(**args) == [DIRECT, OTHER]


def test_changed_file_keeps_consumer_through_unchanged_support_chain():
    args = example()
    args["tests"]["tests/adapter_support.py"] = "from tests.input_support import submit\ndef forward(): submit()"
    args["tests"]["tests/bridge.py"] = "from tests.adapter_support import forward"
    before = "from tests.bridge import forward\ndef test_upload(): forward()\n"
    args["tests"][DIRECT] = before + "def test_added(): pass\n"
    args["previous"] = lambda path: before
    args["selected"] = guard.select(args["changes"], args["tests"], args["changed"],
                                    local_helpers=True)
    assert guard.shared_fixture_plan(**args) == [DIRECT + "::test_added", DIRECT + "::test_upload"]


def test_only_independent_sibling_is_excluded_from_support_propagation():
    before = """def submit(): return 1
def forward(): return submit()
def wrapper(): return forward()
def dynamic(): return globals()['submit']()
def unrelated(): return 0
"""
    after = before.replace("return 1", "return 2")
    assert guard.unchanged_helpers(HELPER, before, after) == {"tests.input_support.unrelated"}
    for uncertain in ("SETTING = 1", "from module import name", "class Adapter: pass"):
        assert not guard.unchanged_helpers(HELPER, before, after + uncertain)


def test_unchanged_adapter_call_keeps_its_independent_test():
    args = example()
    args["tests"][OTHER] = "from src.adapter import upload\ndef test_adapter(): upload()"
    adapter = "from src.upload import send\ndef upload(): send()"
    for extra in ({}, {"src/adapter.py": (adapter, adapter + "\ndef unrelated(): pass")}):
        args["changes"].update(extra)
        args["selected"] = guard.select(args["changes"], args["tests"], args["changed"],
                                        production={"src/adapter.py": adapter}, local_helpers=True)
        assert OTHER in guard.shared_fixture_plan(**args)
    args["tests"]["tests/adapter_support.py"] = "from src.adapter import upload"
    args["tests"][OTHER] = "from tests.adapter_support import upload\ndef test_adapter(): upload()"
    args["selected"] = guard.select(args["changes"], args["tests"], args["changed"],
                                    production={"src/adapter.py": adapter}, local_helpers=True)
    assert OTHER in guard.shared_fixture_plan(**args)


def test_literal_dynamic_helper_import_retains_original_consumer():
    args = example()
    before = "import importlib\ndef test_upload(): importlib.import_module('tests.input_support').submit()\n"
    args["previous"] = lambda path: before
    args["tests"][DIRECT] = before + "def test_added(): pass\n"
    args["selected"] = guard.select(args["changes"], args["tests"], args["changed"], local_helpers=True)
    assert guard.shared_fixture_plan(**args) == [DIRECT + "::test_added", DIRECT + "::test_upload"]


def test_independent_support_call_to_production_is_a_traversal_root():
    args = example()
    args["tests"]["tests/adapter_support.py"] = "from src.upload import send\ndef forward(): send()"
    before = "from tests.adapter_support import forward\ndef test_upload(): forward()\n"
    args["previous"] = lambda path: before
    args["tests"][DIRECT] = before + "from tests.input_support import submit\ndef test_added(): submit(1)\n"
    args["selected"] = guard.select(args["changes"], args["tests"], args["changed"], local_helpers=True)
    assert guard.shared_fixture_plan(**args) == [DIRECT + "::test_added", DIRECT + "::test_upload"]


def test_unchanged_test_reaching_production_through_support_keeps_full_file():
    args = example()
    args["tests"]["tests/adapter_support.py"] = "from tests.input_support import submit"
    args["tests"][OTHER] = "from tests.adapter_support import submit\ndef test_other(): submit()"
    args["selected"] = guard.select(args["changes"], args["tests"], args["changed"], local_helpers=True)
    assert OTHER in guard.shared_fixture_plan(**args)
