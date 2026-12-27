"""Limit retries of reviewed HTTP 403 registry entries using the previous full scan."""

from datetime import date, timedelta

from .models import Source
from .scan_quality import PERSISTENT_FAILURE_THRESHOLD
from .site_freshness import latest_full_scan
from .source_history import source_history


def deferred_sources(sources: list[Source], previous: object, *, today: date) -> dict[str, dict]:
    """Keep the last real observation unchanged until the next eligible scan."""
    history = source_history(sources, latest_full_scan(previous))
    deferred = {}
    for source in sources:
        if not source.monthly_on_403 or source.collector:
            continue
        prior = history.get(source.name, {})
        runs = prior.get("consecutive_failures")
        if (prior.get("retry_url", prior.get("source_url", source.url)) != source.url
                or prior.get("status") != "failed" or prior.get("coverage_stage") != "http_403"
                or prior.get("stale_if_error") or type(runs) is not int or runs < PERSISTENT_FAILURE_THRESHOLD):
            continue
        try:
            last = date.fromisoformat(str(prior.get("last_attempt")))
        except ValueError:
            continue
        if 0 <= (today - last).days < 30:
            deferred[source.name] = {**prior, "retry_url": source.url,
                                    "deferred_until": (last + timedelta(days=30)).isoformat()}
    return deferred
