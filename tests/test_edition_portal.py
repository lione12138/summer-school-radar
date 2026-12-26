from dataclasses import replace
from datetime import date

import pytest

from research_school_radar import linked_programme
from research_school_radar.discovery_content import prepare_discovery_page
from research_school_radar.discovery_input import verified_discovery_claims
from research_school_radar.evidence import required_page_quotes
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import build_evidence_packet, RecordAuditConfig
from research_school_radar.run_date import evaluation_date


DAY = date(2026, 12, 26)
ANNOUNCEMENT = "https://qrs.org/news/school/"
HOME = "https://qrssummerschool27.example.edu"
FORM = HOME + "/apply"
TERMS = "Fee: €250 for QRS members and €650 for non-members, payable by 15 April 2027."
CALL = f"""<main><h1>QRS Summer School 2027: applications are now open</h1>
<p>Applications for doctoral students in survey research are open.</p>
<p>The Summer School will take place at the University of Glasgow, Scotland, from 4 to 9 July 2027.</p>
<p>Application deadline: 15 February 2027 Notification: 15 March 2027 {TERMS}</p>
<p>All details and the application form are on the website: <a href="{HOME}">{HOME}</a></p></main>"""
HEADING = "<h1>QRS Summer School 2027</h1><h2>Glasgow, Scotland | 4 - 9 July 2027</h2>"
LANDING = f"""<body><header><nav><a href="/apply">Application</a></nav></header>
<section>{HEADING}<p>Lectures and practical research.</p></section><main></main>
<footer><h1>Other Summer School 2028</h1>Registration fee €500.</footer></body>"""
INSTRUCTIONS = f"""<title>Application - qrssummerschool27</title><nav><a href="/">Home</a></nav>
<main><p>Submit your application using <a href="{HOME}/forms/12345">{HOME}/forms/12345</a>.</p>
<p>Applications open: 1 December 2026 Application deadline: 15 February 2027
Payment deadline: 15 April 2027</p><p>Registration fees Members 250€ Non-members 650€</p></main>"""


def page(url, html):
    return prepare_discovery_page(Page(
        url, "", "", html, Source("Search", url, "discovery", "global", "search_result"), DAY,
    ))


def collect(monkeypatch, *, body=CALL, landing=LANDING, form=INSTRUCTIONS, limit=4, reuse=False):
    news = page(ANNOUNCEMENT, body)
    fetched = {HOME: page(HOME, landing), FORM: page(FORM, form)}
    profile = {"financial_access": {"approximate_currency_to_eur": {"EUR": 1}}}
    requests = []

    def fetch(source, *, exact_path):
        assert exact_path
        requests.append(source.url)
        return fetched[source.url]

    monkeypatch.setattr(linked_programme, "fetch_discovery_page", fetch)
    with evaluation_date(DAY):
        original = extract_candidate(news, profile)
        pages = [news, *fetched.values()] if reuse else [news]
        result = linked_programme.complete_editions(pages, [original], profile, limit=limit)
        assert result.attempt_log == requests and len(requests) <= limit
        assert original.application_link == ANNOUNCEMENT and not original.source_conflicts
        return news, result, apply_hard_filters(result.candidates[0], profile)


def test_announcement_requires_website_and_real_application_instructions(monkeypatch):
    news, batch, row = collect(monkeypatch)
    assert batch.attempt_log == [HOME, FORM]
    assert row.title == "QRS Summer School 2027" and row.application_link == FORM
    assert row.organizer == "QRS"
    assert row.fee_eur == 650 and row.deadline == date(2027, 2, 15)
    assert not row.source_conflicts and not row.discovery_verified and not public_tier(row)
    assert public_tier(replace(row, discovery_verified=True)) == "self-funded"
    packet = build_evidence_packet(row, [news, *batch.evidence], [], RecordAuditConfig())
    quotes = required_page_quotes(row)
    assert {url for url, _ in quotes} == {ANNOUNCEMENT, HOME, FORM}
    assert all(any(i["kind"] == "official_page" and i["source_url"] == url and q in i["text"]
                   for i in packet) for url, q in quotes)
    claims = {}
    for field, url, quote in (
        ("official_source", HOME, row.evidence_excerpts["application_overview"]),
        ("research_training", ANNOUNCEMENT, "doctoral students in survey research"),
        ("application_link", FORM, row.evidence_excerpts["application_link"]),
    ):
        item = next(i for i in packet if i["kind"] == "official_page" and i["source_url"] == url and quote in i["text"])
        claims[field] = {"verified": True, "quote": quote, "evidence_ids": [item["id"]]}
    verdict = {"verdict": "pass", "discovery_verification": claims}
    assert verified_discovery_claims(verdict, packet, row)
    for url in (HOME, ANNOUNCEMENT, FORM):
        assert not verified_discovery_claims(verdict, [i for i in packet if i["source_url"] != url], row)
    _, reused, again = collect(monkeypatch, reuse=True, limit=0)
    assert again.application_link == FORM and not reused.attempt_log


@pytest.mark.parametrize("changes", [
    {"limit": 0}, {"limit": 1},
    {"body": CALL.replace(f'href="{HOME}"', 'href="https://other.edu/"')},
    {"body": CALL.replace(HOME, HOME.replace("27.", "26."))},
    {"body": CALL.replace("<a ", "<a hidden ")},
    {"landing": LANDING.replace("Glasgow", "Edinburgh")},
    {"landing": LANDING.replace("9 July", "8 July")},
    {"landing": LANDING.replace('href="/apply"', 'href="https://other.edu/apply"')},
    {"landing": LANDING.replace("</nav>", '<a href="/different">Apply</a></nav>')},
    {"landing": LANDING.replace("<section>", '<section style="display:none">')},
    {"landing": LANDING.replace("<main>", f"<section>{HEADING}</section><main>")},
    {"form": INSTRUCTIONS.replace("15 February", "16 February")},
    {"form": INSTRUCTIONS.replace("15 April", "15 May")},
    {"form": INSTRUCTIONS.replace("1 December 2026", "10 January 2027")},
    {"form": INSTRUCTIONS.replace("650€", "651€")},
    {"form": INSTRUCTIONS.replace("250€", "500€")},
    {"form": INSTRUCTIONS.replace("250€", "250€ plus €100")},
    {"form": INSTRUCTIONS.replace("Submit your application", "Applications closed")},
    {"form": INSTRUCTIONS.replace("qrssummerschool27", "qrssummerschool26")},
    {"form": INSTRUCTIONS.replace('href="/"', 'href="/archive/"')},
    {"form": INSTRUCTIONS.replace(f'href="{HOME}', 'href="https://other.org')},
])
def test_unconfirmed_website_never_falls_back_to_the_article(monkeypatch, changes):
    _, _, row = collect(monkeypatch, **changes)
    assert row.source_conflicts and row.failed_hard_conditions
    assert not public_tier(replace(row, discovery_verified=True))
