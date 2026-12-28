"""Count search requests and stop an unavailable provider for this run only."""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Iterator


@dataclass
class SearchUsage:
    # Discovery, resolution and follow-up run sequentially. Keep query text
    # only for the already-private discovery capture, never in the manifest.
    phase: str = "discovery"
    brave_quota: bool = False
    stopped: dict[str, int] = field(default_factory=dict)
    execution: dict[str, str] = field(default_factory=dict)
    providers: dict[str, str] = field(default_factory=dict)
    counts: dict[tuple[str, str], Counter] = field(default_factory=dict)

    def record(self, provider: str, query: str, outcome: str, http_status: int | None = None) -> None:
        if http_status in (401, 402, 403, 429):
            self.stopped[provider] = http_status
        self.counts.setdefault((self.phase, provider), Counter())[outcome] += 1
        if self.phase == "discovery":
            self.execution[query] = outcome
            self.providers[query] = provider

    def summary(self) -> dict:
        summary = {}
        for (phase, provider), counts in self.counts.items():
            summary.setdefault(phase, {})[provider] = {
                "attempted": counts["ok"] + counts["failed"],
                "failed": counts["failed"], "skipped": counts["skipped"],
            }
        if self.stopped:
            summary["stopped_http_status"] = self.stopped.copy()
        return summary


_active: ContextVar[SearchUsage | None] = ContextVar("search_usage", default=None)


def search_usage() -> SearchUsage:
    """Standalone single-provider calls still stop within their own batch."""
    return _active.get() or SearchUsage()


@contextmanager
def search_session(*, brave_quota: bool = False) -> Iterator[SearchUsage]:
    """Share failures across batches without poisoning subsequent scans."""
    # Only a confirmed preflight changes routing. An in-flight failure stops
    # that provider without reallocating already scheduled queries.
    usage = SearchUsage(brave_quota=True, stopped={"brave": 402}) if brave_quota else search_usage()
    token = _active.set(usage)
    try:
        yield usage
    finally:
        _active.reset(token)
