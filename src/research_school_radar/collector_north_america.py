"""Bounded collectors for official SLMath and CRM school catalogues."""
from __future__ import annotations

from datetime import date
import json
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
from dateutil.parser import parse as parse_date

from .collect import _HEADERS, fetch_source
from .extract import extract_candidate
from .http_cache import get_with_cache
from .models import Page, Source
from .pdf_evidence import fetch_pdf_pages
from .run_date import current_date
from .structured import CohortCall, catalogue_candidate

SLMATH_URL = "https://www.slmath.org/summer-schools"
SLMATH_API = "https://www.slmath.org/api/summer_schools.json"
SLMATH_CONTENT = "https://www.slmath.org/api/msri_menus/show_page_contents?menu_path=%2Fsummer-schools"
CRM_URL = "https://www.crmath.ca/en/activities/schools/"


def _shared_programme(candidate):
    """Two named joint series occur in both official catalogues."""
    title = candidate.title.casefold()
    key = ""
    if title.startswith("sms ") or title.startswith("séminaire de mathématiques supérieures "):
        key = "seminaire-mathematiques-superieures"
    elif "crm" in title and "pims" in title and "summer school in probability" in title:
        key = "crm-pims-probability"
    if key and candidate.start_date and candidate.end_date:
        candidate.programme_key = key
        candidate.identity_key = f"{key}:{candidate.start_date}:{candidate.end_date}"


def _json(url, cache):
    return json.loads(get_with_cache(url, headers={**_HEADERS, "Accept": "application/json"}, timeout=30, cache=cache).text)


_FLYER_HOSTS = frozenset({"www.slmath.org", "slmath-production-assets.sfo3.digitaloceanspaces.com"})


def _content(content, name):
    html = next((x.get("value", "") for x in content.get("results", []) if x.get("field_name") == name), "")
    return BeautifulSoup(html, "html.parser")


_QUOTA = re.compile(
    r"(?:^|(?<=\. ))(?:For (?P<tier>[^,]{1,65}), )?"
    r"SLMath provides support for up to (?P<count>\w+) students? per summer\.", re.I,
)
_SPONSOR_LABELS = {
    "full-level academic sponsors": "全额学术赞助机构",
    "mid-level academic sponsors": "中级学术赞助机构",
    "entry-level academic sponsors": "入门级学术赞助机构",
    "non-sponsoring u.s. institutions": "美国非赞助机构",
}
_COUNTS = {word: str(n) for n, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split()
)}


def _nomination_conditions(terms):
    """Keep every sponsor label next to its own quota, including U.S. abbreviations."""
    text = " ".join(terms.split()).replace(" ,", ",")
    quotas = list(_QUOTA.finditer(text))
    tiers = {(q["tier"] or "").casefold() for q in quotas}
    if (not quotas or len(quotas) != len(tiers) or (len(quotas) > 1 and "" in tiers)
            or len(quotas) != len(re.findall(r"SLMath provides support for", text, re.I))):
        return ""
    extra = re.search(
        r"All institutions can nominate additional students to attend [^.]{1,100}?pay an attendance fee"
        r"(?P<rate>[^.]{0,100}?) and also cover the travel expenses[^.]*\.", text, re.I,
    )
    if not extra:
        return ""
    # The quoted amount may be an indicative rate for a different cohort.
    cost = extra[0].replace(extra["rate"], " […]", 1) if extra["rate"] else extra[0]
    capacity = re.search(r"Those additional students will only be considered [^.]*\.", text, re.I)
    nomination = re.search(r"Graduate students must be nominated by their Director of Graduate Studies\.", text, re.I)
    return " ".join([*(q[0] for q in quotas), cost, *(m[0] for m in (capacity, nomination) if m)])


def _support_note_zh(conditions):
    limits = []
    for quota in _QUOTA.finditer(conditions):
        label = _SPONSOR_LABELS.get((quota["tier"] or "").casefold())
        count = _COUNTS.get(quota["count"].casefold(), quota["count"])
        if not label or not count.isdecimal():
            limits = []
            break
        limits.append(f"{label}最多{count}人")
    terms = "每所机构每年夏季的资助上限按类别划分，" + "、".join(limits) if limits else "资助名额按机构设限"
    return (f"须由院系研究生负责人提名。{terms}。获资助者可获当地费用和部分差旅补助。"
            "超额提名须另付参加费和差旅费。")


def nomination_window(text):
    """Parse the one nomination window, excluding organiser proposal deadlines."""
    period = r"([A-Za-z]+\s*\d{1,2},\s*20\d{2})"
    windows = list(re.finditer(
        rf"Graduate students must be nominated by their Director of Graduate Studies "
        rf"during the enrollment period of {period} through {period}\.", text, re.I,
    ))
    if len(windows) != 1:
        return None
    window = windows[0]
    try:
        opens, deadline = (parse_date(re.sub(r"([a-z])(\d)", r"\1 \2", raw)).date() for raw in window.groups())
    except (ValueError, OverflowError):
        return None
    return opens, deadline, window[0]


def _cohort_call(flyer, terms):
    if not flyer or len(flyer[1]) < 2:
        return None
    url, pages = flyer
    text = " ".join(pages[0].split())
    venue = re.search(r"SLMath Summer Graduate Schools are residential programs\b[^.]*\.", text, re.I)
    eligibility = re.search(r"Graduate students from .{1,300}? are eligible to be nominated\.", text, re.I)
    period = nomination_window(text)
    if not venue or not eligibility or not period or re.search(
        r"\bonline[- ]only\b|\bvirtual\b|\bnominations (?:are )?closed\b", text, re.I
    ):
        return None
    opens, deadline, window = period
    if not re.search(rf"\bSUMMER\s+{deadline.year}\b", text, re.I):
        return None
    support = re.search(r"SLMath covers local expenses as well as partial travel expenses for accepted students\.",
                        text, re.I)
    conditions = _nomination_conditions(terms)
    supported = support and conditions and not re.search(
        r"\b(?:no (?:financial )?support|does not (?:cover|provide)|funding (?:is )?unavailable)\b",
        text + " " + terms, re.I,
    )
    limits = ", ".join(f"{q['tier']} up to {q['count']}" for q in _QUOTA.finditer(conditions) if q["tier"])
    quota_text = f"Each summer, {limits}. " if limits else ""
    return CohortCall(
        url + "#page=1", " ".join(pages[1:]), opens, deadline, window,
        eligibility[0] + " " + window, venue[0],
        funding=support[0] if supported else "",
        funding_scope=("Nomination by the Director of Graduate Studies is required. "
                       f"Limited support covers local expenses and partial travel. {quota_text}"
                       "Additional nominees pay an attendance fee and travel costs.") if supported else "",
        conditions=conditions if supported else "", conditions_url=SLMATH_CONTENT,
    )


def slmath_candidates(payload, content, profile, *, as_of=None, source=None, flyer=None, pages=None):
    today = as_of or current_date(date.today)
    intro = _content(content, "global_sgs_description").get_text(" ", strip=True)
    terms = _content(content, "description_tab_content").get_text(" ", strip=True)
    opening = re.search(r"Summer (20\d{2}) nominations will open on ([A-Za-z]+ \d{1,2}, 20\d{2})", intro)
    source = source or Source("SLMath Summer Graduate Schools", SLMATH_URL, "1", "North America", "summer_school")
    call = _cohort_call(flyer, terms)
    output = []
    for section in ("current", "upcoming"):
        for index, item in enumerate(payload[section]["results"]):
            if item.get("event_type") != "SummerSchool" or item.get("visible") is not True:
                continue
            start = date.fromisoformat(item["from"][:10])
            end = date.fromisoformat(item["to"][:10])
            title = item["name"]
            description = BeautifulSoup(item.get("teaser", ""), "html.parser").get_text(" ", strip=True)
            event_title, _, venue = title.rpartition(" (")
            if not event_title or not venue.endswith(")"):
                event_title, venue = title, ""
            # A JSON Pointer preserves the exact evidence row even for simultaneous schools.
            page = Page(f"{SLMATH_API}#/{section}/results/{index}", title,
                        f"{title} {start.isoformat()} – {end.isoformat()} {description}", "", source, today)
            candidate = catalogue_candidate(
                page, profile, identity=f"slmath:school:{item['id']}", organizer="SLMath", kind="summer school",
                start=start, end=end, summary=description, venue=venue.removesuffix(")"),
            )
            candidate.target_level = "Graduate students"
            if opening and int(opening[1]) == start.year and parse_date(opening[2]).date() > today:
                candidate.deadline_status = "not_open"
                candidate.deadline_evidence = opening[0]
                candidate.evidence_sources["deadline_evidence"] = SLMATH_CONTENT
            if call and call.apply(candidate, event_title=event_title, as_of=today) and candidate.funding_available:
                candidate.funding_type = ["local expenses", "travel grant"]
                candidate.financial_note_zh = _support_note_zh(call.conditions)
            _shared_programme(candidate)
            output.append(candidate)
            if pages is not None:
                pages.append(page)
    return output


def slmath(profile, http_cache=None, *, source=None, pages=None):
    payload, content = _json(SLMATH_API, http_cache), _json(SLMATH_CONTENT, http_cache)
    tab = _content(content, "description_tab_content")
    links = {urljoin(SLMATH_URL, a["href"]) for a in tab.select("a[href]")
             if re.search(r"summer[_ -]graduate[_ -]schools.*\.pdf$", a["href"], re.I)}
    errors = []
    flyer = None
    if len(links) == 1:
        url, = links
        try:
            flyer = url, fetch_pdf_pages(url, allowed_hosts=_FLYER_HOSTS, http_cache=http_cache)
        except ValueError as exc:
            errors.append(f"SLMath nomination notice: {exc}")
            flyer = None
    rows = slmath_candidates(payload, content, profile, source=source, pages=pages, flyer=flyer)
    if flyer:
        # Preserve the official menu → checked PDF → matching event chain.
        # Only CohortCall.apply can have attached this notice to a dated row.
        for row in rows:
            sources = row.evidence_sources
            if sources.get("eligibility") == flyer[0] + "#page=1":
                sources["nomination_menu"] = SLMATH_CONTENT
                sources["nomination_notice"] = sources["eligibility"]
                sources["nomination_listing"] = sources["title"]
                row.evidence_excerpts["nomination_listing"] = row.title
    return rows, errors


def crm_links(html):
    soup = BeautifulSoup(html, "html.parser")
    return list(dict.fromkeys(a["href"] for a in soup.select('a[href]')
                if urlparse(a["href"]).hostname == "www.crmath.ca"
                and re.fullmatch(r"/type/activity/id/\d+", urlparse(a["href"]).fragment)))[:20]


def crm_candidate(page, profile):
    soup = BeautifulSoup(page.html, "html.parser")
    body = soup.select_one(".event-details")
    if body is None or body.select_one(".event-header-inner h1") is None:
        raise ValueError("CRM school detail did not render")
    title = body.select_one(".event-header-inner h1").get_text(" ", strip=True)
    text = "Research school. " + body.get_text(" ", strip=True)
    c = extract_candidate(Page(page.url, title, text, str(body), page.source, page.fetched_at), profile)
    if c is None:
        raise ValueError("CRM school detail could not be extracted")
    c.title = title
    c.identity_key = "crm:activity:" + urlparse(page.url).fragment.rsplit("/", 1)[-1]
    c.summary = ""  # Do not use conduct-policy boilerplate as a course description.
    _shared_programme(c)
    return c


def crm(profile, http_cache=None):
    source = Source("CRM Schools", CRM_URL, "1", "North America", "summer_school")
    listing = fetch_source(source, http_cache=http_cache)
    links = crm_links(listing.html)
    if not links:
        return [], ["CRM school catalogue contains no detail links"]
    output, errors = [], []
    for url in links:
        try:
            page = fetch_source(Source(source.name, url, "1", "North America", "summer_school", render=True))
            output.append(crm_candidate(page, profile))
        except Exception as exc:
            errors.append(f"CRM {url}: {exc}")
    return output, errors
