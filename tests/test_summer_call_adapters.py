from datetime import date
from pathlib import Path

import pytest

from research_school_radar.cli import _load_sources
from research_school_radar.extract import extract_candidate
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page
from research_school_radar.page_validation import require_content_page
from research_school_radar.utils import load_yaml


def extract(name, text, html=""):
    source = next(s for s in _load_sources(Path("config/sources.yaml")) if s.name == name)
    page = Page(source.url, name, text, html, source, date(2026, 12, 22))
    return extract_candidate(page, load_yaml(Path("config/profile.yaml")), as_of=page.fetched_at)


def test_iaifi_application_and_housing_are_for_the_school():
    text = ("IAIFI Summer School. August 2–6, 2027 Boston/Cambridge, MA. Apply by February 8, 2027. "
            "There is no registration fee. Costs of dorm accommodations will be reimbursed by IAIFI, "
            "contingent upon attendance. Workshop housing is paid separately.")
    link = "https://app.smartsheet.com/b/form/fixture"
    record = extract("IAIFI Summer School", text, f'<a href="{link}">Apply by February 8, 2027</a>')
    assert record.application_link == link
    assert record.deadline == date(2027, 2, 8)
    assert record.location == "Boston/Cambridge, MA" and record.mode == "in-person"
    assert record.fee_eur == 0 and "accommodation" in record.funding_type
    assert "Workshop" not in record.funding_evidence
    weaker = extract("IAIFI Summer School", text.replace("Boston/Cambridge, MA", "TBD"))
    assert weaker.mode == "uncertain"


def test_ocnc_distinguishes_application_dates_and_course_dates():
    text = ("OIST Computational Neuroscience Course (OCNC 2027) July 5, 2027 - July 22, 2027 "
            "Applications January 1 - 31, 2027. Tuition fee 160,000JPY includes full board accommodation. "
            "Students and postdocs from domestic J-PEAKS partner institutions can receive travel support. "
            "Location OIST Seaside House")
    record = extract("OIST OCNC", text)
    assert record.start_date == date(2027, 7, 5)
    assert record.end_date == date(2027, 7, 22)
    assert record.application_opens == date(2027, 1, 1)
    assert record.deadline == date(2027, 1, 31) and record.deadline_status == "not_open"
    assert record.fee_eur == 960 and financial_terms(record).support_status == "conditional"
    assert extract("OIST OCNC", text.replace("OCNC 2027", "OCNC 2028")) is None


def test_whoi_does_not_invent_pdf_facts_from_a_landing_page():
    record = extract("WHOI GFD Program", "The application for summer 2027 is now open. Apply by February 5. "
                     "Geophysical Fluid Dynamics (GFD) Summer Program. Fellows work on a research project.")
    assert record.deadline == date(2027, 2, 5)
    assert record.application_link.endswith("/gfd-fellowships/application-materials/")
    assert record.start_date is None and record.fee_eur is None and not record.funding_available


def test_js_challenge_does_not_count_as_successful_empty_source():
    with pytest.raises(ValueError, match="access challenge"):
        require_content_page("<title>Client Challenge</title><p>Please enable JavaScript.</p>")
