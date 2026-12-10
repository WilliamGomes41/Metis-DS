"""Durable publication history used by the console's read and write paths."""


def snapshot_has_durable_release(console, snapshot_id: str) -> bool:
    """An envelope or working object cannot establish publication history."""
    return console._durable_release_for_snapshot(snapshot_id) is not None
