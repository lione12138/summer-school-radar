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
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet, record_context
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_detail import render_opportunity_detail


DAY = date(2026, 12, 28)
PROFILE = {"financial_access": {"approximate_currency_to_eur": {"EUR": 1}}}
SITE = "https://research.ec.newtown.edu/schools/summer-school-2027"
SCHOOL = SITE + "-economic-history/"
COURSE = "https://www.newtown.edu/en/courses/summer-schools/roots-of-economic-history/"
NAME = "Back to the Roots of Economic History"
ROUTE = "Application has to be submitted via Student portal"
SESSION = "https://forms.newtown.edu/Home.do?session=invalid-test-only"
DELIVERY = ("The summer school will open on Friday, July 9, with a keynote lecture (also streamed online). "
            "From Monday, July 12, all classes will take place in person.")
CALL = f"""<main><h1>Biennial Summer School in Economic History: 2027</h1>
<h2>{NAME}</h2><p>Apply through the <a href="{COURSE}">University of Newtown webpage</a></p>
<p><strong>9–17 July 2027 · Newtown, Canada</strong></p>
<p>Application deadline: 31 March 2027</p>
<p><a href="{COURSE}?utm_source=news">Apply through the University of Newtown website</a></p>
<p>The program targets PhD students wishing to deepen their knowledge about economic history.</p>
<p>{DELIVERY}</p><p>Faculty: Pat Jones (University of Newtown)</p>
<p>The registration fees are €500, covering tuition costs, lunches and coffee breaks.</p></main>"""
FORM = f"""<main><h1>{NAME}</h1><p>Period: 9 – 17 July 2027</p>
<p>Application Deadline: 31 March 2027</p><p>Tuition f ees: 500€</p>
<p>See the <a href="{SITE}/">dedicated website</a></p>
<p>The Summer School will be held on campus in Newtown, at the library.</p>
<p>Application has to be submitted via <a href="{SESSION}">Student portal</a>.</p>
<p>Tuition fees: 500€</p><p>Refund policy: From 1 to 30 June 2027 (included) cancellations will be possible.</p>
<p>A 30 euro cancellation fee applies.</p>
<p>Coordinator Prof. Pat Jones pat@example.org</p></main>"""


def page(url, html):
    return prepare_discovery_page(Page(
        url, "", "", html, Source("Search", url, "discovery", "global", "search_result"), DAY,
    ))


def collect(monkeypatch, call=CALL, form=FORM, limit=1, reuse=False, stale=False):
    parent = page(SCHOOL, call)
    child = replace(page(COURSE, form), stale_if_error=stale)
    requests = []

    def fetch(source, *, exact_path):
        requests.append(source.url)
        assert exact_path and source.url == COURSE
        return child

    monkeypatch.setattr(linked_programme, "fetch_discovery_page", fetch)
    with evaluation_date(DAY):
        original = extract_candidate(parent, PROFILE)
        pages = [child, parent] if reuse else [parent]
        rows = [extract_candidate(child, PROFILE), original] if reuse else [original]
        batch = linked_programme.complete_editions(pages, rows, PROFILE, limit=limit)
        assert requests == batch.attempt_log and len(requests) <= limit
        assert not original.source_conflicts and original.application_link == SCHOOL
        assert len(batch.candidates) == 1
        return apply_hard_filters(batch.candidates[0], PROFILE), [parent, *batch.evidence], batch


def test_matching_university_call_preserves_role_cost_dates_and_instructions(monkeypatch):
    row, pages, batch = collect(monkeypatch)
    assert batch.attempt_log == [COURSE] and batch.scoped_urls == {COURSE}
    assert row.application_link == COURSE and row.source_url == SCHOOL
    assert not row.organizer and row.location == "Newtown, Canada"
    assert row.evidence_excerpts["coordinator"] == "Coordinator Prof. Pat Jones"
    assert row.evidence_excerpts["application_institution"] == "University of Newtown"
    assert row.evidence_excerpts["application_link"] == ROUTE
    assert row.fee_eur == 500 and row.duration_days == 9 and row.deadline == date(2027, 3, 31)
    assert row.mode == "in-person" and "Opening keynote" in record_context(row)["mode"]
    assert not row.discovery_verified and not row.failed_hard_conditions and not public_tier(row)
    assert "Applications via" not in render_opportunity_detail(row)
    html = render_opportunity_detail(replace(row, discovery_verified=True))
    for label in ("Applications via University of Newtown", "由 University of Newtown 受理申请",
                  "开幕主旨讲座同步直播", record_context(row)["mode"], ROUTE, "Coordinator Prof. Pat Jones"):
        assert label in html
    for private in (SESSION, "pat@example.org", "utm_source"):
        assert private not in html and private not in str(row.evidence_excerpts)
    reused, _, reused_batch = collect(monkeypatch, reuse=True, limit=0)
    assert reused.application_link == COURSE and not reused_batch.attempt_log
    assert {url for url, _ in required_page_quotes(row)} == {p.url for p in pages}


def test_claims_require_the_correct_role_and_original_page(monkeypatch):
    row, pages, _ = collect(monkeypatch)
    packet = build_evidence_packet(row, pages, [], RecordAuditConfig())
    claims = {}
    for field, url, quote in (
        ("official_source", COURSE, row.evidence_excerpts["application_overview"]),
        ("research_training", SCHOOL, NAME),
        ("application_link", COURSE, ROUTE),
    ):
        item = next(i for i in packet if i["kind"] == "official_page" and i["source_url"] == url and quote in i["text"])
        claims[field] = {"verified": True, "quote": quote, "evidence_ids": [item["id"]]}
    payload = {"verdict": "pass", "discovery_verification": claims}
    assert verified_discovery_claims(payload, packet, row)
    for key in ("coordinator", "application_institution", "application_overview", "location", "application_link"):
        wrong = SCHOOL if row.evidence_sources[key] == COURSE else COURSE
        changed = replace(row, evidence_sources={**row.evidence_sources, key: wrong})
        assert not verified_discovery_claims(payload, packet, changed)
    truncated = [{**i, "text": i["text"].replace("Coordinator Prof.", "")} for i in packet]
    assert not verified_discovery_claims(payload, truncated, row)
    assert not verified_discovery_claims(payload, packet, replace(row, mode_evidence="Online only"))


@pytest.mark.parametrize("bad", [
    COURSE.replace("newtown.edu", "other.edu"), COURSE.replace("newtown.edu", "edu"),
    COURSE.replace("newtown.edu", "town.edu"), COURSE.replace("https:", "http:"),
    COURSE + "?session=unsafe", "https://www.newtown.edu/", "https://a@www.newtown.edu/en/summer-schools/form",
])
def test_unrelated_or_unsafe_target_does_not_spend_budget(monkeypatch, bad):
    row, _, batch = collect(monkeypatch, call=CALL.replace(COURSE, bad))
    assert not batch.attempt_log and row.source_conflicts


@pytest.mark.parametrize("changes", [
    {"limit": 0}, {"stale": True},
    {"call": CALL.replace(COURSE, COURSE + "other/", 1)},
    {"call": CALL.replace("<a ", "<a hidden ").replace("</main>", "<p>Apply through the University of Newtown website</p></main>")},
    {"form": FORM.replace(NAME, "Different School")},
    {"form": FORM.replace("31 March", "30 March")},
    {"form": FORM.replace("17 July", "18 July")},
    {"form": FORM.replace("Newtown,", "Oldtown,")},
    {"form": FORM.replace("2027/", "2026/")},
    {"form": FORM.replace("500€", "650€", 1)},
    {"form": FORM.replace("</main>", "<p>Additional mandatory tuition fee €100.</p></main>")},
    {"form": FORM.replace("</main>", "<p>Applications closed.</p></main>")},
    {"form": FORM.replace("</main>", "<p>Fully online.</p></main>")},
    {"form": FORM.replace("cancellations will be possible", "lectures will be held")},
    {"form": FORM.replace(SESSION, "https://other.edu/portal")},
    {"form": FORM.replace(SESSION, "javascript:void(0)")},
    {"form": FORM.replace("<a ", "<a hidden ")},
])
def test_uncorroborated_course_or_conflicts_keep_the_school_private(monkeypatch, changes):
    row, _, _ = collect(monkeypatch, **changes)
    assert row.source_conflicts and row.failed_hard_conditions
    assert not public_tier(replace(row, discovery_verified=True))


def test_coordinator_requires_named_person_on_both_pages(monkeypatch):
    row, _, _ = collect(monkeypatch, form=FORM.replace("Pat Jones", "Sam Smith"))
    assert row.application_link == COURSE and "coordinator" not in row.evidence_excerpts and not row.organizer
