"""Release audit regressions for connection trust and catalog comparison.

# release-control-evidence: scope/belofte
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
import os
from pathlib import Path
import shutil
import subprocess

import psycopg

from tests.postgres_support import database, install_schema


ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "scripts/release_checks/schema.sql"


def test_schema_gate_requires_readable_explicit_root(tmp_path):
    env = dict(os.environ, PGHOST="example.invalid", PGUSER="operator",
               PGSSLROOTCERT=str(tmp_path / "missing.pem"))
    run = subprocess.run(["bash", "scripts/release_checks/verify_schema.sh", "unused", "legacy"],
                         env=env, cwd=ROOT, capture_output=True, text=True)
    assert run.returncode == 1
    assert "trust root unavailable" in run.stderr


def test_catalog_detects_sequence_table_and_collation_drift():
    # Execute the versioned query through the same psql variable path as the operator.
    with database(os.environ["METIS_TEST_POSTGRES_DSN"]) as db:
        install_schema(db.dsn)
        def audit():
            run = subprocess.run(["psql", "-XwqAt", "-v", "card_mode=compact",
                                  "-d", db.dsn, "-f", str(AUDIT)],
                                 check=True, capture_output=True, text=True)
            return [line.split("|") for line in run.stdout.splitlines()]
        clean = audit()
        assert len(clean) == 53
        assert clean[48] == ['048', 'annotation_editor_lookup', '2', '0', 'KOMT OVEREEN', '0']
        assert clean[49] == ['049', 'source_summary_replay', '1', '0', 'KOMT OVEREEN', '0']
        assert clean[50] == ['050', 'annotation_document_context', '25', '0', 'KOMT OVEREEN', '0']
        assert clean[51] == ['051', 'native_document_envelope', '1', '0', 'KOMT OVEREEN', '0']
        assert clean[52] == ['052', 'operational_document_triggers', '1', '0', 'KOMT OVEREEN', '0']
        assert all(row[3:6] == ["0", "KOMT OVEREEN", "0"] for row in clean)
        # The built-in view rules already matched above. A separately defined
        # rule must be reported even when its firing mode is disabled.
        with psycopg.connect(db.dsn) as connection:
            connection.execute("CREATE RULE release_test_notice AS ON INSERT TO workflow.documents "
                               "DO ALSO NOTIFY release_test")
        assert next(row for row in audit() if row[0] == "000")[3] == "1"
        with psycopg.connect(db.dsn) as connection:
            connection.execute("ALTER TABLE workflow.documents DISABLE RULE release_test_notice")
        assert next(row for row in audit() if row[0] == "000")[3] == "1"
        with psycopg.connect(db.dsn) as connection:
            connection.execute("DROP RULE release_test_notice ON workflow.documents")
            connection.execute("ALTER SEQUENCE workflow.publication_refusals_refusal_id_seq INCREMENT BY 2 CYCLE")
            connection.execute("ALTER TABLE workflow.documents ENABLE ROW LEVEL SECURITY")
            connection.execute('ALTER TABLE api_access.tenants ALTER COLUMN name TYPE text COLLATE "C"')
            connection.execute('DROP INDEX workflow.annotation_editor_object_lookup, workflow.annotation_editor_range_lookup')
            connection.execute('ALTER TABLE workflow.annotation_document_context '
                               'DISABLE TRIGGER guard_document_context_history')
            connection.execute('ALTER FUNCTION workflow.current_document_envelope(workflow.documents) VOLATILE')
        drift = audit()
        assert sum(int(row[3]) for row in drift) == 7
        assert next(row for row in drift if row[0] == "010")[3] == "1"
        assert drift[48][3:5] == ['2', 'ONDERZOEK']
        assert drift[50][3:5] == ['1', 'ONDERZOEK']
        assert drift[51][3:5] == ['1', 'ONDERZOEK']
        assert all(row[5] != "0" for row in drift)


def test_release_script_accepts_current_migrations_and_rejects_wrong_collation(tmp_path):
    """Run the operator entry point, including its pinned Git trees and checksum."""
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    # Redirect both psql calls to the disposable database, never to the operator target.
    psql = shutil.which("psql")
    assert psql
    wrapper = tmp_path / "psql"
    # Use the test DSN's TLS policy. Local fixtures may only support plain loopback.
    wrapper.write_text(
        '#!/bin/sh\n'
        'test "$PGSSLMODE" = verify-full || exit 1\n'
        'unset PGSSLMODE\n'
        'exec "$TEST_PSQL" -d "$TEST_DSN" "$@"\n'
    )
    wrapper.chmod(0o700)
    with database(os.environ["METIS_TEST_POSTGRES_DSN"]) as db:
        install_schema(db.dsn)
        env = dict(os.environ, PATH=f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
                   PGHOST="example.invalid", PGUSER="operator", TEST_PSQL=psql, TEST_DSN=db.dsn)
        with psycopg.connect(db.dsn) as con:
            digest = con.execute(AUDIT.with_name("database_collation.sql").read_text()).fetchone()[0]

        def verify(collation):
            return subprocess.run(["bash", str(AUDIT.with_name("verify_schema.sh")), sha,
                                   "compact", collation], cwd=ROOT, env=env,
                                  capture_output=True, text=True)

        clean = verify(digest)
        assert clean.returncode == 0, (clean.stderr, clean.stdout)
        assert clean.stdout.splitlines()[-1].startswith(f"schema_verified commit={sha} ")
        assert 'migration_rows=52 differences=0' in clean.stdout.splitlines()[-1]
        wrong = verify("0" * 32)
        assert wrong.returncode != 0
        assert "collation differs" in wrong.stderr
