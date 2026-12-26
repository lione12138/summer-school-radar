"""Official PDF supplements use one bounded download and literal page citations."""
from dataclasses import replace
from datetime import date
import socket

import pytest
import responses

from research_school_radar import discovery_pdf as pdf
from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.discovery_input import verified_discovery_claims
from research_school_radar.evidence import evidence_url
from research_school_radar.extract import extract_candidate
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet
from research_school_radar.run_date import evaluation_date
from test_linked_fields import CTA, CUTOFF, SCHEDULE, TEACHING, child, serve
from test_linked_programme import DAY, NAME, PROFILE, ROOT, page, run
from test_pdf_evidence import _pdf


URL = ROOT + "/call.pdf"
LINK = f'<a href="{URL}">Call for applications (PDF)</a>'
ATTEND = "River University offers on-site hydrology research training."
FEE = "Registration fee: EUR 150."
AID = "Funding: A limited number of scholarships are available."
ACCESS = "Eligibility: Only doctoral students may apply."
ROLES = {"dates", "fees", "funding", "eligibility"}


@pytest.fixture(autouse=True)
def fixed(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: [(None, None, None, None, ("8.8.8.8", 443))])
    with evaluation_date(DAY):
        yield


def landing(body=CTA, link=LINK):
    return page(ROOT, f"<h1>{NAME}</h1><p>{ATTEND}</p><p>{body}</p>{link}")


def complete(parent, texts, monkeypatch, allowed=ROLES):
    row = extract_candidate(parent, PROFILE, allow_undated_discovery=True)
    monkeypatch.setattr(pdf, "fetch_pdf_pages", lambda *a, **kw: list(texts))
    pages = pdf.fetch_pdf_notice(parent, URL)
    updated, fields = pdf.supplement_pdf(row, parent, pages, allowed, PROFILE)
    return row, updated, fields, pages


@responses.activate
def test_real_pdf_page_numbers_survive_record_and_evidence_validation():
    parent = landing()
    row = extract_candidate(parent, PROFILE, allow_undated_discovery=True)
    assert pdf.pdf_target(parent) == URL
    responses.get(URL, body=_pdf(f"{NAME}. {TEACHING}", f"{CUTOFF} {FEE}", f"{AID} {ACCESS}"),
                  content_type="application/pdf")
    pages = pdf.fetch_pdf_notice(parent, URL)
    updated, fields = pdf.supplement_pdf(row, parent, pages, ROLES, PROFILE)
    assert len(responses.calls) == 1
    assert not row.deadline and not row.fee
    assert set(fields) == {"duration", "deadline", "fee", "funding", "eligibility"}
    result = candidate_from_mapping(candidate_to_dict(updated))
    assert not result.discovery_verified
    assert result.source_url == result.application_link == ROOT
    assert (result.start_date, result.end_date, result.duration_days) == (date(2027, 7, 2), date(2027, 7, 8), 7)
    assert result.deadline == date(2027, 1, 15)
    assert result.fee_eur == 150 and financial_terms(result).support_status == "conditional"
    assert result.eligibility == "Only doctoral students may apply."
    for key, num in {"duration": 1, "deadline": 2, "fee": 2, "funding": 3, "eligibility": 3}.items():
        assert evidence_url(result, key) == f"{URL}#page={num}"
        assert result.evidence_excerpts[key] in pages[num - 1].text
    packet = build_evidence_packet(result, [parent, *pages], [], RecordAuditConfig())
    item = next(p for p in packet if p["kind"] == "official_page" and p["source_url"] == ROOT)
    claim = {"verified": True, "quote": CTA, "evidence_ids": [item["id"]]}
    payload = {"verdict": "pass", "discovery_verification": dict.fromkeys(
        ("official_source", "research_training", "application_link"), claim,
    )}
    assert verified_discovery_claims(payload, packet, result)
    moved = [dict(i, source_url=URL + "#page=1") if i["source_url"] == URL + "#page=2" else i for i in packet]
    assert not verified_discovery_claims(payload, moved, result)


@pytest.mark.parametrize("text", [f"{NAME}. {SCHEDULE}", f"Call for Applications\n{NAME}\n{CUTOFF}\n{TEACHING}"])
def test_one_page_may_contain_both_dates_in_either_order(monkeypatch, text):
    before, after, fields, _ = complete(landing(), [text], monkeypatch)
    assert before != after and set(fields) == {"duration", "deadline"}
    assert after.application_link == ROOT and after.deadline_evidence in text


def test_existing_html_terms_and_reserved_html_roles_are_never_replaced(monkeypatch):
    before, after, fields, _ = complete(landing(SCHEDULE + " " + CTA), [f"{NAME}. {FEE} {AID}"],
                                        monkeypatch, {"funding"})
    assert fields == ["funding"] and not after.fee
    assert before.start_date == after.start_date and evidence_url(after, "duration") == ROOT


@pytest.mark.parametrize("link", [
    LINK + LINK.replace("call.pdf", "another.pdf"), LINK.replace("call.pdf", "2026-call.pdf"),
    LINK.replace("call.pdf", "%63all.pdf"), LINK.replace("call.pdf", "call.pdf?display=1"),
    LINK.replace("Call for applications", "Agenda"), LINK.replace("Call for applications", "Abstract submission"),
    LINK.replace("training.", "other."), LINK.replace("https:", "http:"),
    LINK.replace("<a ", "<a hidden "), f'<div style="display:none">{LINK}</div>', f"<footer>{LINK}</footer>",
    f'<p style="VISIBILITY : hidden">{LINK}</p>', f'<div aria-hidden="true">{LINK}</div>',
])
def test_out_of_scope_or_hidden_links_do_not_trigger_a_download(link):
    assert pdf.pdf_target(landing(link=link)) == ""


@responses.activate
def test_recheck_host_and_refuse_redirects_or_unlisted_paths(monkeypatch):
    parent = landing()
    with pytest.raises(ValueError):
        pdf.fetch_pdf_notice(parent, ROOT + "/other.pdf")
    with pytest.raises(ValueError):
        pdf.fetch_pdf_notice(replace(parent, stale_if_error=True), URL)
    with monkeypatch.context() as m:
        m.setattr(socket, "getaddrinfo", lambda *a, **kw: [(None, None, None, None, ("127.0.0.1", 443))])
        with pytest.raises(ValueError):
            pdf.fetch_pdf_notice(parent, URL)
    assert not responses.calls
    responses.get(URL, status=302, headers={"Location": URL + "/other"})
    with pytest.raises(ValueError):
        pdf.fetch_pdf_notice(parent, URL)
    assert len(responses.calls) == 1


@pytest.mark.parametrize("texts", [
    ["Other Summer School 2027. " + SCHEDULE],
    [NAME.replace("2027", "2026") + ". " + SCHEDULE],
    [NAME + ". " + SCHEDULE, "Other Winter School 2027. " + FEE],
    [NAME + ". " + SCHEDULE, "Track B. " + FEE],
    [NAME + ". " + SCHEDULE, "Applications are closed."],
    [NAME + ". " + SCHEDULE, ""],
    [NAME + ". " + TEACHING, "Scholarship application deadline: 12 January 2027."],
    [NAME + ". " + TEACHING, "Application deadline: 1 August 2027."],
    [NAME + ". " + TEACHING, "Application deadline: 1 December 2026."],
    [NAME + ". " + CUTOFF, "Travel dates: 2-8 July 2027."],
    [NAME + ". " + SCHEDULE, FEE, "Registration fee: EUR 500."],
    [NAME + ". " + SCHEDULE, "Registration fee: EUR 50 for members."],
    [NAME + ". " + SCHEDULE, "Funding: Limited travel aid may be provided."],
    [NAME + ". " + SCHEDULE, "Application deadline: 21 January 2027."],
    [NAME + ". " + SCHEDULE, "Course dates: 8-14 July 2027."],
])
def test_malformed_or_cross_edition_notice_cannot_partially_complete_a_row(monkeypatch, texts):
    before, after, fields, _ = complete(landing(), texts, monkeypatch)
    assert not fields and (after == before or after.source_conflicts)


def test_missing_html_application_route_does_not_create_one_from_a_brochure(monkeypatch):
    before, after, fields, _ = complete(landing("Call now open."), [f"{NAME}. {SCHEDULE}"], monkeypatch)
    assert after == before and not fields


@pytest.mark.parametrize("contradiction", ["Registration fee: EUR 350.", "Application deadline: 1 May 2027.",
                                          "Course dates: 1-10 June 2027."])
def test_direct_contradictions_are_quarantined(monkeypatch, contradiction):
    before, after, fields, _ = complete(landing(f"{SCHEDULE} {FEE} {CTA}"), [f"{NAME}. {contradiction}"], monkeypatch)
    assert not fields and not before.source_conflicts and after.source_conflicts
    assert URL + "#page=1" in after.source_conflicts[0]


def test_complete_editions_fetches_one_pdf_for_a_provisional_row(monkeypatch):
    calls = []

    def fetch(url, *, allowed_hosts):
        calls.append((url, allowed_hosts))
        return [f"{NAME}. {CUTOFF}", TEACHING]

    monkeypatch.setattr(pdf, "fetch_pdf_pages", fetch)
    before, result = run([landing()], limit=1)
    assert not before and calls == [(URL, frozenset({"training.example.edu"}))]
    assert result.attempt_log == [URL]
    assert len(result.candidates) == 1
    row = result.candidates[0]
    assert evidence_url(row, "duration") == URL + "#page=2"
    assert evidence_url(row, "deadline") == URL + "#page=1"
    assert {p.url for p in result.evidence} == {URL + "#page=1", URL + "#page=2"}
    [trace] = result.outcomes
    assert trace["role"] == "pdf" and trace["outcome"] == "completed"
    assert set(trace["fields"]) == {"deadline", "duration"}


def test_pdf_is_budgeted_and_transport_failure_leaves_no_partial_candidate(monkeypatch):
    calls = []

    def unavailable(url, *, allowed_hosts):
        calls.append(url)
        raise ValueError("unavailable notice")

    monkeypatch.setattr(pdf, "fetch_pdf_pages", unavailable)
    for limit in (0, 1):
        _, result = run([landing()], limit=limit)
        assert not result.candidates and not result.evidence
        assert result.attempt_log == calls == [URL] * limit


def test_pdf_dates_do_not_displace_a_dedicated_html_fee_page(monkeypatch):
    fees = child("Fees", FEE)
    html = serve(monkeypatch, fees)
    monkeypatch.setattr(pdf, "fetch_pdf_pages", lambda *a, **kw: [f"{NAME}. {SCHEDULE} {FEE}"])
    _, result = run([landing(link=LINK + f'<a href="{fees.url}">Fees</a>')], limit=2)
    [row] = result.candidates
    assert result.attempt_log == [URL, fees.url] and html == [fees.url]
    assert evidence_url(row, "duration") == URL + "#page=1"
    assert evidence_url(row, "fee") == fees.url and row.fee_eur == 150


@pytest.mark.parametrize("dates_on_html", [False, True])
def test_contradictory_html_and_notice_fees_block_the_row_in_either_order(monkeypatch, dates_on_html):
    fees = child("Fees", "Registration fee: EUR 215.")
    serve(monkeypatch, fees)
    monkeypatch.setattr(pdf, "fetch_pdf_pages", lambda *a, **kw: [f"{NAME}. {SCHEDULE} {FEE}"])
    body = f"{SCHEDULE} {CTA}" if dates_on_html else CTA
    _, result = run([landing(body, LINK + f'<a href="{fees.url}">Fees</a>')], limit=2)
    assert result.attempt_log == ([fees.url, URL] if dates_on_html else [URL, fees.url])
    assert result.outcomes[-1]["outcome"] == "conflict"
    assert not result.candidates or all(row.source_conflicts for row in result.candidates)
