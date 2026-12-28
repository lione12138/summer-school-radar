"""Read a single labelled course table together with its adjacent call."""
from datetime import date
import re

from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .edition_links import registered_single_page, visible_programme_html
from .models import Page
from .utils import clean_space


_LABELS = {"Course dates", "Course fee", "Course format", "Study field", "Study group", "Location"}
_WITHDRAWN = re.compile(r"\b(?:cancelled|canceled|postponed|(?:applications?|registration) (?:are |is )?closed)\b", re.I)
_OTHER_PRICE = re.compile(r"[€£$]\s?\d|\b(?:EUR|USD|GBP) ?\d|\d ?(?:EUR|USD|GBP|[€£$])", re.I)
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
