"""Corroborate a school date and city card with the daily agenda and residential terms."""
from datetime import timedelta
import re
from urllib.parse import urljoin, urlsplit

from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events
from .edition_links import _usable, visible_programme_html
from .fee_extraction import _PARTICIPATION_CHARGE
from .models import Page
from .utils import clean_space


_SCHOOL = re.compile(r"([A-Z][A-Z0-9]{2,12}) ((?:Summer|Winter|Spring|Autumn|Training) School)")
_CITY = re.compile(r"[A-ZÀ-Þ][\w'-]+(?:[ /][A-ZÀ-Þ][\w'-]+){0,3}, [A-ZÀ-Þ][\w'-]+(?: [A-ZÀ-Þ][\w'-]+){0,2}")
_CONFLICT = re.compile(
    r"\b(?:online|virtual|remote|hybrid|webinar|postponed|cancell?ed|closed|not yet open|sold out|"
    r"location|venue|take place in|held in|optional|except|subject to|only for|limited to|"
    r"(?:dorm|accommodations?|housing) (?:is |will )?not|travel (?:grants?|reimbursement))\b", re.I,
)


def _text(node) -> str:
    return clean_space(node.get_text(" ")) if node else ""


def _application(section, page: Page, deadline: str, *, structured: bool) -> str:
    links = [a for a in section.select("a[href]") if re.match(r"Apply\b", _text(a), re.I)]
    if (len(links) != 1 or _text(links[0]) != deadline or not deadline.startswith("Apply by ")
            or links[0].has_attr("disabled") or links[0].get("aria-disabled") == "true"):
        return ""
    if structured and _text(links[0].find_previous(["h1", "h2", "h3"])) not in {"Apply", "Application", "How to apply"}:
        return ""
    try:
        url = urljoin(page.url, links[0]["href"])
        if (_usable(url) and url != page.url
                and re.search(r"/(?:forms?|apply|applications?)/[\w-]{6,}/?$", urlsplit(url).path)):
            return url
    except ValueError:
        pass
    return ""


def _card(section, start, end, dates: str, host: str, school: str) -> dict:
    heading = section.select("h1")[-1]
    card = heading.find_next_sibling("ul")
    items = [_text(item) for item in card.select("li")] if card else []
    if (len(items) != 2 or items[0] != dates or not _CITY.fullmatch(items[1])
            or card.find_previous(["h1", "h2", "h3"]) is not heading):
        return {}
    agenda = [start + timedelta(days=n) for n in range((end - start).days + 1)]
    days = section.select("h3")
    if ([_text(h) for h in days] != [f"{d:%A, %B} {d.day}, {d.year}" for d in agenda]
            or any(_text(h.find_previous("h2")) not in {"Agenda", "Schedule", "Programme"} for h in days)):
        return {}
    # Match the institution to both the school and the reimbursement payer.
    about = [_text(h.find_next_sibling()) for h in section.select("h2") if _text(h) == "About"]
    if len(about) != 1:
        return {}
    overview = re.fullmatch(
        rf"(?:The )?((?:Institute|Center|Centre|Laboratory|University) [\w &-]{{4,110}} \({host}\)) [^.]+\. "
        rf"(The {school} will include lectures [^.]+\. .{{20,320}}\.)", about[0],
    )
    if not overview or not re.search(r"\b(?:hands-on|practical) .{0,60}\btutorials\b", overview[2], re.I):
        return {}
    return dict(organizer=overview[1], summary=overview[2], topic_text=overview[2],
                location=items[1], mode="in-person", mode_evidence=" ".join(items))


def residential_agenda(page: Page, *, form_host="", organizer="", location="") -> dict:
    """Confirm a single school, teaching dates and residential terms on the same page."""
    registered = bool(form_host and organizer and location and page.source.layer != "discovery")
    title = page.source.name if registered else page.title
    name = _SCHOOL.fullmatch(title)
    if not name or page.stale_if_error or title not in page.text or _jsonld_events(page.html):
        return {}
    host, school = name.groups()
    soup = visible_programme_html(page)
    headings = soup.select("h1")
    if not headings and not registered:
        return {}
    section = headings[-1].parent if headings else soup
    text = _text(section) if headings else page.text
    # A closed virtual channel does not close a separate residential call.
    in_person = re.sub(
        r"Will there be an option for virtual attendance\? Applications for virtual attendance are now closed\.",
        "", text,
    )
    periods = _date_ranges(text)
    if (len(periods) != 1 or _CONFLICT.search(in_person) or _PARTICIPATION_CHARGE.search(text)
            or not text or text not in page.text):
        return {}
    start, end, dates = periods[0]
    cutoffs = _all_deadlines(text, start)
    if not 3 <= (end - start).days < 28 or len(cutoffs) != 1 or not 0 <= (start - cutoffs[0][0]).days < 365:
        return {}
    url = _application(section, page, cutoffs[0][1], structured=bool(headings))
    if not url or (registered and urlsplit(url).hostname != form_host):
        return {}
    if headings:
        if [_text(h) for h in headings] != [title, f"{school} {start.year}"]:
            return {}
        fields = _card(section, start, end, dates, host, school)
        costs = [h.find_next_sibling() for h in section.select("h2") if _text(h) in {"Costs", "Fees"}]
        if not fields or len(costs) != 1 or not costs[0] or costs[0].name != "ul":
            return {}
        terms = _text(costs[0].find("li"))
        if not terms.startswith(f"There is no registration fee for the {school}. "):
            return {}
    else:
        # Compact registered notices need the known venue and the approved
        # form host. A discovery result cannot supply either of these facts.
        if f"{dates} {location}" not in text:
            return {}
        fields = dict(organizer=organizer, location=location, mode="in-person", mode_evidence=f"{dates} {location}")
        terms = text
    offer = re.search(
        rf"(There is no registration fee(?: for the {school})?\.) "
        rf"(Costs of (?:dorm )?accommodations? will be reimbursed by {host}, contingent upon attendance\.)"
        rf"( (?:Students|Participants) for the {school} are expected to cover the cost of travel\.)?", terms,
    )
    if not offer or text.count("reimbursed") != 1 or (headings and (not offer[3] or offer[0] != terms)):
        return {}
    # Keep optional workshop lodging separate. The school lunch can follow
    # the reimbursement and self-paid travel instruction in the same list.
    scope = offer[2] + (offer[3] or "")
    lunch = re.search(rf"{re.escape(scope)} (Lunch each day[^.]+will be provided during the {school}[^.]*\.)", text)
    fields.update(fee="no registration fee", fee_eur=0.0, fee_evidence=offer[1],
                  funding_available=True, funding_evidence=lunch[0] if lunch else scope, funding_scope=scope,
                  funding_type=["accommodation", "meals"] if lunch else ["accommodation"])
    if registered:
        fields["application_link"] = url
    return fields
