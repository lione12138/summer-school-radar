"""Share the discovery budget across search families and empty official sources."""
from collections import Counter
from datetime import date
from itertools import islice, zip_longest
from urllib.parse import urlsplit

from .discovery_filter import page_priority
from .run_date import current_date
from .search import SearchResult
from .site_freshness import latest_full_scan, source_health_by_name


DISCOVERY_BUDGET = 24


def discovery_round(manifest: object) -> int:
    """Retry the same plan until a full scan actually replaces the snapshot."""
    previous = (latest_full_scan(manifest) or {}).get("ai", {}).get("broad_discovery", {})
    return int(previous.get("query_round", 0)) + 1


def grouped_queries(groups: dict, *, today: date, round_number: int, limit: int) -> list[str]:
    """Give every configured family a turn before allocating additional slots.

    Within each family move by its own allocation per completed scan. Unlike
    calendar-based rotation this also covers jobs delayed by several days.
    """
    families = [values for values in groups.values() if isinstance(values, list) and values]
    if not families or limit <= 0:
        return []
    if len(families) > limit:
        start = (round_number - 1) * limit
        slots = [divmod(slot, len(families)) for slot in range(start, start + limit)]
    else:
        # Distribute unused slots from short families to the remaining ones.
        positions = zip_longest(*(range(len(family)) for family in families))
        slots = list(islice(((pos, i) for row in positions for i, pos in enumerate(row) if pos is not None), limit))
        quotas = Counter(i for _, i in slots)
        slots = [(pos + (round_number - 1) * quotas[i], i) for pos, i in slots]
    templates = (str(families[i][pos % len(families[i])]) for pos, i in slots)
    cohort = str(today.year + (today.month >= 10))
    return [q.replace("{year}", str(today.year)).replace("{next_year}", str(today.year + 1))
            .replace("{cohort}", cohort) for q in templates]


def budgeted_pages(unseen: list[SearchResult], *, today: date | None = None, limit: int = 40) -> list[SearchResult]:
    """Round-robin by query, spending leftover slots on older or auxiliary pages."""
    today = today or current_date()
    # The input is already deduplicated. Preserve provider order for ties.
    priority = {hit.url: page_priority(hit, today) for hit in unseen}
    groups: dict[str, list[SearchResult]] = {}
    for hit in unseen:
        groups.setdefault(hit.query, []).append(hit)
    for group in groups.values():
        group.sort(key=lambda hit: priority[hit.url])

    def rounds(deferred: bool):
        buckets = [[hit for hit in group if priority[hit.url][0] == deferred] for group in groups.values()]
        for row in zip_longest(*buckets):
            yield from (hit for hit in row if hit is not None)

    hits = (hit for deferred in (False, True) for hit in rounds(deferred))
    return list(islice(hits, max(0, limit)))


def recovery_queries(sources, manifest, *, today=None, limit=4):
    today = today or current_date()
    # Northern summer calls span New Year. Keep the current cohort through
    # spring, overlap during summer and target the following summer in autumn.
    year = str(today.year)
    if today.month >= 10:
        year = str(today.year + 1)
    elif today.month >= 7:
        year = f"({today.year} OR {today.year + 1})"
    health = source_health_by_name(manifest)
    eligible = [s for s in sources if s.enabled and str(s.layer) in {"1", "1.5", "2"}
                and int(health.get(s.name, {}).get("consecutive_empty_scans", 0)) >= 3]
    eligible.sort(key=lambda s: (-int(health[s.name].get("consecutive_empty_scans", 0)), s.name))
    # Multiple registries on the same host would issue identical searches.
    hosts = {}
    for source in eligible:
        host = (urlsplit(source.url).hostname or "").removeprefix("www.")
        if host:
            hosts.setdefault(host, source)
    if not hosts or limit <= 0:
        return []
    offset = (discovery_round(manifest) - 1) * limit % len(hosts)
    batch = list(hosts.values())
    batch = (batch[offset:] + batch[:offset])[:limit]
    return [(s, f'site:{urlsplit(s.url).hostname} {year} ("summer school" OR "summer training" OR "summer research programme")')
            for s in batch]


def same_host_results(source, results):
    host = (urlsplit(source.url).hostname or "").removeprefix("www.")
    return [r for r in results if (urlsplit(r.url).hostname or "").removeprefix("www.") == host]
