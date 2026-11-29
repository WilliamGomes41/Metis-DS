"""One real Settings flow proves that experimental evidence stays outside Review."""
# release-control-evidence: toegang
# release-control-evidence: metrics teller noemer score-must-drop
import psycopg
from fastapi.testclient import TestClient

from src.review.review_ledger import read_events
from src.integrity_kernel import stable_hash
from src.settings.quality_metrics_app_v1 import capture
from src.settings.quality_metrics_v1 import build_report
from tests.test_route_comparison_v1 import archived_record, insert_record
from test_d5_4_review_interaction_evidence import _system, PASSWORD


def test_settings_route_comparison_is_retired_and_keeps_canonical_state_unchanged(tmp_path, *, production_app, production_console, complete_postgres):
    console, users, snapshot_id, _ = _system(tmp_path, production_console=production_console)
    before_objects = stable_hash(console.snapshot_objects(snapshot_id))
    before_events = read_events(console._ledger_path)
    before_quality = build_report(capture(console, users["researcher"])["documents"], as_of="2026-09-28T00:00:00+00:00")
    client = TestClient(production_app(console))
    client.post("/login", data={"username": users["researcher"]["username"], "password": PASSWORD})
    archived = archived_record("assessing")
    archived.update(snapshot_id=snapshot_id, owner_account_id=users["researcher"]["account_id"])
    with psycopg.connect(complete_postgres.dsn) as con:
        insert_record(con, archived)
    detail = "/" + archived["comparison_id"]
    for prefix in ("/settings/quality/compare", "/inzicht/routevergelijking"):
        for suffix in ("", detail):
            assert client.get(prefix + suffix, follow_redirects=False).status_code == 404
        for suffix in ("", detail + "/run/semantic", detail + "/assess/B", detail + "/analyze",
                       detail + "/close", detail + "/cancel"):
            response = client.post(prefix + suffix, data={"snapshot_id": snapshot_id, "version": archived["version"]},
                                   follow_redirects=False)
            assert response.status_code == 404, suffix
        stale = client.post(prefix + detail + "/cancel", data={"version": archived["version"] - 1, "reason": "test"},
                            follow_redirects=False)
        assert stale.status_code == 404
    with psycopg.connect(complete_postgres.dsn) as con:
        payload, = con.execute("SELECT payload FROM workflow.route_comparisons WHERE comparison_id=%s",
                               (archived["comparison_id"],)).fetchone()
    assert payload == archived
    assert client.post("/inzicht/veiligheidstests/run", follow_redirects=False).status_code == 404
    assert client.post("/audit", follow_redirects=False).status_code == 404
    assert stable_hash(console.snapshot_objects(snapshot_id)) == before_objects
    assert read_events(console._ledger_path) == before_events
    after_quality = build_report(capture(console, users["researcher"])["documents"], as_of="2026-09-28T00:00:00+00:00")
    assert after_quality == before_quality
