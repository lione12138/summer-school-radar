"""Single-edition schools with an on-page registration form and a restricted fee waiver."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from .affiliate_fees import PARTNER_EXEMPTION, STUDENT_BURSARY
from .date_extraction import _MONTH_NAME, _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .edition_links import registered_single_page
from .financial_evidence import STUDENT_EXEMPTION
from .models import Page
from .urls import safe_external_url
from .utils import clean_space


def _text(node: Tag) -> str:
    return clean_space(node.get_text(" "))


def _section(main: Tag, name: str) -> Tag | None:
    labels = [h for h in main.select("h2,h3,h4") if _text(h).rstrip(":").casefold() == name]
    return labels[0].find_next_sibling() if len(labels) == 1 else None


def _lab_school(page: Page, main: Tag, text: str, period: tuple, due) -> dict:
    """Require a physical lab, a named campus and a deadline tied to the same intake."""
    start, end, dates = period
    title = _text(main.h1) if main.h1 else ""
    intro = re.search(rf"\bThe {re.escape(title)} \(([A-Z]{{3,12}})\) is a two-week program "
                      r"[^.]{12,160} aimed primarily at students [^.]{8,110}\. "
                      r"The lectures and experiments [^.]{5,180}all interested students are invited to apply\.", text)
    if (not intro or not page.title.startswith(title + " | ") or not title.startswith("Undergraduate School ")
            or not 10 <= (end - start).days <= 13 or text.count(STUDENT_BURSARY) != 1):
        return {}
    acronym = intro[1]
    place = re.search(rf"\b{acronym} is held annually at the (University of [\w -]{{2,56}}) since \d{{4}}\b", text)
    labs = [li for li in main.select("li") if re.fullmatch(
        r"Two weeks of [\w -]{2,36}lectures and lab activities at the [\w -]{3,68} \([A-Z]{2,12}\)", _text(li))]
    if (not place or not page.title.endswith(" | " + place[1]) or len(labs) != 1
            or STUDENT_BURSARY not in [_text(li) for li in labs[0].parent.select("li")]
            or re.search(r"\b(?:virtual|remote(?! video URL)|hybrid|online|optional|off-site|fees?|tuition|costs?)\b"
                         r"|[€£$]\s*\d", text.replace(STUDENT_BURSARY, ""), re.I)):
        return {}
    window = re.search(
        rf"\b{acronym} {start.year} will be held from {re.escape(dates)}\. "
        r"(Applications will be due ([A-Za-z]+, [A-Za-z]+ \d{1,2}, 20\d{2})\. "
        r"Late applications will not be considered\. References are due ([A-Za-z]+, [A-Za-z]+ \d{1,2}, 20\d{2})\.)", text)
    targets = [a for a in main.select("a[href]") if "Apply to " + acronym in _text(a)]
    if (not window or _safe_parse_date(window[2]) != due[0] or not (references := _safe_parse_date(window[3]))
            or not due[0] < references < start or len(targets) != 1
            or _text(targets[0]) != f"{due[1]} Apply to {acronym} {start.year}"
            or targets[0].has_attr("disabled") or targets[0].get("aria-disabled") == "true"
            or targets[0].find_parent(attrs={"aria-disabled": "true"})):
        return {}
    url = targets[0]["href"]
    # SlideRoom links carry the actual programme ID in the fragment.
    host = urlsplit(page.url).hostname or ""
    school = host.removeprefix("www.").partition(".")[0]
    if not safe_external_url(url) or not re.fullmatch(
            rf"https://[a-z0-9]+-{re.escape(school)}\.slideroom\.com/#/permalink/program/\d+", url):
        return {}
    return dict(eligibility=intro[0], location=place[1], mode="in-person", mode_evidence=_text(labs[0]),
                application_link=url, deadline=due[0], deadline_evidence=window[1],
                fee="No cost to students", fee_eur=0.0, fee_evidence=STUDENT_BURSARY, funding_available=True,
                funding_type=["travel grant"], funding_evidence=STUDENT_BURSARY, funding_scope=STUDENT_BURSARY)


def _partner_school(text: str, dates: str) -> dict:
    """The physical period controls duration. Ancillary virtual meetings do not extend it."""
    tariffs = list(PARTNER_EXEMPTION.finditer(text))
    onsite = re.search(r"\bThe on-site program, taking place in the city center of ([\w -]{2,54}), "
                       + re.escape(dates) + r" ?\. Prior, one online preparatory meeting will take place "
                       r"[^.]{2,55}\. An online closing session will take place the week after\.", text)
    if not onsite or len(tariffs) != 1:
        return {}
    venue = re.search(r"Location ?: The on-site program of the Summer School will take place "
                      rf"at ([\w -]{{2,45}} in {re.escape(onsite[1])})\.", text)
    remainder = re.sub(r"minus a € ?\d+ administrative cost", "", text.replace(tariffs[0][0], "", 1))
    if (not venue or re.search(r"[€$£]|\b(?:EUR|USD|GBP|tuition|online only|fully online|"
                               r"scholarships|scholarship (?:is )?(?:available|offered)|travel grants?|"
                               r"participation is free|registration is free)\b", remainder, re.I)):
        return {}
    return dict(location=venue[1], mode="hybrid", mode_evidence=onsite[0],
                fee="€" + tariffs[0]["normal"], fee_evidence=tariffs[0][0], funding_available=None,
                funding_type=[], funding_evidence="", funding_scope="")


def campus_terms(page: Page, soup: BeautifulSoup, period: tuple) -> dict:
    if not registered_single_page(page) or len(soup.select("main")) != 1 or _jsonld_events(page.html):
        return {}
    text = _text(soup.main)
    deadlines = _all_deadlines(text)
    if (len(deadlines) != 1 or deadlines[0][0] >= period[0] or period[2] not in text
            or _date_ranges(text) != [period] or period[0].year != period[1].year
            or re.search(r"\b(?:closed|postponed|fully booked|no longer accepting|school is cancelled)\b", text, re.I)):
        return {}
    if STUDENT_BURSARY in text:
        result = _lab_school(page, soup.main, text, period, deadlines[0])
    elif page.title.rsplit(" — ", 1)[0].endswith(f"School {period[0].year}"):
        result = _partner_school(text, period[2])
    else:
        return {}
    if any(result.get(key, "") not in page.text for key in
           ("location", "mode_evidence", "eligibility", "fee_evidence", "deadline_evidence")):
        return {}
    return result


def campus_call(page: Page, soup: BeautifulSoup) -> dict:
    """Resolve a registration cutoff only within the current school's own application."""
    if (page.url != page.source.url or not soup.main or len(soup.select("main form")) != 1
            or page.stale_if_error or not page.source.programme_key or page.source.layer not in {"1", "1.5"}):
        return {}
    main = soup.main
    registration = _section(main, "registration")
    venue = _section(main, "location")
    if not registration or not venue or not registration.form:
        return {}
    form = registration.form
    try:
        action = urljoin(page.url, str(form.get("action", "")))
    except ValueError:
        return {}
    if (not safe_external_url(action) or urlsplit(action).netloc != urlsplit(page.url).netloc
            or not form.select_one('input[type="file"]:not([disabled])')
            or not form.select_one('[type="submit"]:not([disabled])')):
        return {}

    # Read the call before the form controls. Some hosts punctuate the date
    # "February, 12, 2027". Normalize only this label and retain the raw quote.
    form_text = _text(form)
    if not form_text:
        return {}
    intro = _text(registration).partition(form_text)[0].strip()
    call = re.fullmatch(r"(Registration is open until [^.]{6,35}\.) (.+)", intro, re.I)
    if not call or not STUDENT_EXEMPTION.fullmatch(call[2]) or intro not in page.text:
        return {}
    text = _text(main)
    periods = _date_ranges(page.text)
    titles = [_text(h) for h in main.select("h1,h2")
              if re.search(r"\b(?:spring|summer|winter|autumn|fall) school\b", _text(h), re.I)]
    if (len(periods) != 1 or len(titles) != 1 or not page.title.startswith(titles[0])
            or not re.fullmatch(r"[\w ’'.-]{4,85} Campus, [\w -]{2,40}", _text(venue))
            or _jsonld_events(page.html) or _text(venue) not in page.text
            or re.search(r"\b(?:cancelled|postponed|closed|no longer|online|hybrid|virtual|fees?|tuition|costs?|"
                         r"scholarships?|deadline|session [ab12])\b|[$€£]|\b(?:USD|EUR|GBP)\b", text, re.I)):
        return {}
    start, end, schedule = periods[0]
    normalized = re.sub(rf"({_MONTH_NAME}), (?=\d)", r"\1 ", call[1], flags=re.I)
    dates = _all_deadlines(text.replace(call[1], normalized), event_start=start)
    if (start.year != end.year or schedule not in text or re.findall(r"\b20\d\d\b", titles[0]) != [str(start.year)]
            or len(dates) != 1 or dates[0][0] > start or dates[0][1] not in normalized):
        return {}
    result = dict(title=titles[0], deadline=dates[0][0], deadline_evidence=call[1],
                  location=_text(venue), mode="in-person", mode_evidence=_text(venue),
                  fee=call[2], fee_evidence=call[2], fee_eur=None)
    if organizers := _section(main, "organizers"):
        credit = re.fullmatch(r"This [\w -]{3,40} is organi[sz]ed by (?:the )?([^.]{4,180})\.?", _text(organizers))
        if credit and credit[1] in page.text:
            result["organizer"] = credit[1]
    audience = re.search(r"\bAre you an? (?:Master|PhD|graduate)\b.{10,460}?This school is [^.]{5,220}\.", text, re.I)
    if audience and audience[0] in page.text:
        result["eligibility"] = audience[0]
    lessons = re.search(r"\b(?:Lectures|Workshops|Practical sessions): ([^.]{20,260}\. [^.]{20,260}\."
                        r"(?: The detailed program(?:me)? will be announced shortly\.)?)", text)
    if lessons and lessons[1] in page.text:
        result["summary"] = lessons[1]
    # A registration form can offer unrelated disciplines in a selection list.
    result["topic_text"] = text.partition(call[1])[0]
    return result
