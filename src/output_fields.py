"""Small JSON projections. A declared scalar never opens a nested payload."""
from __future__ import annotations


def fields(names: str = "", **nested) -> dict:
    return {**dict.fromkeys(names.split()), **nested}


def project(value, contract):
    """Preserve nulls, missing keys and order. Unexpected shapes disclose no data."""
    if value is None:
        return None
    if isinstance(contract, dict):
        if not isinstance(value, dict):
            return None
        return {key: project(value[key], shape) for key, shape in contract.items() if key in value}
    if isinstance(contract, list):
        return [project(item, contract[0]) for item in value] if isinstance(value, list) else None
    if callable(contract):
        return contract(value)
    return value if isinstance(value, (str, int, float, bool)) else None
