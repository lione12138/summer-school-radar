"""Explain where accepted search results left the pipeline in private audits."""
from .publication import is_display_candidate


def discovery_outcomes(accepted_urls, known_urls, selected, pages, extracted, ranked, audits, approved):
    """Match redirects to requested URLs. Never alter records or publication decisions."""
    requested = {hit.url for hit in selected}
    fetched = {page.source.url: page.url for page in pages}
    initial = {item.source_url for item in extracted}
    retained = {item.source_url: item for item in ranked}
    audited = {item["source_url"]: item for item in audits or [] if "source_url" in item}
    verified = {item.source_url: item for item in approved if item.source_layer == "discovery"}
    outcomes = []
    for url in accepted_urls:
        row = {"url": url}
        final = fetched.get(url)
        if url.rstrip("/") in known_urls:
            row["outcome"] = "known_source_page"
        elif url not in requested:
            row["outcome"] = "page_budget"
        elif not final:
            row["outcome"] = "fetch_failed"
        elif final in verified:
            row["outcome"] = "published" if is_display_candidate(verified[final]) else "publication_blocked"
        elif final in audited:
            row["outcome"] = "audit_rejected" if audited[final].get("gate_publication") else "unverified"
            row["audit_warnings"] = audited[final].get("validation_warnings", [])
        elif final in retained:
            failures = retained[final].failed_hard_conditions
            row["outcome"] = "hard_conditions" if failures else "not_audited"
            row["failed_hard_conditions"] = list(failures)
        elif final in initial:
            row["outcome"] = "merged_or_removed"
        else:
            row["outcome"] = "no_extraction"
        if final and final != url:
            row["resolved_url"] = final
        outcomes.append(row)
    return outcomes
