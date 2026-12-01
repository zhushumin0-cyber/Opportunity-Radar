from __future__ import annotations

from .base import Signal


class XSignalSource:
    """Extension point for an authorized X API provider; no scraping is performed."""

    name = "x"

    def __init__(self, provider: str | None = None, enabled: bool = False):
        self.provider = provider
        self.enabled = enabled

    def collect(self, keywords: tuple[str, ...]) -> list[Signal]:
        if not self.enabled:
            return []
        raise NotImplementedError(
            "X source is enabled but no authorized provider adapter is installed. "
            "Implement this method with the official X API or another licensed provider."
        )

