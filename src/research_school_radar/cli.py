from __future__ import annotations

import argparse
import json
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .run_date import current_date, evaluation_date
from .ai_pipeline import (
    _load_ai_cache as _load_ai_cache,
    _load_llm_config as _load_llm_config,
    _load_semantic_config as _load_semantic_config,
    _select_top_semantic_pages as _select_top_semantic_pages,
    _write_empty_llm_outputs as _write_empty_llm_outputs,
    _write_llm_outputs as _write_llm_outputs,
    _write_record_audit_outputs as _write_record_audit_outputs,
    _write_semantic_outputs as _write_semantic_outputs,
)
from .api_sources import CollectorOutcome, collect_api_candidates
from .atomic_io import write_text_atomic
from .ai_home import merge_ai_for_homepage
from .candidate_io import candidate_from_mapping
from .collect import DEFAULT_MAX_WORKERS, collect_sources, fetch_source
from .discovery_benchmark import REFERENCE_SETS, public_sample, score_capture
from .discovery_filter import (
    aggregator_discovery_leads, discovery_url_key, filter_discovery_results,
    resolution_plan,
)
from .discovery_history import SearchRotation, backfill_urls, load_misses
from .discovery_input import discovery_inputs, fetch_discovery_page
from .linked_programme import Completion, complete_editions
from .empty_source_recovery import (
    DISCOVERY_BUDGET, RECHECK_LIMIT, discovery_queue, discovery_round, grouped_query_plan, recovery_queries,
    same_host_results,
)
from .discovery_outcomes import discovery_outcomes, search_metrics
from .extract import extract_candidate, sample_candidate
from .filter import apply_hard_filters
from .http_cache import HttpCache
from .models import Candidate, Page, Source
from .parse import candidate_links, looks_like_opportunity_page
from .perimeter_recovery import recover_perimeter
from .programme_evidence import extract_with_programme_evidence
from .publication import approved_scanner_records, is_display_candidate
from .publication_batch import finalize_publication, needs_audit, refresh_scope
from .query_metrics import capture_results, provider_contribution, query_metrics, search_edition_metrics
from .rank import rank_candidates
from .report import update_readme, write_report
from .review import apply_overrides, load_overrides, write_review_queue, with_current_normalization_review
from .search import primary_engines, primary_routes, run_discovery_queries, run_primary_queries, serper_configured
from .search_usage import search_session, search_usage
from .scan_health import (
    SourceCoverage,
    build_source_health,
    full_scan_manifest,
    load_scan_manifest,
    status_refresh_manifest,
    write_scan_manifest,
)
from .semantic import unique_pages
from .scan_quality import _failure_stage, build_scan_quality, persistent_source_failures, attach_extraction_health, explain_coverage
from .site import write_site
from .site_withdrawal import reconcile_withdrawals
from .site_freshness import latest_full_scan
from .source_day_streaks import day_streak_totals
from .source_yield import explain_empty_sources, summarize_yield
from .source_history import match_sources, read_source_snapshot, source_history, validate_health_ids, with_snapshot_urls
from .source_schedule import deferred_sources
from .storage import prepare_seen, write_seen
from .translation import TranslationConfig, load_translation_config
from .utils import ROOT, load_yaml


def main() -> None:
    parser = argparse.ArgumentParser(description="Summa")
    subparsers = parser.add_subparsers(dest="command", required=True)
    scan = subparsers.add_parser("scan", help="Run a scan and write a Markdown report")
    scan.add_argument("--config-dir", type=Path, default=ROOT / "config")
    scan.add_argument("--scan-date", type=date.fromisoformat, metavar="YYYY-MM-DD",
                      help="Use the scheduler's start day for one scan, including work after midnight")
    scan.add_argument("--data-dir", type=Path)
    scan.add_argument("--reports-dir", type=Path)
    scan.add_argument("--site-dir", type=Path)
    scan.add_argument("--no-site", action="store_true")
    scan.add_argument("--no-readme-update", action="store_true")
    scan.add_argument("--include-discovery", action="store_true")
    scan.add_argument("--brave-quota", action="store_true",
                      help="Suspend Brave for this scan after a confirmed quota preflight failure")
    scan.add_argument("--offline-sample", action="store_true",
                      help="Run a fixture scan with outputs under logs/offline-sample by default")
    scan.add_argument("--enable-semantic", action="store_true")
    scan.add_argument("--enable-llm-extraction", action="store_true")
    scan.add_argument("--ai-config", type=Path, default=None)
    scan.add_argument("--refresh-ai-cache", action="store_true")
    scan.add_argument("--refresh-http-cache", action="store_true")
    scan.add_argument("--max-links-per-source", type=int, default=8)
    scan.add_argument("--max-workers", type=int, default=DEFAULT_MAX_WORKERS)
    refresh_status = subparsers.add_parser(
        "refresh-status",
        help="Rebuild the public site from the latest generated candidates without fetching source pages",
    )
    refresh_status.add_argument("--config-dir", type=Path, default=ROOT / "config")
    refresh_status.add_argument("--data-dir", type=Path, default=ROOT / "data")
    refresh_status.add_argument("--site-dir", type=Path, default=ROOT / "site")
    refresh_status.add_argument("--candidates-json", type=Path, default=None)
    args = parser.parse_args()

    if args.command == "scan":
        output_root = ROOT / "logs" / "offline-sample" if args.offline_sample else ROOT
        with evaluation_date(args.scan_date), search_session(brave_quota=args.brave_quota):
            run_scan(
                config_dir=args.config_dir,
                data_dir=args.data_dir or output_root / "data",
                reports_dir=args.reports_dir or output_root / "reports",
                site_dir=args.site_dir or output_root / "site",
                include_discovery=args.include_discovery,
                offline_sample=args.offline_sample,
                max_links_per_source=args.max_links_per_source,
                max_workers=args.max_workers,
                generate_site=not args.no_site,
                update_readme_latest=not args.no_readme_update,
                enable_semantic=args.enable_semantic,
                enable_llm_extraction=args.enable_llm_extraction,
                ai_config=args.ai_config,
                refresh_ai_cache=args.refresh_ai_cache,
                refresh_http_cache=args.refresh_http_cache,
            )
    elif args.command == "refresh-status":
        run_status_refresh(
            config_dir=args.config_dir,
            data_dir=args.data_dir,
            site_dir=args.site_dir,
            candidates_json=args.candidates_json,
        )


@evaluation_date()
@search_session()
def run_scan(
    config_dir: Path,
    data_dir: Path,
    reports_dir: Path,
    site_dir: Path,
    include_discovery: bool = False,
    offline_sample: bool = False,
    max_links_per_source: int = 8,
    max_workers: int = DEFAULT_MAX_WORKERS,
    generate_site: bool = True,
    update_readme_latest: bool = True,
    enable_semantic: bool = False,
    enable_llm_extraction: bool = False,
    ai_config: Path | None = None,
    refresh_ai_cache: bool = False,
    refresh_http_cache: bool = False,
    private_search: SearchRotation | None = None,
) -> Path:
    if enable_llm_extraction and not enable_semantic:
        print("LLM extraction requires semantic chunks; enabling semantic ranking.")
        enable_semantic = True
    profile = load_yaml(config_dir / "profile.yaml")
    site_config = _load_optional_yaml(config_dir / "site.yaml")
    curated = _refresh_curated_deadline_statuses(_load_curated_opportunities(data_dir / "opportunities.yml"))
    overrides = load_overrides(data_dir / "overrides.yml")
    discovery_failures: dict[str, str] = {}
    discovery_skips: dict[str, str] = {}
    errors: list[str] = []
    semantic_pages: list[Page] = []
    unavailable: set[str] = set()
    linked = Completion([])
    recheck_only = include_discovery and search_usage().brave_quota and not serper_configured()
    http_cache = HttpCache(data_dir / "http_cache", refresh=refresh_http_cache)
    coverage = SourceCoverage(attempted=0, succeeded=0)
    previous_manifest = load_scan_manifest(data_dir / "latest_scan_manifest.json")
    previous_candidates_path = data_dir / "latest_candidates.json"
    previous_snapshot = (json.loads(previous_candidates_path.read_text(encoding="utf-8"))
                         if previous_candidates_path.exists() else {})
    source_health: list[dict[str, Any]] = []
    sources: list[Source] = []
    discovery_stats = {
        "queries": 0,
        "results": 0,
        "unique_results": 0,
        "results_accepted": 0,
        "results_rejected": 0,
        "pages_fetched": 0,
        "candidates_extracted": 0,
        "candidates_ranked": 0,
        "candidates_fully_qualified": 0,
    }

    if offline_sample:
        candidates = [sample_candidate(profile)]
    else:
        registered = _load_sources(config_dir / "sources.yaml")
        previous_manifest = with_snapshot_urls(
            latest_full_scan(previous_manifest), read_source_snapshot(data_dir / "latest_sources.json")
        )
        deferred = deferred_sources(registered, previous_manifest, today=current_date(date.today))
        sources = [s for s in registered if s.name not in deferred]
        page_sources = [source for source in sources if not source.collector]
        configured_collectors = {source.collector: source for source in sources if source.collector}
        pruned = http_cache.prune()
        if pruned:
            print(f"Pruned {pruned} stale http-cache entr{'ies' if pruned != 1 else 'y'}")
        pages, collection_errors = collect_sources(page_sources, max_workers=max_workers, http_cache=http_cache)
        # Source retries are owned by the collector. Keep the exact failed
        # document keys out of later queues without excluding the entire host.
        unavailable = {discovery_url_key(s.url) for s in registered if not s.collector}
        unavailable.difference_update(discovery_url_key(url) for p in pages for url in (p.url, p.source.url))
        # Transient network errors (timeouts, connection failures) vary run to run
        # on the shared CI runner and are not useful in the public notes; log them
        # but only surface persistent problems. The Sources page lists coverage.
        for error in collection_errors:
            if _is_transient_error(error):
                print(f"(transient) {error}")
            else:
                errors.append(error)
        # A followed link that fails to load is noise, not a source problem, so
        # those errors are not surfaced in the public collection notes.
        linked_pages, _linked_errors = collect_linked_opportunity_pages(
            pages,
            max_links_per_source,
            max_workers=max_workers,
            http_cache=http_cache,
            unavailable=unavailable,
        )
        # Live applications can corroborate a recent cached announcement,
        # but never turn a failed source request into a successful one.
        corroborated = recover_perimeter(pages, page_sources, http_cache, collection_errors)
        semantic_pages = unique_pages([*pages, *linked_pages, *corroborated])
        candidate_pages = [
            page
            for page in [*pages, *corroborated]
            if looks_like_opportunity_page(page)
            or page.source.source_type == "research_training_provider"
        ]
        # A registered FAQ can corroborate the application scope only.
        candidate_pages.extend(p for p in linked_pages if p.url != p.source.evidence_urls.get("applicant_faq"))
        extraction_skips: dict[str, list[str]] = {}
        candidates = extract_with_programme_evidence(candidate_pages, profile, extraction_skips)

        collector_outcomes: list[CollectorOutcome] = []
        api_candidates, api_errors = collect_api_candidates(
            profile,
            list(configured_collectors.values()),
            http_cache=http_cache,
            outcomes=collector_outcomes,
        )
        candidates.extend(api_candidates)
        errors.extend(api_errors)
        # These rows have already been extracted from typed data. Share only
        # their scoped source material with the evidence and audit pipeline.
        collector_pages = [page for outcome in collector_outcomes for page in outcome.evidence_pages]
        semantic_pages = unique_pages([*semantic_pages, *collector_pages])
        unavailable.difference_update(discovery_url_key(url) for p in semantic_pages for url in (p.url, p.source.url))
        # Stale bodies can still supply evidence, but cannot vouch for uptime.
        fresh_pages = [page for page in pages if not page.stale_if_error]
        coverage = SourceCoverage(
            attempted=len(page_sources) + len(configured_collectors),
            succeeded=len(fresh_pages) + sum(outcome.succeeded for outcome in collector_outcomes),
            deferred=len(deferred),
        )
        coverage.require_healthy()
        collector_success = {outcome.name: outcome.succeeded for outcome in collector_outcomes}
        attempted_names = [source.name for source in sources]
        succeeded_names = {page.source.name for page in fresh_pages}
        succeeded_names.update(
            source.name
            for source in sources
            if source.collector and collector_success.get(source.collector, False)
        )
        stale_collectors = {outcome.name for outcome in collector_outcomes if outcome.stale_fallbacks}
        stale_names = {page.source.name for page in pages if page.stale_if_error}
        stale_names.update(source.name for source in sources if source.collector in stale_collectors)
        source_health = build_source_health(
            attempted_names=attempted_names,
            succeeded_names=succeeded_names,
            stale_names=stale_names,
            previous=previous_manifest,
            sources=sources,
        )
        for row in source_health:
            if any(p.source.name == row["name"] for p in corroborated):
                row["cached_announcement_rechecked"] = True

        if include_discovery:
            query_config = load_yaml(config_dir / "queries.yaml")
            search_date = current_date(date.today)
            discovery_stats["query_round"] = (private_search.round_number if private_search
                                              else discovery_round(previous_manifest))
            live = [s for s in sources if s.name in succeeded_names and s.name not in stale_names]
            # Keep the bounded URL recheck queue even without either search
            # provider. The next real search should still use this round.
            if recheck_only:
                discovery_stats["query_round"] -= 1
            recovery_plan = [] if recheck_only else recovery_queries(
                live, previous_manifest, today=search_date, round_number=discovery_stats["query_round"],
            )
            regions = query_config.get("regional_families", [])
            engines = primary_engines() if regions and not recheck_only else ()
            variants = {}
            query_families = {} if recheck_only else grouped_query_plan(
                query_config.get("queries", {}), today=search_date,
                round_number=discovery_stats["query_round"], limit=DISCOVERY_BUDGET - len(recovery_plan),
                single_engine=len(engines) == 1, variants=variants,
            )
            queries = list(query_families)
            if recheck_only:
                query_providers, search_results, search_errors = {}, [], []
            elif regions:
                query_providers = primary_routes(query_families, regions, discovery_stats["query_round"], engines=engines)
                search_results, search_errors = run_primary_queries(query_providers)
            else:
                query_providers = {}
                search_results, search_errors = run_discovery_queries(queries)
            recovery_result_count = 0
            for recovery_source, recovery_query in recovery_plan:
                recovered, recovery_errors = run_discovery_queries([recovery_query])
                recovered = same_host_results(recovery_source, recovered)
                recovery_result_count += len(recovered)
                search_results.extend(recovered)
                search_errors.extend(recovery_errors)
                queries.append(recovery_query)
                query_families[recovery_query] = "source_recovery"
            discovery_stats["empty_source_recovery_queries"] = len(recovery_plan)
            discovery_stats["empty_source_recovery_results"] = recovery_result_count
            # Deduplicate promotional variants before spending the eight
            # resolution slots. The lead pool is bounded by the search batch.
            leads = aggregator_discovery_leads(search_results, today=search_date, limit=len(search_results))
            resolution_queries, title_queries = resolution_plan(search_results, leads, search_date)
            query_families.update(dict.fromkeys(resolution_queries, "resolution"))
            resolution_queries.extend(title_queries)
            query_families.update(dict.fromkeys(title_queries, "redirect_resolution"))
            discovery_stats["redirect_resolution_queries"] = len(title_queries)
            resolved_results, resolution_errors = run_discovery_queries(resolution_queries) if resolution_queries else ([], [])
            discovery_stats["aggregator_leads"] = len(leads)
            discovery_stats["official_resolution_queries"] = len(resolution_queries)
            discovery_stats["official_resolution_results"] = len(resolved_results)
            search_results.extend(resolved_results)
            search_errors = list(dict.fromkeys([*search_errors, *resolution_errors]))
            discovery_stats["queries"] = len(queries)
            discovery_stats["results"] = len(search_results)
            discovery_stats["unique_results"] = len({result.url for result in search_results if result.url})
            filtered_discovery = filter_discovery_results(search_results, today=search_date)
            discovery_report = {
                "generated": search_date.isoformat(), "queries": queries,
                "query_round": discovery_stats["query_round"],
                "query_families": query_families,
                "query_variants": variants,
                "resolution_queries": resolution_queries, "search_errors": search_errors,
                "query_execution": search_usage().execution.copy(),
                **capture_results(search_results, filtered_discovery.accepted, {**query_providers, **search_usage().providers},
                                  query_families, search_date.year),
                "accepted_urls": [r.url for r in filtered_discovery.accepted],
                "rejected_counts": filtered_discovery.rejected,
            }
            # Preserve the provider capture even when later fetch or AI stages fail.
            discovery_path = reports_dir / f"{search_date.isoformat()}.discovery.json"
            # Read the previous capture before replacing a same-day report.
            history = private_search.misses if private_search else load_misses(
                reports_dir, previous_manifest, today=search_date, round_number=discovery_stats["query_round"],
            )
            discovery_report["recent_misses"] = history
            write_text_atomic(discovery_path, json.dumps(discovery_report, ensure_ascii=False, indent=2))
            known_urls = {discovery_url_key(url) for page in semantic_pages for url in (page.url, page.source.url)}
            attempted = known_urls | unavailable
            unseen = [r for r in filtered_discovery.accepted if discovery_url_key(r.url) not in attempted]
            engines = {r.provider for r in search_results if r.provider}
            engines.update(owner for owner in search_usage().providers.values() if owner != "unavailable")
            discovery_provider = "+".join(sorted(engines)) or "none"
            backfill = backfill_urls(unseen, history)
            matched_rechecks: set[str] = set()
            search_results, rechecks = discovery_queue(
                unseen, attempted, previous_snapshot, today=search_date, windows=query_config.get("recheck_windows"),
                backfill=backfill, matched_rechecks=matched_rechecks,
            )
            discovery_report["selected_urls"] = [hit.url for hit in search_results]
            discovery_report["matched_rechecks"] = sorted(matched_rechecks)
            backfill -= matched_rechecks
            selected_urls = set(discovery_report["selected_urls"])
            discovery_stats.update(
                search_recheck_overlap=len(matched_rechecks),
                search_outside_reserve=len(selected_urls - matched_rechecks),
                flex_rechecks=max(0, len(matched_rechecks) + len(rechecks) - RECHECK_LIMIT),
                recent_misses_selected=len(backfill & selected_urls),
                recent_misses_deferred=len(backfill - selected_urls),
            )
            discovery_stats["prefilter_passed"] = len(filtered_discovery.accepted)
            accepted_keys = {discovery_url_key(r.url) for r in filtered_discovery.accepted}
            discovery_stats["already_known"] = len(accepted_keys & known_urls)
            discovery_stats["registry_unavailable"] = len(accepted_keys & unavailable)
            discovery_stats["page_budget_skipped"] = len(unseen) - len(search_results)
            discovery_stats["results_accepted"] = len(search_results)
            discovery_stats["results_rejected"] = sum(filtered_discovery.rejected.values())
            discovery_stats.update(
                {
                    f"rejected_{reason}": count
                    for reason, count in filtered_discovery.rejected.items()
                }
            )
            errors.extend(search_errors)
            discovery_sources = [
                Source(
                    name=f"Discovery: {result.title}",
                    url=result.url,
                    layer="discovery",
                    region="global",
                    source_type="search_result",
                    keywords=[],
                    notes=f"Provider: {result.provider or 'search'}; query: {result.query}",
                )
                for result in [*search_results, *rechecks]
                if result.url
            ]
            discovery_pages, discovery_errors = _collect_discovery_sources(
                discovery_sources, max_workers=max_workers, failure_reasons=discovery_failures,
            )
            recheck_urls = {hit.url for hit in rechecks}
            search_pages = [p for p in discovery_pages if p.source.url not in recheck_urls]
            discovery_stats["pages_fetched"] = len(search_pages)
            discovery_stats["rechecks_requested"] = len(rechecks)
            discovery_stats["rechecks_fetched"] = len(discovery_pages) - len(search_pages)
            errors.extend(discovery_errors)
            discovery_documents, known_aliases = discovery_inputs(discovery_pages, fresh_pages, candidates)
            known_urls.update(known_aliases)
            discovery_stats["known_after_fetch"] = len(known_aliases)
            semantic_pages = unique_pages([*semantic_pages, *discovery_documents])
            discovery_candidates = _extract_discovery_pages(discovery_documents, profile, discovery_skips)
            linked = complete_editions(
                semantic_pages, discovery_candidates, profile,
                unavailable=unavailable,
                recheck_urls={p.url for p in discovery_pages
                              if p.source.url in recheck_urls or p.source.url in matched_rechecks},
            )
            discovery_candidates = linked.candidates
            discovery_report["edition_links"] = linked.outcomes
            discovery_stats["edition_link_attempts"] = len(linked.attempt_log)
            completed = [entry for entry in linked.outcomes if entry["outcome"] == "completed"]
            discovery_stats["editions_completed"] = len({entry["url"] for entry in completed})
            discovery_stats["supplement_fields_added"] = sum(len(entry.get("fields", [])) for entry in completed)
            discovery_stats["candidates_extracted"] = len(discovery_candidates)
            candidates.extend(discovery_candidates)

        # Recovered targets remain untrusted discovery inputs and undergo the
        # same evidence audit and deterministic gates as search results.
        from .lead_recovery import recover_lead_pages
        from .recovered_calls import connect_recovered_calls
        recovered_pages, recovery_errors = recover_lead_pages(
            semantic_pages, attempted_urls=linked.attempt_log, unavailable=unavailable,
        )
        semantic_pages = unique_pages([*semantic_pages, *recovered_pages])
        recovered_candidates = _extract_discovery_pages(recovered_pages, profile, discovery_skips)
        combined = connect_recovered_calls(candidates, recovered_candidates, semantic_pages)
        discovery_stats["recovered_applications_linked"] = len(candidates) + len(recovered_candidates) - len(combined)
        candidates = combined
        errors.extend(recovery_errors)
        discovery_stats["recovered_pages"] = len(recovered_pages)

        for warning in http_cache.warnings:
            print(f"HTTP cache warning: {warning}")

    before_overrides = deepcopy(candidates)
    candidates = apply_overrides(candidates, overrides)
    carried_withdrawals = previous_snapshot.get("withdrawn_editions", [])
    override_withdrawals = reconcile_withdrawals(before_overrides, candidates, carried_withdrawals)
    filtered = [apply_hard_filters(candidate, profile) for candidate in candidates]
    ranked = rank_candidates(filtered, profile=profile)
    discovery_ranked = [candidate for candidate in ranked if candidate.source_layer == "discovery"]
    discovery_stats["candidates_ranked"] = len(discovery_ranked)
    discovery_stats["candidates_fully_qualified"] = sum(
        candidate.fully_qualified for candidate in discovery_ranked
    )
    semantic_chunks = []
    semantic_ok = True
    ai_items: list[dict[str, Any]] | None = None
    record_audit_items: list[dict[str, Any]] | None = None
    ai_config_path = ai_config if ai_config is not None else config_dir / "ai.yaml"
    cache = _load_ai_cache(ai_config_path, data_dir=data_dir, refresh=refresh_ai_cache) if (
        enable_semantic or enable_llm_extraction
    ) else None
    # Multi-route pages are audited per track. A page-level extraction
    # could otherwise reintroduce a combined record after a failed join.
    extraction_pages = [p for p in semantic_pages if p.url != p.source.evidence_urls.get("applicant_faq")
                        and (p.source.layer != "discovery" or p.url not in linked.scoped_urls)]
    if enable_semantic:
        semantic_chunks, semantic_ok = _write_semantic_outputs(
            ai_config_path, extraction_pages, ranked, site_dir, reports_dir, cache=cache
        )
    if enable_llm_extraction:
        search_usage().phase = "refinement"
        if not semantic_ok:
            print("Warning: LLM extraction skipped because semantic ranking did not run successfully.")
            _write_empty_llm_outputs(
                ai_config_path,
                site_dir,
                reports_dir,
                cache=cache,
                warnings=["llm_skipped:semantic_ranking_unavailable"],
            )
            ai_items = []
        else:
            ai_items = _write_llm_outputs(
                ai_config_path,
                semantic_chunks,
                ranked,
                extraction_pages,
                site_dir,
                reports_dir,
                cache=cache,
                max_workers=max_workers,
                unavailable=unavailable,
            )
    if enable_llm_extraction and not offline_sample:
        discovery_urls = {page.url for page in semantic_pages if page.source.layer == "discovery"}
        for item in ai_items or []:
            if item.get("page_url") in discovery_urls:
                item["source_layer"] = "discovery"
    seen = prepare_seen(data_dir / "seen.json", ranked)
    enriched = merge_ai_for_homepage(ranked, ai_items, profile)
    if overrides and ai_items:
        # Resolve editorial rules on this exact display copy before sealing
        # its evidence. Offline refresh will apply the identical rules again.
        before_advisory_overrides = deepcopy(enriched)
        enriched = apply_overrides(enriched, overrides)
        override_withdrawals = reconcile_withdrawals(before_advisory_overrides, enriched, override_withdrawals)
        enriched = rank_candidates([apply_hard_filters(c, profile) for c in enriched], profile=profile)
    if enable_llm_extraction and not offline_sample:
        from .discovery_eligibility import retain_discovery_eligibility
        from .applicant_faq import retain_registered_faq
        from .decision_evidence import retain_decision_evidence
        from .record_audit import load_record_audit_config
        audit_pages = unique_pages([*semantic_pages, *linked.evidence])
        retain_registered_faq(enriched, audit_pages)
        retain_discovery_eligibility(enriched, semantic_pages)
        retain_decision_evidence(enriched, audit_pages, load_record_audit_config(ai_config_path), ai_items)
        audit_candidates = [row for row in enriched if needs_audit(row)]
        # An application destination must be fetched successfully before an
        # unregistered programme can pass the same final evidence audit.
        # A schedule or application fetched for one edition supplies audit
        # evidence only. Do not extract or recursively follow it as a new lead.
        fetched_urls = {page.url for page in audit_pages}
        for candidate in audit_candidates:
            if (candidate.source_layer != "discovery" or candidate.application_link in fetched_urls
                    or discovery_url_key(candidate.application_link) in unavailable):
                continue
            try:
                page = fetch_discovery_page(Source(
                    name="Discovery: application evidence", url=candidate.application_link,
                    layer="discovery", region="global", source_type="search_result"))
                audit_pages.append(page)
                fetched_urls.add(page.url)
            except Exception as exc:
                errors.append(f"Discovery application unavailable: {candidate.application_link}: {exc}")
        record_audit_items = _write_record_audit_outputs(
            ai_config_path,
            audit_candidates,
            audit_pages,
            site_dir,
            reports_dir,
            ai_items=ai_items,
            cache=cache,
            evidence_candidates=enriched,
        )
    batch = finalize_publication(enriched, profile, audit_items=record_audit_items)
    approved_display = batch.visible
    if include_discovery:
        discovery_stats["candidates_audit_verified"] = sum(
            c.source_layer == "discovery" and c.discovery_verified for c in batch.snapshot)
        discovery_stats["candidates_published"] = sum(
            c.source_layer == "discovery" and is_display_candidate(c) for c in approved_display)
        if not offline_sample:
            discovery_report["outcomes"] = discovery_outcomes(
                discovery_report["accepted_urls"], known_urls, search_results, search_pages,
                [*discovery_candidates, *recovered_candidates], discovery_ranked, record_audit_items, approved_display,
                recovered=recovered_pages, enriched=enriched, unavailable=unavailable, failure_reasons=discovery_failures,
                extraction_skips=discovery_skips,
            )
            discovery_stats.update(search_metrics(discovery_report["outcomes"]))
            discovery_report["family_metrics"] = query_metrics(discovery_report, query_families)
            discovery_report["provider_metrics"] = query_metrics(discovery_report, discovery_report["query_providers"])
            discovery_report["rechecks"] = discovery_outcomes(
                sorted(recheck_urls), known_urls, rechecks,
                [p for p in discovery_pages if p.source.url in recheck_urls],
                discovery_candidates, discovery_ranked, record_audit_items, approved_display, enriched=enriched,
                failure_reasons=discovery_failures, extraction_skips=discovery_skips,
            )
            discovery_stats["rechecks_published"] = search_metrics(discovery_report["rechecks"])["search_published"]
            discovery_report["provider_contribution"] = provider_contribution(
                discovery_report, approved_display, previous_snapshot, previous_manifest=previous_manifest,
            )
            discovery_stats.update(search_edition_metrics(discovery_report))
            for key, (_, reference) in REFERENCE_SETS.items():
                discovery_report[key] = score_capture(
                    discovery_report, scan_date=search_date.isoformat(), discovery=discovery_stats, reference=reference,
                )
            write_text_atomic(discovery_path, json.dumps(discovery_report, ensure_ascii=False, indent=2))
            from .audit_report import log_provider_counts
            log_provider_counts(reports_dir, discovery_report)
    write_review_queue(data_dir / "review_queue.json", ranked, ai_items=ai_items)
    report_records = approved_scanner_records(ranked, approved_display)
    report_path = write_report(report_records, reports_dir, errors)
    if update_readme_latest and not offline_sample and update_readme(ROOT / "README.md", report_records):
        print("Updated README latest-scan section")
    manifest = full_scan_manifest(
        coverage=coverage,
        offline_sample=offline_sample,
        http_cache_stats=http_cache.stats,
        extracted_candidates=len(candidates),
        published_candidates=len(ranked),
        semantic_enabled=enable_semantic,
        llm_enabled=enable_llm_extraction,
        discovery_enabled=include_discovery and not recheck_only,
        discovery_provider=discovery_provider if include_discovery and not offline_sample else "none",
        discovery_stats=discovery_stats if include_discovery else None,
        source_health=source_health,
    )
    if search_usage().brave_quota:
        manifest["ai"].update(refinement_provider="disabled", brave_preflight="quota_exhausted")
    if usage := search_usage().summary():
        manifest["ai"]["search_usage"] = usage
    quality = build_scan_quality(
        ranked, approved_display,
        sources, semantic_pages, extracted=before_overrides, retained=candidates,
    )
    if include_discovery and not offline_sample:
        for key in REFERENCE_SETS:
            quality[key] = public_sample(discovery_report[key])
    manifest["quality"] = quality
    attach_extraction_health(source_health, quality, previous_manifest)
    if not offline_sample:
        quality["observed_day_streaks"] = day_streak_totals(source_health)
        quality["coverage_stages"] = explain_coverage(
            source_health, sources, [*candidate_pages, *collector_pages], collection_errors, _linked_errors, collector_outcomes,
            listings=pages,
        )
        quality["extraction_blockers"] = explain_empty_sources(source_health, extraction_skips)
        quality["source_yield"] = summarize_yield(
            source_health, [*candidate_pages, *collector_pages], quality.pop("scanner_signals", {}),
        )
        # Carry the last failure for the source directory only after measuring
        # this scan. Deferred entries have no new fetch or extraction outcome.
        source_health.extend(deferred.values())
    broken_sources = persistent_source_failures(source_health)
    manifest["quality"]["persistent_source_failures"] = broken_sources
    manifest["source_health"] = source_health
    if broken_sources:
        print(f"Warning: {len(broken_sources)} sources have failed at least 5 consecutive scans: {', '.join(broken_sources)}")
    if generate_site:
        all_sources = _load_all_sources(config_dir / "sources.yaml")
        health_by_name = {item["name"]: item for item in source_health}
        for source in all_sources:
            health = health_by_name.get(str(source.get("name", "")))
            if health is not None:
                source["health"] = health
        translation_config = load_translation_config(ai_config_path, data_dir=data_dir)
        # Offline samples are deterministic smoke tests and must never send
        # fixture text or the source registry to a remote translation API.
        if offline_sample:
            translation_config.enabled = False
        site_path = write_site(
            ranked,
            errors,
            site_dir,
            site_config,
            curated,
            all_sources,
            ai_items=ai_items,
            profile=profile,
            translation_config=translation_config,
            publication_batch=batch,
            withdrawn_editions=override_withdrawals,
            scan_manifest=manifest,
        )
        print(f"Wrote site: {site_path}")
    write_seen(data_dir / "seen.json", seen)
    write_scan_manifest(data_dir / "latest_scan_manifest.json", manifest)
    if generate_site:
        write_scan_manifest(site_dir / "scan-manifest.json", manifest)
    print(f"Wrote report: {report_path}")
    return report_path


@evaluation_date()
def run_status_refresh(
    config_dir: Path,
    data_dir: Path,
    site_dir: Path,
    candidates_json: Path | None = None,
) -> Path:
    """Rebuild generated site files from the latest candidate JSON.

    This is the no-network daily path. It keeps the public site fresh for
    date-sensitive state such as passed deadlines without re-fetching every
    trusted source.
    """
    source_path = candidates_json or site_dir / "candidates.json"
    display_candidates, scanner_candidates = _load_generated_candidates(source_path)
    snapshot_metadata = json.loads(source_path.read_text(encoding="utf-8"))
    profile = load_yaml(config_dir / "profile.yaml")
    overrides = load_overrides(data_dir / "overrides.yml")
    # A maintainer correction should take effect on the next no-network daily
    # rebuild; it must not wait for the next Monday/Wednesday/Friday full scan.
    before_overrides = deepcopy(display_candidates)
    display_candidates = apply_overrides(display_candidates, overrides)
    withdrawals = reconcile_withdrawals(
        before_overrides, display_candidates, snapshot_metadata.get("withdrawn_editions", []),
    )
    scanner_candidates = apply_overrides(scanner_candidates, overrides)
    site_config = _load_optional_yaml(config_dir / "site.yaml")
    curated = _refresh_curated_deadline_statuses(_load_curated_opportunities(data_dir / "opportunities.yml"))
    previous_manifest = load_scan_manifest(data_dir / "latest_scan_manifest.json")
    prior_sources = site_dir / "sources.json"
    sources = _load_existing_site_sources(
        prior_sources if prior_sources.is_file() else data_dir / "latest_sources.json",
        config_dir / "sources.yaml",
        previous_manifest,
    )
    review_queue_payload = _load_existing_review_queue(
        data_dir / "review_queue.json",
        site_dir / "review_queue.json",
    )

    proof = refresh_scope(snapshot_metadata, display_candidates, profile)
    display_ranked = _refresh_generated_candidates(display_candidates, profile)
    scanner_ranked = _refresh_generated_candidates(scanner_candidates, profile)
    batch = finalize_publication(display_ranked, profile, previous=proof)
    if review_queue_payload is None:
        # A first bootstrap refresh may not have a full-scan queue yet. Create
        # one only in that case; existing queues (and their AI advisory fields)
        # are deliberately left untouched.
        write_review_queue(data_dir / "review_queue.json", scanner_ranked, ai_items=None)
        review_queue_payload = _load_existing_review_queue(data_dir / "review_queue.json")
    review_queue_payload = with_current_normalization_review(review_queue_payload or {}, scanner_ranked)
    site_path = write_site(
        display_ranked,
        [],
        site_dir,
        site_config,
        curated,
        sources,
        ai_items=None,
        profile=profile,
        translation_config=_disabled_translation_config(config_dir / "ai.yaml", data_dir=data_dir),
        scanner_candidates=scanner_ranked,
        publication_batch=batch,
        review_queue_payload=review_queue_payload,
        scan_manifest=previous_manifest,
        withdrawn_editions=withdrawals,
    )
    write_scan_manifest(site_dir / "scan-manifest.json", status_refresh_manifest(previous_manifest))
    print(f"Wrote status-refreshed site: {site_path}")
    return site_path


_TRANSIENT_MARKERS = (
    "timed out",
    "timeout",
    "max retries",
    "connection",
    "unreachable",
    "refused",
    "nameresolution",
    "temporary failure",
)


def _is_transient_error(error: str) -> bool:
    lowered = error.lower()
    return any(marker in lowered for marker in _TRANSIENT_MARKERS)


def _load_sources(path: Path) -> list[Source]:
    return [
        Source(
            name=str(item["name"]),
            url=str(item["url"]),
            layer=str(item["layer"]),
            region=str(item["region"]),
            source_type=str(item["source_type"]),
            keywords=list(item.get("keywords", [])),
            notes=str(item.get("notes", "")),
            enabled=bool(item.get("enabled", True)),
            blocked_link_domains=list(item.get("blocked_link_domains", [])),
            render=bool(item.get("render", False)),
            collector=str(item.get("collector", "")).strip(),
            registry_id=str(item.get("id", "")).strip(),
            programme_key=str(item.get("programme_key", "")),
            evidence_urls=dict(item.get("evidence_urls", {})),
            tls_trust=str(item.get("tls_trust", "default")),
            follow_links=item.get("follow_links", True) is not False,
            monthly_on_403=item.get("monthly_on_403") is True,
            health_id=item.get("health_id", ""),
        )
        for item in _load_all_sources(path)
        if bool(item.get("enabled", True))
    ]


def _load_all_sources(path: Path) -> list[dict]:
    config = load_yaml(path)
    sources = config.get("sources", [])
    if not isinstance(sources, list):
        return []
    rows = [source for source in sources if isinstance(source, dict)]
    validate_health_ids(rows)
    return rows


def _load_optional_yaml(path: Path) -> dict:
    if not path.exists():
        return {}
    return load_yaml(path)


def _load_curated_opportunities(path: Path) -> list[dict]:
    if not path.exists():
        return []
    data = load_yaml(path)
    opportunities = data.get("opportunities", [])
    if not isinstance(opportunities, list):
        return []
    return [item for item in opportunities if isinstance(item, dict)]


def _load_generated_candidates(path: Path) -> tuple[list[Candidate], list[Candidate]]:
    if not path.exists():
        raise FileNotFoundError(
            f"Cannot refresh status without {path}. Run a full scan first."
        )
    payload = json.loads(path.read_text(encoding="utf-8"))
    opportunities = payload.get("opportunities", []) if isinstance(payload, dict) else []
    if not isinstance(opportunities, list):
        raise ValueError(f"Invalid generated candidates file: {path}")
    scanner_opportunities = payload.get("scanner_opportunities") if isinstance(payload, dict) else None
    if scanner_opportunities is None:
        # Bootstrap fallback for snapshots written before scanner records were
        # persisted separately. Matched AI-enriched display records cannot be
        # perfectly reconstructed, but AI-only rows must never enter RSS.
        scanner_opportunities = [
            item
            for item in opportunities
            if isinstance(item, dict) and str(item.get("source_layer", "")).strip().upper() != "AI"
        ]
    if not isinstance(scanner_opportunities, list):
        raise ValueError(f"Invalid generated scanner candidates file: {path}")
    display = [candidate_from_mapping(item) for item in opportunities if isinstance(item, dict)]
    scanner = [candidate_from_mapping(item) for item in scanner_opportunities if isinstance(item, dict)]
    return display, scanner


def _refresh_generated_candidates(candidates: list[Candidate], profile: dict[str, Any]) -> list[Candidate]:
    refreshed = []
    for candidate in candidates:
        _refresh_candidate_deadline_status(candidate)
        refreshed.append(apply_hard_filters(candidate, profile))
    return rank_candidates(refreshed, profile=profile)


def _refresh_candidate_deadline_status(candidate: Candidate, *, as_of: date | None = None) -> None:
    today = as_of or current_date(date.today)
    event_start = candidate.status_reference_start
    if event_start is not None and event_start <= today:
        candidate.deadline_status = "closed"
        return
    if candidate.deadline is not None:
        if candidate.deadline < today:
            candidate.deadline_status = "closed"
        elif candidate.deadline_status == "closed":
            return
        elif candidate.application_opens and today < candidate.application_opens:
            candidate.deadline_status = "not_open"
        elif candidate.deadline_status != "not_open" or (
            candidate.application_opens and candidate.opening_evidence.strip()
            and candidate.application_opens <= today <= candidate.deadline
        ):
            candidate.deadline_status = "open"
        return


def _refresh_curated_deadline_statuses(items: list[dict]) -> list[dict]:
    from .curated import curated_status
    return [dict(item, deadline_status=curated_status(item)) for item in items]


def _load_existing_site_sources(
    site_sources_path: Path,
    config_sources_path: Path,
    scan_manifest: object = None,
) -> list[dict]:
    configured = _load_all_sources(config_sources_path)
    existing = read_source_snapshot(site_sources_path)

    # Current configuration is authoritative for enabled state, collectors,
    # and field removal. Reuse a translated note only while its exact English
    # source text is unchanged; otherwise the translation must be regenerated.
    existing_by_name = match_sources(configured, existing)
    full = with_snapshot_urls(latest_full_scan(scan_manifest), existing)
    manifest_health = source_history(configured, full)
    merged: list[dict] = []
    for source in configured:
        current = dict(source)
        previous = existing_by_name.get(current["name"])
        if (
            "notes_zh" not in current
            and previous is not None
            and str(previous.get("notes", "")) == str(current.get("notes", ""))
            and str(previous.get("notes_zh", "")).strip()
        ):
            current["notes_zh"] = previous["notes_zh"]
        health = manifest_health.get(str(current.get("name", "")))
        if health is None and previous is not None and isinstance(previous.get("health"), dict):
            health = dict(previous["health"])
        if health is not None:
            current["health"] = health
        merged.append(current)
    return merged


def _load_existing_review_queue(*paths: Path) -> dict[str, Any] | None:
    """Load the full-scan review payload without stripping AI advisory data."""
    for path in paths:
        if not path.exists():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(payload, dict) and isinstance(payload.get("review_queue"), list):
            return payload
    return None


def _disabled_translation_config(path: Path, *, data_dir: Path) -> TranslationConfig:
    config = load_translation_config(path, data_dir=data_dir)
    config.enabled = False
    return config


def _extract_discovery_pages(pages: list[Page], profile: dict, reasons: dict[str, str]) -> list[Candidate]:
    records = []
    for page in pages:
        # Discovered pages can have the same (or empty) organizer name.
        skips: dict[str, list[str]] = {}
        record = extract_candidate(page, profile, skips=skips)
        if record:
            records.append(record)
        elif skips:
            reasons[page.url] = next(iter(skips.values()))[0]
    return records


def _collect_discovery_sources(sources: list[Source], *, max_workers: int, failure_reasons=None):
    """Overlap independent hosts without changing search order, retries or URL checks."""
    groups = {}
    for index, source in enumerate(sources):
        host = (urlsplit(source.url).hostname or "").rstrip(".").removeprefix("www.")
        groups.setdefault(host, []).append(index)

    def collect(indices):
        for index in indices:
            source = sources[index]
            try:
                results[index] = (fetch_discovery_page(source), None)
            except Exception as exc:  # noqa: BLE001 - isolate errors from arbitrary result pages.
                results[index] = (None, str(exc))

    results = [None] * len(sources)
    workers = min(max_workers, 3, len(groups))
    if workers <= 1:
        collect(range(len(sources)))
    else:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            jobs = [executor.submit(copy_context().run, collect, indices) for indices in groups.values()]
            for job in jobs:
                job.result()
    errors = []
    for source, (_, error) in zip(sources, results):
        if error is not None:
            errors.append(f"{source.name}: {error}")
            if failure_reasons is not None:
                failure_reasons[source.url] = _failure_stage(error)
    return [page for page, _ in results if page is not None], errors


def collect_linked_opportunity_pages(
    source_pages,
    max_links_per_source: int,
    max_workers: int = DEFAULT_MAX_WORKERS,
    *,
    http_cache: HttpCache | None = None,
    unavailable=(),
):
    linked_sources = []
    seen_urls = {page.url for page in source_pages}
    for page in source_pages:
        for url in dict.fromkeys([*page.source.evidence_urls.values(), *candidate_links(
            page,
            limit=max_links_per_source,
            blocked_domains=page.source.blocked_link_domains,
        )]):
            if url in seen_urls or discovery_url_key(url) in unavailable:
                continue
            seen_urls.add(url)
            linked_source = Source(
                name=page.source.name,
                url=url,
                layer=page.source.layer,
                region=page.source.region,
                source_type=page.source.source_type,
                keywords=page.source.keywords,
                notes=f"Linked from {page.url}",
                registry_id=page.source.source_id,
                enabled=True,
                blocked_link_domains=page.source.blocked_link_domains,
                programme_key=page.source.programme_key,
                evidence_urls=page.source.evidence_urls,
                tls_trust=page.source.tls_trust,
            )
            linked_sources.append((page.source.name, url, linked_source))

    if not linked_sources:
        return [], []

    workers = max(1, min(max_workers, len(linked_sources)))
    if workers == 1:
        return _collect_linked_sources_serial(linked_sources, http_cache=http_cache)

    pages_by_index = {}
    errors_by_index = {}
    with ThreadPoolExecutor(max_workers=workers) as executor:
        future_to_link = {
            executor.submit(copy_context().run, _fetch_source_with_optional_cache, linked_source, http_cache):
                (index, source_name, url)
            for index, (source_name, url, linked_source) in enumerate(linked_sources)
        }
        for future in as_completed(future_to_link):
            index, source_name, url = future_to_link[future]
            try:
                linked_page = future.result()
            except Exception as exc:  # noqa: BLE001 - keep a single broken link from failing the scan.
                errors_by_index[index] = f"{source_name} linked page {url}: {exc}"
                continue
            if looks_like_opportunity_page(linked_page) or linked_page.url in linked_page.source.evidence_urls.values():
                pages_by_index[index] = linked_page
    return (
        [pages_by_index[index] for index in sorted(pages_by_index)],
        [errors_by_index[index] for index in sorted(errors_by_index)],
    )


def _collect_linked_sources_serial(linked_sources, *, http_cache: HttpCache | None = None):
    pages = []
    errors = []
    for source_name, url, linked_source in linked_sources:
        try:
            linked_page = _fetch_source_with_optional_cache(linked_source, http_cache)
        except Exception as exc:  # noqa: BLE001 - keep a single broken link from failing the scan.
            errors.append(f"{source_name} linked page {url}: {exc}")
            continue
        if looks_like_opportunity_page(linked_page) or linked_page.url in linked_source.evidence_urls.values():
            pages.append(linked_page)
    return pages, errors


def _fetch_source_with_optional_cache(source: Source, http_cache: HttpCache | None) -> Page:
    if http_cache is None:
        return fetch_source(source)
    return fetch_source(source, http_cache=http_cache)


if __name__ == "__main__":
    main()
