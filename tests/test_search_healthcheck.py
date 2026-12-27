from __future__ import annotations

import pytest
import responses
import sys

from research_school_radar.search import BRAVE_ENDPOINT
from research_school_radar.search_healthcheck import (
    QUOTA_EXIT,
    healthcheck_succeeded,
    main,
    run_healthcheck,
)


@responses.activate
def test_brave_healthcheck_uses_one_tiny_search(monkeypatch) -> None:
    monkeypatch.setattr(
        "research_school_radar.search_healthcheck._api_key",
        lambda name: "test-key" if name == "BRAVE_SEARCH_API_KEY" else "",
    )
    responses.add(
        responses.GET,
        BRAVE_ENDPOINT,
        json={"web": {"results": []}},
        status=200,
    )

    result = run_healthcheck("brave")

    assert healthcheck_succeeded(result) is True
    assert result["reachable"] is True
    assert len(responses.calls) == 1
    request = responses.calls[0].request
    assert request.headers["X-Subscription-Token"] == "test-key"
    assert "count=1" in request.url


def test_brave_healthcheck_fails_without_key(monkeypatch) -> None:
    monkeypatch.setattr("research_school_radar.search_healthcheck._api_key", lambda name: "")

    result = run_healthcheck("brave")

    assert healthcheck_succeeded(result) is False
    assert result["configured"] is False


@responses.activate
def test_payment_required_preserves_strict_gate_and_avoids_leaking_response(monkeypatch, capsys):
    monkeypatch.setattr("research_school_radar.search_healthcheck._api_key", lambda name: "test-key")
    responses.add(responses.GET, BRAVE_ENDPOINT, json={"message": "account detail"}, status=402)
    result = run_healthcheck("brave")
    assert not healthcheck_succeeded(result)
    assert result["http_status"] == 402 and len(responses.calls) == 1
    text = capsys.readouterr().out
    assert "HTTP 402" in text and "subscription" in text
    assert "account detail" not in text and "test-key" not in text


@pytest.mark.parametrize("code,hint", [
    ("USAGE_LIMIT_EXCEEDED", "monthly usage limit"),
    ("CREDIT_EXHAUSTED", "prepaid credit"),
    ("undocumented private value", "subscription"),
])
@responses.activate
def test_402_diagnostic_only_exposes_recognized_categories(monkeypatch, capsys, code, hint):
    monkeypatch.setattr("research_school_radar.search_healthcheck._api_key", lambda name: "test-key")
    responses.add(responses.GET, BRAVE_ENDPOINT, status=402,
                  json={"error": {"code": code, "message": "private value"}})
    result = run_healthcheck("brave")
    assert not healthcheck_succeeded(result) and len(responses.calls) == 1
    assert result.get("error_code") == (None if "private" in code else code)
    assert hint in result["warnings"][0]
    assert "private value" not in capsys.readouterr().out + str(result)


@pytest.mark.parametrize("status,code,quota", [
    (402, "USAGE_LIMIT_EXCEEDED", True), (402, "CREDIT_EXHAUSTED", True),
    (402, "unrecognized", False), (401, "CREDIT_EXHAUSTED", False), (429, "RATE_LIMITED", False),
])
@responses.activate
def test_strict_preflight_distinguishes_only_confirmed_billing_limits(monkeypatch, status, code, quota):
    monkeypatch.setattr(sys, "argv", ["healthcheck", "--provider", "brave", "--strict"])
    monkeypatch.setattr("research_school_radar.search_healthcheck._api_key", lambda name: "test-key")
    responses.add(responses.GET, BRAVE_ENDPOINT, status=status, json={"error": {"code": code}})
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code and (error.value.code == QUOTA_EXIT) is quota
