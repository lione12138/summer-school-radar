from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from research_school_radar.cli import _load_sources
from research_school_radar.evidence import evidence_url
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


SOURCE = next(s for s in _load_sources(Path("config/sources.yaml"))
              if s.programme_key == "florence-research-methodology")
URL = SOURCE.evidence_urls["application"]
PROFILE = {"hard_filters": {"minimum_duration_days": 4}}
SHARED = """<p>In this edition, the registration is free of charge. It includes coffee breaks.
It does not include: lunches, travel and lodging.</p>
<p>Participants who also attend the closing lecture on the 22nd January, receive 1 additional Credit.</p>"""
HOME = f"""<h1>Research Methodology</h1>
<p>18-22 January 2027 Florence about In January 2027, the University of Florence will host
five days of advanced training. The 13th Research Methodology Winter School (18-22 January 2027)
offers classes in research methods for doctoral students.</p>
<a href="{URL}">Registration</a>{SHARED}
<p>December 16, 2026 : Applications for registration are officially open!</p>
<p>January 06, 2027 : Application for registration deadline (or before due to limited availability)</p>
<p>December 31, 2026 : Deadline for requests to cancel registration.</p>"""
FORM = f"""<p>Application for registration deadline 06/01/2027</p>
<a href="https://docs.google.com/forms/d/e/event_form/viewform">Google form</a>{SHARED}
<p>Attendees from all countries are welcome. Master degree is a basic requirement.
We look forward to meeting you in person!</p>"""


def check(home=HOME, form=FORM, *, stale=False, today=date(2026, 12, 30)):
    def page(src, body, title):
        text = clean_space(BeautifulSoup(body, "html.parser").get_text(" "))
        return Page(src.url, title, text, body, src, today)
    child = replace(SOURCE, url=URL, registry_id=SOURCE.source_id, notes=f"Linked from {SOURCE.url}")
    pages = [page(SOURCE, home, "Winter School")]
    if form:
        pages.append(replace(page(child, form, "Registration and Contacts"), stale_if_error=stale))
    with evaluation_date(today):
        rows = extract_with_programme_evidence(pages, PROFILE)
        if not rows:
            return None, ""
        row = apply_hard_filters(rows[0], PROFILE)
        return row, public_tier(row)


def test_confirmed_registration_deadline_outlasts_cancellation_date():
    row, tier = check(today=date(2027, 1, 2))
    assert tier == "low-fee"
    assert row.application_opens == date(2026, 12, 16) and row.deadline == date(2027, 1, 6)
    assert row.application_link == URL and row.location == "Florence"
    assert "limited availability" in row.deadline_evidence
    assert "closing lecture" in row.summary and "Master degree" in row.eligibility
    assert "does not include" in row.fee_evidence
    assert evidence_url(row, "eligibility") == URL and evidence_url(row, "mode") == URL
    assert not check(today=date(2026, 12, 15))[1] and not check(today=date(2027, 1, 7))[1]


@pytest.mark.parametrize("bad", [
    "", FORM.replace("06/01/2027", "01/06/2027"), FORM.replace("22nd", "24th"),
    FORM.replace("free of charge", "€850"), FORM.replace("docs.google.com", "forms.invalid"),
    FORM.replace("<a ", "<a disabled "), FORM + " Registration is closed.",
    FORM + " Applications postponed.", FORM.replace("in person", "online"),
])
def test_invalid_registration_does_not_fill_the_main_page(bad):
    assert not check(form=bad)[1]


def test_no_stale_or_unlinked_registration():
    assert not check(stale=True)[1]
    assert not check(home=HOME.replace(URL, "/past/"))[1]
    assert not check(home=HOME.replace("January 06", "January 05"))[1]
