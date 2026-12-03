"""A ready working revision on the PostgreSQL console for the dashboard browser proof."""
from tests.browser_postgres_support import browser_application
from tests.test_vsa_publish_readiness_ui_v1 import (
    MemorySourceStore,
    TEST_PASSWORD,
    _complete_review,
    _console_with_document,
)

app = browser_application("my-work-publication", immutable_source_store=MemorySourceStore())
console = app.state.operations_kernel
_, accounts, receipt, _ = _console_with_document(console.root, production_console=lambda **_options: console)
_complete_review(console, accounts, receipt)


@app.get("/browser-manifest")
def manifest():
    return {"document": receipt["snapshot_id"], "password": TEST_PASSWORD,
            "publisher": "publisher.carla", "reader": "reviewer.bert"}
