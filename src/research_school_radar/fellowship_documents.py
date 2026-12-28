"""Join an open fellowship, its admissions instructions and the dated programme FAQ."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events
from .edition_links import _links, _words, visible_programme_html
from .evidence import record_origin
from .extract import _deadline_status, _region_priority
from .models import Candidate, Page
from .programme_sessions import FELLOWSHIP_LENGTH
from .stipend_terms import FELLOWSHIP_AWARD, FELLOWSHIP_HOUSING, WEEKS
from .topic_taxonomy import classify_topics
from .urls import safe_external_url
from .utils import clean_space


_STOP = re.compile(
    r"\b(?:closed|suspended|postponed|withdrawn|extended|cancell?ed|tentative dates|not open|no longer|"
    r"remote(?:ly)?|hybrid|virtual|on[- ]?line (?:work|research|option|only|program(?:me)?|fellowship)|fees?|tuition|must pay|"
    r"unpaid|self[- ]funded|funding (?:pending|uncertain)|not guaranteed|subject to funding|"
    r"multiple (?:sessions|tracks)|alternative dates)\b", re.I,
)
_CLOSED = re.compile(r"\b(?:closed|suspended|withdrawn|postponed|cancell?ed|no longer accepting|"
                     r"not accepting applications|applications? (?:have )?ended)\b", re.I)
_TIME = r"(?:0?[1-9]|1[0-2]):[0-5]\d ?[AaPp][Mm] [A-Z]{2,5}"


def _text(node) -> str:
    return clean_space(node.get_text(" "))


def _article(page: Page, title: str, peers: set[tuple[str, str]]):
    doc = visible_programme_html(page)
    headings = [_text(h) for h in doc.select("h1")]
    articles = doc.select("article")
    if (headings != [title] or len(articles) != 1 or _jsonld_events(page.html)
            or _STOP.search(page.title) or _CLOSED.search(_text(doc))
            or not peers.issubset(set(_links(page, soup=doc)))
            or _text(articles[0]) not in page.text):
        return None
    return articles[0]


def _cutoff(guide: str, faq: str, day: str, year: int) -> str:
    """The instructions repeat a local clock without the year. Require exact zone agreement."""
    cutoff = re.search(rf"When is the application deadline\? {day}, {year} \(({_TIME})\)\.", faq)
    submission = re.search(rf"Completed applications must be submitted by ({_TIME}), {day}\s*\.", guide)
    if (not cutoff or not submission or len(re.findall(r"\bsubmitted by\b", guide, re.I)) != 1
            or len(re.findall(r"\bdeadline\b", faq, re.I)) != 1):
        return ""

    def clock(value: str) -> str:
        return value.replace(" ", "").lstrip("0").upper()

    return cutoff[0] if clock(cutoff[1]) == clock(submission[1]) else ""


def _terms(faq: str, name: str, year: int) -> dict:
    schedule = re.search(
        r"Q\. When does the program(?:me)? start\? (The start and end dates are flexible, however "
        r"students should arrive in ([A-Z][\w-]+(?: [A-Z][\w-]+){0,3}) between [^.]{8,120} "
        r"depending on their availability and that of their advisor\.) Q\. How long is the program(?:me)?\? ", faq,
    )
    lengths = list(FELLOWSHIP_LENGTH.finditer(faq))
    if not schedule or len(lengths) != 1 or schedule.end() != lengths[0].start():
        return {}
    minimum, maximum = map(int, lengths[0].groups())
    # The separate stipend answer must corroborate the residence length.
    answer = faq.partition("Q. Do I get a stipend? Yes, ")[2].partition(" Q. ")[0]
    award = FELLOWSHIP_AWARD.fullmatch(answer)
    if (not 3 <= minimum < maximum <= 16 or not award or award["name"] != name or award["year"] != str(year)
            or f"Q. Is housing available? {FELLOWSHIP_HOUSING}" not in faq
            or (WEEKS.get(award["minimum"]), WEEKS.get(award["maximum"])) != (minimum, maximum)
            or re.search(r"[$€£]|\b(?:stipend for the summer|minimum of \d+ weeks|arrive in|"
                         r"housing is not|housing is unavailable)\b", faq.replace(award[0], "", 1)
                         .replace(schedule[0], "", 1).replace(lengths[0][0], "", 1), re.I)):
        return {}
    return dict(location=schedule[2], mode="in-person", mode_evidence=schedule[1],
                duration_days=minimum * 7, duration_evidence=lengths[0][0], flexible_research_dates=True,
                funding_available=True, funding_evidence=answer, funding_scope=FELLOWSHIP_HOUSING,
                funding_type=["stipend", "travel support", "accommodation support"])


def fellowship_documents(root: Page, application: Page, details: Page, profile: dict) -> Candidate | None:
    """Only join reciprocally linked documents of a single, named summer fellowship."""
    name, _, host = root.title.partition(" | ")
    if (not host or not name.endswith("Fellowship") or root.source.name != f"{host} {name}"
            or any(not p.url.startswith(root.url.rstrip("/") + "/") for p in (application, details))):
        return None
    pages = {root.url: name, application.url: "Admissions", details.url: "FAQs"}
    articles = [_article(p, pages[p.url], {(u, _words(t)) for u, t in pages.items() if u != p.url})
                for p in (root, application, details)]
    if not all(articles):
        return None
    home, guide, faq = map(_text, articles)
    # The archive of former fellows may contain old delivery modes and dates.
    archive = "Here is what some past fellows had to say:"
    if any(_text(h) == archive for h in articles[0].select("h2,h3")):
        home = home.partition(archive)[0]
    deadlines = _all_deadlines(faq)
    if len(deadlines) != 1:
        return None
    due, _ = deadlines[0]
    day = f"{due:%B} {due.day}"
    banner = f"The application for Summer {due.year} is now open! Apply by {day}."
    cutoff = _cutoff(guide, faq, day, due.year)
    if (not cutoff or due.month > 5 or not home.startswith(banner) or not guide.startswith(banner)
            or re.search(r"[$€£]", home + " " + guide)
            or any(y != str(due.year) for page in (root, application, details)
                   for y in re.findall(r"\b20\d\d\b", page.title + " " + page.url))
            or any(_STOP.search(t) or _date_ranges(t) or set(re.findall(r"\b20\d\d\b", t)) != {str(due.year)}
                   for t in (home, guide, faq))
            or any(_all_deadlines(t) or re.search(r"\b(?:apply by|deadline|applications? (?:close|due))\b",
                                                  t.removeprefix(banner), re.I) for t in (home, guide))
            or any(d != day for d in re.findall(r"through ([A-Z][a-z]+ \d+)", home))):
        return None
    portals = [a["href"] for a in articles[1].select("a[href]:not([disabled]):not([aria-disabled=true])")
               if _words(_text(a)) == _words(name + " on-line application platform")]
    if (len(portals) != 1 or not safe_external_url(portals[0]) or urlsplit(portals[0]).scheme != "https"
            or urlsplit(portals[0]).hostname != "apply." + urlsplit(root.url).hostname.removeprefix("www.")):
        return None
    project = re.match(
        rf"{re.escape(banner)} (A research project is at the heart of the {re.escape(name)} program(?:me)?\. "
        r"All Fellows work on a project selected in collaboration with their sponsor\(s\) [^.]+\. "
        r"Project topics [^.!?]{10,350}.{0,180}?\.)(?= [A-Z][a-z]{2,} (?![A-Z]))", home,
    )
    audience, marker, _ = guide.removeprefix(banner).strip().partition(" Requirements ")
    if (not project or not marker or not audience.startswith(f"{name}s are awarded to undergraduate students ")
            or not audience.endswith(".") or len(audience) > 1000
            or "Students who will graduate before the fellowship begins are not eligible to apply." not in audience
            or not (terms := _terms(faq, name, due.year))):
        return None
    title = f"{root.source.name} {due.year}"
    topics = classify_topics(title, project[1], profile.get("preferred_topics", []))
    row = Candidate(
        title=title, organizer=host, type="summer_research_programme", source_layer=root.source.layer,
        registry_id=root.source.source_id, source_url=root.url, application_link=application.url,
        region_priority=_region_priority(root.source.region, profile), start_date=None, end_date=None,
        deadline=due, deadline_status=_deadline_status(due), deadline_evidence=cutoff,
        eligibility=audience, target_level="undergraduate", summary=project[1], fee="", fee_eur=None,
        topic_keywords=topics.primary + topics.secondary, primary_topics=topics.primary,
        secondary_topics=topics.secondary, topic_evidence=topics.evidence, recommendation_reason="", risk_points="",
        **terms,
    )
    for field in ("deadline", "duration", "location", "mode", "funding"):
        record_origin(row, field, details.url)
    for field in ("eligibility", "application_link"):
        record_origin(row, field, application.url)
    row.evidence_excerpts.update(location=row.mode_evidence, funding_scope=row.funding_scope)
    return row
