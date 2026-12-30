"""A quoted invitation, its limitations, and the same audit gate on every path."""
from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.applicant_evidence import attach_applicant_conditions, scope_origin
from research_school_radar.application_access import access_flags
from research_school_radar.application_brief import application_brief
from research_school_radar.application_conditions import application_conditions
from research_school_radar.discovery_eligibility import retain_discovery_eligibility
from research_school_radar.discovery_input import verified_discovery_claims
from research_school_radar.extract import sample_candidate
from research_school_radar.models import Page, Source
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet, _missing_applicant_proof
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_evidence import _official_evidence
from research_school_radar.site_filters import INTERNATIONAL_ROUTES, filter_values
from research_school_radar.utils import clean_space


HOME = "https://school.example.edu/summer/"
PORTAL = HOME + "apply/"
TODAY = date(2026, 12, 30)
DUE = "Application deadline: January 31, 2027"
DATES = "April 13–18, 2027"
SCHOOL = "Spring School of Languages 2027"
NOTICE = ("International participants are very welcome! Please note, however, "
          "that we cannot provide invitation letters or other visa-support documents.")
PRIORITY = "Priority in admission will be given to PhD students from Institutions that belong to the ECSR."
QUESTION = "Which countries / nationalities are eligible?"
ANSWER = "We welcome applications from any country / nationality."
FOLLOWUP = "Am I eligible to apply even if my university is not in the country of my citizenship?"
RESIDENCE = "Yes, the only condition is that applicants must live outside Japan at the time of application."
AUDIENCE = "Applicants should be in the year before graduation."


@pytest.fixture
def call():
    with evaluation_date(TODAY):
        yield replace(sample_candidate({}), source_layer="1", title=SCHOOL, programme_key="course",
                      source_url=HOME, application_link=HOME, registry_id=HOME, eligibility="",
                      start_date=date(2027, 4, 13), end_date=date(2027, 4, 18), duration_days=6,
                      deadline=date(2027, 1, 31), deadline_status="open",
                      duration_evidence=DATES, deadline_evidence=DUE, evidence_excerpts={}, evidence_sources={})


def page(content, *, discovery=False, guide=False):
    source = Source(name="School", layer="discovery" if discovery else "1", region="global",
                    source_type="research_training_provider", url=HOME, follow_links=False,
                    programme_key="course", health_id="course", evidence_urls={"application": PORTAL} if guide else {})
    html = f"<main><h1>{SCHOOL}</h1>{content}</main>"
    return Page(HOME, SCHOOL, clean_space(BeautifulSoup(html, "html.parser").get_text(" ")), html, source, TODAY)


def faq():
    def item(question, answer):
        return (f'<li class="accordion"><div class="head"><div class="title">{question}</div>'
                f'<div class="button"></div></div><div class="body" style="display: none;"><p>{answer}</p></div></li>')
    return (f"<p>{AUDIENCE}</p><p>Registration closes at noon on January 31, 2027</p>"
            f"<p>{DATES}</p><h2>FAQ</h2><ul>{item(QUESTION, ANSWER)}{item(FOLLOWUP, RESIDENCE)}</ul>")


def residential(call):
    return replace(call, eligibility=AUDIENCE, application_link=PORTAL,
                   evidence_sources={"eligibility": HOME, "deadline": PORTAL})


def test_adjacent_answers_are_one_residential_requirement_and_never_worldwide(call):
    row = residential(call)
    doc = page(faq(), guide=True)
    attach_applicant_conditions(row, [doc])
    quote = " ".join((QUESTION, ANSWER, FOLLOWUP, RESIDENCE))
    assert scope_origin(row) == HOME and row.eligibility == AUDIENCE
    assert _official_evidence(row)["applicant_scope"]["text"] == quote
    assert filter_values(row)["access"] == "outside_japan_residence"
    assert "outside_japan_residence" in INTERNATIONAL_ROUTES
    assert "申请时须居住在日本境外" in application_conditions(row).access_note[1]
    packet = build_evidence_packet(row, [doc], [], RecordAuditConfig())
    assert not _missing_applicant_proof(row, packet)
    assert any(s["kind"] == "applicant_scope" and s["text"] == quote for s in packet)
    for missing in ([], [replace(doc, stale_if_error=True)], [replace(doc, text=doc.text.replace(RESIDENCE, ""))]):
        packet = build_evidence_packet(row, missing, [], RecordAuditConfig())
        assert _missing_applicant_proof(row, packet) == "applicant_scope"


@pytest.mark.parametrize("old,new", [
    (RESIDENCE, ""), (RESIDENCE, RESIDENCE + " Only local students."),
    ("outside Japan", "in Japan"), ("2027</p>", "2026</p>"), ("FAQ", "FAQ 2026"),
    ('class="button"', 'class="other"'), ("<ul>", "<ul hidden>"),
    ('class="head"', 'class="head" style="display:none"'),
    ('class="accordion"', 'class="accordion" style="display:none"'),
    ("</ul>", "</ul> Only if your citizenship qualifies."),
    (FOLLOWUP, "Questions for a different programme"), (DATES, DATES + " " + DATES),
])
def test_missing_mixed_or_hidden_faq_yields_no_hint(call, old, new):
    row = residential(call)
    attach_applicant_conditions(row, [page(faq().replace(old, new), guide=True)])
    assert not scope_origin(row) and "applicant_scope" not in row.evidence_excerpts


def test_explicit_admission_priority_not_membership_requirement(call):
    body = f"<p>{DATES}</p><p>{DUE}</p><p>{PRIORITY}</p><p>Admission to the School is free of charge.</p>"
    attach_applicant_conditions(call, [page(body)])
    assert filter_values(call)["access"] == "ecsr_priority"
    assert not call.eligibility and "优先" in application_conditions(call).access_note[1]
    assert "ecsr_priority" not in INTERNATIONAL_ROUTES
    assert not access_flags(PRIORITY.replace("admission", "funding"))
    assert not access_flags("Open to students worldwide. Applicants must live outside Japan.")


def discovery_page(notice=NOTICE):
    return page(f"<p>{DUE}</p><p>{DATES}</p><div>{notice}</div>"
                "<h2>DETAILS</h2><p>Apply here for our six days of research training.</p>", discovery=True)


def discovery(call):
    return replace(call, source_layer="discovery", discovery_verified=False, registry_id="", programme_key="")


def test_discovery_keeps_visa_caveat_in_verified_official_window_only(call):
    original = discovery(call)
    doc = discovery_page()
    rows = [original]
    retain_discovery_eligibility(rows, [doc])
    row, = rows
    assert row.eligibility == NOTICE and row.evidence_sources["eligibility"] == HOME
    assert not original.eligibility and not original.evidence_excerpts
    assert not application_conditions(row).access
    packet = build_evidence_packet(row, [doc], [], RecordAuditConfig())
    item = next(s for s in packet if s["kind"] == "official_page" and NOTICE in s["text"])
    claim = {"verified": True, "evidence_ids": [item["id"]], "quote": SCHOOL}
    verdict = {"verdict": "pass", "discovery_verification": {
        k: claim for k in ("official_source", "research_training", "application_link")
    }}
    assert verified_discovery_claims(verdict, packet, row)
    truncated = [dict(e, text=e["text"].replace("other visa-support documents.", "")) for e in packet]
    assert not verified_discovery_claims(verdict, truncated, row)
    verified = replace(row, discovery_verified=True)
    assert filter_values(verified)["access"] == "international_no_visa_docs"
    assert "international_no_visa_docs" in INTERNATIONAL_ROUTES
    assert "不提供邀请函" in application_conditions(verified).access_note[1]
    assert not application_conditions(replace(verified, evidence_excerpts={})).access


def test_unverified_or_shared_discovery_does_not_inherit_invitation(call):
    doc = discovery_page()
    original = discovery(call)
    for other in (replace(doc, stale_if_error=True), replace(doc, catalogue_links=((HOME, SCHOOL, 2027),)),
                  discovery_page(NOTICE.split("!")[0] + "!"), discovery_page(NOTICE + " Except visitors."),
                  discovery_page("<span hidden>" + NOTICE + "</span>"), discovery_page(NOTICE + NOTICE),
                  replace(doc, html=doc.html.replace(DATES, "2025")), replace(doc, fetched_at=date(2027, 2, 1))):
        rows = [original]
        retain_discovery_eligibility(rows, [other])
        assert rows == [original]
    rows = [original]
    retain_discovery_eligibility(rows, [doc, replace(doc, stale_if_error=True)])
    assert rows == [original]
    rows = [original, replace(original, title="Another 2027 call")]
    retain_discovery_eligibility(rows, [doc])
    assert all(not c.evidence_excerpts for c in rows)
    rows = [replace(original, eligibility="US students only."), replace(original, identity_key="discovery-track:name")]
    for row in rows:
        group = [row]
        retain_discovery_eligibility(group, [doc])
        assert group == [row]


def test_named_heading_preserves_complete_eligibility_and_only_owning_page(call):
    text = "The programme is open to students worldwide."
    doc = page(f"<header><h2>Who can apply?</h2></header><p>{text}</p><p>{DUE}</p><p>{DATES}</p>", discovery=True)
    row = replace(discovery(call), eligibility=text, evidence_sources={"eligibility": HOME})
    rows = [row]
    retain_discovery_eligibility(rows, [doc])
    assert rows[0].evidence_excerpts == {"eligibility": text}
    assert not row.evidence_excerpts
    for other in (replace(doc, html=doc.html.replace("Who can apply?", "Last year")),
                  replace(doc, html=doc.html.replace(text, text + " More conditions apply.")),
                  replace(doc, html=doc.html.replace(DUE, "Except visiting students.</p><p>" + DUE)),
                  replace(doc, html=doc.html.replace(DUE, "Limited to partner schools.</p><p>" + DUE))):
        rows = [row]
        retain_discovery_eligibility(rows, [other])
        assert not rows[0].evidence_excerpts


def test_department_and_portal_status_must_both_be_attributed_to_this_call(call):
    portal = "https://etap.nsf.gov/award/1000/opportunity/1234"
    eligibility = ("The department lists US citizenship or permanent residence and undergraduate enrolment. "
                   "Check the NSF application criteria below if you are a US national.")
    excerpt = ("To be eligible you must Be a US citizen or a permanent resident (Note: We will not be able to accept "
               "international students even if they pay for their housing.) Be an undergraduate student prior to "
               "the program start Not graduate by September 2027")
    note = {"heading": "NSF", "heading_zh": "说明", "source_url": portal, "text_zh": "本科生",
            "text": "NSF ETAP lists US citizens, US nationals and permanent residents. "
                    "Undergraduates must not graduate before September 2027."}
    row = replace(call, eligibility=eligibility, evidence_sources={"eligibility": HOME},
                  evidence_excerpts={"eligibility": excerpt}, application_link=portal, detail_sections=[note])
    assert filter_values(row)["access"] == "us_status"
    en, zh = application_conditions(row).access_note
    assert "NSF ETAP also lists US nationals" in en and "向院系确认" in zh
    for other in (replace(row, detail_sections=[]), replace(row, application_link=PORTAL),
                  replace(row, detail_sections=[dict(note, source_url=PORTAL)]),
                  replace(row, detail_sections=[dict(note, text=note["text"].replace("2027", "2026"))]),
                  replace(row, evidence_excerpts={"eligibility": excerpt.replace("2027", "2026")})):
        assert not application_conditions(other).access


def test_ab540_route_is_visible_and_not_unrestricted(call):
    row = replace(call, eligibility="Must be 18 years or older U.S. citizens, permanent residents, AB540 eligible "
                  "Juniors, seniors, or master’s students interested in pursuing a Ph.D. or M.F.A.",
                  evidence_sources={"eligibility": HOME})
    assert filter_values(row)["access"] == "us_ab540"
    assert "us_ab540" not in INTERNATIONAL_ROUTES
    assert all("AB 540" in note for note in application_conditions(row).access_note)


def test_referee_count_is_one_required_action_not_an_optional_alternative(call):
    text = "Arrange for two or three referees to submit their letters through the application portal."
    note = {"heading": "References", "heading_zh": "推荐信", "text": text, "text_zh": "推荐信", "source_url": HOME}
    row = replace(call, detail_sections=[note])
    assert "references" in filter_values(row)["condition"].split("|")
    assert "2 至 3 位" in str(application_brief(row))
    for other in ("If possible, " + text, text.replace("or three", "or no"), text[:-1] + " if available."):
        assert "references" not in filter_values(replace(row, detail_sections=[dict(note, text=other)]))["condition"]


def test_outside_europe_invitation_keeps_preferences_and_exceptions_together():
    text = ("Applicants are doctoral and research students who primarily come from or study in EERA’s member "
            "countries, although we welcome applicants from outside Europe as well. Their research must relate "
            "to educational research. The summer school aims to support doctoral students with their research. "
            "Preferably the participant should be a PhD/Doctoral student in the first or second year of their studies "
            "in order to most benefit from the summer school. In some cases, people who already have their PhD "
            "can attend the summer school - they should explain in their application how the summer school "
            "would support them in their further research.")
    assert access_flags(text) == ["outside_europe_invited"]
    assert "outside_europe_invited" in INTERNATIONAL_ROUTES
    assert not access_flags(text.replace("with their research", "except visitors"))
    assert not access_flags(text.partition("In some cases")[0])
