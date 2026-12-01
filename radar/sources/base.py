from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class Signal:
    source: str
    external_id: str
    url: str
    title: str
    published_at: datetime
    score: float = 0.0


class SignalSource(Protocol):
    name: str

    def collect(self, keywords: tuple[str, ...]) -> list[Signal]: ...

