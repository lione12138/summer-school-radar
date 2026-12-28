from datetime import date

from research_school_radar.extract import _topic_source_text
from research_school_radar.models import Page, Source
from research_school_radar.topic_taxonomy import classify_topics


def test_global_health_title_is_primary_with_a_verbatim_public_health_alias():
    title = 'Summer school "New avenues for Global Health"'
    overview = "Students explore the geopolitical context of global health, migration and economics."
    topics = classify_topics(title, overview, ["economics", "public health"])
    assert topics.primary == ["public health"] and topics.secondary == ["economics"]
    assert topics.evidence["public health"] == overview
    assert classify_topics("GLOBAL-HEALTH COURSE", overview, ["public health"]).primary == ["public health"]
    assert not classify_topics(title, overview, ["physics"]).evidence


def test_global_health_navigation_or_unverified_title_cannot_supply_a_discipline():
    menu = "Knowledge Hub on Global Health | Global Health Summer School"
    for title in ("Methods Course", "Methods Course | Global Health", "Methods Course - Global Health Institute"):
        assert not classify_topics(title, menu, ["public health"]).evidence
    assert not classify_topics("Global Health Course", "Field methods", ["public health"]).evidence
    assert classify_topics("Methods Course", "Applied public health.", ["public health"]).primary == ["public health"]


def test_oncology_requires_evidence_of_a_subject_or_research_activity():
    def subjects(text):
        return classify_topics("Summer students", text, ["oncology"]).primary

    assert subjects("Work with oncology scientists on a project.") == ["oncology"]
    assert subjects("An interest in oncology and cancer research is required.") == ["oncology"]
    assert not subjects("Contact the Department of Interdisciplinary Oncology.")
    assert not subjects("Other opportunities: Radiation Oncology Summer Student Research Program.")
    assert not subjects("Alumni: I enjoy meaningful oncology endeavors.")


def test_programme_archive_and_cookie_banner_do_not_supply_topics():
    html = """
    <h1>Doctoral School</h1><h2>Programme</h2><p>Ethical use of AI tools.</p>
    <div><h2>History</h2></div>
    <div><h3>Lecturers of previous summer school editions</h3>
    <p>University of Chemistry</p><table><tr><td>Economics</td></tr></table></div>
    <h2>Methods</h2>Computing
    <div id="cookiebanner-container"><span>Statistics</span></div>
    """
    source = Source("University", "https://example.edu", "1", "Europe", "research_training_provider",
                    programme_key="summer")
    page = Page(source.url, "School", "", html, source, date(2026, 12, 27))
    assert _topic_source_text(page) == "School Doctoral School Programme Ethical use of AI tools. Methods Computing"
    page.html = "<h2>History</h2><p>Economic history and statistics</p>"
    assert "Economic history and statistics" in _topic_source_text(page)


def test_law_overview_requires_joint_evidence_for_ai_governance():
    content = "Law and social media. What is the impact of generative AI on culture?"
    vocabulary = ["law", "AI"]
    plain = classify_topics("Law School", content, vocabulary)
    assert plain.primary == ["law"] and not plain.secondary
    module = "Session: AI regulation and legislation."
    taught = classify_topics("Law School", content + " " + module, vocabulary)
    assert taught.secondary == ["AI governance"]
    assert module in taught.evidence["AI governance"]
    assert "AI" in classify_topics("Law and AI", "Law and AI", vocabulary).primary


def test_div_overview_is_scoped_to_one_visible_block_and_complete_sentences():
    from research_school_radar.extract import _summary

    text = "The school connects students in the humanities with experienced researchers in cultural history."
    last = "Students present their own projects."
    rest = "An unfinished sentence"
    block = f"<h2>Presentation</h2><div>{text}<br>{last}<br>{rest}</div>"
    body = f"School Presentation {text} {last} {rest}"
    assert _summary(body, f"<main>{block}</main>") == f"{text} {last}"
    assert _summary(body, f"<main>{block}{block}</main>") != f"{text} {last}"
    hidden = block.replace("<div>", "<div hidden>")
    assert _summary(body, f"<main>{hidden}</main>") != f"{text} {last}"
