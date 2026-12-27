"""Explain where accepted search results left the pipeline in private audits."""
from .publication import is_display_candidate
from .discovery_filter import discovery_url_key
from .evidence import document_key
from .programme_catalog import edition_identity
from .record_audit import audit_key


def _by_page(records):
    index = {}
    for item in records:
        if item.source_layer == "discovery":
            index.setdefault(item.source_url, {})[item.identity_key.strip()] = item
    return index


def discovery_outcomes(accepted_urls, known_urls, selected, pages, extracted, ranked, audits, approved,
                       *, recovered=(), enriched=(), unavailable=(), failure_reasons=None, extraction_skips=None):
    """Match redirects to requested URLs. Never alter records or publication decisions."""
    requested = {hit.url for hit in selected}
    fetched = {page.source.url: page.url for page in pages}
    links = {p.source.url: p.source.notes.removeprefix("Lead: ") for p in recovered
             if p.source.notes.removeprefix("Lead: ") in fetched.values()}
    fetched.update({p.source.url: p.url for p in recovered if p.source.url in links})
    initial = _by_page(extracted)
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
        elif discovery_url_key(url) in unavailable and not final:
            row["outcome"] = "registry_unavailable"
        elif url not in requested and url not in links:
            row["outcome"] = "page_budget"
        elif not final:
            row["outcome"] = "fetch_failed"
            if failure_reasons and url in failure_reasons:
                row["failure_reason"] = failure_reasons[url]
        pages_seen.append(row)
    outcomes = attribute_outcomes(pages_seen, ranked, audits, approved, enriched=enriched, initial=initial)
    for row in outcomes:
        if row["outcome"] == "no_extraction" and extraction_skips:
            final = row.get("resolved_url", row["url"])
            if final in extraction_skips:
                row["extraction_skip"] = extraction_skips[final]
    return outcomes


def attribute_outcomes(pages_seen, ranked, audits, approved, *, enriched=(), initial=None):
    """Join fresh or saved fetch rows to the corresponding scan's discovery records."""
    retained, merged, verified = map(_by_page, (ranked, enriched, approved))
    by_key = {item["audit_key"]: item for item in audits or [] if item.get("audit_key")}
    outcomes = []
    for page in pages_seen:
        if not page["fetched"] or page.get("outcome") == "known_source_page":
            outcomes.append(dict(page, ranked=False, audited=False))
            continue
        row = {k: page[k] for k in ("url", "resolved_url", "linked_from", "fetched", "extracted") if k in page}
        final = row.get("resolved_url", row["url"])
        originals = (initial or {}).get(final, {})
        kept, updated, visible = (index.get(final, {}) for index in (retained, merged, verified))
        keys = originals.keys() or kept.keys() | updated.keys() | visible.keys()
        if len(keys) > 1:
            # One URL still occupies just one fetch slot. Never flatten a sibling's
            # dates and another sibling's audit into the same edition.
            tracks = [
                dict(identity_key=key, **_decision(row["extracted"], kept.get(key), updated.get(key),
                                                   visible.get(key), by_key, originals.get(key)))
                for key in sorted(keys)
            ]
            row.update(tracks=tracks, ranked=any(t["ranked"] for t in tracks),
                       audited=any(t["audited"] for t in tracks),
                       outcome="published" if any(t["outcome"] == "published" for t in tracks) else "multiple_tracks")
        else:
            key = next(iter(keys), "")
            row.update(_decision(row["extracted"], kept.get(key), updated.get(key), visible.get(key), by_key))
        outcomes.append(row)
    return outcomes


def _decision(extracted, retained, merged, verified, by_key, original=None):
    record = verified or merged or retained
    audit = by_key.get(audit_key(record)) if record else None
    row = dict(extracted=extracted, ranked=retained is not None, audited=audit is not None)
    if record or original:
        for key in ("start_date", "end_date", "deadline"):
            value = getattr(record or original, key, None)
            row[key] = value.isoformat() if value else None
    if verified:
        row["outcome"] = "published" if is_display_candidate(verified) else "publication_blocked"
        if row["outcome"] == "published":
            row["edition_id"] = edition_identity(verified)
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
    else:
        row["outcome"] = "merged_or_removed" if extracted else "no_extraction"
    return row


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
