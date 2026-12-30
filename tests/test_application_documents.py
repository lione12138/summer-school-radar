"""Only registered, dated and attributable documents can supply the checklist."""
from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.application_brief import application_brief
from research_school_radar.application_documents import MATERIALS, REFERENCES
from research_school_radar.candidate_io import candidate_to_dict, candidate_from_mapping
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet, reviewed_facts
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_detail import render_opportunity_detail
from research_school_radar.site_evidence import _official_evidence
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 29)
MAIN = "https://summer.example.edu/astronomy/"
FAQ = MAIN + "application/"
TITLE = "Observational Astronomy Summer School 2027"
DATE = "March 1, 2027"
CALL = (f"<h1>{TITLE}</h1><p>June 14–25, 2027, Berlin, Germany. "
        f"Application deadline: {DATE}. This is an in-person summer school.</p>")
QUESTION = "Can I file my transcript electronically?"
ACCEPT = "We accept unofficial transcripts."
LETTERS = "Request two letters of recommendation from academic sources."
MATERIALS_TEXT = f"<p>{QUESTION} {ACCEPT}</p><p>{LETTERS}</p>"
CUTOFF = f"<h2>When is the application deadline?</h2><p>{DATE} at noon.</p>"


@pytest.fixture(autouse=True)
def fixed_day():
    with evaluation_date(DAY):
        yield


def document(source, html, title):
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(source.url, title, text, html, source, DAY)


def pair(*, details=MATERIALS_TEXT, cutoff=CUTOFF, back=True, forward=True, url=FAQ):
    source = Source("University", MAIN, "1", "Europe", "research_training_provider",
                    programme_key="astronomy", health_id="astronomy", follow_links=False,
                    evidence_urls={"materials": url})
    child = replace(source, registry_id=source.source_id, notes="Linked from " + MAIN, url=url, health_id="")
    outgoing = f'<a href="{url}">How to apply</a>' if forward else ""
    incoming = f'<a href="{MAIN}">{TITLE}</a>' if back else ""
    return (document(source, CALL + outgoing, TITLE),
            document(child, f"{incoming}<main>{cutoff}{details}</main>", "Application FAQ"))


def extract(pages):
    row, = extract_with_programme_evidence(list(pages), {})
    return row


def test_materials_survive_the_entire_pipeline_with_the_child_citation():
    root, faq = pair()
    row = extract([faq, root])
    original = extract([root])
    assert row.deadline == original.deadline == date(2027, 3, 1)
    assert row.identity_key == original.identity_key and row.application_link == original.application_link
    assert reviewed_facts(row) != reviewed_facts(original)
    restored = candidate_from_mapping(candidate_to_dict(row))
    assert reviewed_facts(row) == reviewed_facts(restored)
    packet = build_evidence_packet(restored, [root, faq], [], RecordAuditConfig())
    assert [(i["kind"], i["text"]) for i in packet if i["source_url"] == FAQ and i["kind"] in (MATERIALS, REFERENCES)] == [
        (MATERIALS, ACCEPT), (REFERENCES, LETTERS),
    ]
    brief = {r["key"]: r for r in application_brief(restored)}
    assert brief["documents"]["zh"] == "接受非正式成绩单"
    assert brief["references"]["zh"] == "2 封学术推荐信"
    assert brief["references"]["url"] == brief["documents"]["url"] == FAQ
    page = BeautifulSoup(render_opportunity_detail(restored), "html.parser")
    assert page.select_one("#evidence-application-references blockquote")["cite"] == FAQ
    assert page.select_one("#evidence-application-materials blockquote").get_text() == ACCEPT
    assert page.select_one("#evidence-deadline blockquote")["cite"] == MAIN


@pytest.mark.parametrize("case", [
    {"cutoff": ""}, {"cutoff": CUTOFF.replace("2027", "2026")}, {"cutoff": CUTOFF.replace("March 1", "March 2")},
    {"cutoff": CUTOFF + "<p>Application deadline: February 2, 2027.</p>"},
    {"details": "<h2>2026 application requirements</h2>" + MATERIALS_TEXT},
    {"details": "<h2>Two tracks</h2>" + MATERIALS_TEXT},
    {"back": False}, {"forward": False}, {"url": "https://unrelated.example.edu/application/"},
    {"url": "http://summer.example.edu/application/"}, {"url": MAIN + "form?programme=mixed"},
    {"details": f"<div hidden>{MATERIALS_TEXT}</div>"}, {"details": f"<footer>{MATERIALS_TEXT}</footer>"},
    {"details": "<p>Applications are closed.</p>" + MATERIALS_TEXT},
    {"details": "<p>Optional materials: " + LETTERS + "</p>"},
    {"details": "<p>For scholarships: " + LETTERS + "</p>"},
    {"details": "<h2>Grant applications</h2><p>" + "Read the instructions. " * 6 + LETTERS + "</p>"},
    {"details": "<p>" + LETTERS.replace("two", "three") + "</p>"},
])
def test_wrong_or_ambiguous_page_never_takes_over_the_edition(case):
    row = extract(pair(**case))
    assert row.deadline == date(2027, 3, 1)
    assert not {MATERIALS, REFERENCES}.intersection(row.evidence_excerpts)


def test_only_unique_fresh_current_pages_and_preserved_origins():
    root, faq = pair()
    for pages in (
        [root, faq, faq], [replace(root, stale_if_error=True), faq], [root, replace(faq, stale_if_error=True)],
        [root, replace(faq, fetched_at=date(2027, 3, 2))], [root, replace(faq, text="Changed")],
        [root, replace(faq, source=replace(faq.source, registry_id="sibling"))],
        [root, replace(faq, source=replace(faq.source, enabled=False))],
    ):
        assert not {MATERIALS, REFERENCES}.intersection(extract(pages).evidence_excerpts)
    row = extract([root, faq])
    assert not {MATERIALS, REFERENCES}.intersection(_official_evidence(replace(row, deadline=date(2028, 3, 1))))
    for url in ("", MAIN + "other", "https://other.example.edu/"):
        row.evidence_sources[REFERENCES] = url
        assert REFERENCES not in _official_evidence(row)
    row.evidence_sources[REFERENCES] = FAQ
    row.evidence_excerpts[REFERENCES] = "Request four letters of recommendation."
    assert REFERENCES not in _official_evidence(row)


def test_portal_optional_references_do_not_become_required():
    statement = ("We require one reference letter on the ETAP application. "
                 "Optionally, we will accept up to two additional reference letters for consideration.")
    row = extract(pair(details=f"<p>How many letters? {statement}</p>"))
    ref = next(r for r in application_brief(row) if r["key"] == "references")
    assert "1 封" in ref["zh"] and "可选交最多 2 封" in ref["zh"]


_LIST = ("<h4>Required application materials</h4><ul><li>Personal statement (up to two pages)</li>"
         "<li>Curriculum vitae (CV)</li><li>Two letters of recommendation submitted directly by your recommenders</li>"
         "<li>Unofficial transcripts combined into one PDF</li></ul>")
_TIMELINE = "<p>Application deadline: March 1, 2027. Program dates: June 14–25, 2027.</p>"
_SECTION = f"<section><h3>2027 Summer Program applications</h3>{_TIMELINE}{_LIST}</section>"


def _dated_page(section=_SECTION):
    source = replace(pair()[0].source, evidence_urls={})
    html = (f"<h1>{TITLE}</h1><p>An in-person summer school in Berlin, Germany.</p>{section}"
            "<h2>2025 Summer Program recap</h2><p>Last year's photos.</p>")
    return document(source, html, TITLE)


def test_current_call_has_its_own_auditable_list_above_a_retrospective():
    root = _dated_page()
    row = extract([root])
    proof = clean_space(BeautifulSoup(_LIST, "html.parser").get_text(" "))
    assert proof in root.text and row.evidence_excerpts[MATERIALS] == proof
    assert row.evidence_sources[MATERIALS] == MAIN
    packet = build_evidence_packet(row, [root], [], RecordAuditConfig())
    assert [(i["source_url"], i["text"]) for i in packet if i["kind"] == MATERIALS] == [(MAIN, proof)]
    brief = {item["key"]: item for item in application_brief(candidate_from_mapping(candidate_to_dict(row)))}
    assert brief["documents"]["url"] == brief["references"]["url"] == MAIN
    assert "一个 PDF" in brief["documents"]["zh"] and "directly" in brief["references"]["en"]


@pytest.mark.parametrize("section", [
    _SECTION.replace("2027 Summer", "2026 Summer"),
    _SECTION.replace("2027 Summer", "Archived 2027 Summer"),
    _SECTION.replace(_TIMELINE, "") + _TIMELINE,
    _SECTION.replace("March 1, 2027", "March 1, 2027 or March 1, 2026"),
    _SECTION + "<p>Application deadline: February 12, 2027.</p>",
    _SECTION + "<p>July 8–20, 2027.</p>",
    _SECTION + _LIST,
    _SECTION + "<p>Please submit three letters of recommendation.</p>",
    _SECTION.replace(_LIST, f"<aside>{_LIST}</aside>"),
    _SECTION.replace(_LIST, f"<div hidden>{_LIST}</div>"),
    _SECTION.replace(_LIST, _LIST + "<p>Optional for returning applicants.</p>"),
    _SECTION.replace("Personal statement", "Optional personal statement"),
    _SECTION.replace("Personal statement", "Scholarship applicants submit a personal statement"),
    "<h2>Grant applications</h2>" + _SECTION,
    "<h2>Previous cohorts</h2>" + _SECTION,
    "<h2>Track A</h2>" + _SECTION,
])
def test_recaps_do_not_override_materials_guards(section):
    assert MATERIALS not in extract([_dated_page(section)]).evidence_excerpts
