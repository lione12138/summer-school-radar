"""Verify an explicitly registered form with separate on-site and remote tracks."""
from __future__ import annotations

from copy import deepcopy
import re

from .date_extraction import _all_deadlines, _date_ranges
from .edition_links import _links, visible_programme_html
from .extract import _applications_closed, _applications_not_open
from .models import Candidate, Page
from .utils import clean_space


def _form_venue(form: Page, primary: Candidate) -> tuple[str, str] | None:
    soup = visible_programme_html(form)
    text = clean_space(soup.get_text(" "))
    periods = _date_ranges(text)
    if (len(periods) != 1 or periods[0][:2] != (primary.start_date, primary.end_date)
            or primary.title.replace("’", "'") not in form.title.replace("’", "'")
            or _all_deadlines(text) or _applications_closed(text) or _applications_not_open(text)):
        return None
    venue = re.search(
        re.escape(periods[0][2]) + r", ([\w ’'-]{2,65}(?:Campus|Yerleşkesi), "
        r"[\w ’'-]{2,80}, [\w ’'-]{2,40} [–-] [A-ZÀ-ÖØ-ÞİŞĞÜÇ]{3,32})\b", text,
    )
    if not venue or venue[0] not in form.text:
        return None
    forms = [f for f in soup.select("form") if "Face to Face" in f.get_text(" ")]
    if len(forms) != 1:
        return None
    entry = forms[0]
    if (not entry.select_one('[type="submit"]:not([disabled])')
            or entry.select_one('[disabled], [aria-disabled="true"]')):
        return None
    # Both labels must select distinct controls in the same radio group.
    controls = []
    for option in ("Face to Face (Prerequisites", "Online via Zoom"):
        labels = [label for label in entry.select("label") if clean_space(label.get_text(" ")).startswith(option)]
        if len(labels) != 1:
            return None
        label = labels[0]
        control = entry.find(id=label["for"]) if label.get("for") else label.find("input")
        if not control or control.get("type") != "radio" or not control.get("name"):
            return None
        controls.append(control)
    if controls[0] is controls[1] or controls[0]["name"] != controls[1]["name"]:
        return None
    return venue[1], venue[0]


def hybrid_application(root: Page, form: Page, primary: Candidate) -> Candidate | None:
    """Only called after the same-host, programme, freshness and document checks."""
    if (primary.mode != "uncertain" or primary.sessions or primary.source_conflicts
            or primary.deadline_status != "open" or not primary.start_date or not primary.deadline
            or primary.deadline >= primary.start_date or primary.fee_eur not in (None, 0)
            or not primary.funding_available or root.title != form.title
            or form.url not in {url for url, _ in _links(root)}):
        return None
    text = clean_space(visible_programme_html(root).get_text(" "))
    mode = re.search(r"\bYou may apply for either face-to-face \(F2F\) or online participation via Zoom\.", text)
    terms = re.search(r"\bF2F applicants are required to submit their academic transcript\(s\) "
                      r"F2F participation is limited to ([1-9]\d{0,2}) people\b", text)
    limits = set(re.findall(r"\bF2F participation is limited to (?:a maximum of )?(\d+)\b", text))
    fees = list(re.finditer(
        r"\bThere is no registration or participation fee for the ([^.;]{2,65}?[’']\d{2})"
        r"(?: Winter| Summer| Spring| Autumn)? School\.", text,
    ))
    support = re.search(
        r"\bAccommodation support will be provided to all selected F2F participants\. "
        r"Travel support \([^.)]{2,90}\) will be provided to selected F2F participants\. "
        r"International F2F applicants are welcome\. If selected, they will receive free accommodation; "
        r"however, international participants must cover their own travel expenses\s*\.", text,
    )
    if (not mode or not terms or limits != {terms[1]} or len(fees) != 1 or not support
            or f"({fees[0][1]})" not in primary.title
            or not fees[0][1].endswith(str(primary.start_date.year)[-2:])
            or re.search(r"\b(?:international|F2F) (?:participants|applicants) (?:must pay|are not eligible|"
                         r"will not|cannot|must cover)\b", text.replace(support[0], ""), re.I)
            or re.search(r"\b(?:closed|cancelled|postponed|full capacity|fully booked|online only|"
                         r"waiting list|waitlist|sold out|no longer)\b|[€$£]\s*\d|"
                         r"\b(?:fees?|tuition|costs?)\b", text.replace(fees[0][0], "") + " " + form.text, re.I)
            or not (venue := _form_venue(form, primary))):
        return None
    row = deepcopy(primary)
    row.location, row.evidence_excerpts["location"] = venue
    row.application_link = form.url
    row.evidence_sources.update(location=form.url, application_link=form.url)
    row.mode, row.mode_evidence = "hybrid", mode[0]
    # Preparation and priority groups may precede the transcript requirement.
    # Never inherit the separate statement for unrestricted online attendance.
    prefix = text[:terms.start()].rpartition("Application Requirements: ")[2]
    if len(prefix) > 360 or re.search(r"\b(?:online|zoom|remote|virtual)\b", prefix, re.I):
        return None
    row.eligibility = prefix + terms[0]
    row.fee, row.fee_eur, row.fee_evidence = fees[0][0], 0.0, fees[0][0]
    row.funding_evidence = row.funding_scope = support[0]
    return row
