"""Product API configuration paths for adapters and retrieval settings."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class ProductPaths:
    real_records: Path
    fixture_records: Path
    real_published: Path
    lexical_config: Path
    vector_config: Path
    hybrid_config: Path
    tenant_config: Path
    usage_db: Path

    @classmethod
    def defaults(cls, root: Path = ROOT) -> "ProductPaths":
        return cls(
            real_records=root / "output/v2/retrieval/real_current_retrieval_records.jsonl",
            fixture_records=root / "data/fixtures/baseline_v0_1/baseline_fixture_records.jsonl",
            real_published=root / "output/v2/retrieval/real_current_published.jsonl",
            lexical_config=root / "config/retrieval_baseline_v1.json",
            vector_config=root / "config/vector_retrieval_v1.json",
            hybrid_config=root / "config/hybrid_retrieval_v1.json",
            tenant_config=Path(os.getenv("VVN_TENANT_CONFIG", str(root / "config/tenants.v1.json"))),
            usage_db=Path(os.getenv("VVN_USAGE_DB", str(root / "output/runtime/product_api_usage.sqlite"))),
        )


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))
