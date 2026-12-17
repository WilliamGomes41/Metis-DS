"""Storeopdracht: one owner per durable command (#678, decision B1).

The outermost store boundary of a console owns the command. It reloads once,
owns the PostgreSQL transaction. Failed mutations refresh disposable process
views from PostgreSQL. Nested boundaries
of the same console join the command; another console MAG NIET join.

This module holds only command ownership and process-view validity. The review
mixin (``workflow_review_cutover_v1``) owns the boundary itself.
"""
from __future__ import annotations

from contextvars import ContextVar, Token
from typing import Any


class StoreCommand:
    """Ownership and process-view validity of one PostgreSQL command."""

    __slots__ = ("owner", "fresh", "poisoned", "audit_store")

    def __init__(self, owner: Any, *, audit_store: Any = None) -> None:
        self.owner = owner
        self.audit_store = audit_store
        self.fresh = False
        # A participant whose state refresh failed: the owner MAG NIET commit.
        self.poisoned = False


_ACTIVE: ContextVar[StoreCommand | None] = ContextVar("metis_store_command", default=None)


def active_store_command() -> StoreCommand | None:
    return _ACTIVE.get()


def owned_store_command(owner: Any) -> StoreCommand | None:
    """The open command when ``owner`` owns it, else None."""
    command = _ACTIVE.get()
    return command if command is not None and command.owner is owner else None


def open_store_command(owner: Any, *, audit_store: Any = None) -> tuple[StoreCommand, Token]:
    command = StoreCommand(owner, audit_store=audit_store)
    return command, _ACTIVE.set(command)


def close_store_command(token: Token) -> None:
    _ACTIVE.reset(token)
