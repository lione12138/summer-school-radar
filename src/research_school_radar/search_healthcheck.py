from __future__ import annotations

import argparse

import requests

from .search import BRAVE_ENDPOINT, _api_key


_BILLING_HINTS = {
    "USAGE_LIMIT_EXCEEDED": "The monthly usage limit has been reached. Check the limit or wait for its reset.",
    "CREDIT_EXHAUSTED": "The prepaid credit balance is too low. Check available credit before retrying.",
}
QUOTA_EXIT = 42  # Only the scheduled Auto path can use a private audit on this code.


def main() -> None:
    parser = argparse.ArgumentParser(description="Check a configured search provider.")
    parser.add_argument("--provider", choices=["brave"], required=True)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero unless the provider accepts a tiny search request.",
    )
    args = parser.parse_args()

    result = run_healthcheck(args.provider)
    if args.strict and not healthcheck_succeeded(result):
        if result.get("http_status") == 402 and result.get("error_code") in _BILLING_HINTS:
            raise SystemExit(QUOTA_EXIT)
        raise SystemExit(
            "Brave Search health check failed; keeping the last successful published snapshot."
        )


def healthcheck_succeeded(result: dict) -> bool:
    return bool(result.get("configured") and result.get("reachable"))


def run_healthcheck(provider: str) -> dict:
    normalized = provider.strip().lower()
    result = {
        "provider": normalized,
        "configured": False,
        "reachable": False,
        "warnings": [],
    }
    print(f"Search provider: {normalized}")

    if normalized != "brave":
        warning = f"Unsupported search provider `{provider}`. Use `brave`."
        print(f"Warning: {warning}")
        result["warnings"].append(warning)
        return result

    api_key = _api_key("BRAVE_SEARCH_API_KEY")
    if not api_key:
        warning = "Brave Search API key is not configured. Set BRAVE_SEARCH_API_KEY."
        print(f"Warning: {warning}")
        result["warnings"].append(warning)
        return result
    result["configured"] = True

    try:
        response = requests.get(
            BRAVE_ENDPOINT,
            headers={
                "X-Subscription-Token": api_key,
                "Accept": "application/json",
            },
            params={
                "q": "site:example.com research",
                "count": 1,
                "safesearch": "strict",
            },
            timeout=20,
            allow_redirects=False,
        )
        response.raise_for_status()
        payload = response.json()
        if response.status_code != 200 or not isinstance(payload, dict) or not payload or "error" in payload:
            raise ValueError("Brave Search returned an invalid search response")
    except (requests.RequestException, ValueError) as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status == 402:
            result["http_status"] = status
            # Only expose documented codes. Never log a provider's account metadata.
            try:
                code = exc.response.json()["error"]["code"]
            except (KeyError, TypeError, ValueError):
                code = None
            if isinstance(code, str) and code in _BILLING_HINTS:
                result["error_code"] = code
                warning = f"Brave Search returned HTTP 402 ({code}). {_BILLING_HINTS[code]}"
            else:
                warning = "Brave Search returned HTTP 402. Check the API subscription, usage limit and credit."
        else:
            reason = f"HTTP {status}" if status else type(exc).__name__
            warning = f"Brave Search request failed: {reason}"
        print(f"Warning: {warning}")
        result["warnings"].append(warning)
        return result

    result["reachable"] = True
    print("Brave Search tiny request succeeded.")
    return result


if __name__ == "__main__":
    main()
