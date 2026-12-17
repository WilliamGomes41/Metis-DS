"""Verify actual pytest calls before accepting expected failures as move proof."""

import pytest


# Keep deselected items and items that never reach the test body outstanding.
_pending = {}


def _strict_marker(item):
    marks = list(item.iter_markers(name="xfail"))
    if len(marks) == 1:
        options = marks[0].kwargs
        if options.get("strict") is True and options.get("run", True) is True:
            return marks[0]
    return None


def pytest_itemcollected(item):
    _pending[item] = _strict_marker(item)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if call.when == "call":
        marker = _pending.get(item)
        if report.passed and not hasattr(report, "wasxfail"):
            item.user_properties.append(("metis_move_proof", f"passed/{item.session.testscollected}"))
            _pending.pop(item, None)
        elif (report.skipped and hasattr(report, "wasxfail")
              and marker is not None and marker is _strict_marker(item)
              and call.excinfo is not None
              and not call.excinfo.errisinstance((pytest.xfail.Exception, pytest.skip.Exception))):
            item.user_properties.append(("metis_move_proof", f"strict_xfail/{item.session.testscollected}"))
            del _pending[item]
    elif not report.passed or hasattr(report, "wasxfail"):
        _pending[item] = None
    return report


def pytest_sessionfinish(session, exitstatus):
    if exitstatus:
        return
    config = session.config
    requested = {(config.invocation_params.dir / path).resolve() for path in config.args}
    collected = {item.path.resolve() for item in session.items}
    if config.getoption("lf", default=False) or config.getoption("runxfail"):
        print("Incomplete proof: --lf and --runxfail are not allowed.")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
    if requested != collected or _pending:
        print(f"Incomplete proof: {len(_pending)} unverified tests, "
              f"file mismatch: {sorted(map(str, requested ^ collected))}.")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
