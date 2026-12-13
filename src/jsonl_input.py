"""UTF-8 JSON Lines inputs. Callers own record validation."""
import json
from pathlib import Path
from typing import Any


def read_required_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def read_optional_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return read_required_jsonl(path)
