from datetime import date
from types import SimpleNamespace

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import extract_candidate
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.registered_call import labelled_call
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 26)
SCHEDULE = "The in-person portion of the summer school will run from June 1 to July 15, 2027 ."
AWARD = ("Successful applicants will receive paid round-trip travel to Mesa, AZ, on-campus housing "
         "for the duration of the school, and a stipend totaling $3200 for the six weeks.")
DUE = "The online application is due by January 24, 2027 at 11:59 pm MST"
ENTRY = ("Students pursuing an undergraduate degree who are not graduating seniors are eligible to apply. "
         "Applicants must be U.S. citizens or permanent residents. Qualified applicants should have "
         "completed introductory physics courses. Preference will be given to first-generation students.")
HTML = f"""<main><h1>Engineering Summer School</h1>
    <p>The Institute for Engineering (TIE) at Western State University is proud to announce the
    2027 TIE Summer School on Materials Science. The programme includes field trips and lectures.</p>
    <h2>Information</h2><p>{SCHEDULE} {AWARD} {DUE} . Results will follow in March.</p>
    <h3>Eligibility</h3><p>{ENTRY}</p>
    <h3>Funding</h3><p>The school is funded by an institutional grant.</p>
    <h3>The 2026 Summer School</h3><p>Participants worked on astronomy.</p>
    <h2>Application</h2><p>Click here for the form. {DUE} .</p></main>"""


def page(html=HTML):
    source = Source("Institute", "https://example.edu/school", "1.5", "North America",
                    "summer_school", programme_key="research-school")
    return Page(source.url, "Engineering Summer School",
                clean_space(BeautifulSoup(html, "html.parser").get_text(" ")), html, source, DAY)


def test_timed_application_matches_schedule_and_preserves_the_entire_audience():
    p = page()
    c = extract_candidate(p, {"preferred_topics": ["materials science", "astronomy", "physics"]}, as_of=DAY)
    assert c.title == "2027 TIE Summer School on Materials Science"
    assert c.organizer == "Institute for Engineering (TIE) at Western State University"
    assert c.topic_keywords == ["materials science"]
    assert c.location == "Mesa, AZ" and c.mode == "in-person"
    assert c.start_date == date(2027, 6, 1) and c.end_date == date(2027, 7, 15)
    assert c.deadline == date(2027, 1, 24) and c.deadline_evidence == DUE
    assert c.eligibility == ENTRY
    assert c.funding_available and c.funding_evidence == AWARD
    assert set(c.funding_type) == {"travel grant", "accommodation support", "stipend"}
    assert not c.fee
    terms = financial_terms(c)
    assert terms.support_status == terms.travel_support == "offered"
    assert terms.accommodation == "covered" and terms.meals == "unknown"
    assert all(quote in p.text for quote in (c.title, c.organizer, c.mode_evidence, c.duration_evidence,
                                            c.deadline_evidence, c.funding_evidence, c.eligibility))


@pytest.mark.parametrize("html", [
    HTML.replace("The online application", "The scholarship application"),
    HTML.replace(AWARD, AWARD + " " + AWARD.replace("Mesa", "Denver")),
    HTML.replace("Results will", "Location: Denver. Results will"),
    HTML.replace("11:59 pm MST", "noon", 1),
    HTML.replace("January 24", "January 25", 1),
    HTML.replace("11:59 pm MST", "11:59 am MST", 1),
    HTML.replace("January", "August"),
    HTML.replace("January 24, 2027", "January 24"),
    HTML.replace("2027 TIE", "2025 TIE"),
    HTML.replace(SCHEDULE, SCHEDULE + " Other school: June 3 to July 4, 2027."),
    HTML.replace(SCHEDULE, "Online-only event. " + SCHEDULE),
    HTML.replace("The in-person portion", "The optional portion"),
    HTML.replace("will receive", "may receive"),
    HTML.replace("on-campus housing", "an optional tour"),
    HTML.replace("Results will", "Only selected students receive support. Results will"),
    HTML.replace("Click here", "Application deadline: February 8, 2027. Click here"),
    HTML.replace("Information</h2><p>", "Information</h2><p hidden>"),
])
def test_disputed_or_restricted_campus_benefits_do_not_supply_a_new_cutoff(html):
    result = labelled_call(page(html))
    assert not result.get("deadline")
    assert not result.get("funding_available")


def test_multiple_eligibility_paragraphs_and_a_package_without_a_stipend():
    extra = "Students must attend for the full period."
    without_cash = AWARD.split(", and a stipend")[0] + "."
    result = labelled_call(page(HTML.replace(ENTRY, ENTRY + "</p><p>" + extra).replace(AWARD, without_cash)))
    assert result["eligibility"] == ENTRY + " " + extra
    assert result["funding_type"] == ["travel grant", "accommodation support"]


@pytest.mark.parametrize(("quote", "travel", "housing"), [
    (AWARD.replace("Successful applicants", "Admitted students"), "offered", "covered"),
    ("Subject to available funding, " + AWARD, "conditional", "conditional"),
    ("Only selected participants qualify. " + AWARD, "conditional", "conditional"),
    (AWARD.replace("will receive", "will not receive"), "unknown", "unknown"),
    (AWARD.replace("will receive", "may apply for"), "unknown", "unknown"),
    (AWARD.replace("Successful applicants", "Invited speakers"), "unknown", "unknown"),
    ("Last year " + AWARD, "unknown", "unknown"),
    ("Participants must pay for their own travel.", "not_covered", "unknown"),
])
def test_costs_come_only_from_the_benefits_actually_promised(quote, travel, housing):
    terms = financial_terms(SimpleNamespace(funding_available=True, funding_evidence=quote,
                                            funding_scope="", fee="", fee_eur=None))
    assert (terms.travel_support, terms.accommodation) == (travel, housing)
