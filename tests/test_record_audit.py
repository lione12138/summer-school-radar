from __future__ import annotations

import json
from dataclasses import replace
from datetime import date

import pytest
import requests

from research_school_radar.ai_cache import AICache
from research_school_radar.application_documents import MATERIALS, REFERENCES
from research_school_radar.extract import sample_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.llm_client import DeepSeekOpenAIClient, LLMClientConfig
from research_school_radar.models import Page, Source
from research_school_radar.record_audit import (
    RecordAuditConfig,
    audit_key,
    build_evidence_packet,
    deterministic_record_issues,
    filter_display_candidates_by_audit,
    record_context,
    run_record_audit,
)
from research_school_radar.site import write_site


PROFILE = {
    "preferred_topics": [],
    "hard_filters": {
        "minimum_duration_days": 4,
        "require_funding_or_low_fee": True,
        "allow_online_only": False,
        "require_open_deadline": True,
    },
    "financial_access": {"maximum_unfunded_fee_eur": 400},
}


def test_summary_excerpts_require_contiguous_text_on_the_correct_document():
    row = _candidate()
    url = row.source_url + "/programme"
    row.evidence_sources["summary"] = url
    lead = "Participants work in small groups with a mentor on a supervised project."
    end = "Students present a poster."
    row.summary = lead + " " + end
    source = Source("Institute", url, "1", "Europe", "research_training_provider")
    page = Page(url, row.title, f"{lead} An omitted paragraph. {end}", "", source, date(2026, 12, 29))
    other = Page(row.source_url, row.title, row.summary, "", source, page.fetched_at)

    def summary_quotes():
        packet = build_evidence_packet(row, [page, other], None, RecordAuditConfig(max_evidence_snippets=20))
        return [(x["source_url"], x["text"]) for x in packet if x["kind"] == "summary_extract"]

    assert summary_quotes() == [(url, lead)]
    assert row.summary == lead + " " + end
    row.summary = lead + " An omitted…"
    assert summary_quotes() == [(url, lead + " An omitted")]
    page.stale_if_error = True
    assert not summary_quotes()
    page.stale_if_error = False
    row.summary = "A claim that is not on this programme page."
    assert not summary_quotes()


class StubClient:
    def __init__(self, response: dict) -> None:
        self.config = LLMClientConfig(api_key="test", model="deepseek-test")
        self.last_model_used = self.config.model
        self.warnings: list[str] = []
        self.response = response
        self.calls = 0
        self.prompts: list[str] = []

    def complete(self, prompt: str) -> str:
        self.calls += 1
        self.prompts.append(prompt)
        return json.dumps(self.response)

    def complete_with_metadata(self, prompt: str):  # pragma: no cover - protocol compatibility only.
        raise NotImplementedError


def _candidate():
    candidate = sample_candidate(PROFILE)
    candidate.title = "Example AI Summer School"
    candidate.organizer = "Listing Network"
    candidate.source_url = "https://example.org/school"
    candidate.application_link = candidate.source_url
    candidate.location = "Bristol, UK"
    candidate.mode = "in-person"
    candidate.start_date = date(2099, 8, 10)
    candidate.end_date = date(2099, 8, 14)
    candidate.duration_days = 5
    candidate.deadline = date(2099, 7, 1)
    candidate.deadline_status = "open"
    candidate.fee = "Fee EUR 0"
    candidate.fee_eur = 0
    candidate.funding_available = False
    candidate.funding_type = []
    candidate.funding_scope = ""
    candidate.summary = "The University AI Lab organizes the school in Bristol."
    return apply_hard_filters(candidate, PROFILE)


@pytest.mark.parametrize(("key", "quote"), [
    (MATERIALS, "We accept unofficial transcripts."),
    (REFERENCES, "Request two letters of recommendation from academic sources."),
])
def test_registered_document_needs_its_own_complete_proof_before_audit(key, quote):
    row = replace(_candidate(), source_layer="1", programme_key="school", registry_id="summer")
    url = row.source_url + "/apply"
    row.evidence_excerpts = {key: quote, "materials_cutoff": "July 1, 2099"}
    row.evidence_sources = {key: url, "materials_cutoff": url}
    source = Source("Lab", url, "1", "UK", "research_training_provider",
                    programme_key=row.programme_key, registry_id=row.registry_id)
    page = Page(url, "Apply", f"Deadline: July 1, 2099. {quote}", "", source, date(2099, 6, 1))
    config = RecordAuditConfig()
    client = StubClient({"verdict": "pass", "issues": []})
    assert record_context(row)[key] == quote
    other = replace(row, identity_key="another")
    for pages, settings, pool in (
        ([], config, [row]),
        ([replace(page, stale_if_error=True)], config, [row]),
        ([replace(page, text=quote[:-1])], config, [row]),
        ([page], replace(config, max_chars_per_snippet=len(quote) - 1), [row]),
        ([page], config, [row, other]),
    ):
        result, = run_record_audit([row], pages, client=client, config=settings, evidence_candidates=pool)
        assert result["gate_publication"] and any(issue["field"] == key for issue in result["issues"])
    assert client.calls == 0

    packet = build_evidence_packet(row, [page], [], config)
    cite = next(s["id"] for s in packet if s["kind"] == key)
    client.response = {"verdict": "reject", "issues": [
        {"field": key, "severity": "high", "reason": "Contradicted by this call.", "evidence_ids": [cite]},
    ]}
    result, = run_record_audit([row], [page], client=client, config=config)
    assert result["gate_publication"] and result["issues"][0]["field"] == key
    allowed = client.prompts[0].split("Allowed fields: ")[1].splitlines()[0]
    assert key in allowed and ({MATERIALS, REFERENCES} - {key}).pop() not in allowed


def test_decision_claim_must_be_attributable_and_survive_review():
    name = "decision_places"
    quote = "Registration is limited to 30 students."
    base = _candidate()
    row = replace(base, source_layer="1", programme_key="school", registry_id=base.source_url,
                  identity_key="school:2099", duration_evidence="10 to 14 August 2099",
                  deadline_evidence="1 July 2099", evidence_excerpts={name: quote},
                  evidence_sources={name: base.source_url})
    source = Source("Lab", row.source_url, "1", "UK", "research_training_provider",
                    programme_key=row.programme_key, registry_id=row.registry_id)
    page = Page(row.source_url, row.title, _page().text + " " + quote, "", source, date(2099, 6, 1))
    config = RecordAuditConfig(max_evidence_snippets=15)
    packet = build_evidence_packet(row, [page], [], config)
    cite = next(s["id"] for s in packet if s["kind"] == name)
    client = StubClient({"verdict": "pass", "issues": []})
    for pages in ([], [replace(page, stale_if_error=True)], [replace(page, text=_page().text)]):
        result, = run_record_audit([row], pages, client=client, config=config)
        assert result["gate_publication"] and client.calls == 0
    issue = {"field": name, "severity": "high", "reason": "This cap applies to one group only."}
    client.response = {"verdict": "reject", "issues": [{**issue, "evidence_ids": [cite]}]}
    result, = run_record_audit([row], [page], client=client, config=config)
    assert result["gate_publication"] and any(x["field"] == name for x in result["issues"])
    wrong = next(s["id"] for s in packet if s["kind"] != name)
    client.response = {"verdict": "reject", "issues": [{**issue, "evidence_ids": [wrong]}]}
    result, = run_record_audit([row], [page], client=client, config=config)
    assert "record_audit_invalid_evidence:decision_places" in result["validation_warnings"]
    assert not any(x["field"] == name for x in result["issues"])


def test_unrelated_records_do_not_acquire_document_context_or_prompt():
    row = _candidate()
    client = StubClient({"verdict": "pass", "issues": []})
    run_record_audit([row], [], client=client, config=RecordAuditConfig())
    for key in (MATERIALS, REFERENCES):
        assert key not in record_context(row) and key not in client.prompts[0]
    assert "Check the application documents" not in client.prompts[0]


def test_invalid_json_retry_requests_fresh_schema_compliant_audit():
    class RecoveringClient(StubClient):
        def complete(self, prompt: str) -> str:
            self.calls += 1
            self.prompts.append(prompt)
            if self.calls == 1:
                return '{"verdict":"pass",{"verified":true}}'
            return '{"verdict":"pass","issues":[]}'

    client = RecoveringClient({})
    item = run_record_audit([_candidate()], [_page()], client=client,
                            config=RecordAuditConfig(max_workers=1))[0]
    assert client.calls == 2
    assert client.prompts[0] != client.prompts[1]
    assert "invalid JSON" in client.prompts[1]
    assert "shortest sufficient exact quote" in client.prompts[1]
    assert "Include every material issue" in client.prompts[1]
    assert '"current_value":' in client.prompts[0] and '"current_value":' not in client.prompts[1]
    assert client.prompts[0].split("RECORD:\n")[1] == client.prompts[1].split("RECORD:\n")[1]
    assert item["validation_warnings"] == []


@pytest.mark.parametrize("recover", [True, False])
def test_length_limited_json_is_never_accepted_or_cached(monkeypatch, tmp_path, recover):
    prompts = []

    def post(url, **kwargs):
        payload = kwargs["json"]
        assert payload["max_tokens"] == 1800 and payload["response_format"] == {"type": "json_object"}
        prompts.append(payload["messages"][0]["content"])
        # Even a syntactically complete object may have been cut off by the provider.
        truncated = len(prompts) == 1 or not recover
        data = {"verdict": "pass", "issues": [], "extra": "discard-this-response"} if truncated else {
            "verdict": "reject",
            "issues": [{"field": "organizer", "severity": "high", "suggested_value": "University AI Lab",
                        "evidence_ids": ["E2"], "reason": "The University AI Lab organizes the school."}],
        }
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps({"choices": [{
            "finish_reason": "length" if truncated else "stop", "message": {"content": json.dumps(data)},
        }]}).encode()
        return response

    monkeypatch.setattr("research_school_radar.llm_client.requests.post", post)
    client = DeepSeekOpenAIClient(LLMClientConfig(api_key="test", max_tokens=1800))
    cache = AICache(enabled=True, directory=tmp_path)
    config = RecordAuditConfig(max_attempts=2)
    item, = run_record_audit([_candidate()], [_page()], client=client, config=config, cache=cache)
    assert len(prompts) == 2 and "discard-this-response" not in prompts[1] + json.dumps(item)
    assert item["gate_publication"] and item["verdict"] == "reject"
    if recover:
        assert item["issues"][0]["current_value"] == "Listing Network"
        cached, = run_record_audit([_candidate()], [_page()], client=client, config=config, cache=cache)
        assert cached["cache_hit"] and cached["gate_publication"] and len(prompts) == 2
    else:
        assert item["validation_warnings"] == ["record_audit_invalid_json"]
        assert not list(tmp_path.rglob("*.json"))


def test_discovery_retry_keeps_each_verification_and_does_not_assume_pass():
    client = StubClient({})
    row = replace(_candidate(), source_layer="discovery")
    item, = run_record_audit([row], [_page()], client=client, config=RecordAuditConfig(max_attempts=2))
    assert item["gate_publication"] and not item["discovery_verified"]
    assert client.calls == 2
    for prompt in client.prompts:
        schema = json.loads(prompt.split("Return one JSON object only with this schema:\n")[1].splitlines()[0])
        assert set(schema["discovery_verification"]) == {"official_source", "research_training", "application_link"}
        assert {"field", "severity", "suggested_value", "reason", "evidence_ids"} <= set(schema["issues"][0])


def test_interrupted_audit_reuses_prompt_and_only_caches_success(monkeypatch, tmp_path):
    prompts, delays = [], []

    def post(url, **kwargs):
        prompts.append(kwargs["json"]["messages"])
        if len(prompts) == 1:
            raise requests.exceptions.SSLError("[SSL: UNEXPECTED_EOF_WHILE_READING]")
        response = requests.Response()
        response.status_code = 200
        content = json.dumps({"verdict": "pass", "issues": []})
        response._content = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
        return response

    monkeypatch.setattr("research_school_radar.llm_client.requests.post", post)
    monkeypatch.setattr("research_school_radar.record_audit.time.sleep", delays.append)
    client = DeepSeekOpenAIClient(LLMClientConfig(api_key="test"))
    cache = AICache(enabled=True, directory=tmp_path)
    for cached in (False, True):
        item = run_record_audit([_candidate()], [_page()], client=client,
                                config=RecordAuditConfig(max_attempts=2), cache=cache)[0]
        assert item["cache_hit"] is cached
        assert not item["gate_publication"] and not item["validation_warnings"]
    assert len(prompts) == 2 and prompts[0] == prompts[1]
    assert delays == [2]


@pytest.mark.parametrize(("error", "limit", "expected"), [
    (requests.ConnectionError("connection reset"), 2, 2),
    (requests.exceptions.SSLError("EOF occurred"), 1, 1),
    (requests.exceptions.SSLError("certificate verify failed"), 2, 1),
    (requests.HTTPError("401 Unauthorized"), 2, 1),
    (requests.ReadTimeout("response timed out"), 2, 1),
    (requests.ConnectionError("Read timed out."), 2, 1),
])
def test_unavailable_audit_stays_blocked(monkeypatch, tmp_path, error, limit, expected):
    calls, delays = [], []

    def post(url, **kwargs):
        calls.append(url)
        raise error

    monkeypatch.setattr("research_school_radar.llm_client.requests.post", post)
    monkeypatch.setattr("research_school_radar.record_audit.time.sleep", delays.append)
    item = run_record_audit([_candidate()], [_page()], client=DeepSeekOpenAIClient(LLMClientConfig(api_key="test")),
                            config=RecordAuditConfig(max_attempts=limit), cache=AICache(True, tmp_path))[0]
    assert len(calls) == expected and len(delays) == expected - 1
    assert item["gate_publication"] and item["verdict"] == "reject"
    assert item["validation_warnings"][0].startswith("record_audit_unavailable:")
    assert not list(tmp_path.rglob("*.json"))


def _page(text: str = "") -> Page:
    source = Source(
        name="Official school",
        url="https://example.org/school",
        layer="1",
        region="global",
        source_type="research_training_provider",
    )
    return Page(
        url=source.url,
        title="Example AI Summer School",
        text=text
        or (
            "The University AI Lab organizes the summer school. "
            "It will take place in Bristol from 10 to 14 August 2099. "
            "Attendance is free and applications close on 1 July 2099."
        ),
        html="",
        source=source,
        fetched_at=date.today(),
    )


def test_record_audit_accepts_only_evidence_backed_issues_and_gates_rejects() -> None:
    candidate = _candidate()
    client = StubClient(
        {
            "verdict": "reject",
            "issues": [
                {
                    "field": "organizer",
                    "severity": "high",
                    "current_value": "Listing Network",
                    "suggested_value": "University AI Lab",
                    "evidence_ids": ["E2"],
                    "reason": "The evidence names the University AI Lab as organizer.",
                }
            ],
        }
    )

    items = run_record_audit(
        [candidate],
        [_page()],
        client=client,
        config=RecordAuditConfig(max_workers=1),
    )

    assert items[0]["verdict"] == "reject"
    assert items[0]["gate_publication"] is True
    assert items[0]["issues"][0]["origin"] == "deepseek"
    assert filter_display_candidates_by_audit([candidate], items) == []
    assert "Every issue must cite" in client.prompts[0]


def test_record_audit_drops_unknown_evidence_ids_and_downgrades_reject() -> None:
    candidate = _candidate()
    client = StubClient(
        {
            "verdict": "reject",
            "issues": [
                {
                    "field": "organizer",
                    "severity": "critical",
                    "suggested_value": "Invented Organizer",
                    "evidence_ids": ["E999"],
                    "reason": "Unsupported claim.",
                }
            ],
        }
    )

    item = run_record_audit(
        [candidate],
        [_page()],
        client=client,
        config=RecordAuditConfig(max_workers=1),
    )[0]

    assert item["verdict"] == "pass"
    assert item["gate_publication"] is False
    assert item["issues"] == []
    assert "record_audit_invalid_evidence:organizer" in item["validation_warnings"]


def test_record_audit_rejects_open_status_that_conflicts_with_past_deadline() -> None:
    candidate = _candidate()
    candidate.deadline = date(2026, 5, 1)
    candidate.deadline_status = "closed"
    client = StubClient(
        {
            "verdict": "needs_correction",
            "issues": [
                {
                    "field": "deadline_status",
                    "severity": "high",
                    "suggested_value": "open",
                    "evidence_ids": ["E1"],
                    "reason": "The model used the wrong current year.",
                }
            ],
        }
    )

    item = run_record_audit(
        [candidate],
        [_page()],
        client=client,
        config=RecordAuditConfig(max_workers=1),
    )[0]

    assert item["issues"] == []
    assert "record_audit_temporal_suggestion_conflict:deadline_status" in item["validation_warnings"]
    assert date.today().isoformat() in client.prompts[0]


def test_record_audit_rejects_open_status_that_conflicts_with_suggested_past_deadline(monkeypatch) -> None:
    class AuditDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 10, 23)

    monkeypatch.setattr("research_school_radar.record_audit.date", AuditDate)
    candidate = _candidate()
    candidate.deadline = None
    candidate.deadline_evidence = "Application deadline: 9 July 2026."
    candidate.deadline_status = "closed"
    client = StubClient(
        {
            "verdict": "needs_correction",
            "issues": [
                {
                    "field": "deadline_status",
                    "severity": "high",
                    "suggested_value": "open",
                    "evidence_ids": ["E1"],
                    "reason": "The model compared the dates incorrectly.",
                },
                {
                    "field": "deadline",
                    "severity": "medium",
                    "suggested_value": "2026-07-09",
                    "evidence_ids": ["E1"],
                    "reason": "The evidence names this deadline.",
                },
            ],
        }
    )

    item = run_record_audit(
        [candidate],
        [_page()],
        client=client,
        config=RecordAuditConfig(max_workers=1),
    )[0]

    assert [issue["field"] for issue in item["issues"]] == ["deadline"]
    assert "record_audit_temporal_suggestion_conflict:deadline_status" in item["validation_warnings"]


def test_record_audit_drops_noop_and_absence_only_unknown_suggestions() -> None:
    candidate = _candidate()
    candidate.funding_available = False
    client = StubClient(
        {
            "verdict": "needs_correction",
            "issues": [
                {
                    "field": "funding",
                    "severity": "low",
                    "suggested_value": "false",
                    "evidence_ids": ["E1"],
                    "reason": "The current value is correct.",
                },
                {
                    "field": "deadline_status",
                    "severity": "medium",
                    "suggested_value": "unknown",
                    "evidence_ids": ["E1"],
                    "reason": "The selected evidence does not provide a deadline.",
                },
            ],
        }
    )

    item = run_record_audit(
        [candidate],
        [_page()],
        client=client,
        config=RecordAuditConfig(max_workers=1),
    )[0]

    assert item["issues"] == []
    assert "record_audit_noop_suggestion:funding" in item["validation_warnings"]
    assert "record_audit_absence_only_suggestion:deadline_status" in item["validation_warnings"]


def test_record_audit_rejects_invented_year_for_ambiguous_deadline() -> None:
    candidate = _candidate()
    candidate.deadline = None
    candidate.deadline_evidence = ""
    candidate.duration_evidence = ""
    candidate.fee_evidence = ""
    candidate.funding_evidence = ""
    candidate.mode_evidence = ""
    candidate.eligibility = ""
    candidate.summary = ""
    page = _page("Applications must be received by Friday 9th July. Applications are closed.")
    client = StubClient(
        {
            "verdict": "needs_correction",
            "issues": [
                {
                    "field": "deadline",
                    "severity": "medium",
                    "suggested_value": "2026-07-09",
                    "evidence_ids": ["E1"],
                    "reason": "The page names 9 July but does not print a year.",
                }
            ],
        }
    )

    item = run_record_audit(
        [candidate],
        [page],
        client=client,
        config=RecordAuditConfig(max_workers=1),
    )[0]

    assert item["issues"] == []
    assert "record_audit_date_year_not_in_evidence:deadline" in item["validation_warnings"]


def test_record_audit_cache_is_keyed_by_record_and_evidence(tmp_path) -> None:
    candidate = _candidate()
    client = StubClient({"verdict": "pass", "issues": []})
    cache = AICache(enabled=True, directory=tmp_path / "cache")
    config = RecordAuditConfig(max_workers=1)

    first = run_record_audit([candidate], [_page()], client=client, config=config, cache=cache)
    second = run_record_audit([candidate], [_page()], client=client, config=config, cache=cache)

    assert client.calls == 1
    assert first[0]["cache_hit"] is False
    assert second[0]["cache_hit"] is True


def test_deterministic_record_audit_catches_cross_field_and_navigation_errors() -> None:
    candidate = _candidate()
    candidate.end_date = date(2099, 8, 9)
    candidate.deadline = date(2099, 8, 11)
    candidate.location = "Bristol Open to"
    candidate.summary = "Skip to content Cookie policy Contact us"

    fields = {issue["field"] for issue in deterministic_record_issues(candidate)}

    assert {"end_date", "deadline", "location", "summary"} <= fields


def test_site_record_audit_gate_suppresses_home_and_feed_but_retains_raw_record(tmp_path) -> None:
    candidate = _candidate()
    audit_item = {
        "audit_key": audit_key(candidate),
        "gate_publication": True,
        "verdict": "reject",
        "issues": [],
        "validation_warnings": [],
    }

    write_site([candidate], [], tmp_path, record_audit_items=[audit_item])
    payload = json.loads((tmp_path / "candidates.json").read_text(encoding="utf-8"))

    assert payload["opportunities"] == []
    assert len(payload["scanner_opportunities"]) == 1
    assert "Example AI Summer School" not in (tmp_path / "feed.xml").read_text(encoding="utf-8")
