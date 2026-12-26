"""Official call details which are easy to confuse with other participation options."""
import re
from urllib.parse import urlsplit

from .date_extraction import _date_ranges, _safe_parse_date
from .models import Page
from .school_agenda import residential_agenda


def iaifi_school(page: Page) -> dict:
    if page.source.layer == "discovery" or urlsplit(page.url).path.rstrip("/") not in {
        "/phd-summer-school", "/phd-summer-school.html",
    }:
        return {}
    return residential_agenda(
        page, form_host="app.smartsheet.com", location="Boston/Cambridge, MA",
        organizer="Institute for Artificial Intelligence and Fundamental Interactions (IAIFI)",
    )


def oist_ocnc(page: Page) -> dict:
    edition = re.fullmatch(r"/conference/OCNC-(20\d\d)/?", urlsplit(page.url).path)
    if not edition or f"OIST Computational Neuroscience Course (OCNC {edition[1]})" not in page.text:
        return {}
    body, _, call = page.text.rpartition("Applications ")
    schedule = [row for row in _date_ranges(body) if str(row[0].year) == edition[1]]
    application = _date_ranges(call.partition("Tuition fee")[0])
    price = re.search(r"Tuition fee ([\d,]+)\s*JPY includes full board accommodation\.", call)
    if (len(schedule) != 1 or len(application) != 1 or application[0][1] > schedule[0][0]
            or not price or "OIST Seaside House" not in call):
        return {}
    start, end, _ = schedule[0]
    opens, deadline, evidence = application[0]
    fields = {
        "programme_confirmed": True, "title": f"OIST Computational Neuroscience Course (OCNC {edition[1]})",
        "organizer": "Okinawa Institute of Science and Technology (OIST)",
        "mode": "in-person", "location": "OIST Seaside House, Okinawa, Japan", "mode_evidence": "OIST Seaside House",
        "start_date": start, "end_date": end,
        "application_opens": opens, "opening_evidence": evidence,
        "deadline": deadline, "deadline_evidence": evidence,
        "fee": f"JPY {price[1].replace(',', '')} includes full board accommodation", "fee_evidence": price[0],
    }
    support = re.search(r"Students and postdocs from domestic J-PEAKS partner institutions can receive travel support\.", call)
    if support:
        fields.update(funding_available=True, funding_type=["travel support"], funding_evidence=support[0],
                      funding_scope="Only students and postdocs at eligible Japanese J-PEAKS partners can receive travel support.")
    return fields


def whoi_gfd(page: Page) -> dict:
    """Preserve the HTML application call for review without inferring dates or stipend from an unparsed PDF."""
    if urlsplit(page.url).path.rstrip("/") != "/gfd-fellowships":
        return {}
    call = re.search(r"application for summer (20\d\d) is now open\. Apply by ([A-Z][a-z]+ \d{1,2})\.", page.text)
    if not call or "Geophysical Fluid Dynamics (GFD) Summer Program" not in page.text or "research project" not in page.text:
        return {}
    deadline = _safe_parse_date(f"{call[2]}, {call[1]}")
    if not deadline:
        return {}
    return {
        "programme_confirmed": True, "title": f"Geophysical Fluid Dynamics Summer Program Fellowships {call[1]}",
        "organizer": "Woods Hole Oceanographic Institution (WHOI)",
        "deadline": deadline, "deadline_evidence": call[0],
        "application_link": page.source.evidence_urls.get("application", page.url),
    }
