from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 27)
URL = "https://example.edu/summer"
PROFILE = {"financial_access": {"approximate_currency_to_eur": {"USD": 0.95}}}
FIELD = """
<main><h1>Example Summer Archaeology Excavation Program</h1>
The Excavation Methods course offers hands-on training in the practice of modern field archaeology.
At the Department of Archaeology at Example University, students gain practical experience.
This fieldwork enables participants to interpret their on-site work and practice recording methods.
The Example Summer Program welcomes international undergraduate and graduate students in all disciplines.
No prior experience is required , but applicants must be ready for strenuous activity.
<ul><li>$950 per participant for one session</li><li>$1,830 per participant for both sessions</li>
<li>Included meals are limited. Please note that weekend accommodation and meals are not included.</li></ul>
<ul><li>First session - July 17-29, 2027</li><li>Second session - July 31 - August 12, 2027</li>
<li>Application Deadline For Summer 2027: May 15th, 2027.</li></ul>
Example: A major location among archaeological sites in southern Italy, dating from antiquity.
<a href="https://forms.example.edu/field">Apply Here</a></main>"""
NAME = "SUMX 2027 | Summer Undergraduate Math Research at Example"
MENTORED = f"""
<title>{NAME}</title><main><h1>SUMX 2027</h1>
Applications for SUMX 2027 will open soon.
The SUMX program is open to undergraduate students.
We are not able to support non-local international students.
SUMX 2027: June 7, 2027 to July 30, 2027 at Example University in Town, CT
The due date for applications is February 15, 2027.
Students must accept or decline our invitations by the national REU deadline of March 8, 2027.
Research project on approximation. Mentors: Dr. Test</main>"""


def extract(html, title="Archaeological Dig", *, stale=False, key="example"):
    source = Source("College", URL, "1", "Europe", "research_training_provider", programme_key=key)
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    page = Page(URL, title, text, html, source, DAY, stale_if_error=stale)
    candidate = extract_candidate(page, PROFILE, as_of=DAY)
    return apply_hard_filters(candidate, PROFILE) if candidate else None


def test_field_blocks_and_bundle_prices_remain_separate():
    with evaluation_date(DAY):
        row = extract(FIELD)
        assert public_tier(row) == "self-funded"
        assert row.duration_days == 13
        assert [(s.start_date, s.end_date) for s in row.sessions] == [
            (date(2027, 7, 17), date(2027, 7, 29)), (date(2027, 7, 31), date(2027, 8, 12)),
        ]
        assert row.deadline == date(2027, 5, 15)
        assert row.fee_eur == 902.5
        assert [o.amount for o in financial_terms(row).fee_options] == [950, 1830]
        assert "weekend accommodation and meals are not included" in row.fee_evidence
        assert row.application_link == "https://forms.example.edu/field"
        assert "on-site work" in row.mode_evidence
        assert not public_tier(extract(FIELD.replace("$950", "$1,700")))


def test_paid_session_costs_include_weekdays_only_without_promising_a_grant():
    package = FIELD.replace("Included meals are limited.", "This all-inclusive price covers: accommodation, meals, insurance.")
    with evaluation_date(DAY):
        record = extract(package)
        terms = financial_terms(record)
        assert terms.meals == terms.accommodation == "included_except_weekends"
        assert terms.support_status == terms.travel_support == "unknown"
        assert public_tier(record) == "self-funded"
        assert "except on weekends" in record.financial_summary
        zh = financial_summary_zh(record)
        assert "$950" in zh and "$1,830" in zh and "周末除外" in zh and "per participant" not in zh
        assert financial_terms(extract(FIELD)).meals == "unknown"
        assert financial_terms(extract(package.replace("insurance.", "insurance only."))).meals == "unknown"


@pytest.mark.parametrize("original,altered", [
    ("First session", "Previous session"), ("July 17-29", "July 19-31"),
    ("August 12, 2027", "August 12, 2028"), ("May 15th", "July 27th"),
    ("Summer 2027:", "Summer 2026:"), ("$1,830", "€1,830"), ("$950", "$0"),
    ("hands-on training", "advertisements"), ("their on-site work", "their virtual work"),
    ("Apply Here", "Apply Later"), ("https://forms", "http://forms"),
    ("</main>", "Applications closed.</main>"), ("</main>", "Additional fee: $300.</main>"),
])
def test_field_sessions_require_aligned_evidence(original, altered):
    assert extract(FIELD.replace(original, altered)) is None


def test_registered_fresh_evidence_is_required():
    assert extract(FIELD, stale=True) is None
    assert extract(FIELD, key="") is None


def test_decision_reply_cannot_replace_the_application_cutoff():
    with evaluation_date(DAY):
        row = extract(MENTORED, NAME)
        assert row.type == "summer_research_programme"
        assert row.deadline == date(2027, 2, 15)
        assert row.deadline_status == "not_open"
        assert not public_tier(row)
        assert "March" not in row.deadline_evidence
        assert "not able to support" in row.eligibility
        assert extract(MENTORED.replace("March 8", "January 1"), NAME) is None
        assert extract(MENTORED.replace("Mentors:", "Contact:"), NAME) is None
