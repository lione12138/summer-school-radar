from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.evidence import evidence_url
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space, load_yaml


TODAY = date(2026, 12, 29)
PROFILE = load_yaml(Path("config/profile.yaml"))
INDEX = "https://example.edu/summer/"
EDITION = "https://example.edu/editions/summer-school-2027/"
ARCHIVE = f"""<h1>Economics Summer School</h1>
<a href="{EDITION}">Applications open Summer School 2027 19 – 26 June 2027</a>
Summer School Editions Summer School 2026 20 – 27 June 2026. Previous fee €80.
Summer School 2025 21 – 28 June 2025."""
SCHOOL = f"""<a href="{INDEX}">Summer School</a>
Registrations open <h1>Summer School 2027</h1> Changing markets 19 – 26 June 2027, Lakes (Italy)
The economics summer school gives graduate students a chance to present their research.
All speakers will take part in person, and every lecture is followed by a discussion.
Apply by 1 May 2027
<h3>Application</h3>Applications are open to graduate students in economics.
The deadline to apply is May 1st . For a visa we recommend applying by March 1st.
<h3>Fees and Scholarships</h3><p>The participation fee is €2,800 .
The Foundation offers partial scholarships of €1,600 each, reducing the fee to €1,200
for selected applicants. Full scholarships are unavailable.</p>
Seven nights’ accommodation, from 19 to 26 June 2027 and full board are included.
<h2>Application form</h2>
<form method="post" action="{EDITION}"><input type="email"><button type="submit">Submit application</button></form>"""


def _pages(index=ARCHIVE, school=SCHOOL):
    source = Source("Economics Summer School", INDEX, "1", "continental Europe", "research_training_provider",
                    health_id="economics", programme_key="economics", follow_links=False,
                    evidence_urls={"programme": EDITION})
    child = replace(source, url=EDITION, registry_id=INDEX, notes="Linked from " + INDEX, health_id="")
    return [Page(s.url, title, clean_space(BeautifulSoup(html, "html.parser").get_text(" ")), html, s, TODAY)
            for s, title, html in ((source, source.name, index), (child, "Summer School 2027", school))]


def test_index_supplies_only_identity_and_active_edition():
    with evaluation_date(TODAY):
        row, = extract_with_programme_evidence(_pages(), PROFILE)
        row = apply_hard_filters(row, PROFILE)
        assert row.identity_key == "economics:2027"
        assert row.deadline == date(2027, 5, 1) and row.duration_days == 8
        assert row.source_url == INDEX and row.application_link == EDITION
        assert row.location == "Lakes (Italy)"
        assert row.fee_eur == 2800 and row.fee == "€2,800"
        assert financial_terms(row).support_status == "conditional" and not public_tier(row)
        assert "€1,200 for selected applicants" in row.funding_evidence
        for field in ("deadline", "duration", "mode", "funding", "fee"):
            assert evidence_url(row, field) == EDITION


@pytest.mark.parametrize("before,after", [
    ("€1,600", "€1,900"), ("selected applicants", "all applicants"), ("May 1st", "May 3rd"),
    ("19 to 26", "19 to 25"), ("Lakes (Italy)", "TBD"), ("in person", "fully online"),
    ("Registrations open", "Registrations closed"), (INDEX, "https://example.edu/other/"),
    ('type="submit"', 'type="submit" disabled'), ('type="email"', 'type="hidden"'),
    ('action="' + EDITION, 'action="https://unsafe.example.net/'), ("<p>", "<p hidden>"),
    ("<form", "Application fee €200 <form"), ("<form", "Remote participation available <form"),
])
def test_edition_needs_a_consistent_participant_offer_and_application_form(before, after):
    assert before in SCHOOL
    with evaluation_date(TODAY):
        assert not extract_with_programme_evidence(_pages(school=SCHOOL.replace(before, after)), PROFILE)


@pytest.mark.parametrize("index", [
    ARCHIVE.replace("19 –", "20 –"), ARCHIVE.replace("Applications open", "Archived"),
    ARCHIVE.replace("<a ", "<a hidden "), ARCHIVE.replace("<a ", "<a aria-disabled='true' "),
    ARCHIVE + '<a href="/other/">Applications open Winter School 2027</a>',
    ARCHIVE + "<p>Applications closed Summer School 2027</p>",
])
def test_old_or_ambiguous_school_link_does_not_authorize_join(index):
    with evaluation_date(TODAY):
        assert not extract_with_programme_evidence(_pages(index=index), PROFILE)
