"""Read historical route-comparison evidence in its recorded format."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import re
from typing import Any, Callable


_ID = re.compile(r"rc_[0-9a-f]{32}")


class ComparisonError(ValueError):
    pass


def blind_view(row: dict[str, Any]) -> dict[str, Any]:
    if row["state"] not in {"output_ready", "assessing", "assessed"}:
        raise ComparisonError("comparison_not_assessable")
    return {"comparison_id": row["comparison_id"], "snapshot_id": row["snapshot_id"],
            "title": row["title"], "source_hash": row["source_hash"],
            "source_text": [str(f.get("clean_text") or f.get("raw_text") or "") for f in row["fragments"]],
            "arms": {label: deepcopy(row["arms"][route]["output"])
                     for label, route in zip(("A", "B"), row["blind_order"])},
            "assessed": sorted(row["assessments"])}


class ComparisonStore:
    """Read archived records from PostgreSQL or a historical JSON directory."""

    def __init__(self, directory: Path, *, connect: Callable | None = None):
        self.directory = Path(directory)
        self.connect = connect

    def get(self, comparison_id: str, *, allowed_scope: set[str]) -> dict[str, Any] | None:
        if not _ID.fullmatch(comparison_id):
            raise ComparisonError("comparison_id_invalid")
        if self.connect is not None:
            with self.connect() as con:
                record = con.execute(
                    "SELECT payload FROM workflow.route_comparisons WHERE comparison_id=%s",
                    (comparison_id,),
                ).fetchone()
            row = record["payload"] if record else None
        else:
            path = self.directory / (comparison_id + ".json")
            try:
                row = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return None
        if row and row["snapshot_id"] in allowed_scope:
            return row
        return None

    def list(self, *, owner: str, allowed_scope: set[str]) -> list[dict[str, Any]]:
        if self.connect is not None:
            with self.connect() as con:
                records = con.execute(
                    "SELECT payload FROM workflow.route_comparisons "
                    "WHERE owner_account_id=%s ORDER BY updated_at DESC",
                    (owner,),
                ).fetchall()
                rows = [record["payload"] for record in records]
        else:
            rows = [json.loads(p.read_text(encoding="utf-8")) for p in self.directory.glob("rc_*.json")]
        return [row for row in rows if row["owner_account_id"] == owner and row["snapshot_id"] in allowed_scope]
