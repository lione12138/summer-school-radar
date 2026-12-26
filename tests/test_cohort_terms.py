from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.ai_home import _merge_topic_evidence
from research_school_radar.extract import extract_candidate
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.parse import is_excluded_programme
from research_school_radar.registered_call import labelled_call
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space

DAY = date(2026, 12, 26)
PORTAL = "https://etap.nsf.gov/award/123/opportunity/456"
REU = f"""
<h1>Research Experience for Undergraduates</h1><h2>Scientific Computing | June 1st - August 3rd, 2027</h2>
<p>NSF summer research projects. A computing research experience at The University of Example.
Mentoring by researchers at The University of Example. Apply before April 1, 2027.</p>
<a href="{PORTAL}">Apply now</a><a href="https://etap.nsf.gov/sso/sign-in">Sign in</a>
<h3>Eligibility</h3><ol><li>Enrolled as an undergraduate student in good standing and plan to complete
an undergraduate degree program at a U.S. college or university.</li>
<li>At least 18 years of age.</li><li>A U.S. citizen or permanent resident of the U.S.</li></ol>
<h3>Stipend</h3><p>Participants will receive:</p>
<ul><li>A $6,300 stipend.</li><li>Housing + $700 meal card at The University of Example.</li>
<li>Travel grants for a later conference are available to selected participants.</li></ul>
"""


def page(markup):
    source = Source("Example University", "https://example.edu/summer", "1", "global",
                    "research_training_provider", programme_key="example")
    soup = BeautifulSoup(markup, "html.parser")
    return Page(source.url, soup.h1.get_text(), clean_space(soup.get_text(" ")), markup, source, DAY)


def candidate(markup):
    with evaluation_date(DAY):
        profile = {"financial_access": {"approximate_currency_to_eur": {"EUR": 1.0}}}
        return extract_candidate(page(markup), profile)


def test_residential_offer_keeps_eligibility_and_separate_conference_award():
    row = candidate(REU)
    assert row.deadline == date(2027, 4, 1)
    assert row.application_link == PORTAL
    assert row.mode == "in-person" and row.location == "University of Example"
    assert "Scientific Computing" in row.title and "permanent resident" in row.eligibility
    assert "$6,300" in row.funding_evidence and "conference" not in row.funding_evidence
    terms = financial_terms(row)
    assert terms.support_status == "offered" and terms.accommodation == "covered"
    assert terms.meals == terms.travel_support == "unknown"
    assert is_excluded_programme(page(REU).text + " Apply for our degree program.")


@pytest.mark.parametrize("change", [
    REU.replace("card at The University of Example", "card at The University of Elsewhere"),
    REU.replace("will receive:", "may receive:"),
    REU + "<p>Remote participation available.</p>",
    REU.replace("Housing +", "Optional housing +"),
])
def test_no_physical_attendance_from_unrelated_or_conditional_housing(change):
    assert "mode" not in labelled_call(page(change))


@pytest.mark.parametrize("markup", [
    REU.replace("etap.nsf.gov/award", "etap.nsf.gov.example.com/award"),
    REU.replace("Apply now", "Old application"),
    REU + f'<a href="{PORTAL}9">Other award</a>',
    REU.replace("<a href=", "<a hidden href="),
])
def test_only_one_visible_and_official_application_target(markup):
    assert not labelled_call(page(markup)).get("application_link")


def test_offer_limits_and_denials_are_independent_from_proposed_fee():
    call = """<h1>Summer School in Algebra</h1>In-person summer school in algebra.
    It will take place in Hamburg between 26-30 July 2027. Application deadline: 15 January 2027.
    The total fee for the programme is €590. """
    denied = candidate(call + "What are the preconditions for the scholarship? We can’t offer any scholarship this year.")
    assert denied.location == "Hamburg"
    assert denied.fee_eur == 590 and denied.funding_available is not True
    limited = candidate(call + "We offer up to 10 fully funded scholarships, covering accommodation and travel expenses.")
    terms = financial_terms(limited)
    assert terms.support_status == terms.accommodation == terms.travel_support == "conditional"
    separate = candidate(call + "We cannot offer any scholarships. All students receive a stipend of $600.")
    assert "stipend" in separate.funding_type


SUBMISSION = """
<h1>Summer School 2027</h1><h3>Climate Change and Society</h3>
<p>Summer School of the Research Institute to be held at Example University (Germany), June 15-18, 2027</p>
<p>The summer school addresses doctoral researchers.</p>
<p>There are no registration fees associated with the summer school.
Lunch and accommodation (incl. breakfast) for four nights (June 15-19, 2027)
for early-career participants will be covered by the institute.
Participants are asked to make their own travel arrangements and cover their travel costs.</p>
<p>Please submit an abstract describing how your research relates to the summer school
until March 1st, 2027, to the Organizing Committee.</p>
<p>Decisions on acceptance to the summer school will be communicated by April 20th, 2027.</p>
"""


def test_application_abstract_is_not_a_separate_conference_or_lodging_period():
    row = candidate(SUBMISSION)
    assert row.duration_days == 4 and row.deadline == date(2027, 3, 1)
    terms = financial_terms(row)
    assert terms.support_status == terms.accommodation == "conditional"
    assert terms.travel_support == "not_covered"
    assert "deadline" not in labelled_call(page(SUBMISSION.replace("to the summer school will", "to the conference will")))
    assert "deadline" not in labelled_call(page(SUBMISSION.replace("March 1st", "July 1st")))
    assert "deadline" not in labelled_call(page(SUBMISSION + "<p>Please submit an abstract for the conference.</p>"))


def test_scoped_overview_excludes_topics_from_other_sections():
    row = candidate(REU)
    row.topic_evidence = {"computing": "Scientific Computing"}
    row.evidence_sources["topic_evidence"] = row.source_url
    other = {"value": "physics", "evidence_ids": ["E1"], "resolved_evidence_texts": ["Particle physics"]}
    item = {"llm_extraction": {"topics": other}}
    _merge_topic_evidence(row, item, {"preferred_topics": ["physics"]})
    assert row.topic_evidence == {"computing": "Scientific Computing"}
    row.evidence_sources.clear()
    _merge_topic_evidence(row, item, {"preferred_topics": ["physics"]})
    assert "physics" in row.topic_keywords
