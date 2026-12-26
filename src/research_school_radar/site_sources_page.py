from __future__ import annotations

from collections import Counter
import re
from typing import Any

from .localization import region_zh, source_type_zh, topic_zh
from .scan_quality import PERSISTENT_FAILURE_THRESHOLD
from .site_assets import render_template
from .site_components import bilingual
from .site_freshness import site_freshness
from .site_layout import footer_section, site_nav
from .site_localization import language_urls
from .site_seo import SITE_URL, seo_head
from .urls import safe_external_url


def render_sources_page(
    sources: list[dict[str, Any]],
    *,
    scan_manifest: dict[str, Any] | None = None,
) -> str:
    manual = [source for source in sources if source.get("check_manually")]
    registry = [source for source in sources if not source.get("check_manually")]
    classifications = [_source_classification(source) for source in registry]
    states = Counter(state for state, _ in classifications)
    outcomes = Counter(outcome for _, outcome in classifications)
    persistent = sum(_persistent_failure(source) for source in registry)
    disabled_count = states["disabled"]
    enabled_count = len(registry) - disabled_count
    rows = "".join(
        _source_row(source, state, outcome)
        for source, (state, outcome) in zip(registry, classifications)
    )
    coverage = [
        (key, outcomes[key], en, zh)
        for key, en, zh in [
            ("records", "With candidates", "已提取候选"),
            ("empty", "No candidates", "未提取到候选"),
            ("failed", "Fetch failed", "抓取失败"),
            ("unknown", "Not measured", "尚未测量"),
        ]
    ]
    if outcomes["deferred"]:
        coverage.append(("deferred", outcomes["deferred"], "Retry scheduled", "等待复查"))
    repeated_empty = sum(_repeated_empty(s, outcome) for s, (_, outcome) in zip(registry, classifications))
    choices = [
        ("", len(registry), "All sources", "全部来源"),
        ("healthy", states["healthy"], "Fetch succeeded", "抓取成功"),
        *coverage,
        ("repeated-empty", repeated_empty, "No candidates for 3+ scans", "连续至少 3 次无候选"),
        ("persistent", persistent, f"Failed {PERSISTENT_FAILURE_THRESHOLD}+ consecutive scans",
         f"连续至少 {PERSISTENT_FAILURE_THRESHOLD} 次抓取失败"),
        ("attention", states["attention"], "Needs attention", "异常或尚未确认"),
        ("disabled", disabled_count, "Disabled", "已停用"),
    ]
    manual_section = _manual_sources_section(manual) if manual else ""
    freshness = site_freshness(scan_manifest)
    source_scan_date = freshness.source_scan_date.isoformat() if freshness.source_scan_date else None
    return render_template(
        "sources.html",
        seo_head=seo_head(
            SITE_URL + "sources.html",
            "The trusted source registry behind Summa, including coverage notes and sources that must be checked manually.",
            {},
            title="Sources & Coverage · Summa",
            image_alt="Summa trusted academic source coverage",
            alternates=language_urls("sources.html"),
        ),
        nav=site_nav(home="index.html"),
        coverage=coverage,
        choices=choices,
        total=len(registry),
        enabled_total=enabled_count,
        enabled_count=bilingual(f"{enabled_count} enabled", f"{enabled_count} 个已启用"),
        disabled_count=bilingual(f"{disabled_count} disabled", f"{disabled_count} 个已停用"),
        source_scan_date=bilingual(
            f"Sources last scanned: {source_scan_date or 'Not available'}",
            f"来源最近扫描：{source_scan_date or '暂无扫描日期'}",
        ),
        rows=rows,
        manual_section=manual_section,
        footer=footer_section(freshness.deadline_refresh_date.isoformat()),
    )


def _manual_sources_section(manual: list[dict[str, Any]]) -> str:
    rows = "".join(_manual_source_row(source) for source in manual)
    return render_template("sources/manual_section.html", rows=rows)


def _manual_source_row(source: dict[str, Any]) -> str:
    url = safe_external_url(source.get("url"))
    name = str(source.get("name", "Unnamed source"))
    keyword_values = _list_value(source.get("keywords"))
    keywords = ", ".join(keyword_values)
    keywords_cn = "、".join(topic_zh(value) for value in keyword_values)
    notes = str(source.get("notes", ""))
    notes_cn = str(source.get("notes_zh", ""))
    return render_template(
        "sources/manual_row.html",
        url=url,
        name=name,
        region=bilingual(str(source.get("region", "")), region_zh(str(source.get("region", "")))),
        keywords=bilingual(keywords, keywords_cn),
        notes=bilingual(notes, notes_cn),
    )


def _source_classification(source: dict[str, Any]) -> tuple[str, str]:
    """Separate access from extraction without inferring coverage from a successful request."""
    if not source.get("enabled", True):
        return "disabled", "disabled"
    health = source.get("health") or {}
    if health.get("deferred_until"):
        return "attention", "deferred"
    if health.get("status") == "failed" or int(health.get("consecutive_failures", 0) or 0) > 0:
        return "attention", "failed"
    if health.get("status") != "healthy":
        return "attention", "unknown"
    extracted = health.get("extracted_records")
    if isinstance(extracted, int) and extracted >= 0:
        return "healthy", "records" if extracted else "empty"
    return "healthy", {"records_found": "records", "no_records": "empty"}.get(
        health.get("extraction_health"), "unknown"
    )


def _repeated_empty(source: dict[str, Any], outcome: str) -> bool:
    return outcome == "empty" and int((source.get("health") or {}).get("consecutive_empty_scans") or 0) >= 3


def _persistent_failure(source: dict[str, Any]) -> bool:
    health = source.get("health") or {}
    return bool(source.get("enabled", True)) and int(health.get("consecutive_failures") or 0) >= PERSISTENT_FAILURE_THRESHOLD


def _source_row(source: dict[str, Any], state: str, outcome: str) -> str:
    enabled = bool(source.get("enabled", True))
    status = "enabled" if enabled else "disabled"
    status_class = "status-enabled" if enabled else "status-disabled"
    url = safe_external_url(source.get("url"))
    name = str(source.get("name", "Unnamed source"))
    keyword_values = _list_value(source.get("keywords"))
    keywords = ", ".join(keyword_values)
    keywords_cn = "、".join(topic_zh(value) for value in keyword_values)
    notes = str(source.get("notes", ""))
    notes_cn = str(source.get("notes_zh", ""))
    health_status, last_success, failures = _health_fields(source, outcome)
    health = source.get("health") or {}
    blocked_domains = _list_value(source.get("blocked_link_domains"))
    if blocked_domains:
        notes = f"{notes} Blocked linked domains: {', '.join(blocked_domains)}".strip()
        notes_cn = f"{notes_cn} 已阻止的链接域名：{'、'.join(blocked_domains)}".strip()
    if source.get("render"):
        notes = f"{notes} Rendered with a headless browser.".strip()
        notes_cn = f"{notes_cn} 使用无头浏览器渲染。".strip()
    return render_template(
        "sources/source_row.html",
        url=url,
        name=name,
        source_state=state,
        outcome=outcome,
        persistent=_persistent_failure(source),
        repeated_empty=_repeated_empty(source, outcome),
        extracted=health.get("extracted_records") if outcome in {"records", "empty"} else None,
        empty_streak=health.get("consecutive_empty_scans") if outcome == "empty" else None,
        status_class=status_class,
        status=bilingual(status, "已启用" if enabled else "已停用"),
        health=health_status,
        extraction_health=_extraction_label(outcome, health),
        last_success=last_success,
        failures=failures,
        scanner_records="—" if outcome == "deferred" else health.get("scanner_records", "—"),
        public_records="—" if outcome == "deferred" else health.get("public_open_records", "—"),
        layer=str(source.get("layer", "")),
        region=bilingual(str(source.get("region", "")), region_zh(str(source.get("region", "")))),
        source_type=bilingual(
            str(source.get("source_type", "")),
            source_type_zh(str(source.get("source_type", ""))),
        ),
        keywords=bilingual(keywords, keywords_cn),
        notes=bilingual(notes, notes_cn),
    )


def _health_fields(source: dict[str, Any], outcome: str) -> tuple[str, str | None, int | str]:
    health = source.get("health")
    if not isinstance(health, dict):
        return bilingual("Not scanned yet", "尚未扫描"), None, "—"
    failures = int(health.get("consecutive_failures", 0) or 0)
    last_success = str(health["last_success"]) if health.get("last_success") else None
    if outcome == "deferred":
        label_en = "Retry scheduled"
        label_zh = "等待复查"
    elif failures == 0 and str(health.get("status")) == "healthy":
        label_en = "Fetch succeeded"
        label_zh = "抓取成功"
    elif failures >= PERSISTENT_FAILURE_THRESHOLD:
        label_en = "Broken"
        label_zh = "持续故障"
    elif failures > 0:
        label_en = "Degraded"
        label_zh = "降级"
    elif health.get("status") == "failed":
        label_en = "Fetch failed"
        label_zh = "抓取失败"
    else:
        label_en = "Unknown"
        label_zh = "未知"
    return bilingual(label_en, label_zh), last_success, failures


def _extraction_label(outcome: str, health: dict) -> str:
    stage = health.get("coverage_stage")
    if outcome == "deferred":
        last, retry = health.get("last_attempt", "—"), health["deferred_until"]
        return bilingual(f"HTTP 403 on {last}. Retry on or after {retry}.",
                         f"{last} 请求返回 HTTP 403，最早于 {retry} 复查。")
    if outcome == "failed":
        if health.get("cached_announcement_rechecked"):
            return bilingual("Page unavailable. The live application notice confirmed the cached school dates.",
                             "官网暂不可访问。已通过当前申请公告核对缓存中的项目日期。")
        if stage == "stale_if_error":
            return bilingual("A request failed. Cached content was used without revalidation.",
                             "部分请求失败，沿用的缓存内容未经本次核实。")
        if re.fullmatch(r"http_[45][0-9]{2}", str(stage)):
            return bilingual(f"Fetch failed (HTTP {stage[5:]}).", f"抓取失败（HTTP {stage[5:]}）。")
        if stage == "access_challenge":
            return bilingual("Site requires access verification.", "官网要求访问验证。")
        if stage == "tls_error":
            return bilingual("Secure connection failed.", "安全连接失败。")
    if outcome == "empty":
        if stage == "listing_empty":
            return bilingual("The fetched listing explicitly reported no results.",
                             "抓取时该目录明确显示暂无结果。")
        if stage == "no_eligible_page":
            return bilingual("No programme page was selected for extraction.", "未找到可供提取的项目页。")
        if stage == "linked_fetch_failed":
            return bilingual("The listing loaded, but linked pages failed to load.", "目录可访问，详情页抓取失败。")
        if stage == "no_extraction":
            n = int(health.get("extraction_pages") or 0)
            return bilingual(f"Checked {n} {'page' if n == 1 else 'pages'} without extracting a candidate.",
                             f"已检查 {n} 个页面，未提取到候选。")
        if stage == "collector_empty":
            return bilingual("The structured listing returned no candidates.", "结构化目录未返回候选。")
    if outcome == "records":
        return bilingual("Some candidates found. Coverage may be incomplete.", "已抽出候选，实际项目可能更多。")
    if outcome == "empty":
        return bilingual("No candidates found. Check the source for other opportunities.", "未抽出候选，建议到官网查看。")
    if outcome == "failed":
        return bilingual("The source could not be reached.", "抓取失败，无法判断。")
    return bilingual("Not measured in this snapshot", "此快照未测量")


def _list_value(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if isinstance(value, str) and value.strip():
        return [item.strip() for item in value.split(",") if item.strip()]
    return []
