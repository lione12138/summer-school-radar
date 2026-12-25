from dataclasses import replace
from datetime import date

import pytest
import requests

from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.discovery_content import prepare_discovery_page
from research_school_radar.evidence import evidence_url
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.publication import is_display_candidate
from research_school_radar.run_date import evaluation_date


DAY = date(2026, 12, 24)
PROFILE = {"financial_access": {"approximate_currency_to_eur": {"EUR": 1}}}
ROOT = "https://training.example.edu/schools/river-summer-school-2027"
APPLY = ROOT + "/application-/-cost-/-terms-of-registration"
NAME = "River Summer School 2027"


def page(url, body, *, trail=""):
    source = Source("Search headline", url, "discovery", "global", "search_result")
    html = f'<html><body>{trail}<main>{body}</main></body></html>'
    return prepare_discovery_page(Page(url, "", "", html, source, DAY))


def application(*, href=ROOT, label=NAME, extra="", url=APPLY):
    return page(url, f"""
        <h1>Application / Cost / Terms of Registration</h1>
        <h3>Call for Applications to RSS 2027</h3>
        <p>The Summer School will be held in English. PhD students may apply.</p>
        <p>Application deadline: 15 January 2027. Registration fee: EUR 155.</p>{extra}
    """, trail=f'<ul class="breadcrumb"><li><a href="{href}">{label}</a></li></ul>')


def overview(*, href=APPLY, title=NAME, dates="28 June - 2 July 2027", extra=""):
    return page(ROOT, f"""
        <h1>{title}</h1><p>Hosted by River University, Lithuania</p>
        <p>{dates}</p><p>Venue: River University, Lithuania. In-person research training for doctoral students.</p>
        <a href="{href}">Application / Cost / Terms of Registration</a>{extra}
    """)


def run(pages, **opts):
    from research_school_radar.linked_programme import complete_editions
    with evaluation_date(DAY):
        initial = [c for p in pages if (c := extract_candidate(p, PROFILE))]
        return initial, complete_editions(pages, initial, PROFILE, **opts)


def test_language_is_not_a_location_or_in_person_proof():
    raw = extract_candidate(application(), {}, as_of=DAY)
    assert not raw.location and raw.mode == "uncertain"


@pytest.mark.parametrize("reverse", [False, True])
def test_one_edition_two_official_pages_keep_separate_field_origins(monkeypatch, reverse):
    from research_school_radar import linked_programme
    first, second = (overview(), application()) if reverse else (application(), overview())
    requests = []

    def fetch(source, **kwargs):
        requests.append(source.url)
        return second

    monkeypatch.setattr(linked_programme, "fetch_discovery_page", fetch)
    initial, result = run([first])
    assert len(result.candidates) == 1 and requests == [second.url]
    assert result.evidence == [second]
    assert not (initial[0].deadline and initial[0].start_date)
    row = candidate_from_mapping(candidate_to_dict(result.candidates[0]))
    assert row.source_url == first.url and row.application_link == APPLY
    assert row.title == NAME and row.organizer == "River University"
    assert row.source_layer == "discovery" and not row.discovery_verified
    assert (row.start_date, row.end_date, row.duration_days) == (date(2027, 6, 28), date(2027, 7, 2), 5)
    assert row.deadline == date(2027, 1, 15)
    assert row.fee_eur == 155 and row.fee_evidence in application().text
    assert row.duration_evidence in overview().text and row.deadline_evidence in application().text
    for field in ("duration", "duration_evidence", "start_date", "end_date", "title", "mode"):
        assert evidence_url(row, field) == ROOT
    for field in ("deadline", "fee", "eligibility", "application_link"):
        assert evidence_url(row, field) == APPLY
    with evaluation_date(DAY):
        apply_hard_filters(row, {})
        assert not row.failed_hard_conditions
        assert not is_display_candidate(row)


def test_reuse_captured_pair_without_request_or_second_candidate(monkeypatch):
    from research_school_radar import linked_programme
    monkeypatch.setattr(linked_programme, "fetch_discovery_page", lambda *_a, **_k: pytest.fail("already fetched"))
    _, result = run([application(), overview()], limit=0)
    assert len(result.candidates) == 1
    assert result.candidates[0].title == NAME
    assert result.candidates[0].duration_days == 5
    assert not result.attempted


@pytest.mark.parametrize("change", [
    {"href": ROOT.replace("2027", "2026")}, {"label": "Forest Summer School 2027"},
    {"href": "https://another.edu/schools/river-summer-school-2027"},
    {"href": ROOT + "?track=second"}, {"href": ROOT + "#another-school"},
    {"href": "http://training.example.edu/schools/river-summer-school-2027"},
    {"extra": "<p>Application deadline: 16 January 2027</p>"},
    {"extra": "<h2>Forest Summer School 2027</h2>"},
    {"extra": "<h2>Call for applications for 2026</h2>"},
])
def test_ambiguous_application_never_triggers_fetch(change, monkeypatch):
    from research_school_radar import linked_programme
    monkeypatch.setattr(linked_programme, "fetch_discovery_page", lambda *_a, **_k: pytest.fail("unsafe or ambiguous"))
    initial, result = run([application(**change)])
    assert initial == result.candidates and not result.attempted


@pytest.mark.parametrize("other", [
    overview(title="Forest Summer School 2027"), overview(title="River Summer School 2026"),
    overview(dates="28 June - 2 July 2026"), overview(href=APPLY + "/international"),
    overview(dates="10-14 January 2027"), overview(extra="<p>Alternative: 10-18 August 2027</p>"),
    overview(extra="<p>Application deadline: 16 January 2027</p>"),
    overview(extra="<p>Two tracks are available.</p>"),
    replace(overview(), stale_if_error=True), replace(overview(), url=ROOT + "/other"),
])
def test_mismatched_or_ambiguous_donor_cannot_complete_application(monkeypatch, other):
    from research_school_radar import linked_programme
    monkeypatch.setattr(linked_programme, "fetch_discovery_page", lambda *_a, **_k: other)
    initial, result = run([application()])
    assert initial == result.candidates and not result.evidence
    assert not initial[0].start_date


def test_sidebar_can_contradict_teaching_dates_but_cannot_supply_them():
    form = application()
    markup = ("<aside><strong>Applications</strong><br>10 November 2026 - 15 January 2027"
              "<br><strong>Payment</strong><br>2-31 March 2027"
              "<br><strong>Summer School</strong><br>28 June – 2 July 2027</aside>")
    same = replace(form, html=form.html + markup)
    _, result = run([same, overview()], limit=0)
    assert result.candidates[0].duration_days == 5
    different = replace(form, html=form.html + markup.replace("28 June", "27 June"))
    initial, result = run([different, overview()], limit=0)
    assert result.candidates == initial and not result.evidence
    _, alone = run([same], limit=0)
    assert not alone.candidates[0].start_date


def test_two_pages_preserve_host_role_venue_opens_and_cost_evidence():
    from research_school_radar.record_audit import build_evidence_packet, RecordAuditConfig
    from research_school_radar.financial_normalization import financial_terms

    form = application(extra="""
        <p>Applications can be made beginning 10 November 2026.</p>
        <p>The local organisers at River University can suggest hotels.</p>
        <p>Participation fee (without accommodation) is 60 € for residents of Low GDP Countries
        and 155 € for residents of High GDP Countries. Participants must cover their travel costs.</p>""")
    course = page(ROOT, f"""<h1>{NAME}</h1>
        <p>Hosted by River University, Lithuania</p>
        <p>28 June - 2 July 2027</p>
        <div>Doctoral students will learn how to compare environmental research findings and
        design research projects with senior researchers.</div>
        <h3>Venue</h3><p>The Summer School will take place at the central campus of River University.</p>
        <a href="{APPLY}">Application</a>""")
    _, result = run([form, course], limit=0)
    assert len(result.candidates) == 1
    row = result.candidates[0]
    assert row.organizer == "River University (local host)"
    assert row.location == "River University, Lithuania"
    assert row.summary.startswith("Doctoral students")
    assert row.application_opens == date(2026, 11, 10)
    assert row.fee_eur == 155 and row.funding_available is False
    assert financial_terms(row).travel_support == "not_covered"
    packet = build_evidence_packet(row, [form, course], [], RecordAuditConfig())
    assert any("cover their travel costs" in r["text"] and r["source_url"] == form.url
               for r in packet if r["kind"] == "official_page")


def test_failed_edition_fetches_retain_original_rows_and_spend_shared_budget(monkeypatch):
    from research_school_radar import linked_programme, lead_recovery
    from test_lead_recovery import lead
    attempts = []

    def offline(source, **kwargs):
        attempts.append(source.url)
        raise ValueError("request failed")

    monkeypatch.setattr(linked_programme, "fetch_discovery_page", offline)
    monkeypatch.setattr(lead_recovery, "fetch_discovery_page", offline)
    initial, result = run([application()])
    assert result.candidates == initial and result.attempted == {ROOT}
    assert result.outcomes[0]["outcome"] == "fetch_failed"
    leads = [lead(ROOT), *(lead(f"https://partner{i}.edu/programme") for i in range(12))]
    lead_recovery.recover_lead_pages(leads, attempted_urls=result.attempted)
    assert len(set(attempts)) == len(attempts) == 8


def test_recheck_recovers_overview_after_timeout_and_spends_two_slots(monkeypatch):
    from research_school_radar import linked_programme, lead_recovery
    from test_lead_recovery import lead
    attempts = []

    def fetch(source, *, exact_path):
        assert exact_path and source.url == ROOT
        attempts.append(source.url)
        if len(attempts) == 1:
            raise requests.ReadTimeout("private request details")
        return overview()

    monkeypatch.setattr(linked_programme, "fetch_discovery_page", fetch)
    monkeypatch.setattr(linked_programme, "sleep", lambda _: None)
    initial, result = run([application()], recheck_urls={APPLY})
    [row] = result.candidates
    assert attempts == [ROOT, ROOT] == result.attempt_log
    assert not initial[0].start_date
    assert row.duration_days == 5 and row.mode == "in-person" and not row.discovery_verified
    assert result.outcomes == [{"url": APPLY, "evidence_url": ROOT, "reused": False,
                                "outcome": "completed", "attempt_errors": ["ReadTimeout"]}]

    def failed_lead(source):
        attempts.append(source.url)
        raise ValueError("failed")

    monkeypatch.setattr(lead_recovery, "fetch_discovery_page", failed_lead)
    leads = [lead(ROOT), *(lead(f"https://partner{i}.edu/programme") for i in range(12))]
    lead_recovery.recover_lead_pages(leads, attempted_urls=result.attempt_log)
    assert len(attempts) == 8 and attempts.count(ROOT) == 2


def test_existing_edition_takes_first_turn_in_a_tight_overview_budget(monkeypatch):
    from research_school_radar import linked_programme
    other = application(href=ROOT.replace("river", "lake"), label="Lake Summer School 2027",
                        url=APPLY.replace("river", "lake"))
    monkeypatch.setattr(linked_programme, "fetch_discovery_page", lambda *a, **k: overview())
    _, result = run([other, application()], recheck_urls={APPLY}, limit=1)
    assert result.attempt_log == [ROOT]
    assert {r["url"]: r["outcome"] for r in result.outcomes} == {APPLY: "completed", other.url: "budget"}
    assert len(result.candidates) == 2


@pytest.mark.parametrize("failure, limit, recheck, attempts", [
    (requests.ReadTimeout(), 4, True, 2),
    (requests.ReadTimeout(), 1, True, 1),
    (requests.ReadTimeout(), 4, False, 1),
    (requests.exceptions.SSLError(), 4, True, 1),
    (ValueError("redirect rejected"), 4, True, 1),
    (403, 4, True, 1),
    (404, 4, True, 1),
    (429, 4, True, 1),
    (502, 4, True, 2),
    (503, 4, True, 1),
])
def test_unavailable_overview_stays_unverified(monkeypatch, failure, limit, recheck, attempts):
    from research_school_radar import linked_programme
    if isinstance(failure, int):
        response = requests.Response()
        response.status_code = failure
        if failure == 503:
            response.headers["Retry-After"] = "60"
        failure = requests.HTTPError(response=response)

    def unavailable(*args, **kwargs):
        raise failure

    monkeypatch.setattr(linked_programme, "fetch_discovery_page", unavailable)
    monkeypatch.setattr(linked_programme, "sleep", lambda _: None)
    initial, result = run([application()], recheck_urls={APPLY} if recheck else set(), limit=limit)
    assert result.attempt_log == [ROOT] * attempts
    assert result.outcomes[0]["outcome"] == "fetch_failed"
    assert result.candidates == initial and not result.evidence
    assert not result.candidates[0].discovery_verified and not result.candidates[0].start_date


@pytest.mark.parametrize("target", ["https://offsite.edu/login", ROOT.replace("2027", "2026"), ROOT + "?id=2"])
def test_rejected_redirect_is_not_contacted(monkeypatch, target):
    from research_school_radar import discovery_input
    from contextlib import nullcontext
    from types import SimpleNamespace
    contacted = []
    monkeypatch.setattr(discovery_input, "public_fetch_url", contacted.append)
    response = SimpleNamespace(is_redirect=True, headers={"Location": target})
    monkeypatch.setattr(discovery_input.requests, "get", lambda *a, **k: nullcontext(response))
    with pytest.raises(ValueError, match="edition path"):
        discovery_input.fetch_discovery_page(overview().source, exact_path=True)
    assert contacted == [ROOT]


def test_advisory_overview_cannot_supply_a_grant_or_replace_the_application():
    from research_school_radar.ai_home import merge_ai_for_homepage
    _, result = run([application(), overview()], limit=0)
    item = {"page_url": ROOT, "source_layer": "discovery", "llm_extraction": {
        "funding": {"value": "scholarship", "resolved_evidence_texts": ["A scholarship is available."]},
        "application_url": {"value": "https://another.edu/apply", "resolved_evidence_texts": ["Apply here"]},
    }}
    with evaluation_date(DAY):
        [row] = merge_ai_for_homepage(result.candidates, [item, dict(item, page_url=APPLY,
            llm_extraction={"application_url": item["llm_extraction"]["application_url"]})], {"hard_filters": {}})
    assert row.application_link == APPLY and not row.funding_available
    assert evidence_url(row, "deadline") == APPLY and evidence_url(row, "duration") == ROOT


def test_scan_routes_only_the_joined_edition_to_audit_and_counts_one_search_hit(tmp_path, monkeypatch):
    import json
    from research_school_radar import cli, linked_programme
    from research_school_radar.search import SearchResult
    from research_school_radar.record_audit import run_record_audit, RecordAuditConfig
    from test_record_audit import StubClient

    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "profile.yaml").write_text(json.dumps(PROFILE), encoding="utf-8")
    (cfg / "queries.yaml").write_text("queries: {region: [river]}", encoding="utf-8")
    fixed = Source("Institute", "https://another.example.edu/", "1", "Europe", "university")
    fixed_page = Page(fixed.url, "", "", "", fixed, DAY)
    monkeypatch.setattr(cli, "_load_sources", lambda *_: [fixed])
    monkeypatch.setattr(cli, "collect_sources", lambda *a, **k: ([fixed_page], []))
    hit = SearchResult(NAME, APPLY, "University summer school application", "river")
    monkeypatch.setattr(cli, "run_discovery_queries", lambda _: ([hit], []))
    monkeypatch.setattr(cli, "fetch_discovery_page", lambda source: application())
    monkeypatch.setattr(linked_programme, "fetch_discovery_page", lambda *a, **k: overview())
    seen = []

    def advisory(_config, _chunks, _ranked, pages, *_a, **_k):
        assert ROOT not in {p.url for p in pages}
        return []

    def audit(_config, candidates, pages, *_a, **_k):
        assert {p.url for p in pages} == {ROOT, APPLY, fixed.url}
        [row] = candidates
        seen.append(row)
        def claim(key, text):
            return {"verified": True, "evidence_ids": [key], "quote": text}
        claims = {
            "official_source": claim("E2", "Hosted by River University, Lithuania"),
            "research_training": claim("E2", "In-person research training for doctoral students."),
            "application_link": claim("E1", "Application deadline: 15 January 2027"),
        }
        stub = StubClient({"verdict": "pass", "issues": [], "discovery_verification": claims})
        return run_record_audit(candidates, pages, client=stub, config=RecordAuditConfig())

    monkeypatch.setattr(cli, "_write_semantic_outputs", lambda *a, **k: ([], True))
    monkeypatch.setattr(cli, "_write_llm_outputs", advisory)
    monkeypatch.setattr(cli, "_write_record_audit_outputs", audit)
    with evaluation_date(DAY):
        cli.run_scan(cfg, tmp_path / "data", tmp_path / "reports", tmp_path / "site", include_discovery=True,
                     enable_llm_extraction=True, generate_site=False, update_readme_latest=False)
    assert len(seen) == 1
    report = json.loads((tmp_path / "reports/2026-12-24.discovery.json").read_text(encoding="utf-8"))
    assert report["edition_links"] == [{"url": APPLY, "evidence_url": ROOT, "outcome": "completed", "reused": False}]
    assert [r["outcome"] for r in report["outcomes"]] == ["published"]
    assert report["family_metrics"]["region"]["published"] == 1
    stats = json.loads((tmp_path / "data/latest_scan_manifest.json").read_text(encoding="utf-8"))["ai"]["broad_discovery"]
    assert stats["edition_link_attempts"] == stats["editions_completed"] == stats["pages_fetched"] == 1

    # On the next scan the search result disappears, and the school changes
    # its dates. Only the re-fetched overview can support the new schedule.
    previous = candidate_to_dict(replace(seen[0], discovery_verified=True))
    (tmp_path / "data/latest_candidates.json").write_text(json.dumps({"opportunities": [previous]}), encoding="utf-8")
    monkeypatch.setattr(cli, "run_discovery_queries", lambda _: ([], []))
    monkeypatch.setattr(linked_programme, "sleep", lambda _: None)
    responses = iter([requests.ReadTimeout(), overview(dates="29 June - 3 July 2027")])

    def refetch(source, *, exact_path):
        response = next(responses)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(linked_programme, "fetch_discovery_page", refetch)
    with evaluation_date(date(2026, 12, 25)):
        cli.run_scan(cfg, tmp_path / "data", tmp_path / "reports", tmp_path / "site", include_discovery=True,
                     enable_llm_extraction=True, generate_site=False, update_readme_latest=False)
    report = json.loads((tmp_path / "reports/2026-12-25.discovery.json").read_text(encoding="utf-8"))
    assert not report["outcomes"] and len(seen) == 2
    assert report["rechecks"][0]["outcome"] == "published"
    assert report["rechecks"][0]["start_date"] == "2027-06-29"
    stats = json.loads((tmp_path / "data/latest_scan_manifest.json").read_text(encoding="utf-8"))["ai"]["broad_discovery"]
    assert stats["edition_link_attempts"] == 2 and stats["rechecks_published"] == 1
    assert stats["pages_fetched"] == stats["search_published"] == 0


def test_missing_browse_topics_require_a_verified_overview_and_leave_the_snapshot_alone():
    from research_school_radar.topic_taxonomy import overview_browse_topics
    _, result = run([application(), overview()], limit=0)
    row = replace(result.candidates[0], summary="The programme covers educational research methods.")
    vocabulary = ["education research", "climate science"]
    assert overview_browse_topics(row, vocabulary) is row
    original = replace(row, discovery_verified=True)
    display = overview_browse_topics(original, vocabulary)
    assert not original.topic_keywords
    assert display.topic_keywords == display.primary_topics == ["education research"]
    assert display.topic_evidence["education research"] == original.summary
    original.evidence_sources["summary"] = APPLY
    assert overview_browse_topics(original, vocabulary) is original
