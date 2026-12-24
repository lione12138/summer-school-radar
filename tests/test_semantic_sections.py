"""Checks for literal retrieval windows over both scanner and discovery documents."""
from datetime import date

import pytest
from bs4 import BeautifulSoup

from research_school_radar.models import Page, Source
from research_school_radar.semantic import chunk_text
from research_school_radar.semantic_sections import section_chunks
from research_school_radar.utils import clean_space


def _page(html, *, text=None):
    source = Source("River", "https://river.example.edu", "1", "global", "test")
    if text is None:
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        text = soup.get_text(" ")
    return Page(source.url, "River Summer School", text, html, source, date(2026, 12, 24))


def _chunks(page, size=100, overlap=15):
    chunks = section_chunks(page, size, overlap)
    assert all(chunk and len(chunk) <= size and chunk in clean_space(page.text) for chunk in chunks)
    return chunks


def test_move_heading_and_conditions_to_the_next_window_together():
    page = _page("""
        <h1>River Summer School</h1><p>We study the physics of mountain rivers and lakes.</p>
        <h2>Financial support</h2><p>Travel grants are available.</p>
        <p>Only students from developing countries are eligible.</p>
    """)
    assert _chunks(page) == [
        "River Summer School We study the physics of mountain rivers and lakes.",
        "Financial support Travel grants are available. Only students from developing countries are eligible.",
    ]


@pytest.mark.parametrize("answer", [
    "<details><summary>Who can apply?</summary><p>Only PhD students.</p></details>",
    "<dl><dt>Who can apply?</dt><dd>Only PhD students.</dd></dl>",
    "<h3>Who can apply?</h3><p>Only <b>PhD</b> students.</p>",
])
def test_keep_questions_with_answers(answer):
    page = _page("<p>" + "Intro " * 13 + "</p>" + answer)
    assert "Who can apply? Only PhD students." in _chunks(page)


def test_keep_table_rows_and_list_entries_intact_without_cloning_headers():
    page = _page("""
        <table><tr><th>Programme</th><th>Tuition</th><th>Housing</th></tr>
        <tr><td>River Summer School 2027</td><td>€125</td><td>Not included</td></tr>
        <tr><td>Forest Summer School 2027</td><td>€900</td><td>Included</td></tr></table>
        <ul><li>申请截止日期：2027年一月十五日。</li><li>Fee waived for residents only.</li></ul>
    """)
    chunks = _chunks(page)
    assert any("River Summer School 2027 €125 Not included" in chunk for chunk in chunks)
    assert any("Forest Summer School 2027 €900 Included" in chunk for chunk in chunks)
    assert not any("River" in chunk and "Forest" in chunk for chunk in chunks)
    assert sum("Housing" in chunk for chunk in chunks) == 1
    assert any("申请截止日期：2027年一月十五日。" in chunk for chunk in chunks)
    assert any("Fee waived for residents only." in chunk for chunk in chunks)


@pytest.mark.parametrize("element", ["article", "section"])
def test_distinct_programme_headings_are_never_joined(element):
    page = _page("".join(
        f"<{element}><h2>{title} Winter School 2027</h2><p>Fee: EUR {cost}.</p></{element}>"
        for title, cost in (("Water", 200), ("Ice", 1200))
    ))
    assert _chunks(page, 1800) == ["Water Winter School 2027 Fee: EUR 200.", "Ice Winter School 2027 Fee: EUR 1200."]


def test_avoid_navigation_and_never_restore_excluded_markup():
    html = """
        <nav>Fee: €900.</nav><main><h2>Fees</h2><p>Registration&nbsp;is free.</p>
        <script>Deadline: 10 May.</script><p>Travel &amp; accommodation excluded.</p></main>
        <footer>Old fees: €999.</footer>"""
    expected = "Fees Registration is free. Travel & accommodation excluded."
    assert _chunks(_page(html)) == [expected]
    assert _chunks(_page(html, text=expected)) == [expected]
    assert _chunks(_page(html, text="Fees Registration is free.")) == ["Fees Registration is free."]


@pytest.mark.parametrize("html", ["", "<h2>Funding</h2><p>A different programme</p>", "<div>plain prose</div>"])
def test_without_matching_markup_use_flat_overlap(html):
    text = " ".join("0123456789" for _ in range(15))
    page = _page(html, text=text)
    assert _chunks(page) == chunk_text(text, 100, 15)


def test_only_an_oversized_paragraph_needs_a_raw_split():
    paragraph = "x" * 249
    page = _page(f"<p>{paragraph}</p><p>Fee: EUR 150.</p>")
    chunks = _chunks(page)
    assert chunks[:2] == chunk_text(paragraph, 100, 15)[:2]
    assert "Fee: EUR 150." in chunks[-1]


def test_many_tiny_rows_do_not_create_one_inference_per_row():
    page = _page("<table>" + "".join(f"<tr><td>Cost {i}</td><td>EUR 10</td></tr>" for i in range(300)) + "</table>")
    chunks = _chunks(page, 1800, 250)
    assert 1 < len(chunks) <= 4
    assert " ".join(chunks) == clean_space(page.text)


def test_a_listed_grant_cap_is_not_a_new_course():
    page = _page("""
        <h2>Travel grant</h2><p>Travel grants are limited to:</p>
        <ul><li>up to €500 for travel to an EMBO Practical Course.</li></ul>
    """)
    assert _chunks(page, 1800) == [clean_space(page.text)]


def test_group_short_speaker_cards_but_keep_two_offers_separate():
    page = _page(
        "<article><h3>Speaker</h3><p>River Institute</p></article>" * 30
        + "<article><h3>River</h3><p>Fee: EUR 100</p></article>"
        + "<article><h3>Forest</h3><p>Fee: EUR 600</p></article>"
    )
    chunks = _chunks(page, 1800)
    assert len(chunks) == 3
    assert chunks[-2:] == ["River Fee: EUR 100", "Forest Fee: EUR 600"]


def test_invalid_window_parameters_follow_chunk_text():
    page = _page("<h1>Summer School</h1><p>Apply now.</p>")
    with pytest.raises(ValueError):
        _chunks(page, 100, 100)


def test_offer_is_not_cut_from_its_condition_at_a_forced_paragraph_boundary():
    page = _page("<p>" + "Intro " * 12 + "</p><p>Fee: EUR 100.</p><p>Only regional members pay this rate.</p>")
    assert any("Fee: EUR 100. Only regional members pay this rate." in c for c in _chunks(page))


def test_do_not_let_a_short_preamble_displace_the_next_label():
    page = _page("<p>Introduction.</p><h2>Funding</h2><p>" + "x" * 86 + "</p>")
    assert _chunks(page) == ["Introduction.", "Funding " + "x" * 86]


def test_preserve_language_boundaries_and_exact_quotation_after_removing_inner_nav():
    page = _page(
        "<h2>甲暑期学校 2027</h2><p>注册费免费。</p><nav>Archive links</nav>"
        "<h2>乙暑期学校 2027</h2><p>注册费 100 元。</p>",
        text="甲暑期学校 2027 注册费免费。 乙暑期学校 2027 注册费 100 元。",
    )
    assert _chunks(page) == ["甲暑期学校 2027 注册费免费。", "乙暑期学校 2027 注册费 100 元。"]


def test_malformed_declaration_keeps_plaintext_fallback():
    page = _page("<![invalid]><p>Other data.</p>", text=" ".join(["Official programme dates."] * 12))
    assert _chunks(page) == chunk_text(page.text, 100, 15)
