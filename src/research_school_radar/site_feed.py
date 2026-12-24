from __future__ import annotations

from datetime import date, datetime, timezone
from email.utils import format_datetime
from html import escape
from typing import Any, Callable

from .run_date import current_date
from .models import Candidate
from .programme_catalog import edition_identity
from .publication import public_tier
from .site_seo import CANARY, SITE_URL
from .urls import safe_external_url


def render_feed(
    candidates: list[Candidate],
    site_config: dict[str, Any] | None = None,
    *,
    tier: str = "",
    duration: Callable[[Candidate], str],
    public_location: Callable[[str], str],
    topics_label: Callable[[list[str]], str],
) -> str:
    """An RSS 2.0 feed so people can subscribe instead of visiting the page."""
    configured_site_url = safe_external_url((site_config or {}).get("site_url"))
    site_url = (configured_site_url or SITE_URL).rstrip("/") + "/"
    feed_url = site_url + (f"feed-{tier}.xml" if tier else "feed.xml")
    title = {"funded": "Funding offered", "competitive": "Competitive funding"}.get(tier, "Research training opportunities")
    included = {tier} if tier else {"funded", "low-fee", "competitive", "self-funded"}
    items = _dedupe_feed_items([
        _candidate_feed_item(item, duration, public_location, topics_label)
        for item in candidates if public_tier(item) in included
    ])[:40]
    item_xml = "".join(_feed_item_xml(item, site_url) for item in items)
    built = format_datetime(datetime.now(timezone.utc))
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom" xmlns:summa="urn:summa:edition">\n'
        "  <channel>\n"
        f"    <title>Summa · {title}</title>\n"
        f"    <link>{escape(site_url)}</link>\n"
        f'    <atom:link href="{escape(feed_url)}" rel="self" type="application/rss+xml"/>\n'
        f"    <description>{title} from Summa. Check each programme for eligibility and costs.</description>\n"
        "    <language>en</language>\n"
        f"    <copyright>Data CC BY 4.0 — reuse with attribution and a link back to {escape(site_url)}</copyright>\n"
        "    <generator>Summa</generator>\n"
        f"    <!-- {CANARY} -->\n"
        f"    <lastBuildDate>{built}</lastBuildDate>\n"
        f"{item_xml}"
        "  </channel>\n"
        "</rss>\n"
    )


def _candidate_feed_item(
    candidate: Candidate,
    duration: Callable[[Candidate], str],
    public_location: Callable[[str], str],
    topics_label: Callable[[list[str]], str],
) -> dict[str, Any]:
    parts = [f"Dates: {duration(candidate)}"]
    if candidate.location:
        parts.append(f"Location: {public_location(candidate.location)}")
    deadline_label = candidate.deadline.isoformat() if candidate.deadline else "uncertain"
    if candidate.deadline is not None and any(
        session.application_deadline for session in candidate.sessions
    ):
        deadline_label = f"latest session deadline {deadline_label}"
    parts.append(f"Deadline: {deadline_label}")
    parts.append(candidate.financial_summary)
    if candidate.topic_keywords:
        parts.append(f"Topics: {topics_label(candidate.topic_keywords)}")
    return {
        "title": f"{candidate.title} — {candidate.organizer}",
        "link": safe_external_url(candidate.application_link or candidate.source_url),
        "guid": candidate.identity_key or safe_external_url(candidate.source_url),
        "edition": edition_identity(candidate),
        "tag": {
            "funded": "Funding offered", "competitive": "Competitive funding",
            "low-fee": "Low fee", "self-funded": "Verified self-funded",
        }[public_tier(candidate)],
        "date": candidate.first_seen or current_date(date.today),
        "summary": ". ".join(part for part in parts if part),
    }


def _dedupe_feed_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        identity = str(item.get("guid") or item.get("link") or item.get("title") or "").strip().lower()
        if identity and identity in seen:
            continue
        if identity:
            seen.add(identity)
        deduped.append(item)
    return deduped


def _feed_item_xml(item: dict[str, Any], site_url: str) -> str:
    published = item["date"]
    pub_date = format_datetime(
        datetime(published.year, published.month, published.day, tzinfo=timezone.utc)
    )
    link = safe_external_url(item.get("link")) or site_url
    guid = str(item.get("guid") or link or item["title"]).strip()
    return (
        "    <item>\n"
        f"      <title>{escape(item['title'])}</title>\n"
        f"      <link>{escape(link)}</link>\n"
        f'      <guid isPermaLink="false">{escape(guid)}</guid>\n'
        f"      <summa:id>{escape(item['edition'])}</summa:id>\n"
        f"      <category>{escape(item['tag'])}</category>\n"
        f"      <pubDate>{pub_date}</pubDate>\n"
        f"      <description>{escape(item['summary'])}</description>\n"
        "    </item>\n"
    )
