"""A second eligibility source cannot establish a new intake or inherit another track's terms."""
import json
from dataclasses import replace
from datetime import date
from unittest.mock import Mock

from bs4 import BeautifulSoup
import pytest

from research_school_radar.applicant_evidence import SCOPE, attach_applicant_conditions
from research_school_radar.application_brief import application_brief
from research_school_radar.application_conditions import application_conditions
from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.record_audit import (
    RecordAuditConfig, build_evidence_packet, record_context, reviewed_facts, run_record_audit,
)
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_detail import render_opportunity_detail
from research_school_radar.site_evidence import _official_evidence
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 29)
MAIN = "https://summer.example.edu/host/"
FAQ = MAIN + "faqs.html"
TITLE = "Observational Astronomy Summer School 2027"
CALL = (f"<h1>{TITLE}</h1><p>June 14–25, 2027, Berlin, Germany. "
        "Application deadline: March 1, 2027. This is an in-person summer school.</p>")
PAIR = ("<dl><dt>I'm a foreign student. Am I eligible?</dt>"
        "<dd>No, only U.S. citizens and permanent residents are eligible.</dd></dl>")


@pytest.fixture(autouse=True)
def fixed_day():
    with evaluation_date(DAY):
        yield


def document(source, html, title):
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(source.url, title, text, html, source, DAY)


def pair(body=PAIR, url=FAQ, *, forward=True, back=True):
    source = Source("University", MAIN, "1", "Europe", "research_training_provider",
                    programme_key="astronomy", health_id="astronomy", follow_links=False,
                    evidence_urls={"eligibility": url})
    child = replace(source, registry_id=source.source_id, notes="Linked from " + MAIN, url=url, health_id="")
    outgoing = f'<a href="{url}">How to apply</a>' if forward else ""
    incoming = f'<a href="{MAIN}">{TITLE}</a>' if back else ""
    return (document(source, CALL + outgoing, TITLE),
            document(child, f"{incoming}<main>{body}</main>", "Application FAQ"))


def extract(*pages):
    row, = extract_with_programme_evidence(list(pages), {})
    return row


def test_optional_faq_reaches_review_and_cannot_modify_schedule_or_application_link():
    root, faq = pair()
    original = extract(root)
    candidate = extract(faq, root)
    assert not original.eligibility and not candidate.eligibility
    assert candidate.evidence_sources[SCOPE] == FAQ
    assert "foreign student" in candidate.evidence_excerpts[SCOPE]
    for key in ("start_date", "end_date", "deadline", "application_link", "funding_available", "identity_key"):
        assert getattr(original, key) == getattr(candidate, key)
    assert reviewed_facts(candidate) != reviewed_facts(original)
    packet = build_evidence_packet(candidate, [root, faq], [], RecordAuditConfig())
    assert any(s["kind"] == SCOPE and s["source_url"] == FAQ and
               s["text"] == candidate.evidence_excerpts[SCOPE] for s in packet)
    assert application_conditions(candidate).access == ("us_status",)


@pytest.mark.parametrize("options", [
    {"back": False}, {"forward": False}, {"body": PAIR * 2}, {"body": "<h2>Archived FAQ</h2>" + PAIR},
    {"body": "<p>2026 eligibility</p>" + PAIR}, {"body": "<del>" + PAIR + "</del>"},
    {"body": PAIR + "<p>Students from partner universities may also apply regardless of citizenship.</p>"},
    {"url": "https://other.example.edu/faqs.html"}, {"url": MAIN + "2025/faqs.html"},
    {"url": MAIN + "faqs.html?route=other"}, {"body": PAIR.replace("eligible.", "eligible with exceptions.")},
])
def test_unverified_faq_does_not_suppress_or_rewrite_the_root(options):
    root, child = pair(**options)
    row = extract(root, child)
    assert row.deadline == date(2027, 3, 1) and not row.eligibility and SCOPE not in row.evidence_excerpts


def test_fresh_reciprocal_supplement_keeps_both_citations():
    root, faq = pair()
    row = extract(root)
    row.eligibility = "Students graduating prior to the start of the internship are not eligible to apply."
    row.evidence_sources["eligibility"] = MAIN
    old = reviewed_facts(row)
    attach_applicant_conditions(row, [root, faq])
    restored = candidate_from_mapping(candidate_to_dict(row))
    assert reviewed_facts(restored) != old
    assert record_context(restored)[SCOPE] == restored.evidence_excerpts[SCOPE]
    brief = {r["key"]: r for r in application_brief(restored)}
    assert brief["access"]["url"] == FAQ and brief["study"]["url"] == MAIN
    assert restored.eligibility == row.eligibility
    packet = build_evidence_packet(restored, [root, faq], [], RecordAuditConfig())
    assert any(s["kind"] == SCOPE and s["source_url"] == FAQ for s in packet)
    doc = BeautifulSoup(render_opportunity_detail(restored), "html.parser")
    assert doc.select_one(f"#evidence-{SCOPE.replace('_', '-')} blockquote")["cite"] == FAQ
    forged = replace(restored, evidence_sources={SCOPE: "https://elsewhere.example.org/faq"})
    assert SCOPE not in _official_evidence(forged) and not application_conditions(forged).access
    assert not application_conditions(replace(restored, deadline_status="closed")).access


def test_explicit_scope_and_unreliable_pages_cannot_be_overwritten():
    root, faq = pair()
    row = extract(root)
    for invalid in (replace(faq, stale_if_error=True), replace(faq, fetched_at=date(2026, 12, 1)),
                    replace(faq, source=replace(faq.source, registry_id="another")),
                    replace(faq, text="not a literal quote")):
        attach_applicant_conditions(row, [root, invalid])
        assert not row.eligibility and SCOPE not in row.evidence_excerpts
    row.eligibility = "Open to students worldwide."
    attach_applicant_conditions(row, [root, faq])
    assert application_conditions(row).access == ("worldwide",)
    assert SCOPE not in row.evidence_excerpts


def test_eligibility_directory_dates_must_belong_to_this_host():
    url = "https://summer.example.edu/asia/"
    root, _ = pair(url=url)
    row = extract(root)
    dates = f"Program dates: {row.duration_evidence} {row.deadline_evidence}"
    host = f'<div><a href="{MAIN}">Host campus</a></div>'
    other = '<div><a href="/other/">Other university</a></div>'
    rules = ("<div><h2>Eligibility</h2></div><div><p>Applicants must be undergraduate students who are:</p>"
             "<ul><li>Enrolled in colleges or universities in Asia* that award a bachelor's degree.</li></ul>"
             "<p>Additional conditions</p><ul><li>Good grades.</li></ul>"
             "<p>*Eligible students must attend colleges or universities in Asia as listed.</p></div>")
    def joined(block):
        pages = pair(block + rules, url, back=False)
        return extract(*pages)
    assert application_conditions(joined(host + f"<div>{dates}</div>")).access == ("asia_enrolment",)
    wrong = host + f"<div>{dates.replace('2027', '2026')}</div>" + other + f"<div>{dates}</div>"
    assert not joined(wrong).eligibility
    assert not joined(host * 2 + f"<div>{dates}</div>").eligibility
    assert not joined(f"<nav>{host}</nav><div>{dates}</div>").eligibility


@pytest.mark.parametrize("heading", ["", "<h2>2026 Eligibility</h2>", "<h5>Archived FAQ</h5>"])
def test_separate_edition_cannot_supply_employment_or_international_rules(heading):
    root, _ = pair()
    rule = "Eligible to be employed in the US Note: You don't have to be a U.S. citizen to participate."
    main = document(root.source, root.html + heading + f"<ul><li>{rule}</li></ul>", TITLE)
    row = extract(root)
    row.eligibility = "Students in their third year of undergraduate study may apply."
    attach_applicant_conditions(row, [main])
    assert (SCOPE in row.evidence_excerpts) == (not heading)

    row = extract(root)
    row.eligibility = "Students in their third year of undergraduate study may apply."
    row.evidence_sources["deadline"] = FAQ
    answer = ("International students may apply but participation will be dependent on any visa, "
              "travel, or research security restrictions.")
    root, child = pair(f"<p>{row.deadline_evidence}</p>{heading}<p>{answer}</p>")
    root = replace(root, source=replace(root.source, evidence_urls={"programme": FAQ}))
    attach_applicant_conditions(row, [root, child])
    assert (SCOPE in row.evidence_excerpts) == (not heading)


def test_audit_requires_complete_scope_and_accepts_cited_objections():
    main, faq = pair()
    row = extract(main, faq)
    config = RecordAuditConfig()
    client = Mock()
    client.config.model = "test"
    for docs, limit, pool in (
        ([main], 9, [row]),
        ([main, faq], 1, [row]),
        ([main, faq], 9, [row, replace(row, identity_key="other")]),
    ):
        item, = run_record_audit(
            [row], docs, client=client, config=replace(config, max_evidence_snippets=limit),
            evidence_candidates=pool,
        )
        assert item["gate_publication"] and any("truncated" in issue["reason"] for issue in item["issues"])
    client.complete.assert_not_called()
    packet = build_evidence_packet(row, [main, faq], [], config)
    cite = next(s["id"] for s in packet if s["kind"] == SCOPE)
    client.complete.return_value = json.dumps({
        "verdict": "reject",
        "issues": [{"field": SCOPE, "severity": "critical", "reason": "Another intake.",
                    "evidence_ids": [cite]}],
    })
    result, = run_record_audit([row], [main, faq], client=client, config=config)
    assert result["gate_publication"] and any(s["field"] == SCOPE for s in result["issues"])
    assert "Check applicant_scope" in client.complete.call_args.args[0]


def test_literal_eligibility_cannot_supply_its_own_evidence():
    main, faq = pair()
    row = extract(main)
    row.eligibility = "Open to students worldwide."
    row.evidence_excerpts["eligibility"] = row.eligibility
    row.evidence_sources["eligibility"] = FAQ
    for docs in ([main], [main, faq]):
        packet = build_evidence_packet(row, docs, [], RecordAuditConfig())
        assert all(s["kind"] != "eligibility_extract" for s in packet)


def test_work_authorization_does_not_imply_visa_support():
    dates = "Begins: June 14 2027 Ends: Jun 25 2027"
    body = (f"<p>{dates}</p><h4>International applicants</h4>"
            "<p>The UCR program welcomes applications from any individual whose citizenship or residency "
            "makes them eligible to work in the U.S.</p><ul><li>International students enrolled outside the "
            "U.S. may receive visa assistance (i.e., for eligible participants, SFI can sponsor a short-term "
            "J-1 visa).</li></ul><h3>Contact</h3>")
    def candidate(html):
        return extract(*pair(html, MAIN + "applying/"))
    assisted = application_conditions(candidate(body))
    assert assisted.access == ("us_work_authorization",) and "可能获得" in assisted.access_note[1]
    assert not application_conditions(candidate(body.replace("Jun 25", "Jun 24"))).access
    assert not application_conditions(candidate(body + dates)).access
    generic = candidate(body.replace("may receive", "will not receive"))
    assert "J-1" not in application_conditions(generic).access_note[1]
    root, _ = pair()
    rule = ("Eligible to be employed in the US Note: You don't have to be a U.S. citizen to participate. "
            "MHIR does not sponsor visas for individuals coming to do research as undergraduates, so non-US "
            "citizens studying at non-US schools will need to secure their own visa and employment authorization "
            "in order to participate.")
    main = document(root.source, root.html + f"<ul><li>{rule}</li></ul>", TITLE)
    row = extract(root)
    attach_applicant_conditions(row, [main])
    assert "不为本科" in application_conditions(row).access_note[1]


def test_local_enrolment_and_age_keep_their_own_deadline_bound_source():
    url = MAIN + "application-guidelines/"
    body = ("<h2>Step 1: Review eligibility criteria and expectations</h2><p>Minimum qualifications:</p>"
            "<ul><li>Must be at least 18 years of age by the start of the program.</li>"
            "<li>Must be a U.S. citizen or permanent resident.</li>"
            "<li>Must be a rising second-, third- or fourth-year student currently enrolled in an undergraduate, "
            "community or technical college in the greater Seattle area, and in good standing with your institution. "
            "Applicants currently in graduate school or medical school are not eligible to apply. "
            "Post-baccs are also not eligible.</li></ul><p>Please also review details under FAQ</p>"
            "<h2>Step 2: Review timelines and deadlines</h2><p>Application Period: January 1 – March 1, 2027</p>")
    row = extract(*pair(body, url))
    brief = {r["key"]: r for r in application_brief(row)}
    assert "西雅图" in brief["study"]["zh"] and "18" in brief["study"]["en"]
    assert brief["study"]["url"] == brief["access"]["url"] == url
    wrong = extract(*pair(body.replace("March 1", "March 2"), url))
    assert SCOPE not in wrong.evidence_excerpts
