"""Pluggable output sinks for ambient-sync."""

from __future__ import annotations

from typing import Protocol

from ..models import SyncContext


class Output(Protocol):
    """Protocol implemented by all ambient-sync output devices."""

    name: str

    def update(self, ctx: SyncContext) -> None: ...

    def turn_off(self) -> None: ...

    def on_wake(self) -> None: ...

    def close(self) -> None: ...
