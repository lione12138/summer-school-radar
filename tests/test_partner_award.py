"""A waiver for everyone and a selective travel award are different claims."""
from datetime import date
from dataclasses import replace

from bs4 import BeautifulSoup
import pytest

from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 26)
URL = "https://school.edu/school/"
FORM = URL + "apply/"
TITLE = "Summer School on Learning Theory"
FEE = "Tuition is covered by the project for all participants, and there is no application fee."
SUPPORT = ("The ABC covers travel and stay (accommodation) for about 18–24 students; "
           "meals are not covered.")
AUDIENCE = "Advanced Bachelor's students with a strong mathematical background. Open to applicants worldwide."
ROOT = f"""
<main><h1>{TITLE}</h1>
<div>When July 19 – 30, 2027 Where Institute of Computing, University of Reading, UK</div>
<div>Cost Tuition covered by the project · No application fee · ABC funding (travel and stay)
for ~18–24 selected students from our partner universities</div>
Application deadline January 31, 2027 <a href="/school/apply/">Apply now</a>
<h2>What it is</h2><p>Our annual summer school run jointly by SIMD and QAI, funded by ABC.</p>
<h2>Who should apply</h2><p>{AUDIENCE} Application deadline: January 31, 2027.</p>
<h2>Funding</h2><p>{FEE} The ABC funds travel and stay (accommodation) for ~18–24 students;
meals are not covered. This funding is only available to students from the project's partner
universities in Europe. Students from other universities are welcome to apply for the unfunded places;
partner-university students have priority.</p>
<details><summary>Who can receive ABC funding?</summary>
Only students from the project's partner universities. {SUPPORT}</details></main>
<script type="application/ld+json">
{{"@type":"EducationEvent","name":"{TITLE}","url":"{URL}",
  "startDate":"2027-07-19","endDate":"2027-07-30",
  "location":{{"name":"Institute of Computing, University of Reading"}},
  "eventAttendanceMode":"https://schema.org/OfflineEventAttendanceMode"}}
</script>"""
APPLICATION = f"""
<main><h1>Apply for the Summer School</h1>
Applications for the Learning Theory Summer School are open. Apply online by January 31, 2027 .
Choose "{TITLE}". There is no application fee.
<a href="/school/">Summer School page</a></main>"""


def result(html=ROOT, form=APPLICATION, stale=False, day=DAY):
    src = Source("University of Reading", URL, "1", "Europe", "research_training_provider",
                 programme_key="learning-theory", evidence_urls={"application": FORM}, follow_links=False)

    def page(source, body):
        text = clean_space(BeautifulSoup(body, "html.parser").get_text(" "))
        return Page(source.url, TITLE, text, body, source, day)

    pages = [page(src, html)]
    if form:
        linked = replace(src, url=FORM, notes="Linked from " + URL)
        pages.append(replace(page(linked, form), stale_if_error=stale))
    with evaluation_date(day):
        [record] = extract_with_programme_evidence(pages, {})
        record = apply_hard_filters(record, {})
        return record, public_tier(record)


def test_tuition_covered_for_everyone_does_not_imply_a_universal_travel_award():
    row, tier = result()
    assert row.fee_eur == 0 and row.fee_evidence == FEE
    assert row.organizer == "SIMD and QAI" and row.organizer in row.summary
    assert "University of Reading" in row.location
    assert row.deadline == date(2027, 1, 31) and row.application_link == FORM
    assert row.evidence_sources["application_link"] == FORM
    assert row.evidence_sources["fee_evidence"] == row.evidence_sources["funding_evidence"] == URL
    assert row.deadline_evidence in APPLICATION and row.evidence_sources["deadline"] == FORM
    assert row.eligibility == AUDIENCE
    assert SUPPORT in row.funding_evidence and "partner universities" in row.funding_evidence
    assert "unfunded places" in row.funding_scope
    assert row.evidence_excerpts["funding_scope"] == row.funding_scope
    assert row.mode_evidence in ROOT and "Where Institute" in row.mode_evidence
    terms = financial_terms(row)
    assert terms.meals == "not_covered"
    assert terms.travel_support == terms.accommodation == terms.support_status == "conditional"
    assert tier == "competitive" and row.identity_key == "learning-theory:2027"


@pytest.mark.parametrize("form", [
    "", APPLICATION.replace(TITLE, "Another School"), APPLICATION.replace("January 31", "January 30"),
    APPLICATION.replace("/school/", "/other/"), APPLICATION.replace("are open", "are closed"),
    APPLICATION.replace("are open", "are not yet open"), APPLICATION + " Application deadline February 12, 2027.",
    APPLICATION + ' Choose "Another School".', APPLICATION + " July 19 – 31, 2027.",
    APPLICATION + " All participants receive funding.", APPLICATION + " A €900 registration fee is required.",
    APPLICATION + " Tuition: EUR 500.", APPLICATION + " Meals are included.",
    APPLICATION.replace("There is no application fee", "Application fee: EUR 16"),
    APPLICATION.replace("Choose", "<del>Choose").replace('". There', '".</del> There'),
])
def test_unverified_or_conflicting_application_cannot_fall_back_to_an_ordinary_listing(form):
    row, tier = result(form=form)
    assert not tier and row.source_conflicts


@pytest.mark.parametrize("before,after", [
    ("2027-07-30", "2027-07-29"), ("OfflineEvent", "OnlineEvent"), ("Where Institute", "Where Another Institute"),
    ("18–24 selected", "17–19 selected"), ("18–24 students;", "18–22 students;"),
    ("<details>", "<details hidden>"), ("for all participants", "for some participants"),
    ("Only students", "All students"), ("meals are not covered", "meals are covered"),
    ('href="/school/apply/"', 'href="https://other.edu/apply/"'),
])
def test_all_visible_claims_must_agree(before, after):
    row, tier = result(html=ROOT.replace(before, after, 1))
    assert not tier and row.source_conflicts


def test_stale_form_and_past_deadline_cannot_authorize_publication():
    assert not result(stale=True)[1]
    assert not result(day=date(2027, 2, 1))[1]
