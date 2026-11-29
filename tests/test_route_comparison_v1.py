"""Read synthetic records produced by the original v1 writer (commit 17961535).

# release-control-evidence: scope/belofte
# release-control-evidence: opslag concurrent stale
# release-control-evidence: slop
# release-control-evidence: releasebewijs
"""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
import pytest

from src.settings.route_comparison_v1 import ComparisonError, ComparisonStore, blind_view


FIXTURES = Path(__file__).parent / "fixtures" / "route_comparison_v1"


def archived_record(state):
    return json.loads((FIXTURES / f"{state}.json").read_text(encoding="utf-8"))


def insert_record(con, row):
    con.execute(
        "INSERT INTO workflow.route_comparisons(comparison_id, owner_account_id, payload) "
        "VALUES (%s, %s, %s)",
        (row["comparison_id"], row["owner_account_id"], Jsonb(row)),
    )


def check_archived_reads(store, closed, assessing):
    scope = {closed["snapshot_id"], assessing["snapshot_id"]}
    for row in (closed, assessing):
        assert store.get(row["comparison_id"], allowed_scope=scope) == row
        assert store.list(owner=row["owner_account_id"], allowed_scope=scope) == [row]
        other_scope = scope - {row["snapshot_id"]}
        assert store.get(row["comparison_id"], allowed_scope=other_scope) is None
        assert store.list(owner=row["owner_account_id"], allowed_scope=other_scope) == []
    assert store.get("rc_" + "f" * 32, allowed_scope=scope) is None
    with pytest.raises(ComparisonError, match="comparison_id_invalid"):
        store.get("../" + closed["comparison_id"], allowed_scope=scope)

    def read_closed(_):
        return store.get(closed["comparison_id"], allowed_scope=scope)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(read_closed, range(2))) == [closed, closed]


def test_local_archive_reads_preserve_files_and_do_not_create_a_missing_directory(tmp_path):
    directory = tmp_path / "route_comparisons"
    store = ComparisonStore(directory)
    closed, assessing = archived_record("closed"), archived_record("assessing")
    assert store.get(closed["comparison_id"], allowed_scope={closed["snapshot_id"]}) is None
    assert store.list(owner=closed["owner_account_id"], allowed_scope={closed["snapshot_id"]}) == []
    assert not directory.exists()

    directory.mkdir()
    for row in (closed, assessing):
        (directory / (row["comparison_id"] + ".json")).write_bytes(
            (FIXTURES / (row["state"] + ".json")).read_bytes()
        )

    def files():
        return {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in directory.iterdir()}

    before = files()
    check_archived_reads(store, closed, assessing)
    assert files() == before


def test_postgres_archive_reads_in_read_only_transactions(tmp_path, complete_postgres):
    closed, assessing = archived_record("closed"), archived_record("assessing")
    with psycopg.connect(complete_postgres.dsn) as con:
        insert_record(con, closed)
        insert_record(con, assessing)

    def connect():
        return psycopg.connect(complete_postgres.dsn, row_factory=dict_row,
                               options="-c default_transaction_read_only=on")

    store = ComparisonStore(tmp_path, connect=connect)
    check_archived_reads(store, closed, assessing)


def test_recorded_blind_view_uses_stored_order_and_reveals_only_blinded_output():
    row = archived_record("assessing")
    view = blind_view(row)
    assert view == {
        "comparison_id": row["comparison_id"], "snapshot_id": row["snapshot_id"],
        "title": row["title"], "source_hash": row["source_hash"],
        "source_text": ["Lees beide paragrafen."],
        "arms": {"A": row["arms"]["semantic"]["output"], "B": row["arms"]["deterministic"]["output"]},
        "assessed": ["A"],
    }
    view["arms"]["A"].clear()
    assert row == archived_record("assessing")
    with pytest.raises(ComparisonError, match="comparison_not_assessable"):
        blind_view(archived_record("closed"))
