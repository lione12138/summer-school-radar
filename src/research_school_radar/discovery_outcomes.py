"""Explain where accepted search results left the pipeline in private audits."""
from .publication import is_display_candidate
from .discovery_filter import discovery_url_key
from .evidence import document_key
from .record_audit import audit_key


def discovery_outcomes(accepted_urls, known_urls, selected, pages, extracted, ranked, audits, approved,
                       *, recovered=(), enriched=()):
    """Match redirects to requested URLs. Never alter records or publication decisions."""
    requested = {hit.url for hit in selected}
    fetched = {page.source.url: page.url for page in pages}
    links = {p.source.url: p.source.notes.removeprefix("Lead: ") for p in recovered
             if p.source.notes.removeprefix("Lead: ") in fetched.values()}
    fetched.update({p.source.url: p.url for p in recovered if p.source.url in links})
    initial = {item.source_url for item in extracted}
    pages_seen = []
    for url in dict.fromkeys([*accepted_urls, *links]):
        final = fetched.get(url)
        row = {"url": url, "fetched": bool(final), "extracted": final in initial}
        if url in links:
            row["linked_from"] = links[url]
        if final and final != url:
            row["resolved_url"] = final
        if discovery_url_key(url) in known_urls:
            row["outcome"] = "known_source_page"
        elif url not in requested and url not in links:
            row["outcome"] = "page_budget"
        elif not final:
            row["outcome"] = "fetch_failed"
        pages_seen.append(row)
    return attribute_outcomes(pages_seen, ranked, audits, approved, enriched=enriched)


def attribute_outcomes(pages_seen, ranked, audits, approved, *, enriched=()):
    """Join fresh or saved fetch rows to the corresponding scan's discovery records."""
    retained = {item.source_url: item for item in ranked if item.source_layer == "discovery"}
    merged = {item.source_url: item for item in enriched if item.source_layer == "discovery"}
    verified = {item.source_url: item for item in approved if item.source_layer == "discovery"}
    by_key = {item["audit_key"]: item for item in audits or [] if item.get("audit_key")}
    outcomes = []
    for page in pages_seen:
        if not page["fetched"] or page.get("outcome") == "known_source_page":
            outcomes.append(dict(page, ranked=False, audited=False))
            continue
        row = {k: page[k] for k in ("url", "resolved_url", "linked_from", "fetched", "extracted") if k in page}
        final = row.get("resolved_url", row["url"])
        record = verified.get(final) or merged.get(final) or retained.get(final)
        # A redirect may land on a fixed collector's URL. Its own audit is
        # unrelated unless it matches the discovery candidate's record key.
        audit = by_key.get(audit_key(record)) if record else None
        row.update(ranked=final in retained, audited=audit is not None)
        if record:
            for key in ("start_date", "end_date", "deadline"):
                value = getattr(record, key, None)
                row[key] = value.isoformat() if value else None
        if final in verified:
            row["outcome"] = "published" if is_display_candidate(verified[final]) else "publication_blocked"
        elif audit:
            if audit.get("gate_publication"):
                row["outcome"] = "audit_rejected"
            elif audit.get("discovery_verified") is True:
                row["outcome"] = "publication_blocked"
            else:
                row["outcome"] = "unverified"
            row["audit_warnings"] = audit.get("validation_warnings", [])
            row["audit_fields"] = sorted({i["field"] for i in audit.get("issues", []) if i.get("field")})
        elif record:
            failures = record.failed_hard_conditions
            row["outcome"] = "hard_conditions" if failures else "not_audited"
            row["failed_hard_conditions"] = list(failures)
        elif row["extracted"]:
            row["outcome"] = "merged_or_removed"
        else:
            row["outcome"] = "no_extraction"
        outcomes.append(row)
    return outcomes


def search_metrics(outcomes):
    """Keep each attempted URL in the capture, count distinct destinations per stage."""
    published, audited, linked = set(), set(), set()
    for row in outcomes:
        final = document_key(row.get("resolved_url", row["url"]))
        if row["outcome"] == "published":
            published.add(final)
        if row["audited"]:
            audited.add(final)
        if "linked_from" in row:
            linked.add(final)
    return {"search_published": len(published), "search_audited": len(audited), "search_linked_pages": len(linked)}
