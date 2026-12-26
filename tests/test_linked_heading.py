from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from research_school_radar.discovery_input import verified_discovery_claims
from research_school_radar.evidence import evidence_url
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import load_yaml

from test_linked_fields import serve
from test_linked_programme import DAY, page, run

HOME = "https://research.example.edu/"
NAME = "Delta Summer School in Economics"
HOST = "Centre for Economics at Delta"
DATES = "July 5–10, 2027"
FORM = '<a href="https://forms.example.edu/register/delta">Apply now</a>'
APPLICATION = "Applications must be submitted through the online application form."
DESCRIPTION = f"The {NAME} is an annual initiative of the {HOST} (CED)."
SELECTION = "Successful applicants will be invited to complete their registration online."
LATER = "Registration deadline: March 01, 2027"
ROUTE = '<a href="/applications/">Information &amp; Fees</a>'
PAYMENT = "Accepted applicants must complete their registration by March 1, 2027."
FEES = f"""
<p>Applications are open to master students and early-stage researchers in economics.</p>
<p>{APPLICATION}</p><p>{PAYMENT}</p>
<table><tr><th>Participant</th><th>Participation fee</th></tr>
<tr><td>Students of Delta University</td><td>Free</td></tr>
<tr><td>External participants — without accommodation</td><td>€900</td></tr>
<tr><td>External participants — with accommodation*</td><td>€2,000</td></tr></table>
<h2>Venue</h2><p>Delta University, North Road, France</p>
<p>Courses and lectures will take place on the Delta University campus.</p>"""


def parent(extra="", *, links=ROUTE, registration=LATER):
    return page(HOME, f"""
        <div><h1>{NAME}</h1><div>{HOST}</div><div>{DATES}</div>{FORM}</div>
        <div>ORGANIZED BY</div><div>VENUE</div><div>FINANCIAL SUPPORT</div>
        <p>{DESCRIPTION} Research training in applied economic research.</p>
        <p>{SELECTION}</p><p>Application deadline: January 15, 2027</p>
        <p>{registration}</p><nav>{links}</nav>{extra}""")


def child(body=FEES, *, role="Information &amp; Fees", path="applications", back="/", name=NAME, host=HOST,
          form=FORM, dates=DATES):
    return page(HOME + path + "/", f"""
        <div><h1>{role}</h1><div>{name}</div><div>{host}</div><div>{dates}</div>{form}</div>
        <nav><a href="{back}">Overview</a></nav>{body}""")


def test_dedicated_domain_terms_survive_independent_review_packet(monkeypatch):
    overview, terms = parent(), child()
    calls = serve(monkeypatch, terms)
    initial, done = run([overview])
    assert calls == [terms.url]
    [row] = done.candidates
    assert not initial[0].fee and not initial[0].location and initial[0].mode == "uncertain"
    assert row.organizer == HOST and row.location == "Delta University, North Road, France"
    assert row.mode == "in-person" and row.application_link == terms.url
    assert row.fee_eur == 900 and "€2,000" in row.fee and "Delta University Free" in row.fee
    assert row.deadline == date(2027, 1, 15) and row.deadline_evidence in overview.text
    assert row.duration_days == 6 and row.funding_available is None
    assert row.eligibility.startswith("Applications are open to master")
    for key in ("fee", "eligibility", "location", "mode", "application_link"):
        assert evidence_url(row, key) == terms.url and row.evidence_excerpts[key] in terms.text
    with evaluation_date(DAY):
        profile = load_yaml(Path("config/profile.yaml"))
        checked = apply_hard_filters(row, profile)
        assert not checked.discovery_verified and not public_tier(checked)
        assert public_tier(replace(checked, discovery_verified=True)) == "self-funded"
        packet = build_evidence_packet(row, [overview, terms], None, RecordAuditConfig())
    claims = {}
    for field, quote in (("official_source", DESCRIPTION), ("research_training", DESCRIPTION),
                         ("application_link", APPLICATION)):
        ids = [p["id"] for p in packet if p["kind"] == "official_page" and quote in p["text"]]
        claims[field] = {"verified": True, "evidence_ids": ids, "quote": quote}
    payload = {"verdict": "pass", "discovery_verification": claims}
    assert verified_discovery_claims(payload, packet, row)
    for excerpt in (row.fee_evidence, row.mode_evidence, row.deadline_evidence):
        damaged = [dict(p, text=p["text"].replace(excerpt, "")) for p in packet]
        assert not verified_discovery_claims(payload, damaged, row)


def test_two_distinct_child_documents_keep_competitive_funding_separate(monkeypatch):
    home = parent(links='<a href="/fees/">Fees</a><a href="/funding/">Funding</a>', registration="")
    fees = child("<p>Registration fee: EUR 170.</p>", role="Fees", path="fees")
    aid = child("<p>A limited number of scholarships are available.</p>", role="Funding", path="funding")
    calls = serve(monkeypatch, fees, aid)
    _, done = run([home])
    [row] = done.candidates
    assert calls == [fees.url, aid.url]
    assert row.fee_eur == 170 and evidence_url(row, "fee") == fees.url
    assert row.funding_available and evidence_url(row, "funding") == aid.url
    assert financial_terms(row).support_status == "conditional"
    assert not row.discovery_verified


@pytest.mark.parametrize("terms", [
    child(host="Other University"), child(name="Valley Summer School"), child(back="/other/"),
    child(form=FORM.replace("delta", "other")), child(dates="July 6–10, 2027"),
    child(FEES.replace(PAYMENT, "")), child(FEES.replace("March 1", "March 2")),
    child(FEES + "<h3>Other Summer School 2027</h3>"), child(FEES + "<p>Application deadline: May 1, 2027</p>"),
    child(FEES + "<p>Applications are closed.</p>"), child(FEES + "<p>Two separate sessions.</p>"),
    child(FEES + "<p>Fees for 2025.</p>"), replace(child(), stale_if_error=True),
    child(FEES + '<a href="/other/form">Apply now</a>'), child(form=FORM.replace("<a ", "<a hidden ")),
])
def test_different_call_or_uncorroborated_deadlines_cannot_supply_facts(monkeypatch, terms):
    serve(monkeypatch, terms)
    _, done = run([parent()])
    assert not done.evidence and not done.candidates[0].fee


@pytest.mark.parametrize("home", [
    parent(links=ROUTE + '<a href="/fees/">Fees</a>'), parent(links=ROUTE.replace("/applications/", "//other.edu/fees/")),
    parent(links=ROUTE.replace("/applications/", "/old/applications/")), parent(registration="Funding deadline: March 01, 2027"),
    parent(registration="Registration deadline: August 01, 2027"), replace(parent(), stale_if_error=True),
    parent("<p>Applications open: January 1, 2027</p>"),
])
def test_no_request_for_ambiguous_or_out_of_scope_routes(monkeypatch, home):
    calls = serve(monkeypatch, child())
    run([home])
    assert not calls
