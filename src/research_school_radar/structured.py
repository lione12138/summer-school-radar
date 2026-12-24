"""Small adapter boundary for dated catalogue rows and edition-scoped notices."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import re

from .evidence import record_origin
from .extract import _region_priority
from .models import Candidate, Page
from .topic_taxonomy import classify_topics


def catalogue_candidate(
    page: Page, profile: dict, *, identity: str, organizer: str, kind: str,
    start: date, end: date, summary: str, venue: str,
) -> Candidate:
    """Read typed fields directly. A venue alone cannot prove on-site attendance."""
    if not identity or not page.title or end < start:
        raise ValueError("Invalid dated catalogue entry")
    topics = classify_topics(page.title, summary, profile.get("preferred_topics", []))
    return Candidate(
        title=page.title, identity_key=identity, registry_id=page.source.source_id, type=kind, organizer=organizer,
        source_layer=page.source.layer, source_url=page.source.url, application_link=page.source.url,
        region_priority=_region_priority(page.source.region, profile),
        location=venue, mode="uncertain", start_date=start, end_date=end, duration_days=(end-start).days + 1,
        duration_evidence=f"{start.isoformat()} – {end.isoformat()}",
        deadline=None, deadline_status="uncertain", funding_available=None, funding_type=[],
        funding_evidence="", fee="", fee_eur=None, summary=summary, eligibility="", target_level="uncertain",
        topic_keywords=topics.primary + topics.secondary, primary_topics=topics.primary,
        secondary_topics=topics.secondary, topic_evidence=topics.evidence,
        recommendation_reason="", risk_points="",
        evidence_sources={key: page.url for key in (
            "title", "summary", "start_date", "end_date", "duration_evidence", "location"
        )},
    )


def _compact(text: str) -> str:
    # Some PDF fonts introduce a space between each adjacent glyph.
    return re.sub(r"\s+", "", text).casefold().replace("–", "-").replace("—", "-")


def matches_schedule(schedule: str, title: str, start: date, end: date) -> bool:
    """Require the full title adjacent to its complete date range, not a year in a footer."""
    if not title.strip() or start.year != end.year:
        return False
    months = ("", "January", "February", "March", "April", "May", "June",
              "July", "August", "September", "October", "November", "December")
    last_month = "" if end.month == start.month else months[end.month]
    entry = f"{months[start.month]}{start.day}-{last_month}{end.day},{end.year}{title}"
    packed = _compact(schedule)
    needle = _compact(entry)
    return packed.count(needle) == 1 and bool(re.search(re.escape(needle) + r"(?:organizers?:|$)", packed))


@dataclass(frozen=True)
class CohortCall:
    """Admission facts from a shared official notice. No authority to publish a row."""
    url: str
    schedule: str
    opens: date
    deadline: date
    window: str
    eligibility: str
    on_site: str
    funding: str = ""
    funding_scope: str = ""
    conditions: str = ""
    conditions_url: str = ""

    def apply(self, row: Candidate, *, event_title: str, as_of: date) -> bool:
        if not (row.start_date and row.end_date and self.opens <= self.deadline <= row.start_date
                and self.deadline.year == row.start_date.year and self.window and self.eligibility
                and self.on_site and matches_schedule(self.schedule, event_title, row.start_date, row.end_date)):
            return False
        if row.deadline is not None or row.mode != "uncertain" or row.deadline_status == "closed":
            return False
        row.application_opens, row.deadline = self.opens, self.deadline
        row.opening_evidence = row.deadline_evidence = self.window
        row.deadline_status = "not_open" if as_of < self.opens else "closed" if as_of > self.deadline else "open"
        row.eligibility = self.eligibility
        row.mode, row.mode_evidence = "in-person", self.on_site
        for field in ("mode", "deadline", "application_opens", "opening_evidence", "eligibility"):
            record_origin(row, field, self.url)
        if self.funding and self.funding_scope and row.funding_available is None:
            row.funding_available = True
            row.funding_scope = self.funding_scope
            row.funding_evidence = self.funding
            record_origin(row, "funding", self.url)
            if self.conditions and self.conditions_url:
                row.evidence_excerpts["funding_scope"] = self.conditions
                row.evidence_sources["funding_scope"] = self.conditions_url
        return True
