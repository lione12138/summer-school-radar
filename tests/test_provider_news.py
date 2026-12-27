"""Preserve the school's call when a separate news feed advertises another event."""
from dataclasses import replace
from datetime import date

import pytest
from bs4 import BeautifulSoup

from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.provider_content import course_body
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 27)
TITLE = "Vienna International Summer School on Transnational Crime and Justice"
ARTICLE = f"""<div class="article"><h2>{TITLE}</h2>
    <p>Location: Vienna/Austria<br>07 Jun 2027, 10:00 - 18 Jun 2027, 18:00 (GMT+2)</p>
    <a href="/apply">Apply Now!</a>
    <p>The application deadline is February 10, 2027.</p>
    <p>Participants are responsible for their own travel and accommodation.</p>
    <p>Funding: two full tuition waivers will be awarded.</p></div>"""
CARD = """<a class="newsCard" href="/congress">
    <h5>Participation at the 15th Crime Congress</h5>
    <p>Registration for the 15th Crime Congress will open in January 2026.</p></a>"""


def _page(article=ARTICLE, card=CARD, notice=""):
    html = f'<main>{article}<aside>{notice}<div class="homepageNews">{card}</div></aside></main>'
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    source = Source(TITLE, "https://example.org/events/507", "1", "Europe",
                    "research_training_provider", programme_key="justice")
    return Page(source.url, TITLE, text, html, source, DAY)


def test_sibling_news_announcement_cannot_close_school_or_change_award_scope():
    page = _page(notice="<p>Fees to be confirmed.</p>")
    body = course_body(page)
    assert "Crime Congress" not in body.text and "Crime Congress" not in body.html
    assert "Fees to be confirmed." in body.text and TITLE in body.text
    assert "Crime Congress" in page.text and "Crime Congress" in page.html
    with evaluation_date(DAY):
        row = apply_hard_filters(extract_candidate(page, {}), {})
        assert row.deadline_status == "open" and row.deadline == date(2027, 2, 10)
        assert (row.start_date, row.end_date) == (date(2027, 6, 7), date(2027, 6, 18))
        assert row.fee_eur is None and "two full tuition waivers" in row.funding_evidence
        assert public_tier(row) == "competitive"


@pytest.mark.parametrize("page", [
    _page(article=ARTICLE + ARTICLE),
    _page(article=ARTICLE.replace("class=\"article\"", "")),
    _page(article=ARTICLE.replace("February 10, 2027", "to be confirmed")),
    _page(card=CARD.replace("newsCard", "notice")),
    _page(card=CARD.replace("/congress", "#registration")),
    _page(card=CARD.replace("January 2026", "January 2027")),
    _page(card=CARD.replace("January 2026", "January")),
    _page(card=CARD.replace("Crime Congress", "Summer School")),
    _page(card=CARD.replace("</p>", " Summer school postponed.</p>")),
    _page(card=CARD.replace("</p>", " Tuition fees apply.</p>")),
    replace(_page(), stale_if_error=True),
])
def test_ambiguous_news_stays_in_evidence(page):
    assert course_body(page) == page


def test_actual_sidebar_notice_remains_binding():
    page = _page(notice="<p>Applications are not yet open.</p>")
    assert extract_candidate(page, {}, as_of=DAY).deadline_status == "not_open"
