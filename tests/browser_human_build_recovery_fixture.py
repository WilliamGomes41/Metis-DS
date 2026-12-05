"""One real PostgreSQL build failing in the source stage for Chromium."""
import os

from src.vorming.worker_handover_v1 import native_attempt
from tests.browser_postgres_support import browser_application
from tests.test_human_annotation_build_postgres import saved_source
from tests.test_human_build_operational_recovery import PASSWORD, make_operators, reserve, stop
from pytest import MonkeyPatch

app = browser_application('human-build-recovery')
console = app.state.operations_kernel
_, actor, sid, _ = saved_source(lambda **_: console, console.root)
with MonkeyPatch.context() as configure:
    primary, backup = make_operators(console, configure)
    attempt = reserve(console, actor, sid)
    stop(console, actor, sid, attempt, 'source', configure)
    assert native_attempt(console, sid, attempt)['state'] == 'failed'
os.environ.update(METIS_BUILD_RECOVERY_PRIMARY_ACCOUNT_ID=primary, METIS_BUILD_RECOVERY_BACKUP_ACCOUNT_ID=backup)


@app.get('/browser-manifest')
def manifest():
    return {'document': sid, 'attempt': attempt, 'recipient': actor, 'password': PASSWORD}
