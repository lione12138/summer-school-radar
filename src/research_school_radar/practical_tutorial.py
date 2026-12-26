"""Registered, multi-day research tutorials with separate application and venue evidence."""
import re
from urllib.parse import urljoin, urlsplit

from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events
from .edition_links import visible_programme_html
from .models import Candidate, Page
from .urls import safe_external_url
from .utils import clean_space


_TITLE = re.compile(r"([A-Z][A-Z0-9]{1,14}) Tutorial (20\d\d)")
_CONFLICT = re.compile(
    r"\b(?:hybrid|online[- ]only|fully online|entirely virtual|exclusively online|"
    r"(?:application|registration|participation|course|tuition) fees?|no travel support|"
    r"(?:applications?|registration|form) (?:(?:is|are|have|has|will|now|already) ){0,3}"
    r"(?:closed|not open|not yet open|open on|no longer)|cancell?ed|postponed|sold out)\b", re.I,
)


def _text(node) -> str:
    return clean_space(node.get_text(" "))


def _paragraph(soup, pattern: str) -> str:
    hits = [_text(p) for p in soup.select("main p") if re.match(pattern, _text(p), re.I)]
    return hits[0] if len(hits) == 1 else ""


def _deadline(soup) -> str:
    return _paragraph(soup, r"The deadline to apply is ")


def _links(soup, page: Page, label: str) -> set[str]:
    try:
        return {urljoin(page.url, a["href"]) for a in soup.select("a[href]") if _text(a) == label}
    except ValueError:
        return set()


def _dates(text: str) -> list:
    # A calendar banner can repeat the teaching dates with abbreviated months.
    return _date_ranges(re.sub(r"\b([A-Z][a-z]{2})\.(?= \d)", r"\1", text))


def tutorial_call(page: Page, soup, text: str) -> dict:
    """Do not add 'tutorial' to generic opportunity keywords."""
    title, _, host = page.title.partition(" | ")
    name = _TITLE.fullmatch(title)
    roles = page.source.evidence_urls
    if (not name or page.source.source_type != "research_training_provider" or set(roles) != {"venue", "application"}
            or [_text(h) for h in soup.select("h1")] != [title] or _CONFLICT.search(text)
            or re.search(r"\b(?:conference|workshop|symposium)\b", text, re.I)
            or not host or host not in page.text or "".join(w[0] for w in host.split() if w[0].isupper()) != name[1]):
        return {}
    for role, label in (("application", "Apply"), ("venue", "Logistics")):
        target = roles[role]
        if (_links(soup, page, label) != {target} or not safe_external_url(target) or urlsplit(target).scheme != "https"
                or urlsplit(target).netloc != urlsplit(page.url).netloc or target == page.url):
            return {}
    stem = f"{name[1]} Tutorial"
    teaching = _paragraph(soup, rf"The {stem} will consist of lectures\b")
    audience = _paragraph(soup, rf"The {stem} is targeted to\b|We welcome applications from\b")
    mode = _paragraph(soup, rf"The {name[2]} {stem} is an in-person event, ")
    price = _paragraph(soup, r"There is no cost to apply or to attend the tutorial\.")
    deadline = _deadline(soup)
    if (not all(t and t in page.text for t in (teaching, audience, mode, price, deadline))
            or not re.search(r"\b(?:practical|hands-on) sessions\b", teaching, re.I)
            or not re.search(r"\b(?:postdocs|researchers|research scientists)\b", audience, re.I)):
        return {}
    cost = re.fullmatch(r"(There is no cost to apply or to attend the tutorial\.) "
                        r"((?:Some|Limited) travel (?:support|assistance) may be available to "
                        r"selected (?:applicants|participants)\.)", price, re.I)
    dates, closing = _date_ranges(mode), _all_deadlines(deadline)
    if not cost or len(dates) != 1 or len(closing) != 1:
        return {}
    start, end, _ = dates[0]
    cutoff = closing[0][0]
    if (str(start.year) != name[2] or not 4 <= (end - start).days + 1 <= 28 or not 0 <= (start - cutoff).days < 365
            or any((a, b) != (start, end) for a, b, _ in _dates(text))
            or any(d != cutoff for d, _ in _all_deadlines(text, start)) or _jsonld_events(page.html)):
        return {}
    return dict(programme_confirmed=True, title=title, organizer=host, eligibility=audience, summary=teaching,
                topic_text=teaching, mode="in-person", mode_evidence=mode, deadline=cutoff, deadline_evidence=deadline,
                fee=cost[1], fee_evidence=cost[1], fee_eur=0.0, funding_available=True,
                funding_scope=cost[2], funding_evidence=cost[2], funding_type=["travel grant"],
                application_link=roles["application"])


def tutorial_evidence(row: Candidate, form: Page, venue: Page) -> tuple[str, str, str] | None:
    """Corroborate the live application cutoff and read only the edition's teaching address."""
    if (not (name := _TITLE.fullmatch(row.title)) or not row.start_date or not row.end_date
            or not row.deadline or row.application_link != form.url):
        return None
    docs = []
    for page in (form, venue):
        soup = visible_programme_html(page, keep_navigation=True)
        if page is form and _links(soup, page, row.title) != {row.source_url}:
            return None
        for nav in soup.select("nav"):
            nav.decompose()
        text = _text(soup)
        if (page.stale_if_error or row.title not in page.text or _CONFLICT.search(text)
                or any((a, b) != (row.start_date, row.end_date) for a, b, _ in _dates(text))
                or any(d != row.deadline for d, _ in _all_deadlines(text, row.start_date))):
            return None
        docs.append(soup)
    application, logistics = docs
    cutoff = _deadline(application)
    if ([_text(h) for h in application.select("h1")] != [f"{name[1]} Tutorial Application"]
            or [_text(h) for h in logistics.select("h1")] != [row.title]
            or not cutoff or cutoff.casefold() != row.deadline_evidence.casefold() or cutoff not in form.text
            or not application.select_one('form[method="post"] [type="submit"]:not([disabled])')):
        return None
    prefix = f"The {name[2]} {name[1]} Tutorial will take place at "
    location = _paragraph(logistics, prefix)
    if (location not in venue.text or not location.startswith(prefix)
            or not re.fullmatch(r"\d+ [\w .'-]+, [\w '-]+, [A-Z]{2} \d{5}\.?", location[len(prefix):])):
        return None
    return location[len(prefix):].rstrip("."), location, cutoff
