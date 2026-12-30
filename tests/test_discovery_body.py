"""Discovery should recover one announcement without joining adjacent calls."""
from datetime import date

import pytest

from research_school_radar.discovery_content import prepare_discovery_page
from research_school_radar.models import Page, Source


def _prepare(html):
    source = Source("Search", "https://example.edu/news", "discovery", "global", "search_result")
    return prepare_discovery_page(Page(source.url, "Search", "snippet", html, source, date(2026, 12, 30)))


_SHELL = """<body><main><a href="/search">Cerca</a> | <button>日本語</button></main>
    <h1 class="d-none">Spring School 2027</h1>
    <div><div><h1>Spring School in Orbital Dynamics</h1></div>
    <div><p>5 - 11 April 2027, Namur</p></div>
    <div><h3>Come partecipare</h3><a href="/school">Programme</a></div></div>
    <aside><h1>Winter School</h1><a href="/other">Offre</a></aside></body>"""


def test_use_named_article_beside_a_language_menu_and_scope_the_html_too():
    page = _prepare(_SHELL)
    assert page.title == "Spring School in Orbital Dynamics"
    assert "5 - 11 April 2027" in page.text and "Come partecipare" in page.text
    assert 'href="/school"' in page.html
    assert not any(word in page.html + page.text for word in ("/search", "/other", "日本語", "Winter School"))


@pytest.mark.parametrize("html", [
    _SHELL.replace("</main>", "<p>Applications closed</p></main>"),
    _SHELL.replace("</body>", "<section><h1>Another Summer School</h1></section></body>"),
    _SHELL.replace("<div><div>", '<div style="display:none"><div>'),
])
def test_real_body_or_ambiguous_outer_column_keeps_the_original_scope(html):
    assert "Namur" not in _prepare(html).text


_CALL = """<title>Summer School – Economics Lab</title><main>
    <h3>Campus · 14–18 June 2027</h3><p>Application deadline: 15 March 2027</p>
    <div><a href="#faculty">Docentes</a><a href="#fees">费用</a>
    <div class="tab-content" data-id="faculty" aria-hidden="false">Faculty list</div>
    <div class="tab-content" data-id="fees" aria-hidden="true">
    Selected participants pay €100.<span aria-hidden="true">€500</span></div></div>
    <div aria-hidden="true">Free registration</div>
    <ul><li class="timeline-post"><h2>Apply</h2>
    <div itemprop="articleBody"><a href="/apply">Online form</a></div></li>
    <li class="timeline-post"><h2>Summer School 2027</h2><div itemprop="articleBody">Arrival</div></li></ul></main>"""


def test_milestone_snippets_dont_replace_the_call_or_its_linked_fee_tab():
    page = _prepare(_CALL)
    assert "14–18 June 2027" in page.text and "15 March 2027" in page.text
    assert "Selected participants pay €100." in page.text and 'href="/apply"' in page.html
    assert "Free registration" not in page.html + page.text and "€500" not in page.html + page.text


@pytest.mark.parametrize("html", [
    _CALL.replace('href="#fees"', 'href="/elsewhere#fees"'),
    _CALL.replace('href="#fees"', 'hidden href="#fees"'),
    _CALL.replace('data-id="fees"', 'hidden data-id="fees"'),
    _CALL.replace('data-id="fees"', 'data-id="faculty"'),
    _CALL.replace("费用", "Winter School 2028"),
    _CALL.replace("Selected participants", "<h3>Winter School 2028</h3>Selected participants"),
    _CALL.replace('href="#fees"', 'aria-hidden="true" href="#fees"'),
    _CALL.replace('href="#fees"', 'aria-disabled="true" href="#fees"'),
    _CALL.replace('href="#fees"', 'style="visibility: hidden" href="#fees"'),
])
def test_hidden_unlinked_or_ambiguous_panels_do_not_supply_fees(html):
    assert "€100" not in _prepare(html).text


@pytest.mark.parametrize("html", [
    _CALL.replace("Summer School 2027", "Winter School 2027"),
    _CALL.replace("Summer School 2027", "Summer School 2026"),
    _CALL.replace("<h2>Apply", "<h2>Other Summer School"),
    _CALL.replace("</main>", "<h3>Other cohort, 21–25 June 2027</h3></main>"),
    _CALL.replace("</main>", '<article itemprop="articleBody">Other post</article></main>'),
])
def test_multiple_announcements_never_share_timeline_evidence(html):
    assert _prepare(html).text == "Online form"
