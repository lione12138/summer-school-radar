"""Read a single registered course with a document-backed enrolment period."""
from datetime import date
import re
from urllib.parse import urljoin, urlsplit

from .date_extraction import _NAMED_DATE, _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .edition_links import registered_single_page, visible_programme_html
from .evidence_snippets import sentence_ends
from .fee_extraction import SUPPORTED_FEE_CURRENCIES, _PRICE
from .models import Page
from .urls import safe_external_url
from .utils import clean_space


_LABELS = {"Course dates", "Course fee", "Course format", "Study field", "Study group", "Location"}
_WITHDRAWN = re.compile(r"\b(?:cancelled|canceled|postponed|(?:applications?|registration) (?:are |is )?closed)\b", re.I)
_OTHER_PRICE = re.compile(r"[€£$]\s?\d|\b(?:EUR|USD|GBP) ?\d|\d ?(?:EUR|USD|GBP|[€£$])", re.I)
_ADDITIONAL_CHARGE = re.compile(
    rf"{_PRICE}|\d ?(?:(?:{'|'.join(sorted(SUPPORTED_FEE_CURRENCIES))}|Euros?)\b|[€£$])", re.I,
)
_TIMESTAMP = rf"({_NAMED_DATE}), (?:[01]\d|2[0-3]):[0-5]\d"
_PERIOD = re.compile(rf"Date & time: {_TIMESTAMP} [-–] {_TIMESTAMP} [A-Z]{{2,6}}(?: \([A-Za-z/_-]+\))?")
_CHARGE = re.compile(
    r"\bA (?:contribution|fee) of ([1-9]\d{0,4} (?:Euros?|EUR)) is charged for (?:lodging|accommodation) and meals\.", re.I,
)
_EXTRA_FEE = re.compile(
    r"\bThe application fee of ([1-9]\d{0,3}) EUR must be paid by the application deadline"
    r" \((\d{1,2} [A-Za-z]+)\)[^.]{0,40}\. The application fee is non-refundable\s?\."
    r" The course fee is (\d[\d ]{0,7}) EUR\s?\.(?: Includes: .{1,160}? Not included: [^.;]{1,90}(?= Please note|\.|$))?",
    re.I,
)


def _price(text: str, price: str, closing: date) -> dict:
    # Do not quote a discounted price or a small application charge as tuition.
    if not re.fullmatch(r"[1-9]\d{0,4} EUR", price):
        return {}
    remaining = text.replace(f"Course fee {price}", "", 1)
    if not _OTHER_PRICE.search(remaining) and not re.search(r"\bapplication fee\b", text, re.I):
        return dict(fee=price, fee_evidence=f"Course fee {price}")
    charges = list(_EXTRA_FEE.finditer(text))
    if len(charges) != 1:
        return {}
    charge = charges[0]
    tuition = price.split()[0]
    remaining = remaining.replace(charge[0], "").replace(f"Proof of payment of the application fee ({charge[1]} EUR)", "")
    if (charge[3].replace(" ", "") != tuition or _safe_parse_date(f"{charge[2]} {closing.year}") != closing
            or _OTHER_PRICE.search(remaining)):
        return {}
    return dict(fee=f"Course fee {price} + application fee of {charge[1]} EUR",
                fee_eur=int(tuition) + int(charge[1]), fee_evidence=charge[0])


def _attendance(text: str, place: str) -> dict:
    # A registration form is not remote teaching. Online lectures, however,
    # leave the proportion of in-person teaching unresolved even with an address.
    teaching = re.sub(r"\b(?:online application form|virtual tour|virtual open day)\b", "", text, flags=re.I)
    teaching = re.sub(r"(\bFuture study options [^.]{1,130}\b\d[- ]year )online "
                      r"(?=programme [^.]{1,360}\. Read more about (?:MA|MSc|BA|BSc) in )",
                      r"\1", teaching, flags=re.I)
    if (not re.search(r"[A-Za-z].*\d", place) or len(place) > 120
            or re.search(r"\b(?:online|virtual|remote|hybrid|distance learning|TBD|TBC)\b", teaching, re.I)):
        return dict(attendance_unconfirmed=True)
    return dict(location=place, mode="in-person", mode_evidence=f"Location {place}")


def _text(node) -> str:
    return clean_space(node.get_text(" "))


def _overview(article, text: str) -> str:
    """Use a contiguous teaching description in preference to the marketing lead."""
    heading = next((h for h in article.select("h2,h3") if _text(h).lower() in
                    {"course description", "course content", "course overview"}), None)
    if heading and (paragraph := heading.find_next("p")):
        body = _text(paragraph)
        if (sibling := paragraph.find_next_sibling()) and sibling.name == "p":
            body += " " + _text(sibling)
        ends = [end for end in sentence_ends(body + " ") if 80 <= end <= 650]
        if ends and body[:ends[-1]] in text:
            return body[:ends[-1]]
    return next((_text(n) for n in article.select("p") if 90 <= len(_text(n)) <= 650 and _text(n) in text), "")


def _portal(article, url: str) -> str:
    """Repeated calls to action must all point at the same active form."""
    links = set()
    for anchor in article.select("a[href]"):
        if not re.fullmatch(r"apply(?: now)?!?|(?:this )?registration form", _text(anchor), re.I):
            continue
        try:
            target = safe_external_url(urljoin(url, anchor["href"]))
            parts = urlsplit(target)
        except ValueError:
            return ""
        if (parts.scheme != "https" or parts.username is not None or target.partition("#")[0] == url
                or anchor.has_attr("disabled") or anchor.get("aria-disabled") == "true"):
            return ""
        links.add(target)
    return links.pop() if len(links) == 1 else ""


def _course_audience(article, text: str) -> str:
    """Retain all adjacent admission paragraphs, including residency or affiliation."""
    labels = [n for n in article.select("h2,h3,h4,h5")
              if _text(n) in {"Admission requirements", "Eligibility requirements"}]
    if len(labels) != 1:
        return ""
    label = labels[0]
    first = label.find_next(["p", "ul", "ol"])
    if not first:
        return ""
    parts = [_text(first)]
    if first.name == "p":
        for sibling in first.find_next_siblings():
            if sibling.name != "p":
                break
            parts.append(_text(sibling))
    quote = " ".join(parts)
    return quote if 25 <= len(quote) <= 1800 and f"{_text(label)} {quote}" in text else ""


def _residential_course(article, title: str, text: str) -> dict:
    """A mandatory residential contribution is a participant cost, even without tuition."""
    sections = [n for n in article.select("h2,h3") if _text(n).lower() == "course enrolment"]
    if len(sections) != 1 or not (intro := sections[0].find_next_sibling("p")):
        return {}
    dates = _date_ranges(_text(intro))
    if len(dates) != 1 or title not in _text(intro) or not intro.select_one("a[href]"):
        return {}
    start, end, span = dates[0]
    if [r[:2] for r in _date_ranges(text.partition("Course enrolment")[0])] != [(start, end)]:
        return {}
    calls = list(re.finditer(rf"\bLast day to register is ({_NAMED_DATE})\.", text))
    place = re.search(r"\bThe course is (?:being )?held at ([^.;]{3,80})\. Participants will be staying at [^.]{4,200}\.", text)
    charges = list(_CHARGE.finditer(text))
    if (len(calls) != 1 or not place or len(charges) != 1
            or re.search(r"\b(?:online|virtual|hybrid|remote|webinar|optional (?:housing|accommodation))\b", text, re.I)
            or not text.index(span) < calls[0].start() < place.start() < charges[0].start()):
        return {}
    return dict(start_date=start, end_date=end, duration_evidence=span, deadline=_safe_parse_date(calls[0][1]),
                deadline_evidence=calls[0][0], location=place[1], mode="in-person", mode_evidence=place[0],
                fee=charges[0][1], fee_evidence=charges[0][0])


def _hybrid_course(article, text: str) -> dict:
    """Count the dated in-person component, never an undated online introduction."""
    periods = list(_PERIOD.finditer(text))
    locations = re.findall(r"\bPlace: ([\w -]{2,48}) Format: On-site and online\b", text, re.I)
    deadlines = list(re.finditer(rf"Registration deadline: {_TIMESTAMP} [A-Z]{{2,6}}(?: \([A-Za-z/_-]+\))?", text))
    confirmations = re.findall(r"\bApplications are open until (\d{1,2}(?:st|nd|rd|th)? (?:of )?\w+ 20\d\d)\b", text)
    free = re.search(r"\bThe (?:summer school|winter school|course) is free of charge\.", text, re.I)
    if len(periods) != 1 or len(locations) != 1 or len(deadlines) != 1 or len(confirmations) != 1 or not free:
        return {}
    start, end = map(_safe_parse_date, periods[0].groups())
    deadline = _safe_parse_date(deadlines[0][1])
    if not start or not end or start.year != end.year or deadline != _safe_parse_date(confirmations[0]):
        return {}
    blocks = [_text(n) for n in article.select("ul,ol") if re.search(r"\bonline sessions?\b", _text(n), re.I)]
    if len(blocks) != 1 or len(blocks[0]) > 1000:
        return {}
    onsite = re.findall(r"\bon[- ]?site (?:courses?|sessions?) from (\d{1,2} \w+) to (\d{1,2} \w+) in "
                        + re.escape(locations[0]) + r"\b", blocks[0], re.I)
    if len(onsite) != 1 or [_safe_parse_date(f"{d} {start.year}") for d in onsite[0]] != [start, end]:
        return {}
    return dict(start_date=start, end_date=end, duration_evidence=periods[0][0], deadline=deadline,
                deadline_evidence=deadlines[0][0], location=locations[0], mode="hybrid", mode_evidence=blocks[0],
                fee="free of charge", fee_eur=0, fee_evidence=free[0])


def course_enrolment(page: Page) -> dict:
    """Only fill missing enrolment facts on a single, consistent course article."""
    timed = "Date & time:" in page.text and "Format: On-site and online" in page.text
    residential = "Course enrolment" in page.text and "Last day to register" in page.text
    if not (timed or residential) or not registered_single_page(page):
        return {}
    terms = _article_enrolment(page, timed) if timed != residential else {}
    if not terms and (_date_ranges(page.text) or _jsonld_events(page.html)):
        # A stray date on the same page must not resurrect a conflicting
        # or closed call through the generic date and price selectors.
        return {"source_conflicts": ["Course registration and teaching details could not be reconciled."]}
    return terms


def _article_enrolment(page: Page, timed: bool) -> dict:
    if (_WITHDRAWN.search(page.text)
            or re.search(r"\b(?:online[- ]only|fully online|waiting list|not open|closed|extended|sold out|"
                         r"optional (?:in-person|on[- ]?site)|no longer accepting)\b", page.text, re.I)):
        return {}
    labels = ("Date & time:", "Format:", "Registration deadline:") if timed else ("Course enrolment", "Last day to register")
    if any(page.text.count(label) != 1 for label in labels):
        return {}
    soup = visible_programme_html(page)
    articles = soup.select("article")
    if len(articles) != 1 or len(soup.select("h1")) != 1 or not (heading := articles[0].select_one("h1")):
        return {}
    article = articles[0]
    text, title = _text(article), _text(heading)
    if (text not in page.text or title not in page.title or not re.search(r"\b(?:course|school)\b", title, re.I)
            or not (portal := _portal(article, page.url))):
        return {}
    terms = _hybrid_course(article, text) if timed else _residential_course(article, title, text)
    if (not terms or not (deadline := terms.get("deadline"))
            or _ADDITIONAL_CHARGE.search(page.text.replace(terms["fee_evidence"], "", 1))
            or not (eligibility := _course_audience(article, text))):
        return {}
    start, end = terms["start_date"], terms["end_date"]
    if (not deadline < start < end or (end - start).days > 120
            or any((s, e) != (start, end) for s, e, _ in _date_ranges(page.text))
            or any(d != deadline for d, _ in _all_deadlines(page.text, event_start=start))
            or any((e["start_date"], e["end_date"]) != (start, end) for e in _jsonld_events(page.html))):
        return {}
    summary = _overview(article, text)
    # Keep eligibility rules, meal policies and secondary announcements out of the topic classifier.
    topics = (summary or title) if timed else text.partition("Admission requirements")[0]
    return dict(programme_confirmed=True, labelled_period=True, title=title, summary=summary,
                eligibility=eligibility, application_link=portal, topic_text=topics, **terms)


def course_information(page: Page) -> dict:
    """A unique, visible teaching period must agree with the whole document."""
    if ("Course dates" not in page.text or "Course format" not in page.text or not registered_single_page(page)
            or _WITHDRAWN.search(page.text)):
        return {}
    soup = visible_programme_html(page)
    titles = soup.select("h1")
    if len(titles) != 1 or not (title := clean_space(titles[0].get_text(" "))) or title not in page.title:
        return {}
    tables = [table for table in soup.select("table") if "Course dates" in table.get_text(" ")]
    if len(tables) != 1 or tables[0].find_parent(["aside", "header"]):
        return {}
    table = tables[0]
    values = {}
    for row in table.select("tr"):
        cells = row.find_all(["th", "td"], recursive=False)
        if len(cells) != 2:
            return {}
        label, value = (clean_space(cell.get_text(" ")) for cell in cells)
        if label in values or not value:
            return {}
        values[label] = value
    if (not _LABELS.issubset(values)
            or not re.fullmatch(r"(?:summer|winter|spring|autumn|short|advanced) course", values["Course format"], re.I)):
        return {}
    dates = _date_ranges(page.text)
    calls = _date_ranges(page.text, application_window=True)
    if len(dates) != 1 or len(calls) != 1 or _date_ranges(values["Course dates"]) != dates:
        return {}
    start, end, period = dates[0]
    opening, closing, window = calls[0]
    if not opening < closing <= start < end or opening.year != closing.year:
        return {}
    if any((e["start_date"], e["end_date"]) != (start, end) for e in _jsonld_events(page.html)):
        return {}
    visible = clean_space(soup.get_text(" "))
    label = f"Applications open {window}"
    statement = re.search(re.escape(label) + r"\.(?: Apply by (\d{1,2} [A-Za-z]+) for a \d+% discount on the course fee\.)?",
                          visible)
    if not statement:
        return {}
    quote = f"{clean_space(table.get_text(' '))} {statement[0]}"
    if quote not in visible or quote not in page.text or title not in page.text:
        return {}
    early = _safe_parse_date(f"{statement[1]} {opening.year}") if statement[1] else None
    if statement[1] and not (early and opening <= early < closing):
        return {}
    for cutoff, evidence in _all_deadlines(page.text, event_start=start):
        if cutoff != closing and not (cutoff == early and evidence in statement[0]):
            return {}
    price = _price(page.text, values["Course fee"], closing)
    if not price or price["fee_evidence"] not in visible:
        return {}
    return dict(title=title, programme_confirmed=True, start_date=start, end_date=end, labelled_period=True,
                duration_evidence=f"Course dates {period}", application_opens=opening, opening_evidence=label,
                deadline=closing, deadline_evidence=statement[0], eligibility=f"Study group {values['Study group']}",
                topic_text=f"{title} {values['Study field']} {values.get('Course topics', '')}",
                **price, **_attendance(visible, values["Location"]))
