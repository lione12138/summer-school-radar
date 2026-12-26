"""Read the visible admission requirements and residential offer for one registered cohort."""
from __future__ import annotations

import re

from .financial_evidence import STIPEND_HOUSING
from .utils import clean_space


def _text(node) -> str:
    return clean_space(node.get_text(" "))


def _eligibility(soup, text: str) -> str:
    headings = [h for h in soup.select("h1,h2,h3,h4")
                if re.fullmatch(r"Eligibility(?: and Selection Criteria)?:?", _text(h), re.I)]
    if len(headings) != 1:
        return ""
    block = headings[0].find_next_sibling()
    if not block or block.name not in ("p", "ol", "ul"):
        return ""
    entry = _text(block)
    if not (entry in text and 50 < len(entry) <= 1000 and re.search(
        r"\b(?:undergraduate|university students?|graduate students?)\b", entry, re.I,
    )):
        return ""
    # Do not truncate a numbered list at the first U.S. abbreviation or
    # omit a priority/exception in the same paragraph.
    if re.search(r"\b(?:citizens?|nationality|permanent residents?)\b", entry, re.I):
        return entry
    return ""


def _campus_award(soup, text: str, when: str) -> dict:
    """The same host must appear in both the research stay and the guaranteed housing."""
    if re.search(r"\b(?:remote|hybrid|online|virtual|optional housing|off-campus|cancelled|postponed)\b", text, re.I):
        return {}
    # In some calls the logistics block lists compensation separately
    # from the rooms. Do not label those rooms as a paid benefit.
    logistics = re.search(
        rf"\bLogistics Dates\s*:\s*{re.escape(when)} \(\d+ weeks\) "
        r"(Compensation\s*:\s*stipend provided \(\$[\d,]+ per week, for \d+ weeks\), travel expense covered) "
        r"Housing\s*:\s*Rooms in [^.;]{2,90}, close to campus\b", text,
    )
    host = re.search(
        r"\b(?:The )?(Department of [\w -]+ at ([A-Z][\w -]+ University in (?:St\. )?[A-Z][\w -]+)) "
        r"is (?:excited to )?host an? (?:NSF-funded )?Research Experiences? for Undergraduates "
        r"\(REU\) program, entitled:\s*([^,.;]{5,90}),", text,
    )
    if logistics and host and re.search(r"\bparticipants take part in [^.]{0,65}\ba campus tour\b", text, re.I):
        return dict(title=f"Research Experience for Undergraduates – {host[3]}", organizer=host[1],
                    mode="in-person", location=host[2], mode_evidence=logistics[0],
                    funding_type=["stipend", "travel grant"], funding_available=True,
                    funding_evidence=logistics[1])
    offers = [node for node in soup.select("p") if _text(node) == "Participants will receive:"]
    if len(offers) != 1:
        return {}
    items = offers[0].find_next_sibling()
    if not items or items.name not in {"ol", "ul"}:
        return {}
    benefits = [_text(item) for item in items.find_all("li", recursive=False)]
    if len(benefits) < 2:
        return {}
    package = " ".join([_text(offers[0]), *benefits[:2]])
    housing = STIPEND_HOUSING.fullmatch(package)
    if (not housing or package not in text
            or re.search(r"\b(?:if|may|only|limited|except|subject to|not guaranteed)\b", _text(items), re.I)):
        return {}
    host = housing[1]
    statement = re.search(r"\bresearch experience at (?:[Tt]he )?" + re.escape(host) + r"\.", text)
    if not statement or not re.search(r"Mentoring by researchers at (?:[Tt]he )?" + re.escape(host) + r"\b", text):
        return {}
    result = dict(location=host, mode="in-person", mode_evidence=statement[0],
                  funding_available=True, funding_evidence=package, funding_type=["stipend", "accommodation support"])
    # A generic REU heading may have a subject and dates directly below it.
    headings = soup.select("h1")
    if len(headings) == 1 and re.fullmatch(r"Research Experiences? for Undergraduates", _text(headings[0])):
        titles = [_text(h).removesuffix(" | " + when) for h in soup.select("h2")
                  if _text(h).endswith(" | " + when) and _text(h) in text]
        if len(titles) == 1 and 8 < len(titles[0]) < 80:
            result["title"] = f"{_text(headings[0])} – {titles[0]}"
    return result


def cohort_terms(soup, text: str, when: str) -> dict:
    result = _campus_award(soup, text, when)
    if entry := _eligibility(soup, text):
        result["eligibility"] = entry
    # Housing arranged by the host and paid from a stipend is not an
    # independent free dormitory. Keep the complete terms together.
    paragraphs = [_text(p) for p in soup.select("p")]
    terms = [p for p in paragraphs if p in text and len(p) <= 900
             and re.match(r"Travel costs to/from [\w -]+ will be covered for participants\b", p)
             and "Accommodation will be arranged" in p
             and "Students will receive a stipend intended to cover" in p]
    if len(terms) == 1 and not result.get("funding_evidence"):
        result["funding_evidence"] = terms[0]
    return result
