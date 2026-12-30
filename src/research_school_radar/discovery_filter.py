from __future__ import annotations

from html import unescape
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from urllib.parse import unquote, urlsplit

from .run_date import current_date
from .evidence import document_key
from .programme_scope import ACADEMIC_HOST_RE as _ACADEMIC_HOST_RE, PROGRAMME_RE as _PROGRAMME_RE, academic_call
from .search import RESOLUTION_BUDGET, SearchResult, official_resolution_queries
from .urls import safe_external_url


_BLOCKED_HOSTS = {
    "bsky.app",
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "reddit.com",
    "tiktok.com",
    "threads.com",
    "threads.net",
    "twitter.com",
    "x.com",
    "youtube.com",
}
_AGGREGATOR_HOSTS = {
    "caisdeoportunidades.com.br",
    "campusreality.in",
    "fellowshipsguide.com",
    "grantforyouth.com",
    "linkforscholarship.com",
    "opportunitiesradar.com",
    "scholarshiptally.com",
    "vishvo.com",
    "opencallsboard.com",
    "aspirova.org",
    "usajobs.gov",
    "indeed.com",
    "glassdoor.com",
    "freehire.me",
    "opportunitytracker.ug",
    "successtonicsblog.com",
    "careershelpdesk.com",
    "excelsiorscholarships.com",
    "freshscholarship.com",
    "globaljobsatlas.com",
    "globalsouthopportunities.com",
    "leadersoftoday.com",
    "mindshipglobal.com",
    "opportunitiescircle.com",
    "pathwaystoscience.org",
    "petersons.com",
    "persmind.com",
    "phdportal.com",
    "researchdecode.com",
    "studygraduate.com",
    "opportunitiesforyouth.org",
    "opportunitiescorners.com",
    "opportunitydesk.org",
    "scholarshippositions.com",
    "scholarshiproar.com",
    "gksscholarships.com",
    "scholarships.link",
    "scholarships.com",
    "opportunitiesforafricans.com",
    "youthop.com",
    "summerschoolsineurope.eu",
    "study.eu",
}
_EXCLUDED_TYPE_RE = re.compile(
    r"\b(phd studentships?|phd positions?|doctoral positions?|degree programmes?|"
    r"high school students?|secondary school students?|webinars?|conferences?|calls? for papers?)\b",
    flags=re.IGNORECASE,
)
_DEGREE_TITLE_RE = re.compile(
    r"\b(?:bachelor|master)(?:['’]s|s)?\b.{0,35}\b(?:degrees?|programmes?|programs?|admissions?|scholarships?)\b",
    flags=re.IGNORECASE,
)
_INSTITUTION_RE = re.compile(
    r"\b(university|institute|academy|faculty|department|research cent(?:er|re)|"
    r"official|application|registration|programme dates|program dates|course dates)\b",
    flags=re.IGNORECASE,
)
_YEAR_RE = re.compile(r"\b20\d{2}\b")
_SCHOOL_PUPIL_RE = re.compile(
    r"\b(?:(?:high|secondary) school|pre college) (?:program(?:me)?s?|summer school|courses?)\b", re.I,
)
_PUPIL_TITLE_RE = re.compile(
    r"\b(?:research program(?:me)?s?|summer schools?) for (?:high|secondary) school"
    r"(?=\s*(?:20\d\d\b|[|:·–—-]|$))", re.I,
)


def _pupil_title(title: str) -> bool:
    title = unescape(re.sub(r"<[^>]+>", "", title))
    return bool(_SCHOOL_PUPIL_RE.search(title.replace("-", " ")) or _PUPIL_TITLE_RE.search(title))


_AUXILIARY_RE = re.compile(
    r"^(?:undergraduate )?summer research (?:program(?:me)?s|opportunities)\s*(?:$|[|–—-])|"
    r"^(?:frequently asked questions|(?:application )?faqs?|(?:travel )?grants|cost and aid|financial support for enrolled students)\b"
    r"|\btravel grant (?:application|form)\b"
    r"|\b(?:application guide|guide and funding)\b",
    re.I,
)


def discovery_url_key(url: str) -> str:
    """Ignore tracking and simple terminal slashes without trimming opaque query values."""
    key = document_key(url)
    return key if "?" in key or "#" in key else key.rstrip("/")


def _resolved_application(hit: SearchResult, current_year: int) -> bool:
    """Allow specific academic application leads into fetch only.

    A programme-specific application page may simply say 'How to apply'.
    The resolution query supplies no evidence to extraction or audit.
    """
    parts = urlsplit(hit.url)
    if not _ACADEMIC_HOST_RE.search(parts.hostname or ""):
        return False
    if not re.fullmatch(r"(?:how to apply|apply now|applications?)", hit.title.strip(), re.I):
        return False
    if not re.search(r"/(?:how-to-apply|apply|applications?)/?$", parts.path, re.I):
        return False
    return bool(
        re.search(r" application -site:\S+$| official university institute application$| application official$", hit.query)
        and _PROGRAMME_RE.search(hit.query)
        and any(current_year <= int(y) <= current_year + 1 for y in _YEAR_RE.findall(hit.query))
    )


_CALL_TITLE = re.compile(r"\b(?:applications?|apply|register|registration|call (?:is )?(?:now )?open)\b", re.I)
_CLOSED_TITLE = re.compile(
    r"(?:^|[|:–—-]\s*)(?:applications? (?:are )?(?:now )?closed[.!]?$|call for faculty projects\b)"
    r"|^spring college planning calendar\b", re.I,
)
_APPLY_BY_TITLE = re.compile(
    r"(?:^|[|:–—-]\s*)(?:apply by|applications? close|application deadline)\s*:?\s+"
    r"(\d{1,2} [a-z]{3,9} 20\d\d|[a-z]{3,9} \d{1,2},? 20\d\d|20\d\d-\d\d-\d\d)[.!]?$", re.I,
)


def _expired_title(title: str, today: date) -> bool:
    """Only a self-contained, dated application cutoff may demote a result."""
    from .date_extraction import _safe_parse_date
    match = _APPLY_BY_TITLE.search(title)
    if not match or re.search(r"\b(?:early|priority|grant|scholarship|waiver|extended|round)\b", title, re.I):
        return False
    cutoff = _safe_parse_date(match[1])
    return cutoff is not None and cutoff < today


_EDITION_PATH = re.compile(
    r"(?:^|[/_-])(?:summer|winter|spring|autumn|field|training)?"
    r"(?:schools?|program(?:me)?|course|institute|fellowship|studentship|reu|srop)[-_/]?(20\d{2})(?!\d|/\d{1,2}/)"
)


def _named_title(title: str) -> bool:
    name = _GENERIC_NAME.sub(" ", _PROGRAMME_RE.sub(" ", title))
    name = re.sub(r"\b(?:now|process|call|instructions?|form|register)\b", "", name, flags=re.I)
    return bool(re.search(r"[^\W\d_]{3,}", name))


_ADMISSIONS_TITLE = re.compile(
    r"\b(?:admissions?|recruitment (?:schedule|fee)|doctoral program(?:me)?|ph\.?d\.? program(?:me)?|"
    r"rector['’]s ordinance)\b", re.I,
)
_NEWS_TITLE = re.compile(
    r"\b(?:students?(?: and faculty)? (?:attend(?:ed)?|join(?:ed)?|presented|represent(?:ed)?)|"
    r"graduates? (?:attend(?:ed)?|join(?:ed)?))\b", re.I,
)
_SECONDARY_AGE = re.compile(r"\bages? (?:1[0-6])\s*[-–—]\s*1[678]\b", re.I)


def _low_priority_title(title: str, path: str) -> bool:
    """Defer unrelated announcements without discarding possible application leads."""
    if _SECONDARY_AGE.search(title) or (_NEWS_TITLE.search(title) and "/news" in path and not _CALL_TITLE.search(title)):
        return True
    if re.search(r"\b(?:symposium short courses|short courses\s*[|–—-].*symposium)\b", title, re.I):
        return True
    # A generic doctoral school may be a permanent degree-granting unit.
    # Preserve admissions instructions explicitly naming a short programme.
    short = _PROGRAMME_RE.search(re.sub(r"\bdoctoral school\b", "", title, flags=re.I))
    return not short and bool(_ADMISSIONS_TITLE.search(title))


# Only these listing routes were observed relaying third-party programmes.
# They stay eligible for backfill and never change official-resolution queries.
_SECONDARY_SECTIONS = {
    "inomics.com": (r"/course/[^/]+-\d+", r"inomics"),
    "world-wide.org": (r"/workshops/[^/]+", r"world[ -]?wide"),
    "networks.h-net.org": (r"/group/announcements/\d+/[^/]+", r"h[ -]?net"),
    "www2.fundsforngos.org": (r"/individuals/open-call-[^/]+", r"funds[ -]?for[ -]?ngos"),
    "morrowguide.com": (r"/opportunities/[^/]+", r"morrow[ -]?guide"),
    "opportunitiesforeveryone.net": (r"/applications-are-now-open-for-[^/]+", r"opportunities[ -]?for[ -]?everyone"),
}


def _relayed_notice(host: str, path: str, title: str) -> bool:
    """Identify forwarding channels without demoting the publisher's whole domain."""
    if re.match(r"^https?-[a-z0-9-]+-(?:443|80)\.webvpn\.", host):
        return True
    if re.search(r"/hyperkitty/list/[^/]+@[^/]+/(?:thread|message)/[a-z0-9]+/?$", path):
        return True
    if re.fullmatch(r"/discussion/call-for-applications-[^/]+/?", path):
        return bool(_PROGRAMME_RE.search(title) and _PROGRAMME_RE.search(path.replace("-", " ")))

    # International offices also run their own schools. Only defer dated,
    # explicitly tagged exchange posts with a matching announcement slug.
    if not re.match(r"^(?:oia|global|outbound|exchange)\.", host) or not _PROGRAMME_RE.search(title):
        return False
    article = re.fullmatch(r"/20\d\d/\d\d/\d\d/([^/]+)/?", path)
    if not article:
        return False
    label = title.casefold()
    if label.startswith("[exchange opportunity] "):
        return article[1].startswith("exchange-opportunity-") and "-at-" in article[1]
    partner = re.match(r"^\[([a-z]{3,})\] ([a-z]{3,}) university\b", label)
    return bool(partner and partner[2] not in host and article[1].startswith(
        f"{partner[1]}-{partner[2]}-university-"
    ))


def secondary_listing(hit: SearchResult) -> bool:
    parts = urlsplit(hit.url)
    host = (parts.hostname or "").removeprefix("www.")
    path = unquote(parts.path).casefold()
    title = unescape(re.sub(r"<[^>]+>", "", hit.title)).strip()
    if _relayed_notice(host, path, title):
        return True
    section = _SECONDARY_SECTIONS.get(host)
    # A newsletter issue and a jobs-board opportunity view can lead to
    # a real call. Leave them in backfill, unlike a dedicated application.
    if re.search(r"/newsletters?/\d+/[^/]+\.html?$", path):
        return True
    if (path.rstrip("/") == "/jobs" and "view=opportunities" in parts.query.split("&")
            and re.search(r"\bjobs\s*$", title, re.I)):
        return True
    if re.search(r"\b(?:field school opportunities list|other field school opportunities)\b", title, re.I):
        return True
    if not section or not re.fullmatch(section[0], path.rstrip("/")):
        return False
    if not _PROGRAMME_RE.search(title) or not _PROGRAMME_RE.search(path.replace("-", " ")):
        return False
    # A publisher credit at the end is common. A publisher named in the
    # programme itself could be hosting the course, so keep its priority.
    brand = section[1]
    headline = re.sub(rf"\s+[|–—-]\s+{brand}(?:\.(?:org|net|com))?$", "", title, flags=re.I)
    return not re.search(rf"\b{brand}\b", f"{headline} {path}", re.I)


def alternate_reports(hits: list[SearchResult], today: date) -> set[str]:
    """Prefer a matching institutional call over a second report of the same named edition."""
    cohort = today.year + (today.month >= 10)
    pattern = re.compile(rf"^([A-Z]{{3,10}}) ((?:Summer|Winter|Spring|Autumn|Training) School) {cohort}\b")
    groups: dict[str, list[SearchResult]] = {}
    for hit in hits:
        if match := pattern.match(hit.title.strip()):
            groups.setdefault(match[0], []).append(hit)
    secondary = set()
    for name, group in groups.items():
        if len(group) < 2:
            continue
        acronym = name.split()[0].lower()
        hosts = {h.url: (urlsplit(h.url).hostname or "").split(".") for h in group}
        direct = [h for h in group if acronym in hosts[h.url] and _CALL_TITLE.search(h.title)
                  and not page_priority(h, today)[0]]
        if len(direct) == 1:
            secondary.update(h.url for h in group if acronym not in hosts[h.url]
                             and not _ACADEMIC_HOST_RE.search(urlsplit(h.url).hostname or "")
                             and urlsplit(h.url).path.strip("/") == name.lower().replace(" ", "-"))
    return secondary


def page_priority(hit: SearchResult, today: date) -> tuple[bool, bool, bool, bool]:
    """Prioritize named current calls using only replayable titles and URL paths."""
    title = unescape(re.sub(r"<[^>]+>", "", hit.title)).strip()
    parts = urlsplit(hit.url)
    path = unquote(parts.path).casefold()
    host = parts.hostname or ""
    # An explicit title supersedes a stale slug. A posting date, tracking
    # parameter or search query alone cannot establish the edition.
    years = _YEAR_RE.findall(title) or _EDITION_PATH.findall(path)
    cohort = today.year + (today.month >= 10)
    latest = max(map(int, years), default=None)
    auxiliary = _AUXILIARY_RE.search(title) or re.search(r"/(?:past[-_]\w|archives?/|faqs?/?$)", path)
    deferred = bool(auxiliary or _CLOSED_TITLE.search(title)) or (latest is not None and latest < cohort)
    deferred = deferred or _expired_title(title, today)
    # Keep first-party programme directories with a relevant title near
    # specific calls, even when a plural form did not match the scope regex.
    programme = (_PROGRAMME_RE.search(title) or academic_call(title, hit.url)
                 or re.search(r"\b(?:short courses|(?:winter|summer) schools)\b", title, re.I))
    if (re.search(r"\b(?:now hiring|application reviewers?|call for proposals|info(?:rmation)? session)\b", title, re.I)
            or _low_priority_title(title, path)):
        deferred = True
    call = bool(_CALL_TITLE.search(title))
    academic = bool(_ACADEMIC_HOST_RE.search(host))
    dedicated = re.search(r"(?:summer|winter|spring|autumn|field)-?(?:school|students?)", host)
    # A year in a jobs board, blog or scholarship portal headline alone
    # should not displace an institution's own undated programme page.
    indirect = not academic and (re.search(r"^/(?:job|blog|opportunity|scholarship|grant)(?:/|$)", path)
                                 or re.search(r"scholarship|opportunit|jobs\.", host))
    current = latest == cohort and (
        (programme and (call or dedicated or _EDITION_PATH.search(path)))
        or ((programme or call) and _named_title(title))
    )
    strong = programme or current or _resolved_application(hit, today.year)
    return deferred, bool(indirect) or not strong, not current, not (academic or dedicated or call)


def _subject_slug(title: str, path: str, cohort: str) -> set[str]:
    """Corroborate a dated programme name against its own descriptive URL."""
    if cohort not in _YEAR_RE.findall(title) or not _PROGRAMME_RE.search(title):
        return set()
    subject = _GENERIC_NAME.sub(" ", _PROGRAMME_RE.sub(" ", title))
    words = set(re.findall(r"[^\W\d_]{4,}", subject.casefold()))
    slug = set(re.findall(r"[^\W\d_]{4,}", path.rstrip("/").rsplit("/", 1)[-1]))
    return words & slug


def priority_sibling(first: SearchResult, hit: SearchResult, today: date) -> bool:
    """Allow a second named call or its application page before snippet-only hits."""
    title = unescape(re.sub(r"<[^>]+>", "", hit.title)).strip()
    parts = urlsplit(hit.url)
    path = unquote(parts.path).casefold()
    first_path = unquote(urlsplit(first.url).path).casefold().rstrip("/")
    if path.rstrip("/") == first_path:
        return False
    programme = _PROGRAMME_RE.search(title)
    if not programme:
        return False
    academic = bool(_ACADEMIC_HOST_RE.search(parts.hostname or ""))
    # The institution may run a dedicated programme site whose only name
    # is the full research format, e.g. "Summer Student Research Program".
    if (academic and "research" in programme[0].casefold() and programme[0].casefold() in first.title.casefold()
            and _CALL_TITLE.search(title)
            and path.rstrip("/") in {first_path + "/apply", first_path + "/how-to-apply"}):
        return True
    if not _named_title(title):
        return False
    if (_CALL_TITLE.search(title)
            or re.search(r"/(?:how-to-apply|apply|applications?|registration|register)/?$", path)):
        return True
    cohort = str(today.year + (today.month >= 10))
    if (cohort not in _YEAR_RE.findall(title) or title.casefold() == first.title.strip().casefold()
            or re.search(r"\b(?:partners?|sponsors?|venue|speakers?|committee|contact|faqs?)\b", path)):
        return False
    if academic:
        return True
    # Independent institutes often use country domains. Each distinct call
    # must name its own subject in both the title and the URL.
    if re.search(r"/(?:news|articles?|announcements?|events?|press|blogs?)/", first_path + " " + path):
        return False
    a = _subject_slug(first.title, first_path, cohort)
    b = _subject_slug(title, path, cohort)
    return len(a) >= 2 and len(b) >= 2 and bool(a - b) and bool(b - a)


@dataclass(frozen=True, slots=True)
class DiscoveryFilterResult:
    accepted: list[SearchResult]
    rejected: dict[str, int]


def _search_text(result: SearchResult) -> str:
    # Brave marks matches with <strong>. Keep query operators and URL
    # tracking parameters out of the programme name and year signals.
    text = unescape(f"{result.title} {result.snippet}")
    path = unquote(urlsplit(result.url).path)
    return " ".join(re.sub(r"[-_/]+", " ", re.sub(r"<[^>]+>", " ", text) + " " + path).split())


def is_search_redirect(url: str) -> bool:
    parts = urlsplit(url)
    return ((parts.hostname or "").rstrip(".").removeprefix("www.") == "google.com"
            and unquote(parts.path).casefold().rstrip("/") in {"/goto", "/url", "/search"})


_LEAD_FORMAT = re.compile(
    r"\b(?:summer research internships?|fellowships? for summer research|reu summer program(?:me)?|"
    r"(?:summer|winter) courses?)\b", re.I,
)
_GENERIC_NAME = re.compile(
    r"\b(?:international|fully|funded|applications?|open|apply|reu|university|students?|registration|fees?|"
    r"dates?|important|key|deadlines?|details?|overview|calendar|information|other|opportunities|"
    r"exchange|mobility|contact|faq|program(?:me)?s?|funding|grants?|scholarships?|eligibility|"
    r"the|for|and|how|from|with|about|january|february|march|april|may|june|july|august|september|"
    r"october|november|december)\b", re.I,
)


def redirect_title_queries(results: list[SearchResult], *, today: date, remaining: int) -> list[str]:
    """Search named calls hidden behind result wrappers, one per query before seconds.

    Only the displayed title and the configured cycle enter a new search. The
    opaque destination is neither decoded nor fetched. Prefer distinct queries.
    """
    if remaining <= 0:
        return []
    cohort = today.year + (today.month >= 10)
    choices = []
    for hit in results:
        if not hit.query.startswith("site:") or not safe_external_url(hit.url) or not is_search_redirect(hit.url):
            continue
        title = unescape(re.sub(r"<[^>]+>", "", hit.title)).strip()
        if (not (_PROGRAMME_RE.search(title) or _LEAD_FORMAT.search(title)) or _EXCLUDED_TYPE_RE.search(title)
                or _pupil_title(title) or _DEGREE_TITLE_RE.search(title) or re.search(r"\.\.\.|…|https?://|\bsite:", title, re.I)):
            continue
        years = _YEAR_RE.findall(title)
        if years and str(cohort) not in years:
            continue
        # A generic format, date or funding label alone is not a programme name.
        name = _GENERIC_NAME.sub(" ", _LEAD_FORMAT.sub(" ", _PROGRAMME_RE.sub(" ", title)))
        if not re.search(r"[^\W\d_]{3,}", name):
            continue
        terms = " ".join(re.sub(r"[^\w\s]", " ", _YEAR_RE.sub("", title)).split())
        if not 8 <= len(terms) <= 115:
            continue
        query = f'{terms} {cohort} application official'
        priority = (not years, not _INSTITUTION_RE.search(title))
        choices.append((priority, hit.query, query))
    counts = Counter()
    seen = set()
    ordered = []
    for _, origin, query in sorted(choices, key=lambda row: row[0]):
        if query.casefold() in seen:
            continue
        seen.add(query.casefold())
        ordered.append((counts[origin], query))
        counts[origin] += 1
    ordered.sort(key=lambda pair: pair[0])
    return [query for _, query in ordered[:remaining]]


def _resolution_key(query: str) -> str:
    name = re.sub(r" (?:application (?:official|-site:\S+)|official university institute application)$", "", query)
    return " ".join(re.findall(r"\w+", _YEAR_RE.sub("", name).casefold()))


def resolution_plan(results: list[SearchResult], leads: list[SearchResult], today: date) -> tuple[list[str], list[str]]:
    """Share the fixed cap. Prefer the named regional lead to its syndicated copy."""
    titles = redirect_title_queries(results, today=today, remaining=RESOLUTION_BUDGET)
    reserved = min(len(titles), RESOLUTION_BUDGET // 2)
    seen = {_resolution_key(q) for q in titles[:reserved]}
    syndicated = []
    for query in official_resolution_queries(leads, limit=len(leads)):
        key = _resolution_key(query)
        if key not in seen:
            syndicated.append(query)
            seen.add(key)
        if len(syndicated) >= RESOLUTION_BUDGET - reserved:
            break
    titles = titles[:reserved] + [q for q in titles[reserved:] if _resolution_key(q) not in seen]
    return syndicated, titles[:RESOLUTION_BUDGET - len(syndicated)]


def aggregator_discovery_leads(
    results: list[SearchResult], *, today: date | None = None, limit: int = 8
) -> list[SearchResult]:
    """Keep aggregator hits only as title leads for a second official search.

    Their URLs are never fetched and their snippets never become evidence.
    LinkedIn and other social results remain excluded entirely.
    """
    if limit <= 0:
        return []
    current_year = (today or current_date(date.today)).year
    leads: list[SearchResult] = []
    seen_titles: set[str] = set()
    for result in results:
        url = safe_external_url(result.url)
        hostname = (urlsplit(url).hostname or "").lower().removeprefix("www.") if url else ""
        combined = _search_text(result)
        years = [int(value) for value in _YEAR_RE.findall(combined)]
        title_key = re.sub(r"[-–—]", "-", " ".join(result.title.split())).casefold()
        if not _host_matches(hostname, _AGGREGATOR_HOSTS):
            continue
        # A general ranking page often mentions a school only in its snippet.
        # The second query is built from the title, so require a named lead.
        title = re.sub(r"<[^>]+>", "", result.title)
        if (not _PROGRAMME_RE.search(title) or (years and max(years) < current_year)
                or _pupil_title(title) or _EXCLUDED_TYPE_RE.search(title)):
            continue
        if re.search(r"^(?:top |best )?\d{1,3}\s+(?!weeks?\b)", title, re.I):
            continue
        if len(title_key) < 12 or title_key in seen_titles:
            continue
        seen_titles.add(title_key)
        leads.append(result)
        if len(leads) >= limit:
            break
    return leads


def filter_discovery_results(
    results: list[SearchResult], *, today: date | None = None
) -> DiscoveryFilterResult:
    today = today or current_date(date.today)
    current_year = today.year
    accepted: dict[str, SearchResult] = {}
    rejected: Counter[str] = Counter()
    for result in results:
        reason = discovery_rejection_reason(result, current_year=current_year)
        if reason:
            rejected[reason] += 1
            continue
        key = discovery_url_key(result.url)
        if key in accepted:
            rejected["duplicate_url"] += 1
            if page_priority(result, today) >= page_priority(accepted[key], today):
                continue
        accepted[key] = result
    return DiscoveryFilterResult(accepted=list(accepted.values()), rejected=dict(sorted(rejected.items())))


def discovery_rejection_reason(result: SearchResult, *, current_year: int) -> str:
    url = safe_external_url(result.url)
    if not url:
        return "invalid_url"
    hostname = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    if _host_matches(hostname, _BLOCKED_HOSTS):
        return "social_domain"
    if _host_matches(hostname, _AGGREGATOR_HOSTS):
        return "aggregator_domain"
    path = unquote(urlsplit(url).path).casefold()
    if is_search_redirect(url):
        return "search_redirect"
    # The bounded discovery client only accepts HTML. Structured collectors
    # can still fetch official documents under their own policies.
    if re.search(r"\.(?:pdf|docx?|xlsx?|pptx?|zip|ics)$", path):
        return "unsupported_document"
    if ((hostname == "github.com" and re.match(r"^/[^/]+/awesome[-_]", path))
            or (path.startswith("/guides/") and re.search(
                r"\bsummer (?:research program(?:me)?s|schools) for\b", result.title, re.I,
            ))):
        return "aggregate_listing"
    combined = _search_text(result)
    # Degree level in an eligibility snippet is not degree recruitment: e.g.
    # ICTP's short Spring College explicitly invites masters and PhD students.
    if (_EXCLUDED_TYPE_RE.search(combined) or _pupil_title(result.title) or _SCHOOL_PUPIL_RE.search(re.sub(r"[-_/]+", " ", path))
            or (_DEGREE_TITLE_RE.search(result.title) and not _PROGRAMME_RE.search(result.title))):
        return "excluded_programme_type"
    if (not _PROGRAMME_RE.search(combined) and not _resolved_application(result, current_year)
            and not (academic_call(result.title, url) and re.search(r"\b(?:application|apply|deadline)\b", combined, re.I))):
        return "missing_programme_signal"
    years = [int(value) for value in _YEAR_RE.findall(combined)]
    if years and max(years) < current_year:
        return "past_year"
    institutional_host = bool(_ACADEMIC_HOST_RE.search(hostname))
    has_current_year = any(year >= current_year for year in years)
    if not (institutional_host or has_current_year or _INSTITUTION_RE.search(combined)):
        return "missing_official_signal"
    return ""


def _host_matches(hostname: str, blocked: set[str]) -> bool:
    return any(hostname == value or hostname.endswith(f".{value}") for value in blocked)
