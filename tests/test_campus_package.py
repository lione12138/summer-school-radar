from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.application_brief import application_brief
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_filters import support_types
from research_school_radar.stipend_terms import stipend_terms
from research_school_radar.utils import clean_space


TODAY = date(2026, 12, 30)
PARAGRAPH = (
    "Participants will receive a stipend of $6800 for the summer. Students will also receive "
    "compensation for travel to and from Madison for the summer. On-campus housing and 90 "
    "on-campus meals will also be provided."
)
SUPPORT = f"<h2>Support for Participants</h2><p>{PARAGRAPH}</p>"
FAQ = """
<p>4. What compensation and benefits does the program provide?</p>
<p>Participants receive:</p>
<ul><li>A $7,000 stipend for the 10-week program.</li>
<li>Free on-campus housing and 15 meals per week</li><li>Up to $450 in travel funds</li></ul>
<p>5. When is the application deadline?</p>"""
CALL = """
<main><h1>Research Experiences for Undergraduates (REU) Program</h1>
<p>Students will carry out in-person research projects with faculty mentors at Example University.</p>
<h2>2027 Program Dates</h2><p>May 24 through July 30, 2027.</p>
{support}
<h2>How to Apply</h2><p>The application deadline for the 2027 program is February 4, 2027.</p>
<p>See photos from previous summer programs.</p></main>
"""


def page(support, template=CALL):
    html = template.format(support=support)
    source = Source("University", "https://example.edu/reu/", "1", "North America", "research_training_provider",
                    health_id="campus", programme_key="summer-research", follow_links=False)
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(source.url, "Research Experiences for Undergraduates", text, html, source, TODAY)


@pytest.mark.parametrize(("support", "pay", "meals", "travel"), [
    (SUPPORT, "$6800 stipend", "校内供餐共 90 餐", "提供往返 Madison 的交通补助"),
    (FAQ, "$7,000 for 10 weeks", "每周 15 餐", "差旅支持最高 $450"),
], ids=["paragraph", "benefits-list"])
def test_complete_award_preserves_the_stipend_and_cites_the_registered_call(support, pay, meals, travel):
    root = page(support)
    with evaluation_date(TODAY):
        item = extract_candidate(root, {})
        assert item.deadline == date(2027, 2, 4)
        assert item.funding_evidence == item.funding_scope and item.funding_evidence in root.text
        assert public_tier(apply_hard_filters(item, {})) == "funded"
        assert set(support_types(item)) == {"salary", "lodging", "travel", "meals"}
        packet = build_evidence_packet(item, [root], None, RecordAuditConfig())
        proof, = [entry for entry in packet if entry["kind"] == "funding_evidence"]
        assert proof["text"] == item.funding_evidence and proof["source_url"] == root.url
        notes = {line["key"]: line for line in application_brief(item)}
        assert notes["pay"]["en"] == pay and notes["travel"]["zh"] == travel
        assert notes["meals"]["zh"] == meals
        assert notes["accommodation"]["zh"] == ("免费校内住宿" if support == FAQ else "提供校内住宿")
        assert all(line["url"] == root.url for line in notes.values())
        assert financial_terms(item).meals != "covered"  # The allocation does not guarantee full board.
        assert "meals" in item.financial_summary
        assert not stipend_terms(replace(item, funding_scope="Only for local students."))
        assert not stipend_terms(replace(item, duration_days=42))


@pytest.mark.parametrize("root", [
    replace(page(SUPPORT), stale_if_error=True),
    replace(page(FAQ), source=replace(page(FAQ).source, follow_links=True)),
    page(SUPPORT, CALL.replace("2027 Program Dates", "2026 Program Dates")),
    page(SUPPORT, CALL.replace("{support}", "<h2>Previous summer</h2>{support}")),
    page(SUPPORT.replace("will also be", "may also be")),
    page(SUPPORT.replace("90 on-campus", "900 on-campus")),
    page(SUPPORT + "<p>Only some students qualify.</p>"),
    page(SUPPORT + "<h2>Expenses</h2><p>Students pay for their own travel.</p>"),
    page(FAQ.replace("10-week", "9-week")),
    page(FAQ.replace("<ul>", "<ul hidden>")),
    page(FAQ.replace("</ul>", "<li>Subject to availability.</li></ul>")),
    page(FAQ.replace("</ul>", "</ul><p>Not available to all participants.</p>")),
    page(FAQ.replace("</ul>", "</ul>Local students excluded.")),
    page(FAQ, CALL.replace("{support}", "<p>Available only to residents.</p>{support}")),
    page(FAQ.replace("Up to", "Up to an additional")),
    page(FAQ.replace("15 meals", "150 meals")),
    page(FAQ + FAQ),
])
def test_never_expand_an_unconfirmed_or_incomplete_award(root):
    item = extract_candidate(root, {}, as_of=TODAY)
    assert item is not None
    assert "meal support" not in item.funding_type
    assert not stipend_terms(item)
