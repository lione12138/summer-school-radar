from datetime import date

from research_school_radar.discovery_content import discovery_overrides, prepare_discovery_page
from research_school_radar.models import Page, Source


def _page(html):
    source = Source("Discovery: search engine headline", "https://example.edu/news", "discovery", "global", "search_result")
    return Page(source.url, source.name, "irrelevant search snippet", html, source, date(2026, 12, 23))


def test_oxford_article_discards_other_news_but_preserves_both_attendance_options():
    page = _page("""
        <title>Oxford Spring School 2027 | DPIR</title><main>
        <nav>Funding for PhD admissions</nav>
        <article><div class="dpir-region__primary with-sidebar">
        <h1>Oxford Spring School 2027</h1>
        <div class="content"><p>All eight courses are available in person in Oxford and online.</p>
        <p>Apply by 3 March 2027.</p></div></div>
        <div class="dpir-region__secondary"><h2>Other news</h2>PhD prize</div></article></main>""")
    result = prepare_discovery_page(page)
    assert "PhD" not in result.text and "3 March 2027" in result.text
    assert "search" not in result.text and not result.source.name.startswith("Discovery:")
    assert result.source.region != "global"
    assert result.source.layer == "discovery" and result.source.url == page.source.url
    assert result.html == page.html and page.source.region == "global"
    assert discovery_overrides(result)["mode"] == "hybrid"
    assert discovery_overrides(result)["location"] == "Oxford"


def test_application_form_and_online_qa_are_not_hybrid_attendance():
    page = _page("""
        <header>Online courses</header><h1>Research Summer School</h1>
        <div id="content-section">
        <p>Organised by Tallinn University.</p>
        <p>Attend in person in Tallinn and online registration is mandatory.</p>
        <aside><p>Application deadline: 1 February 2027</p></aside>
        <p>Online Q&amp;A on Zoom.</p></div>
        <div id="marginal-section">Other summer schools</div>""")
    result = prepare_discovery_page(page)
    assert "Online courses" not in result.text and "Other summer schools" not in result.text
    assert "Research Summer School" in result.text and "Application deadline" in result.text
    assert discovery_overrides(result)["organizer"] == "Tallinn University"
    assert "mode" not in discovery_overrides(result)


def test_discovery_does_not_promote_a_publisher_to_organizer_or_use_search_snippets():
    result = prepare_discovery_page(_page('<meta property="og:site_name" content="News"><h1>Summer School</h1>'))
    assert result.text == "Summer School"
    assert result.title == "Summer School"
    assert not discovery_overrides(result).get("organizer")
    assert not result.source.name and not result.source.region


def test_dense_side_navigation_does_not_turn_an_archaeology_school_into_degree_recruitment():
    from research_school_radar.extract import extract_candidate
    from research_school_radar.filter import apply_hard_filters
    from research_school_radar.publication import is_display_candidate
    from research_school_radar.run_date import evaluation_date

    items = "".join(f'<li><a href="/department/{i}">Department {i}</a></li>' for i in range(8))
    links = f'<ul><li><a href="/degree">Doctoral Program</a><ul>{items}</ul></li></ul>'
    body = """<h1>Coastal Archaeology Field School 2027</h1>
        <p>Students practice excavation and surveying in person. Applications due: January 25, 2027.</p>
        <p>Standard tuition is required in addition to field school fees.</p>"""

    def prepare(menu, content=body):
        return prepare_discovery_page(_page(
            f'<main><div class="page-content__side-nav--container">{menu}</div>{content}</main>'))

    cleaned = prepare(links)
    assert "Doctoral Program" not in cleaned.text and "Standard tuition" in cleaned.text
    with evaluation_date(date(2026, 12, 23)):
        row = extract_candidate(cleaned, {})
        assert row and row.deadline == date(2027, 1, 25)
        assert not is_display_candidate(apply_hard_filters(row, {}))
    assert "Doctoral Program" in prepare(links, body + "<p>Doctoral Program admissions</p>").text
    assert "Doctoral Program" in prepare(links.replace("Department 1</a>", "Department 1</a> required")).text
    assert "Doctoral Program" in prepare_discovery_page(_page(f"<main>{links}{body}</main>")).text


def test_venue_ends_before_the_next_link_and_application_audience_beats_generic_heading():
    page = prepare_discovery_page(_page("""
        <h1>History of Education Doctoral Summer School</h1>
        <div id="content-section"><p>Venue: University of the Balearic Islands, Palma (Mallorca), Spain</p>
        <p><a href="call.pdf">Call for Applications</a></p>
        <p>This conference invites applications from postgraduate students in the history of education.</p>
        <p>Eligibility and selection criteria</p></div>"""))
    overrides = discovery_overrides(page)
    assert overrides["location"] == "University of the Balearic Islands, Palma (Mallorca), Spain"
    assert overrides["eligibility"] == "postgraduate students in the history of education"


def test_online_only_notice_cannot_be_overridden_by_a_mixed_attendance_example():
    page = prepare_discovery_page(_page("""
        <main>Previously available in person and online. This year the school is fully online.</main>"""))
    assert "mode" not in discovery_overrides(page)


def test_dated_onsite_school_can_have_separate_online_orientation():
    page = prepare_discovery_page(_page("""
        <main><h1>Applications Open: Example Summer School 2027</h1>
        Organised by Tallinn University within the framework of a research project.
        The Summer School 2027 will take place on 7–11 June 2027 in Tallinn, Estonia.
        There is an online orientation before the summer school.
        Participants cover their own travel and accommodation costs.</main>"""))
    facts = discovery_overrides(page)
    assert facts["organizer"] == "Tallinn University"
    assert facts["location"] == "Tallinn, Estonia"
    assert facts["mode"] == "in-person"
    assert facts["mode_evidence"] in page.text


def test_free_attendance_keeps_out_of_pocket_costs_and_adjacent_inclusions():
    from research_school_radar.extract import extract_candidate
    from research_school_radar.financial_normalization import financial_terms
    from research_school_radar.localization import financial_summary_zh

    page = prepare_discovery_page(_page("""
        <main><h1>Climate Summer School 2027</h1>
        The Summer School 2027 will take place on 7–11 June 2027 in Tallinn, Estonia.
        The application deadline is February 1, 2027. Attendance at the summer school is free of charge
        but participants are responsible for covering their own travel and accommodation costs,
        with the option to apply for a separate external mobility grant through their home university.
        Lunches and excursions are covered by the host organization. Contact us.</main>"""))
    record = extract_candidate(page, {}, as_of=date(2026, 12, 23))
    assert record.funding_evidence.endswith("host organization.")
    assert record.funding_evidence in page.text
    assert record.funding_available is False and record.fee_eur == 0
    assert "差旅及住宿自理" in financial_summary_zh(record)
    assert "Lunch and excursions included" in record.financial_summary
    assert financial_terms(record).travel_support == financial_terms(record).accommodation == "not_covered"
    assert financial_terms(record).meals == "lunch_included"
    record.funding_evidence = record.funding_evidence.split(" Lunches")[0]
    assert financial_terms(record).meals == "unknown"
    assert "午餐" not in financial_summary_zh(record)
