"""Only an active, reciprocal FAQ may add an applicant quote for the final audit."""
from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.applicant_faq import retain_registered_faq
from research_school_radar.application_brief import application_brief
from research_school_radar.extract import sample_candidate
from research_school_radar.models import Page, Source
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet, _missing_applicant_proof
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_filters import filter_values
from research_school_radar.utils import clean_space

DAY = date(2026, 12, 30)
HOME = "https://school.example.edu/summer/"
FAQ = HOME + "questions/"
PORTAL = "https://apply.example.edu/jobs/2045"
CLOSE = "Deadline: Jan 17, 2027"
PERIOD = "June 14-25, 2027"
QUESTION = "Can anyone in the world apply? Which countries are eligible?"
ANSWER = "Students around the world who meet the eligibility criteria are welcome to apply."


def pages():
    source = Source("Summer school", HOME, "1", "global", "summer_school",
                    evidence_urls={"applicant_faq": FAQ})
    def page(s, content):
        html = f'<main>{content}<p>{CLOSE}</p><a href="{PORTAL}">Apply today</a></main>'
        return Page(s.url, s.name, clean_space(BeautifulSoup(html, "html.parser").get_text(" ")), html, s, DAY)
    return [page(source, f'<p>{PERIOD}</p><a href="{FAQ}">FAQ</a>'),
            page(replace(source, url=FAQ, registry_id=HOME),
                 f'<a href="{HOME}">School</a><h5>{QUESTION}</h5><p>{ANSWER}</p><h5>What else?</h5>')]


@pytest.fixture
def call():
    with evaluation_date(DAY):
        yield replace(sample_candidate({}), source_layer="1", programme_key="single", registry_id=HOME,
                      source_url=HOME, application_link=PORTAL, start_date=date(2027, 6, 14),
                      end_date=date(2027, 6, 25), duration_days=12, duration_evidence=PERIOD,
                      deadline=date(2027, 1, 17), deadline_status="open", deadline_evidence=CLOSE,
                      eligibility="Undergraduates with physics coursework.", evidence_sources={}, evidence_excerpts={})


def test_faq_proof_and_source_survive_audit_without_changing_inputs(call):
    originals = pages()
    rows, docs = [call], list(originals)
    retain_registered_faq(rows, docs)
    updated, = rows
    assert not call.evidence_excerpts and not originals[1].source.programme_key
    assert updated.eligibility == call.eligibility
    assert filter_values(updated)["access"] == "worldwide"
    assert next(r["url"] for r in application_brief(updated) if r["key"] == "access") == FAQ
    packet = build_evidence_packet(updated, docs, [], RecordAuditConfig())
    assert not _missing_applicant_proof(updated, packet)
    assert any(x["kind"] == "applicant_scope" and x["text"] == QUESTION + " " + ANSWER for x in packet)
    for bad in (originals, docs[:1], [docs[0], replace(docs[1], stale_if_error=True)]):
        packet = build_evidence_packet(updated, bad, [], RecordAuditConfig())
        assert _missing_applicant_proof(updated, packet) == "applicant_scope"


@pytest.mark.parametrize("before,after", [
    (CLOSE, "Deadline: Jan 17, 2026"), (HOME, "/unrelated/"), (PORTAL, PORTAL + "2"),
    ("<p>" + ANSWER, "<p hidden>" + ANSWER), (ANSWER, ANSWER + " Local students only."),
    ("<h5>What", "<p>Except for students from other countries.</p><h5>What"),
    (QUESTION, "Is the grant available?"), ("<h5>What", "<p>Applicants must live in Canada.</p><h5>What"),
])
def test_partial_or_conflicting_faq_cannot_add_scope(call, before, after):
    root, faq = pages()
    rows = [call]
    retain_registered_faq(rows, [root, replace(faq, html=faq.html.replace(before, after))])
    assert rows[0] is call


def test_shared_stale_or_misassigned_pages_are_ignored(call):
    root, faq = pages()
    for group in ([root, faq, faq], [root, replace(faq, stale_if_error=True)],
                  [root, replace(faq, source=replace(faq.source, programme_key="another"))],
                  [root, replace(faq, fetched_at=date(2026, 12, 29))]):
        rows = [call]
        retain_registered_faq(rows, group)
        assert rows[0] is call
    rows = [call, replace(call, identity_key="other")]
    retain_registered_faq(rows, [root, faq])
    assert all(not c.evidence_excerpts for c in rows)
