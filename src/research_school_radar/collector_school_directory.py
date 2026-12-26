"""Read typed school cards and corroborate each one with its own official detail page."""
from dataclasses import dataclass, replace
from datetime import date
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .collect import fetch_source
from .date_extraction import _safe_parse_date
from .extract import _region_priority
from .models import Candidate, Page
from .run_date import current_date
from .topic_taxonomy import classify_topics, topic_match
from .urls import safe_external_url
from .utils import clean_space


MAX_SCHOOL_DETAILS = 15


@dataclass(frozen=True)
class Schedule:
    country: str
    start: date
    end: date
    deadline: date


def _text(node):
    return clean_space(node.get_text(" ")) if node else ""


def _field(article, name):
    items = article.select(".field--name-field-" + name, limit=2)
    return items[0] if len(items) == 1 else None


def _value(article, name):
    field = _field(article, name)
    return _text(field.select_one(".field__item")) if field else ""


def _schedule(article):
    dates, cutoff = _field(article, "dates"), _field(article, "deadline")
    if not dates or not cutoff:
        return None
    teaching, closing = dates.select("time"), cutoff.select("time")
    if len(teaching) != 2 or len(closing) != 1:
        return None
    days = []
    for node in [*teaching, *closing]:
        if not re.fullmatch(r"\d{1,2} [A-Za-z]+ 20\d{2}", _text(node)):
            return None
        visible = _safe_parse_date(_text(node))
        if not visible or visible.isoformat() != node.get("datetime", "").split("T")[0]:
            return None
        days.append(visible)
    start, end, deadline = days
    country = _value(article, "country")
    if country and current_date() <= deadline <= start <= end:
        return Schedule(country, start, end, deadline)
    return None


def _document(page):
    soup = BeautifulSoup(page.html, "html.parser")
    for node in soup.select('script, style, template, noscript, [hidden], [aria-hidden="true"], del, s'):
        node.decompose()
    return soup


def _cards(soup, url):
    cards = {}
    for article in soup.select("article.node--type-school"):
        anchors = article.select("h2 a[rel~=bookmark][href]")
        if len(anchors) != 1:
            continue
        anchor = anchors[0]
        target = safe_external_url(urljoin(url, anchor["href"]))
        parts = urlsplit(target)
        if (parts.scheme != "https" or parts.netloc != urlsplit(url).netloc
                or parts.query or parts.fragment or not parts.path.strip("/")):
            continue
        schedule, city = _schedule(article), _value(article, "city")
        if target in cards or not schedule or not city or not _text(anchor):
            cards[target] = None
        else:
            cards[target] = (_text(anchor), city, schedule)
    return sorted(((k, v) for k, v in cards.items() if v), key=lambda item: item[1][2].deadline)


def _shared_terms(listing, soup):
    """Require explicit school-wide conditions, isolated from individual announcements."""
    for article in soup.select("article.node--type-school"):
        article.decompose()
    text = _text(soup)
    fee = "In all cases, there is no registration fee."
    support = re.search(r"\bOnly participants from [^.]{1,120} are eligible for funding\."
                        r".{1,350}?partial funding may be granted\.", text, re.I)
    audience = re.search(r"\bschools are primarily aimed at [^.]{10,350}\.", text, re.I)
    if (not support or not audience or fee not in text or not re.search(r"\bMap of open [^.]{1,60} schools\b", text, re.I)
            or re.search(r"\b(?:applications (?:are )?closed|(?:registration|participation) fee (?:of|is) \S*\d)", text, re.I)):
        raise ValueError("School directory lacks explicit shared terms or open status")
    if any(quote not in listing.text for quote in (fee, support[0], audience[0])):
        raise ValueError("School terms absent from the collected official text")
    portals = {safe_external_url(urljoin(listing.url, a["href"])).rstrip("/")
               for a in soup.select("a[href]") if _text(a).lower() in {"application website", "application site"}}
    return fee, support[0], audience[0], portals


def _organizers(article, network):
    """Use the two explicitly labelled roles, never adjacent contact fields."""
    parts = [network]
    for role, suffix in (("External organizer", "ext"), ("Local organizer", "loc")):
        values = []
        for key, label in ((role.lower().replace(" ", "-"), role),
                           (f"affiliation-{suffix}-org", f"Affiliation {role.lower()}")):
            field = _field(article, key)
            if not field or _text(field.select_one(".field__label")) != label:
                return network
            items = field.select(".field__item", limit=2)
            if len(items) != 1 or items[0].find(True):
                return network
            value = _text(items[0])
            if (not value or len(value) > 100 or len(re.findall(r"\d", value)) > 4
                    or re.search(r"@|://|\b(?:tel|email|contact|phone)\b", value, re.I)):
                return network
            values.append(value)
        name, affiliation = values
        if len(name.split()) < 2 or not all(c.isalpha() or c in " .’'-" for c in name):
            return network
        parts.append(f"{role} {name} ({affiliation})")
    return " · ".join(parts)


def _school_topics(title, overview, vocabulary):
    """Keep the subject of the school separate from individual lecture titles."""
    # A short term nested in a more specific discipline is not independent
    # evidence. Keep both when the short term also appears on its own.
    # Keep the heading and description on different lines so an evidence
    # excerpt cannot silently join two non-adjacent parts of the source.
    text = f"{title}\n{overview}"
    matches = [term for term in vocabulary if topic_match(term, text)]
    nested = set()
    for term in matches:
        longer = [other for other in matches if term != other and topic_match(term, other)]
        if longer:
            pattern = r"(?<!\w)(?:" + "|".join(map(re.escape, longer)) + r")(?!\w)"
            if not topic_match(term, re.sub(pattern, " ", text, flags=re.I)):
                nested.add(term)
    topics = classify_topics(title, text, [term for term in vocabulary if term not in nested])
    for term, excerpt in topics.evidence.items():
        if "\n" in excerpt:
            topics.evidence[term] = title if topic_match(term, title) else excerpt.split("\n", 1)[1]
    return topics


def _school(listing, detail, card, terms, profile):
    title, city, schedule = card
    soup = _document(detail)
    articles = soup.select("article.node--type-school")
    if len(articles) != 1 or [_text(h) for h in soup.select("main h1")] != [title]:
        return None
    article = articles[0]
    if (_schedule(article) != schedule or not _value(article, "info-address")
            or re.search(r"\b(?:cancelled|postponed|applications? (?:are )?closed|online[- ]only|"
                         r"(?:online|virtual|hybrid) (?:event|format|school|participation)|fully online|"
                         r"(?:registration|participation|tuition) fees?)\b", _text(article), re.I)):
        return None
    links = {safe_external_url(urljoin(detail.url, a["href"])) for a in article.select("a[href]")}
    # Require the detail to point back to these shared rules and to the same application portal.
    home = urlsplit(listing.url)
    policies = {listing.url, home._replace(netloc="www." + home.netloc.removeprefix("www.")).geturl()}
    fee, support, eligibility, shared_portals = terms
    portals = {link for link in links if link.rstrip("/") in shared_portals and urlsplit(link).scheme == "https"
               and not urlsplit(link).query and not urlsplit(link).fragment
               and urlsplit(link).netloc == "applications." + home.netloc.removeprefix("www.")}
    if not links.intersection(policies) or len(portals) != 1 or not re.search(r"\bapply\b", _text(article), re.I):
        return None
    body = article.select_one(".field--name-body")
    if not body or len(_text(body)) < 60:
        return None
    start, end = schedule.start, schedule.end
    # The opening two sentences normally introduce the audience and topic.
    # Leave out the longer syllabus and duplicate restatements farther down.
    overview = " ".join(re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-Þ])", _text(body), maxsplit=2)[:2])
    if len(overview) > 650:
        overview = overview[:650].rsplit(" ", 1)[0] + "…"
    topics = _school_topics(title, overview, profile.get("preferred_topics", []))
    origins = {field: listing.url for field in ("location", "eligibility", "funding", "funding_scope", "fee")}
    if topics.evidence:
        origins["topic_evidence"] = detail.url
    return Candidate(
        title=title, type="research training", organizer=_organizers(article, listing.source.name),
        source_layer=listing.source.layer, region_priority=_region_priority(listing.source.region, profile),
        location=f"{city}, {schedule.country}", mode="in-person", mode_evidence=_text(_field(article, "info-address")),
        start_date=start, end_date=end, duration_days=(end - start).days + 1,
        duration_evidence=_text(_field(article, "dates")), deadline=schedule.deadline,
        deadline_status="open", deadline_evidence=_text(_field(article, "deadline")),
        funding_available=True, funding_type=["financial support"], funding_evidence=support, funding_scope=support,
        fee="No registration fee", fee_eur=0.0, fee_evidence=fee,
        topic_keywords=topics.primary + topics.secondary, primary_topics=topics.primary,
        secondary_topics=topics.secondary, topic_evidence=topics.evidence,
        eligibility=eligibility, target_level="uncertain", summary=overview,
        source_url=detail.url, application_link=next(iter(portals)), recommendation_reason="", risk_points="",
        identity_key=f"{detail.url}#{start.isoformat()}",
        evidence_sources=origins,
    )


def school_directory(profile, http_cache=None, *, source, pages):
    listing = fetch_source(source, http_cache=http_cache)
    if listing.stale_if_error:
        return [], [f"{source.name} directory unavailable"]
    soup = _document(listing)
    cards = _cards(soup, listing.url)
    terms = _shared_terms(listing, soup)
    records, errors = [], []
    pages.append(listing)
    for url, card in cards[:MAX_SCHOOL_DETAILS]:
        try:
            detail: Page = fetch_source(replace(source, url=url, registry_id=source.source_id), http_cache=http_cache)
            if detail.url == url and not detail.stale_if_error:
                if row := _school(listing, detail, card, terms, profile):
                    pages.append(detail)
                    records.append(row)
        except (OSError, ValueError) as exc:
            errors.append(f"{source.name} school detail {url}: {type(exc).__name__}")
    if cards and not records and not errors:
        errors.append(f"{source.name} open cards could not be matched to their details")
    return records, errors
