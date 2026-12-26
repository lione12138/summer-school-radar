from dataclasses import replace
from datetime import date

import pytest

from research_school_radar import linked_programme
from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.evidence import evidence_url
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.publication import is_display_candidate
from research_school_radar.run_date import evaluation_date

from test_linked_programme import DAY, ROOT, NAME, PROFILE, page, run

CUTOFF = "Application deadline: 15 January 2027."
TEACHING = "Course dates: 2-8 July 2027."
SCHEDULE = f"{TEACHING} {CUTOFF}"
INTRO = "Hosted by River University, Lithuania."
TRAINING = "In-person research training in hydrology."
CTA = "Apply now using the application form on this page."


def landing(body=SCHEDULE, labels=("Dates", "Fees", "Funding", "Eligibility", "FAQ"), *, extra="", root=ROOT):
    links = "".join(f'<a href="{root}/{label.lower().replace(" ", "-")}">{label}</a>' for label in labels)
    return page(root, f"""
        <h1>{NAME}</h1><p>{INTRO}</p><p>Venue: River University, Lithuania. {TRAINING}</p>
        <p>{body}</p><nav>{links}{extra}</nav>""")


def child(role, text, *, href=ROOT, label=NAME, url=None, heading=None):
    return page(url or ROOT + "/" + role.lower().replace(" ", "-"), f"<h1>{heading or role}</h1>{text}",
                trail=f'<nav><a href="{href}">{label}</a></nav>')


def serve(monkeypatch, *pages):
    calls = []
    responses = {p.url: p for p in pages}

    def fetch(source, *, exact_path):
        assert exact_path
        calls.append(source.url)
        if source.url not in responses:
            raise TimeoutError()
        return responses[source.url]

    monkeypatch.setattr(linked_programme, "fetch_discovery_page", fetch)
    return calls


def test_four_supplements_keep_literal_field_evidence_and_single_candidate(monkeypatch):
    dates = child("Dates", SCHEDULE)
    fees = child("Fees", "Registration fee: EUR 150.")
    aid = child("Funding", "A limited number of scholarships are available.")
    entry = child("Eligibility", "Only doctoral students may apply. Applicants must be based in Thailand.")
    calls = serve(monkeypatch, dates, fees, aid, entry)
    initial, done = run([landing(CUTOFF)])
    [row] = done.candidates
    assert len(calls) == 4 and set(calls) == done.attempted
    assert len(done.evidence) == 4
    assert not initial[0].start_date and not initial[0].evidence_excerpts
    assert row.source_url == row.application_link == ROOT
    assert row.duration_days == 7 and row.fee_eur == 150 and row.funding_available
    assert "Thailand" in row.eligibility and row.target_level == "PhD"
    assert financial_terms(row).support_status == "conditional"
    saved = candidate_from_mapping(candidate_to_dict(row))
    for field, doc in (("fee", fees), ("duration", dates), ("funding", aid), ("eligibility", entry)):
        assert evidence_url(saved, field) == doc.url
        assert saved.evidence_excerpts[field] in doc.text
    assert evidence_url(saved, "target_level") == entry.url
    assert evidence_url(saved, "start_date") == evidence_url(saved, "end_date") == dates.url
    assert evidence_url(saved, "deadline") == ROOT
    with evaluation_date(DAY):
        apply_hard_filters(saved, PROFILE)
        assert not saved.discovery_verified and not is_display_candidate(saved)


def test_long_eligibility_page_keeps_programme_rules_separate_from_funding(monkeypatch):
    terms = "Only doctoral students may apply. Applicants must be enrolled in a partner university."
    entry = child("Eligibility", terms + " Scholarships are available to residents only. " + "Course materials. " * 40)
    serve(monkeypatch, entry)
    initial, done = run([landing(labels=("Eligibility",))])
    [row] = done.candidates
    assert not initial[0].eligibility and row.eligibility == terms
    assert row.evidence_excerpts["eligibility"] == terms
    assert evidence_url(row, "eligibility") == entry.url and not row.discovery_verified


def test_provisional_home_needs_both_dates_and_its_own_application_route():
    dates = child("Important dates", SCHEDULE)
    initial, done = run([landing(CTA, ("Important dates",)), dates], limit=0)
    assert not initial and not done.attempted
    [row] = done.candidates
    assert row.deadline == date(2027, 1, 15) and row.duration_days == 7
    assert evidence_url(row, "deadline") == dates.url and row.application_link == ROOT
    for body, calendar in ((CTA, TEACHING), ("Application information will follow.", SCHEDULE),
                           (CTA, CUTOFF), (CTA, SCHEDULE.replace("2027.", "2026."))):
        _, result = run([landing(body, ("Dates",)), child("Dates", calendar)], limit=0)
        assert not result.candidates


def test_earlier_calendar_year_only_allowed_for_open_cutoff():
    dates = child("Dates", f"{TEACHING} Application deadline: 30 December 2026.")
    _, done = run([landing(CTA, ("Dates",)), dates], limit=0)
    assert done.candidates[0].deadline == date(2026, 12, 30)


def test_overview_calendar_call_and_terms_share_four_attempts(monkeypatch):
    from research_school_radar.evidence import required_page_quotes
    from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet
    home = landing(CTA, ("Dates", "Application", "Fees", "Funding"))
    calendar = child("Dates", TEACHING)
    call = child("Application", f"{CUTOFF} Apply via the official application portal.")
    fees = child("Fees", "Registration fee: EUR 180.")
    aid = child("Funding", "A limited number of scholarships are available.")
    calls = serve(monkeypatch, calendar, call, fees, aid)
    initial, done = run([home])
    assert not initial and calls == [calendar.url, call.url, fees.url, aid.url]
    [row] = done.candidates
    assert row.deadline == date(2027, 1, 15) and row.duration_days == 7 and not row.discovery_verified
    assert row.fee_eur == 180 and financial_terms(row).support_status == "conditional"
    assert row.application_link == call.url
    for field, doc in (("deadline", call), ("duration", calendar), ("fee", fees), ("funding", aid)):
        assert evidence_url(row, field) == doc.url and row.evidence_excerpts[field] in doc.text
    packet = build_evidence_packet(row, [home, *done.evidence], None, RecordAuditConfig())
    for url, quote in required_page_quotes(row):
        assert any(p["kind"] == "official_page" and p["source_url"] == url and quote in p["text"] for p in packet)
    assert [t["fields"] for t in done.outcomes[:2]] == [["duration"], ["deadline", "application_link"]]


@pytest.mark.parametrize("call", [
    child("Application", CUTOFF),
    child("Application", f"{CUTOFF} Apply now.", href=ROOT + "-2026"),
    child("Application", "Scholarship application deadline: 15 January 2027. Apply now."),
    child("Application", "Application deadline: 15 August 2027. Apply now."),
    child("Application", f"{CUTOFF} Apply now. Applications are now closed."),
    child("Application", f"{CUTOFF} Apply now. Course dates: 5-12 July 2027."),
    child("Application", f"{CUTOFF} Apply now. Registration fee: EUR 700."),
    replace(child("Application", f"{CUTOFF} Apply now."), stale_if_error=True),
])
def test_partial_calendar_never_escapes_a_failed_application_join(monkeypatch, call):
    home = landing(CTA, ("Dates", "Application", "Fees"))
    calendar = child("Dates", TEACHING)
    calls = serve(monkeypatch, calendar, call)
    _, done = run([home])
    assert not done.candidates and not done.evidence
    assert calls == [calendar.url, call.url]


def test_staged_schedule_never_takes_another_programmes_first_slot(monkeypatch):
    home = landing(CTA, ("Dates", "Application"))
    calendar = child("Dates", TEACHING)
    other = landing(CTA, ("Dates",), root="https://second.example.edu/river-summer-school-2027")
    other_calendar = child("Dates", SCHEDULE, href=other.url, url=other.url + "/dates")
    calls = serve(monkeypatch, calendar, other_calendar)
    _, done = run([home, other], limit=2)
    assert calls == [calendar.url, other_calendar.url]
    assert [c.source_url for c in done.candidates] == [other.url]


@pytest.mark.parametrize("phrase", ["Applications open on", "Registration opens on"])
def test_opening_day_is_inclusive(phrase):
    from research_school_radar.extract import extract_candidate
    source = landing(f"{SCHEDULE} {phrase} 1 January 2027.")
    assert extract_candidate(source, PROFILE, as_of=DAY).deadline_status == "not_open"
    assert extract_candidate(source, PROFILE, as_of=date(2027, 1, 1)).deadline_status == "open"


@pytest.mark.parametrize("calendar", [
    "Accommodation dates: 2-8 July 2027.", "Arrival: 2-8 July 2027.",
    "Application period: 2-8 July 2027.", "Payment window: 2-8 July 2027.",
    "Course dates: 2-8 July 2026.", "Course dates: 2-8 January 2027.",
    TEACHING + " Course dates: 7-12 August 2027.", TEACHING + " Choose one of two tracks.",
    TEACHING + " Applications are closed.", TEACHING + " Applications open on 1 January 2027.",
    TEACHING + ' <script type="application/ld+json">{"@type":"Event","startDate":"2027-08-10"}</script>',
])
def test_never_turn_a_side_event_or_conflicting_schedule_into_teaching_dates(calendar):
    before, result = run([landing(CUTOFF, ("Dates",)), child("Dates", calendar)], limit=0)
    assert result.candidates == before and not result.evidence


@pytest.mark.parametrize("cutoff", [
    "Scholarship application deadline: 10 January 2027.", "Visa application deadline: 10 January 2027.",
    "Early bird registration deadline: 10 January 2027.", "Payment deadline: 10 January 2027.",
    "Registration deadline: 7 August 2027.", "Application deadline: 5 December 2026.",
    "Application deadline: 10 January 2027. Application deadline: 10 March 2027.",
])
def test_special_deadlines_never_become_general_cutoffs(cutoff):
    before, result = run([landing(TEACHING + " " + CTA, ("Dates",)), child("Dates", cutoff)], limit=0)
    assert result.candidates == before and not result.evidence


@pytest.mark.parametrize("change", [
    {"href": ROOT.replace("2027", "2026")}, {"label": "Forest Summer School 2027"}, {"heading": "Travel costs"},
    {"heading": "Funding"}, {"heading": "Forest Summer School 2027 Fees"},
    {"text": "Registration fee: EUR 125. Terms for 2026."},
    {"text": "Registration fee: EUR 125. For the Forest Summer School 2027."},
])
def test_independent_name_year_and_reverse_link_checks(change):
    before, result = run([landing(labels=("Fees",)),
                          child("Fees", **{"text": "Registration fee: EUR 125.", **change})], limit=0)
    assert result.candidates == before and not result.evidence


@pytest.mark.parametrize("url", [
    ROOT + "/details/fees", ROOT + "/fees?from=2026", ROOT + "/fees#other", ROOT + "/funding",
    ROOT + "/%66ees", ROOT.replace("https:", "http:") + "/fees", ROOT.replace("river", "another") + "/fees",
    ROOT.replace("training.", "other.") + "/fees",
])
def test_out_of_scope_urls_cost_no_requests(monkeypatch, url):
    calls = serve(monkeypatch)
    _, result = run([landing(labels=(), extra=f'<a href="{url}">Fees</a>')])
    assert not calls and not result.attempted


def test_wrong_path_stale_or_untrusted_in_memory_document_cannot_supply_facts(monkeypatch):
    fees = child("Fees", "Registration fee: EUR 150.")
    for other in (replace(fees, stale_if_error=True), replace(fees, source=replace(fees.source, layer="1")),
                  replace(fees, source=replace(fees.source, url=ROOT + "/other"))):
        _, done = run([landing(labels=("Fees",)), other], limit=0)
        assert not done.evidence and not done.candidates[0].fee
    monkeypatch.setattr(linked_programme, "fetch_discovery_page",
                        lambda *a, **k: replace(fees, url=ROOT + "/another/fees"))
    _, done = run([landing(labels=("Fees",))])
    assert not done.evidence and len(done.attempted) == 1


def test_faq_boundaries_and_private_questions():
    faq = child("FAQ", """
        <details><summary>What is the registration fee?</summary><p>EUR 125.</p></details>
        <details><summary>What does accommodation cost?</summary><p>EUR 400.</p></details>
        <dl><dt>Is funding available?</dt><dd>All accepted participants receive a travel grant.</dd></dl>
        <h2>Who can apply?</h2><p>Doctoral students may apply.</p><p>Only applicants from Thailand are eligible.</p>
        <h2>What is the hotel price?</h2><p>EUR 600.</p>
    """)
    _, result = run([landing(labels=("FAQ",)), faq], limit=0)
    [row] = result.candidates
    assert row.fee_eur == 125 and row.funding_available and "Thailand" in row.eligibility
    assert all("600" not in value and "400" not in value for value in row.evidence_excerpts.values())
    assert set(row.evidence_excerpts) == {"fee", "funding", "eligibility"}
    assert all(evidence_url(row, key) == faq.url for key in row.evidence_excerpts)


@pytest.mark.parametrize("markup", [
    "<p>What is the registration fee? EUR 100.</p>",
    "<h2>What is the registration fee?</h2><h2>Accommodation</h2><p>EUR 100.</p>",
    "<h2>What is the registration fee?</h2><p>EUR 100.</p><h2>What is the course fee?</h2><p>EUR 900.</p>",
    "<details><summary>Who can apply?</summary><p>PhD students may apply for scholarships.</p></details>",
])
def test_no_unstructured_or_ambiguous_faq_facts(markup):
    _, result = run([landing(labels=("FAQ",)), child("FAQ", markup)], limit=0)
    assert not result.evidence


def test_ambiguous_direct_role_blocks_faq_fallback():
    extra = f'<a href="{ROOT}/registration-fees">Registration fees</a>'
    faq = child("FAQ", "<h2>What is the registration fee?</h2><p>EUR 100.</p>")
    _, result = run([landing(labels=("Fees", "FAQ"), extra=extra), faq], limit=0)
    assert not result.evidence and not result.candidates[0].fee


def test_known_price_is_untouched_and_new_schedule_contradiction_blocks_publication():
    fees = child("Fees", "Registration fee: EUR 150.")
    base = landing(SCHEDULE + " Registration fee: EUR 250.", ("Fees",))
    _, result = run([base, fees], limit=0)
    assert result.candidates[0].fee_eur == 250 and not result.evidence
    conflict = child("Fees", "Registration fee: EUR 150. Course dates: 3-8 July 2027.")
    before, done = run([landing(labels=("Fees",)), conflict], limit=0)
    [row] = done.candidates
    assert row.source_conflicts and not before[0].source_conflicts and not row.fee
    with evaluation_date(DAY):
        assert not is_display_candidate(replace(row, discovery_verified=True))


def test_attempts_include_failures_and_are_shared_across_programmes(monkeypatch):
    root2 = ROOT.replace("schools/", "projects/")
    calls = serve(monkeypatch)
    _, done = run([landing(), landing(root=root2)], limit=2)
    assert calls == [ROOT + "/fees", root2 + "/fees"]
    assert len(done.attempted) == 2 and not done.evidence
    assert {entry["outcome"] for entry in done.outcomes} == {"fetch_failed", "budget"}


def test_scan_forwards_one_completed_edition_to_real_audit_and_counts_distinct_programmes(tmp_path, monkeypatch):
    import json

    from research_school_radar import cli
    from research_school_radar.models import Page, Source
    from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet, run_record_audit
    from research_school_radar.search import SearchResult
    from test_record_audit import StubClient

    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "profile.yaml").write_text(json.dumps(PROFILE), encoding="utf-8")
    (cfg / "queries.yaml").write_text("queries: {region: [river]}", encoding="utf-8")
    fixed = Source("Institute", "https://another.example.edu/", "1", "Europe", "university")
    fixed_page = Page(fixed.url, "", "", "", fixed, DAY)
    monkeypatch.setattr(cli, "_load_sources", lambda *_: [fixed])
    monkeypatch.setattr(cli, "collect_sources", lambda *a, **k: ([fixed_page], []))
    hit = SearchResult(NAME, ROOT, "University summer school application", "river")
    monkeypatch.setattr(cli, "run_discovery_queries", lambda _: ([hit], []))
    master = landing(CTA, ("Dates", "Fees", "FAQ"))
    monkeypatch.setattr(cli, "fetch_discovery_page", lambda source: master)
    calls = serve(monkeypatch, child("Dates", SCHEDULE), child("Fees", "Registration fee: EUR 150."),
                  child("FAQ", "<h2>Who can apply?</h2><p>Only PhD students may apply.</p>"
                               "<h2>Is funding available?</h2><p>A limited number of scholarships are available.</p>"))

    def advisory(_config, _chunks, _ranked, pages, *_a, **_k):
        assert {p.url for p in pages} == {ROOT, fixed.url}
        return []

    def audit(_config, candidates, pages, *_a, **_k):
        assert {p.url for p in pages} == {ROOT, fixed.url, *calls}
        [row] = candidates
        assert row.source_url == row.application_link == ROOT and len(row.evidence_excerpts) == 5
        config = RecordAuditConfig()
        packet = build_evidence_packet(row, pages, [], config)

        def claim(text):
            doc = next(x for x in packet if x["source_url"] == ROOT and text in x["text"])
            return {"verified": True, "evidence_ids": [doc["id"]], "quote": text}

        claims = {"official_source": claim(INTRO), "research_training": claim(TRAINING), "application_link": claim(CTA)}
        stub = StubClient({"verdict": "pass", "issues": [], "discovery_verification": claims})
        return run_record_audit(candidates, pages, client=stub, config=config)

    monkeypatch.setattr(cli, "_write_semantic_outputs", lambda *a, **k: ([], True))
    monkeypatch.setattr(cli, "_write_llm_outputs", advisory)
    monkeypatch.setattr(cli, "_write_record_audit_outputs", audit)
    with evaluation_date(DAY):
        cli.run_scan(cfg, tmp_path / "data", tmp_path / "reports", tmp_path / "site", include_discovery=True,
                     enable_llm_extraction=True, generate_site=False, update_readme_latest=False)
    report = json.loads((tmp_path / "reports/2026-12-24.discovery.json").read_text(encoding="utf-8"))
    assert len(calls) == 3 and [x["role"] for x in report["edition_links"]] == ["dates", "fees", "faq"]
    assert [r["outcome"] for r in report["outcomes"]] == ["published"]
    stats = json.loads((tmp_path / "data/latest_scan_manifest.json").read_text(encoding="utf-8"))["ai"]["broad_discovery"]
    assert stats["pages_fetched"] == stats["editions_completed"] == 1
    assert stats["edition_link_attempts"] == 3 and stats["supplement_fields_added"] == 5


@pytest.mark.parametrize("markup", [
    "<del>Registration fee: EUR 100.</del>", '<p style="display: none">Registration fee: EUR 100.</p>',
    '<p hidden>Registration fee: EUR 100.</p>', "Registration fee: EUR 100. This rate is only for local students.",
])
def test_hidden_withdrawn_or_restricted_fees_do_not_count(markup):
    _, done = run([landing(labels=("Fees",)), child("Fees", markup)], limit=0)
    assert not done.evidence and not done.candidates[0].fee


@pytest.mark.parametrize("heading", [f"Fees – {NAME}", f"{NAME} – Fees"])
def test_edition_in_child_heading_is_identity_not_price(heading):
    fees = child("Fees", "Registration fee: EUR 200.", heading=heading)
    _, done = run([landing(labels=("Fees",)), fees], limit=0)
    assert done.candidates[0].fee_eur == 200 and done.evidence == [fees]


def test_scholarship_cutoff_in_parent_cannot_be_combined_with_teaching_window():
    _, done = run([landing("Scholarship application deadline: 15 January 2027.", ("Dates",)),
                   child("Dates", TEACHING)], limit=0)
    assert not done.evidence and not done.candidates[0].start_date


def test_overview_and_application_join_can_share_remaining_budget_with_funding(monkeypatch):
    from test_linked_programme import application, overview
    overview_page = overview(extra=f'<nav><a href="{ROOT}/funding">Financial support</a></nav>')
    aid = child("Funding", "A limited number of scholarships are available.")
    calls = serve(monkeypatch, application(), aid)
    _, done = run([overview_page], limit=2)
    assert calls == [application().url, aid.url]
    [row] = done.candidates
    assert row.application_link == application().url and evidence_url(row, "funding") == aid.url
    calls.clear()
    serve(monkeypatch, overview_page, aid)
    _, reverse = run([application()], limit=2)
    assert reverse.attempted == {ROOT} and not reverse.candidates[0].funding_available
