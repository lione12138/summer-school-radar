"""Share the discovery budget across search families and empty official sources."""
from collections import Counter
from datetime import date
from itertools import islice, takewhile, zip_longest
import re
from urllib.parse import urlsplit

from .discovery_filter import alternate_reports, discovery_url_key, page_priority, priority_sibling, secondary_listing
from .programme_scope import ACADEMIC_HOST_RE, is_summer_research
from .run_date import current_date
from .search import SearchResult
from .site_freshness import latest_full_scan
from .source_history import source_history
from .utils import content_hash


DISCOVERY_BUDGET = 24
RECOVERY_BUDGET = 4
PAGE_BUDGET = 40
RECHECK_LIMIT = 6
FLEX_RECHECK_LIMIT = 2
PRIORITY_SIBLINGS = 2


def discovery_round(manifest: object) -> int:
    """Retry the same plan until a full scan actually replaces the snapshot."""
    previous = (latest_full_scan(manifest) or {}).get("ai", {}).get("broad_discovery", {})
    return int(previous.get("query_round", 0)) + 1


def grouped_queries(groups: dict, *, today: date, round_number: int, limit: int) -> list[str]:
    return list(grouped_query_plan(groups, today=today, round_number=round_number, limit=limit))


def grouped_query_plan(groups: dict, *, today: date, round_number: int, limit: int,
                       single_engine: bool = False, variants: dict | None = None) -> dict[str, str]:
    """Give every configured family a turn before allocating additional slots.

    Within each family move by its own allocation per completed scan. Unlike
    calendar-based rotation this also covers jobs delayed by several days.
    """
    names = [name for name, values in groups.items() if isinstance(values, list) and values]
    families = [groups[name] for name in names]
    if not families or limit <= 0:
        return {}
    if len(families) > limit:
        start = (round_number - 1) * limit
        slots = [divmod(slot, len(families)) for slot in range(start, start + limit)]
    else:
        # Distribute unused slots from short families to the remaining ones.
        positions = zip_longest(*(range(len(family)) for family in families))
        slots = list(islice(((pos, i) for row in positions for i, pos in enumerate(row) if pos is not None), limit))
        # Borrowing unused recovery slots must not advance the core rotation.
        # A varying stride would skip some countries even after a full cycle.
        core = slots[:DISCOVERY_BUDGET - RECOVERY_BUDGET]
        quotas = Counter(i for _, i in core)
        slots = [(pos + (round_number - 1) * max(1, quotas[i]), i) for pos, i in slots]
    cohort = str(today.year + (today.month >= 10))
    plan = {}
    for pos, i in slots:
        slot = pos % len(families[i])
        entry = families[i][slot]
        trial = None
        if isinstance(entry, list):
            # With one engine a second pass would repeat the same requests.
            # With two, give both a turn before switching the wording.
            if len(entry) != 2 or not all(isinstance(s, str) and s.strip() for s in entry):
                raise ValueError("Expected two nonempty discovery query variants")
            arm = ((round_number - 1) // (4 if single_engine else 8)) % 2
            if variants is not None:
                # Never compare an edited pair to its predecessor or another intake.
                pair = content_hash("\n".join([cohort, *entry]))[:16]
                trial = {"slot": f"{names[i]}:{slot + 1}", "pair": pair, "arm": arm}
            entry = entry[arm]
        template = str(entry).strip()
        query = (template.replace("{year}", str(today.year)).replace("{next_year}", str(today.year + 1))
                 .replace("{cohort}", cohort))
        if query and query not in plan:
            plan[query] = names[i]
            if trial is not None:
                variants[query] = trial
    return plan


def budgeted_pages(unseen: list[SearchResult], *, today: date | None = None, limit: int = PAGE_BUDGET,
                   backfill=(), protected=(), flex_slots=0) -> list[SearchResult]:
    """Share each quality tier across queries, then backfill repeated hosts."""
    today = today or current_date()
    # The input is already deduplicated. Preserve provider order for ties.
    priority = {hit.url: page_priority(hit, today) for hit in unseen}
    groups: dict[str, list[SearchResult]] = {}
    for hit in unseen:
        groups.setdefault(hit.query, []).append(hit)
    for group in groups.values():
        group.sort(key=lambda hit: priority[hit.url])

    # A generic page that matched only in a snippet should not consume a
    # guaranteed slot ahead of a named programme from a later query.
    def tier(hit: SearchResult) -> int:
        deferred, weak_title, undated, indirect = priority[hit.url]
        if deferred:
            return 4
        if weak_title:
            return 3
        return 2 if undated else int(indirect)

    def ranked():
        first_by_host = {}
        served = Counter()
        sibling_hosts = set()
        repeats = []
        for level in range(5):
            siblings = []
            if level == 4:
                yield from repeats
                repeats.clear()
            # Prioritize queries still unrepresented after stronger tiers,
            # preserving provider order for equal allocations.
            order = sorted(groups, key=lambda query: served[query])
            buckets = [[hit for hit in groups[query] if tier(hit) == level] for query in order]
            for row in zip_longest(*buckets):
                for hit in row:
                    if hit is None:
                        continue
                    host = (urlsplit(hit.url).hostname or "").removeprefix("www.")
                    if host not in first_by_host:
                        first_by_host[host] = hit
                        served[hit.query] += 1
                        yield hit
                    elif (level <= 2 and len(sibling_hosts) < PRIORITY_SIBLINGS and host not in sibling_hosts
                          and priority_sibling(first_by_host[host], hit, today)):
                        sibling_hosts.add(host)
                        siblings.append(hit)
                        served[hit.query] += 1
                    else:
                        repeats.append(hit)
            # A distinct named call from the same cohort can outrank an
            # undated result. New hosts within its tier still come first.
            yield from siblings
        yield from repeats

    # Shift only the affected slots. Changing tiers before the query/host
    # allocation would also move unrelated calls across the budget cutoff.
    def replacement_priority(hit):
        research = ACADEMIC_HOST_RE.search(urlsplit(hit.url).hostname or "") and is_summer_research(hit.title)
        return tier(hit), not research, priority[hit.url][-1]

    reports = alternate_reports(unseen, today)

    def hold(hit):
        return hit.url not in protected and (hit.url in backfill or hit.url in reports or secondary_listing(hit))

    queue = ranked()
    selected = list(islice(queue, max(0, limit)))
    if flex_slots:
        # Fill any unused places first. Only an unprotected weak result or
        # a held page can yield an occupied place to an additional recheck.
        needed = max(0, flex_slots - (limit - len(selected)))
        for hit in reversed(selected.copy()):
            if not needed:
                break
            if hit.url not in protected and (tier(hit) > 2 or hold(hit)):
                selected.remove(hit)
                limit -= 1
                needed -= 1
    strong = list(takewhile(lambda hit: tier(hit) <= 2, selected))
    held = [hit for hit in strong if hold(hit)]
    if not held:
        return selected
    # Never substitute a weak snippet or auxiliary page for a named call.
    fresh = [hit for hit in strong if not hold(hit)]
    if len(strong) == len(selected):
        remaining = takewhile(lambda hit: tier(hit) <= 2, queue)
        fresh.extend(sorted((hit for hit in remaining if not hold(hit)), key=replacement_priority)[:len(held)])
    return (fresh + held + selected[len(strong):])[:limit]


def _temporary_urls(windows, today):
    """Windows control retrieval only. Never pass metadata or search evidence to the page."""
    from .urls import safe_external_url

    for window in windows or ():
        if not isinstance(window, dict) or not isinstance(window.get("urls"), list):
            continue
        try:
            if not date.fromisoformat(window["start"]) <= today <= date.fromisoformat(window["end"]):
                continue
        except (KeyError, TypeError, ValueError):
            continue
        for raw in window["urls"]:
            url = safe_external_url(raw)
            parts = urlsplit(url)
            if parts.scheme == "https" and not parts.username and not parts.password and parts.port in (None, 443):
                yield url


def discovery_queue(unseen, known_urls, snapshot, *, today: date, windows=(), backfill=(), matched_rechecks=None):
    """Revisit verified and time-limited official pages within the same 40-page budget.

    Only the URL crosses the scan boundary. A missed search result must be
    fetched, extracted, audited and validated again, and earns no search hit.
    """
    from .candidate_io import candidate_from_mapping
    from .programme_catalog import edition_identity
    from .publication import is_display_candidate
    from .urls import safe_external_url

    withdrawn = {row["id"] for row in snapshot.get("withdrawn_editions", [])}
    eligible = []
    for row in snapshot.get("opportunities", []):
        if row.get("source_layer") != "discovery" or row.get("discovery_verified") is not True:
            continue
        item = candidate_from_mapping(row)
        if (item.deadline and item.deadline >= today and edition_identity(item) not in withdrawn
                and safe_external_url(item.source_url) and is_display_candidate(item)):
            eligible.append((item.deadline, item.source_url))

    by_url = {discovery_url_key(hit.url): hit for hit in unseen}
    verified = {}
    for _, url in sorted(eligible):
        key = discovery_url_key(url)
        if key not in known_urls and key not in verified:
            verified[key] = by_url.get(key) or SearchResult("", url, "", "", "recheck")
    reserved = dict(islice(verified.items(), RECHECK_LIMIT))
    # Previously verified calls have first claim on the reserved slots. If the
    # same URL was found organically, leave it in normal search order.
    trial = {}
    for url in _temporary_urls(windows, today):
        trial.setdefault(discovery_url_key(url), url)
    for key, url in trial.items():
        if len(reserved) == RECHECK_LIMIT:
            break
        if key not in known_urls and key not in reserved and key not in by_url:
            reserved[key] = SearchResult("", url, "", "", "recheck")
    rest = [hit for hit in unseen if discovery_url_key(hit.url) not in reserved]
    selected = [hit for key, hit in reserved.items() if key in by_url]
    # A search hit on a verified page uses one reserved slot and still needs
    # the same linked-evidence priority as a recheck absent from search.
    if matched_rechecks is not None:
        matched_rechecks.update(hit.url for hit in selected)
    protected = {by_url[key].url for key in by_url if key in trial or key in verified}
    limit = PAGE_BUDGET - len(reserved)
    rechecks = [hit for key, hit in reserved.items() if key not in by_url]
    # All six slots may already be occupied by live listings. In that case
    # use empty or genuinely weak slots for at most two additional revisits.
    # Never turn an organic match into a manual recheck, or expand the cap.
    extra = {}
    if len(verified) >= RECHECK_LIMIT:
        extra = {key: hit.url for key, hit in verified.items() if key not in reserved and key not in by_url}
        for key, url in trial.items():
            if key not in known_urls and key not in by_url and key not in reserved:
                extra.setdefault(key, url)
    flex = min(FLEX_RECHECK_LIMIT, len(extra))
    ranked = budgeted_pages(rest, today=today, limit=limit, backfill=backfill, protected=protected, flex_slots=flex)
    for url in islice(extra.values(), min(flex, limit - len(ranked))):
        rechecks.append(SearchResult("", url, "", "", "recheck"))
    return selected + ranked, rechecks


def _recovery_query(source, year: str, signal: str) -> str:
    # Use only registered text. Keep same-host validation on the results.
    host = (urlsplit(source.url).hostname or "").removeprefix("www.")
    label = f"{source.name} {source.source_type.replace('_', ' ')}"
    if re.search(r"\b(?:REU|research experiences? for undergraduates?)\b", label, re.I):
        focus = '("REU" OR "research experiences for undergraduates")'
    elif re.search(r"\b(?:summer (?:undergraduate )?research|summer student|SURF|summer fellows?)\b", label, re.I):
        focus = '("summer research" OR "summer undergraduate" OR "summer student")'
    elif term := re.search(r"\b(?:field|winter|summer|spring|autumn|doctoral|training) (?:school|institute)\b", label, re.I):
        focus = f'"{term[0].lower()}"'
    else:
        focus = '("summer school" OR "training school" OR "summer research" OR "winter school")'
    action = ' ("apply" OR "application" OR "deadline")' if signal in {
        "future_dates", "future_dates_and_call", "application_signal",
    } else ""
    return f"site:{host} {year} {focus}{action}"


def _priority_empty(row: dict) -> bool:
    # A fresh call on one page can justify looking for a better description
    # on the same host. A calendar, exclusion or unknown skip reason cannot.
    days = row.get("observed_days") or {}
    blockers = row.get("extraction_blockers")
    return (row.get("status") == "healthy" and row.get("coverage_stage") == "no_extraction"
            and row.get("yield_signal") == "future_dates_and_call"
            and isinstance(days, dict) and isinstance(days.get("empty"), int) and days["empty"] >= 2
            and isinstance(blockers, list) and len(blockers) == 1
            and blockers[0] in ("research_cohort_unconfirmed", "programme_type_unconfirmed",
                                "academic_placement_unconfirmed", "missing_title"))


def _rotation(pool: list, slots: int, index: int) -> list:
    if not pool or not slots:
        return []
    offset = index * slots % len(pool)
    return (pool[offset:] + pool[:offset])[:slots]


def recovery_queries(sources, manifest, *, today=None, limit=RECOVERY_BUDGET, round_number=None):
    today = today or current_date()
    # Northern summer calls span New Year. Keep the current cohort through
    # spring, overlap during summer and target the following summer in autumn.
    year = str(today.year)
    if today.month >= 10:
        year = str(today.year + 1)
    elif today.month >= 7:
        year = f"({today.year} OR {today.year + 1})"
    health = source_history(sources, latest_full_scan(manifest))
    eligible = [s for s in sources if s.enabled and str(s.layer) in {"1", "1.5", "2"}
                and int(health.get(s.name, {}).get("consecutive_empty_scans", 0)) >= 3
                and health[s.name].get("coverage_stage") not in {"listing_empty", "collector_empty"}
                and not health[s.name].get("stale_if_error") and health[s.name].get("status") != "failed"]
    eligible.sort(key=lambda s: (-int(health[s.name].get("consecutive_empty_scans", 0)), s.name))
    # Multiple registries on the same host would issue identical searches.
    hosts = {}
    priority = {}
    for source in eligible:
        host = (urlsplit(source.url).hostname or "").removeprefix("www.")
        if host:
            hosts.setdefault(host, source)
            if _priority_empty(health[source.name]):
                priority.setdefault(host, source)
    if not hosts or limit <= 0:
        return []
    index = (round_number or discovery_round(manifest)) - 1
    if priority and limit >= 2:
        # Normally one of four searches. Rotate the other hosts independently
        # so priority never displaces a particular position on every pass.
        regular = [s for host, s in hosts.items() if host not in priority]
        ordinary_slots = min(len(regular), limit - 1)
        batch = _rotation(list(priority.values()), limit - ordinary_slots, index)
        batch += _rotation(regular, ordinary_slots, index)
    else:
        batch = _rotation(list(hosts.values()), limit, index)
    return [(s, _recovery_query(s, year, health[s.name].get("yield_signal", ""))) for s in batch]


def same_host_results(source, results):
    host = (urlsplit(source.url).hostname or "").removeprefix("www.")
    return [r for r in results if (urlsplit(r.url).hostname or "").removeprefix("www.") == host]
