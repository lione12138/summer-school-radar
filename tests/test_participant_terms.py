from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.date_extraction import _all_deadlines, _date_ranges, application_opening
from research_school_radar.extract import _extract_mode, _funding_offer_match, extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import fee_options, financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.participant_terms import participant_terms
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.provider_content import course_body
from research_school_radar.publication import has_meaningful_title, public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.source_yield import explain_empty_sources
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 27)
TITLE = "Applied Statistics Summer School 2027"
URL = "https://school.example.edu/summer"
INFO = f"{TITLE}. June 14–25, 2027, University of Example. Application deadline: March 1, 2027. "
CASH = "Accepted students receive approximately $600 per week for ten weeks in financial support."
ROOM = " Summer housing is available at a local college. Accepted students are responsible for housing, room and board costs."


def page(html):
    source = Source("University", URL, "1", "Europe", "research_training_provider", programme_key="summer")
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(URL, TITLE, text, html, source, DAY)


def terms(text):
    record = page(INFO + text)
    return participant_terms(record, _date_ranges(record.text)[0])


def candidate(text):
    with evaluation_date(DAY):
        return extract_candidate(page(INFO + text), {"financial_access": {"approximate_currency_to_eur": {"EUR": 1}}})


COURSE = """<div><h3>ABC Practical Course</h3><h1>Population biology</h1>
<p>05 – 12 June 2027 | Padua, Italy</p></div>
Registration Deadline 29 January 2027
<h2>About the Practical Course</h2> This in-person course provides research training in population biology.
<h2>Registration</h2> STUDENTS/POSTDOCS EUR 550 ACADEMIC EUR 550 INDUSTRY EUR 1100
<h3>Travel grants and registration fee waivers</h3>
<p>Travel grants and registration fee waivers are available for participants.
Selection of awardees is handled directly by the organizers.
ABC travel grants and registration fee waivers are allocated on the basis of the quality of the submitted abstract.
Applicants do not need to apply separately for these but should indicate on the registration form if they wish to be considered.</p>"""


def _course(html=COURSE):
    root = page(html)
    source = replace(root.source, name="ABC Practical Course on Population Biology", health_id="abc-biology",
                     follow_links=False)
    return replace(root, source=source, title="Population biology")


def test_practical_course_keeps_title_location_full_fee_and_competitive_terms():
    root = _course()
    profile = {"financial_access": {"approximate_currency_to_eur": {"EUR": 1}}}
    with evaluation_date(DAY):
        row, = extract_with_programme_evidence([root], profile)
        assert row.title == "ABC Practical Course: Population biology"
        assert row.organizer == "ABC" and row.location == "Padua, Italy"
        assert row.deadline == date(2027, 1, 29) and row.duration_days == 8
        assert row.fee_eur == 550 and "INDUSTRY EUR 1100" in row.fee_evidence
        assert row.funding_evidence in root.text and "quality of the submitted abstract" in row.funding_evidence
        assert "registration form" in row.funding_evidence
        terms = financial_terms(row)
        assert terms.support_status == terms.travel_support == "conditional"
        assert public_tier(apply_hard_filters(row, profile)) == "competitive"
    assert not has_meaningful_title("About the Practical Course")


@pytest.mark.parametrize("html", [
    COURSE.replace("<h1>", "<h1 hidden>"),
    COURSE.replace("<h1>", "<h1>Another edition</h1><h1>"),
    COURSE.replace("ABC travel", "DEF travel"),
    COURSE.replace("quality of the submitted abstract", "another condition"),
    COURSE.replace("Padua, Italy", "Online, Italy"),
    COURSE.replace("<p>Travel grants", "<p hidden>Travel grants"),
    COURSE + " Grants are unavailable.",
])
def test_unconfirmed_course_terms_do_not_supply_a_new_award(html):
    root = _course(html)
    result = participant_terms(root, _date_ranges(root.text)[0])
    assert not result.get("funding_available")
    assert not result.get("title")


@pytest.mark.parametrize("label", ["application site", "construction site", "on Sitemap", "in personnel"])
def test_site_substrings_do_not_confirm_attendance(label):
    assert _extract_mode(label) == "uncertain"
    assert _extract_mode("The programme takes place on-site.") == "in-person"


def test_only_standalone_menu_labels_are_ignored():
    body = ("<nav><li><a>Dual Degree Programs</a></li><li><a>Applications closed</a></li></nav>"
            "<article>Apply for Language courses <nav><li><a>Doctoral programmes</a></li></nav></article>")
    p = page(body)
    assert course_body(p).text == "Applications closed Apply for Language courses Doctoral programmes"
    assert course_body(replace(p, source=replace(p.source, programme_key=""))).text == p.text
    assert course_body(replace(p, stale_if_error=True)).text == p.text


def test_teaching_period_is_not_the_application_window():
    window = "Applications for Summer 2027 will be open from November 23, 2026, through January 8, 2027"
    text = window + ". The Summer 2027 program will run from June 14 through August 13, 2027."
    start, end = date(2027, 6, 14), date(2027, 8, 13)
    assert [item[:2] for item in _date_ranges(text)] == [(start, end)]
    assert _all_deadlines(text, start) == [(date(2027, 1, 8), window)]
    assert application_opening(text, date(2027, 1, 8)) == (date(2026, 11, 23), window)
    assert not _all_deadlines(text.replace("Summer 2027", "Summer 2028", 1), start)
    assert not _all_deadlines("Scholarship " + text, start)


def test_paired_dates_check_the_weekdays():
    text = TITLE + ". Program start date: Monday, May 24, 2027 Program end date: Friday, July 30, 2027"
    assert _date_ranges(text)[0][:2] == (date(2027, 5, 24), date(2027, 7, 30))
    assert not _date_ranges(text.replace("Friday", "Thursday"))
    assert not _date_ranges(text.replace("Monday", "Sunday"))


@pytest.mark.parametrize("label", ["Accommodation", "Early-bird", "Poster", "Travel support", "Priority"])
def test_additional_deadlines_do_not_set_main_cutoff(label):
    assert not _all_deadlines(f"{label} applications will close on February 1, 2027.")


@pytest.mark.parametrize("mode", ["delivered entirely online", "taught remotely", "held virtually"])
def test_address_cannot_override_explicit_remote_instruction(mode):
    record = candidate(f"This course is {mode}.")
    assert record is None or record.mode != "in-person"


def test_cash_is_distinct_from_housing():
    record = candidate(CASH + ROOM)
    assert record.funding_evidence == CASH + ROOM
    facts = financial_terms(record)
    assert facts.support_status == "offered"
    assert facts.accommodation == "not_covered"
    assert facts.travel_support == "unknown"


@pytest.mark.parametrize("text", [
    "Last year's award. " + CASH, "Only if eligible: " + CASH, CASH + " Stipends are unavailable.",
    CASH + " " + CASH, CASH + " Subject to funding.",
    CASH + " This award is no longer available.", "2025 support. " + CASH,
    CASH + " This support is not guaranteed.", CASH + " This award is subject to funding.",
    CASH + " This payment is only available to international students.", CASH + " This applies only to seniors.",
])
def test_no_blanket_award_from_qualified_or_conflicting_terms(text):
    assert "funding_available" not in terms(text)


def test_unique_fresh_registered_call_required():
    p = page(INFO + CASH)
    period = _date_ranges(p.text)[0]
    assert not participant_terms(replace(p, stale_if_error=True), period)
    assert not participant_terms(replace(p, source=replace(p.source, layer="discovery")), period)
    assert not participant_terms(replace(p, source=replace(p.source, programme_key="")), period)
    assert not participant_terms(page(INFO + CASH + " Application deadline: April 4, 2027."), period)
    assert "mode" not in terms("This school is cancelled.")


def test_consortium_price_and_external_payer_do_not_set_ordinary_rate():
    prices = ("Tuition fee for the summer school: Early bird until 1 May – 400 EUR Standard fee from 2 May – 450 EUR "
              "Tuition fee for partner students: Early bird until 1 May – 400 EUR Standard fee from 2 May – 420 EUR")
    p = candidate(prices)
    options = fee_options(p.fee)
    assert [item.amount for item in options] == [400, 450, 400, 420]
    assert "partner students" in options[-1].conditions
    assert p.fee_eur == 450
    assert not _funding_offer_match("Your scholarship organization may pay.", r"scholarship")


def test_separate_unconditional_lodging_and_limited_travel():
    text = ("Example University will pay for lodging, instruction, and course materials. "
            "A limited amount of travel support is available for eligible students.")
    facts = financial_terms(candidate(text))
    assert (facts.accommodation, facts.travel_support) == ("covered", "conditional")


def test_hybrid_uses_physical_cost_and_keeps_conditions():
    text = ("Venue: Hybrid Online (Zoom) In-person (Kampala, Uganda) "
            "Participation in the course online is $150 (USD). In person attendance is $250 (USD) "
            "Scholarships Participants wishing to attend physically are required to submit a separate form. "
            "A limited number of scholarships are available. These scholarships are awarded on a very competitive basis.")
    row = terms(text)
    assert (row["mode"], row["fee"], row["location"]) == ("hybrid", "$250 (USD)", "Kampala, Uganda")
    assert "separate form" in row["funding_evidence"]
    assert "fee" not in terms(text + " In-person places are full.")


def test_blockers_count_sources_and_do_not_change_extraction():
    p = replace(page("University home"), title="Home")
    skips = {}
    assert extract_with_programme_evidence([p], {}, skips) == extract_with_programme_evidence([p], {}) == []
    assert skips == {"University": ["programme_type_unconfirmed"]}
    extract_with_programme_evidence([p], {}, skips)
    extract_with_programme_evidence([p, p], {}, skips)
    row = dict(name="University", status="healthy", coverage_stage="no_extraction")
    health = [row, dict(row, status="failed"), dict(row, coverage_stage="has_records"), dict(row, name="Other")]
    assert explain_empty_sources(health, skips) == {
        "ambiguous_programme_root": 1, "programme_type_unconfirmed": 1, "unattributed": 1,
    }
    assert health[0]["extraction_blockers"] == ["ambiguous_programme_root", "programme_type_unconfirmed"]
    assert all("extraction_blockers" not in item for item in health[1:3])
