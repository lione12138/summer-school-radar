from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import _extract_mode, _mode_evidence, extract_candidate
from research_school_radar.models import Page, Source
from research_school_radar.utils import clean_space


TODAY = date(2026, 12, 26)
OFFER = (
    "The students will receive $5,600 toward stipend and expenses. "
    "We will provide free on-campus housing and will pay up to $400 for travel expenses."
)
PAPER = "The Asymptotic Distribution of a Hybrid Arithmetic Function , INTEGERS, 15 (2015), A28, 16 pages."
CALL = f"""
<nav>Awards and Scholarships Login Phone Directory Search Apply</nav>
<main><h1>Research Experiences for Undergraduates</h1>
<div><p>The University will run an NSF-funded REU program from June 1 through July 23, 2027.
Students will work on research projects with faculty mentors.</p>
<h3>Eligibility</h3><p>Undergraduates in the mathematical sciences.</p>
<h3>Stipend, Room, and Travel</h3><p>{OFFER}</p>
<h3>Selection Criteria</h3><p>We will select nine students for our Summer 2027 program.</p></div>
<div><p>Research publications: {PAPER}</p></div>
<div><h3>Application Deadline: Friday February 13, 2027</h3></div></main>
"""


def page(html=CALL, **source_changes):
    source = Source("University", "https://example.edu/math/reu", "1", "North America", "research_training_provider",
                    health_id="reu", programme_key="math-reu", follow_links=False)
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(source.url, "Research Experiences for Undergraduates", text, html,
                replace(source, **source_changes), TODAY)


def test_replace_a_menu_snippet_with_the_complete_current_award():
    root = page()
    item = extract_candidate(root, {}, as_of=TODAY)
    assert item.funding_evidence == item.funding_scope == OFFER
    assert item.funding_evidence in root.text
    assert set(item.funding_type) == {"stipend", "accommodation support", "travel grant"}
    assert item.mode == "uncertain" and not item.mode_evidence


@pytest.mark.parametrize("root", [
    page(layer="2"),
    page(follow_links=True),
    replace(page(), stale_if_error=True),
    page(CALL.replace("<h3>Stipend", "<h3 hidden>Stipend")),
    page(CALL.replace("<h3>Application", "<h3 hidden>Application")),
    page(CALL.replace("<h3>Stipend", "<h3>Stipend</h3><h3>Stipend")),
    page(CALL.replace("Eligibility", "Previous program 2026")),
    page(CALL.replace("<h3>Eligibility", "</div><div><h3>Eligibility")),
    page(CALL.replace("will receive", "may receive")),
    page(CALL.replace("<h3>Selection", "<p>Subject to available funds.</p><h3>Selection")),
    page(CALL.replace("<h3>Selection", "Only for selected applicants.<h3>Selection")),
    page(CALL.replace("We will select", "The stipend is conditional. We will select")),
    page(CALL.replace("We will select", "Funding is limited. We will select")),
    page(CALL.replace("Search Apply", "Search Apply Scholarships are available.")),
    page(CALL.replace("Search Apply", "Search Apply Awards up to USD 900.")),
    replace(page(), text=page().text.replace("$400", "$200")),
], ids=["wrong-layer", "follow", "stale", "hidden", "hidden-deadline", "duplicate", "prior-year", "different-section",
        "tentative", "qualification", "bare-qualification", "other-stipend", "limited", "existing-offer",
        "existing-price", "missing-quote"])
def test_do_not_substitute_an_unverified_award(root):
    item = extract_candidate(root, {}, as_of=TODAY)
    assert item.funding_evidence != OFFER
    assert not item.funding_scope


@pytest.mark.parametrize(("notice", "mode"), [
    ("", "uncertain"),
    ("This programme is hybrid.", "hybrid"),
    ("An in-person programme with a hybrid option.", "hybrid"),
    ("In-person training only.", "in-person"),
    ("Fully online", "online"),
    ("Hybrid Arithmetic Function", "hybrid"),
])
def test_only_ignore_hybrid_in_a_journal_citation(notice, mode):
    text = PAPER + " " + notice
    assert _extract_mode(text) == mode
    proof = _mode_evidence(text)
    assert bool(proof) == bool(notice)
    assert proof in notice
