from datetime import date

from research_school_radar.api_sources import CollectorOutcome
from research_school_radar.models import Page, Source
from research_school_radar.scan_quality import _failure_stage, explain_coverage


def test_failure_stage_uses_the_error_instead_of_url_or_port_numbers():
    assert _failure_stage("connection refused on port 443 for https://example.org/challenge/500") == "fetch_failed"
    assert _failure_stage("HTTP 405 https://example.org/ssl") == "http_405"
    assert _failure_stage("503 Server Error for url: https://example.org") == "http_503"
    assert _failure_stage("SSL certificate verify failed on port 443") == "tls_error"


def test_partial_listing_reports_only_current_bounded_failure_counts():
    source = Source("TLS University", "https://example.edu", "1", "", "")
    health = [{"name": source.name, "status": "healthy", "extracted_records": 2}]
    errors = [f"{source.name} linked page https://example.edu/ssl?private=123: {reason}"
              for reason in ("timeout", "timeout", "403 Client Error: Forbidden", "Cloudflare challenge")]
    assert explain_coverage(health, [source], [], [], errors, []) == {"records_found": 1}
    assert health[0]["linked_fetch_failures"] == 4
    assert health[0]["linked_failure_reasons"] == {"timeout": 2, "http_403": 1, "access_challenge": 1}
    assert "private" not in str(health) and "Forbidden" not in str(health)
    explain_coverage(health, [source], [], [], [], [])
    assert not health[0]["linked_fetch_failures"] and "linked_failure_reasons" not in health[0]


def test_empty_notice_cannot_hide_a_detail_failure_or_a_nonempty_course():
    sources = [Source(str(n), "https://example.edu", "1", "", "") for n in range(5)]
    health = [{"name": s.name, "status": "healthy", "extracted_records": int(s.name == "4")} for s in sources]
    pages = [Page(s.url, "Directory", text, "", s, date.today()) for s, text in zip(sources, [
        "Training. No courses are currently listed.",
        "Training listing. No results found",
        "Site search: No results found. Actual course listing follows",
        "No courses are currently listed.",
        "No courses are currently listed.",
    ])]
    pages[1].html = "<main>Training listing. No results found</main><footer>Privacy</footer>"
    pages[1].text += " Privacy"
    counts = explain_coverage(health, sources, [], [], ["3 linked page failed"], [], listings=pages)
    assert counts == {"listing_empty": 2, "no_eligible_page": 1, "linked_fetch_failed": 1, "records_found": 1}


def test_empty_and_transport_stages_remain_distinct_and_do_not_leak_failure_messages():
    sources = [Source(key, f"https://{key}.edu/", "1", "global", "school") for key in ("a", "b", "c", "d", "e")]
    sources.append(Source("api", "https://api.edu/", "1", "global", "school", collector="test"))
    health = [
        {"name": s.name, "status": "failed" if s.name == "d" else "healthy",
         "extracted_records": int(s.name == "e"), "consecutive_empty_scans": 4 if s.name == "a" else 0}
        for s in sources
    ]
    page = Page(sources[1].url, "School", "", "", sources[1], date.today())
    counts = explain_coverage(
        health, sources, [page],
        ["d: 403 Client Error: Forbidden for url: https://d.edu/?private"],
        ["c linked page https://c.edu/course: timeout"], [CollectorOutcome("test", True, 0)],
    )
    assert counts == {"collector_empty": 1, "http_403": 1, "linked_fetch_failed": 1,
                      "no_eligible_page": 1, "no_extraction": 1, "records_found": 1}
    assert health[0]["coverage_stage"] == "no_eligible_page"
    assert health[1]["extraction_pages"] == 1
    assert "private" not in str(health)
