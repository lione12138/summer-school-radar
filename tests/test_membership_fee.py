"""Edition dates, payment terms and a restricted discount must stay separate."""
from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.discovery_content import prepare_discovery_page
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import fee_options
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date


DAY = date(2026, 12, 26)
VENUE = "The Summer School will take place at the University of Glasgow, Scotland, from 4 to 9 July 2027 ."
FEES = "Fee: €250 for ABC members and €650 for non-members, payable by 15 April 2027."
HTML = f"""<main><h1>Logistics Summer School 2027</h1>
<p>Applications for doctoral students are open. {VENUE}</p>
<p>Students fill in an online form with a summary of their research.</p>
<p>Application deadline: 15 February 2027 Notification: 15 March 2027 {FEES}</p>
<p>The fee covers lunches and local excursions.</p></main>"""


def parse(html):
    src = Source("Search", "https://example.edu/school", "discovery", "global", "search_result")
    page = prepare_discovery_page(Page(src.url, "", "", html, src, DAY))
    profile = {"financial_access": {"approximate_currency_to_eur": {"EUR": 1.0}}}
    with evaluation_date(DAY):
        row = apply_hard_filters(extract_candidate(page, profile), profile)
        assert not public_tier(row)
        return row, public_tier(replace(row, discovery_verified=True))


def test_non_member_rate_sets_directory_tier_and_payment_date_remains_in_quote():
    row, tier = parse(HTML)
    assert row.start_date == date(2027, 7, 4) and row.end_date == date(2027, 7, 9)
    assert row.location == "University of Glasgow, Scotland" and row.mode == "in-person"
    assert row.mode_evidence == VENUE
    assert row.deadline == date(2027, 2, 15) and "April" not in row.deadline_evidence
    assert row.fee_evidence == FEES and "2027" not in row.fee
    assert [(o.conditions, o.amount, o.currency) for o in fee_options(row.fee)] == [
        ("for ABC members", 250, "EUR"), ("for non-members", 650, "EUR"),
    ]
    assert row.fee_eur == 650 and not row.funding_available and tier == "self-funded"


def test_another_school_and_membership_currency_notation():
    html = HTML.replace("the University of Glasgow, Scotland", "Example University, New Zealand")
    html = html.replace("€250 for ABC members", "250 EUR for members").replace("€650", "EUR 675")
    row, tier = parse(html)
    assert row.location == "Example University, New Zealand"
    assert row.fee_eur == 675 and tier == "self-funded"


@pytest.mark.parametrize("changed", [
    HTML.replace("15 April", "15 January"), HTML.replace("15 April", "15 August"),
    HTML.replace("15 April", "31 April"), HTML.replace("15 April 2027", "May"),
    HTML.replace("€650", "CHF 650"), HTML.replace("€250", "€750"), HTML.replace("€", "$"),
    HTML.replace("Fee:", "Dinner fee:"),
    *(HTML.replace("</main>", f"<p>{clause}</p></main>") for clause in (
        "Course fee: EUR 100.", "No tuition fee.", "Payment deadline: 1 May 2027.", FEES,
        "Venue: London, UK.", "The school will be held in Paris.", "Participants may attend online.",
    )),
    HTML + """<script type="application/ld+json">{"@type": "Event", "startDate": "2027-07-05",
            "endDate": "2027-07-09", "location": "London"}</script>""",
])
def test_conflicting_or_ambiguous_terms_cannot_be_published(changed):
    row, tier = parse(changed)
    assert row.source_conflicts and not tier
