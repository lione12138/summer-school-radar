from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .run_date import current_date


@dataclass(slots=True)
class Source:
    name: str
    url: str
    layer: str
    region: str
    source_type: str
    keywords: list[str] = field(default_factory=list)
    notes: str = ""
    enabled: bool = True
    blocked_link_domains: list[str] = field(default_factory=list)
    render: bool = False
    collector: str = ""
    programme_key: str = ""
    evidence_urls: dict[str, str] = field(default_factory=dict)
    tls_trust: str = "default"
    registry_id: str = ""
    follow_links: bool = True
    monthly_on_403: bool = False
    # Operational history only. Keep source_id stable for collectors and audits.
    health_id: str = ""

    @property
    def source_id(self) -> str:
        return self.registry_id or self.collector or self.url


@dataclass(slots=True)
class Page:
    url: str
    title: str
    text: str
    html: str
    source: Source
    fetched_at: date
    stale_if_error: bool = False
    # Discovery catalogues retain only (URL, normalized name, edition year).
    catalogue_links: tuple[tuple[str, str, int], ...] = ()


@dataclass(frozen=True, slots=True)
class ProgrammeSession:
    """One selectable teaching block inside a multi-session programme."""

    name: str
    start_date: date
    end_date: date
    application_deadline: date | None = None

    @property
    def duration_days(self) -> int:
        return (self.end_date - self.start_date).days + 1


@dataclass(slots=True)
class Candidate:
    title: str
    type: str
    organizer: str
    source_layer: str
    region_priority: str
    location: str
    mode: str
    start_date: date | None
    end_date: date | None
    duration_days: int | None
    deadline: date | None
    deadline_status: str
    funding_available: bool | None
    funding_type: list[str]
    funding_evidence: str
    topic_keywords: list[str]
    eligibility: str
    target_level: str
    fee: str
    fee_eur: float | None
    application_link: str
    source_url: str
    summary: str
    recommendation_reason: str
    risk_points: str
    sessions: list[ProgrammeSession] = field(default_factory=list)
    # Stable opportunity identity supplied by structured collectors. This is
    # deliberately separate from source/application URLs: one catalogue page
    # can describe many distinct opportunities.
    application_opens: date | None = None
    opening_evidence: str = ""
    flexible_research_dates: bool = False
    identity_key: str = ""
    discovery_verified: bool = False
    # Stable recurring-programme identity. One programme can have multiple
    # dated editions; collectors/overrides may provide this explicitly, while
    # the site catalogue derives a conservative fallback when it is absent.
    programme_key: str = ""
    evidence_sources: dict[str, str] = field(default_factory=dict)
    # Literal contradictory official facts; retained through advisory copies
    # and snapshot refreshes so AI cannot silently resolve an ambiguous edition.
    source_conflicts: list[str] = field(default_factory=list)
    # A non-numeric benefit can be precise even when no single currency amount
    # applies, e.g. a scholarship that covers each selected participant's
    # applicable registration fee.
    funding_scope: str = ""
    financial_note_zh: str = ""
    financial_access_status: str = "unresolved"
    failed_hard_conditions: list[str] = field(default_factory=list)
    # Recommendation conditions are stricter than safe public-listing
    # conditions. A transparent self-funded school may appear in the directory
    # without being labelled as a funded/low-fee Summa recommendation.
    failed_recommendation_conditions: list[str] = field(default_factory=list)
    score: float = 0.0
    score_explanation: list[str] = field(default_factory=list)
    first_seen: date | None = None
    # Supporting source text for the high-risk fields, and a transparent
    # heuristic confidence (fraction of core fields that were resolved).
    deadline_evidence: str = ""
    duration_evidence: str = ""
    fee_evidence: str = ""
    mode_evidence: str = ""
    extraction_confidence: float = 0.0
    # Build-time Chinese translations. The English source fields remain the
    # canonical evidence; these fields are presentation-only and may be filled
    # from the translation cache or an optional translation provider.
    title_zh: str = ""
    organizer_zh: str = ""
    organizer_zh_curated: bool = False
    location_zh: str = ""
    summary_zh: str = ""
    eligibility_zh: str = ""
    recommendation_reason_zh: str = ""
    risk_points_zh: str = ""
    primary_topics: list[str] = field(default_factory=list)
    secondary_topics: list[str] = field(default_factory=list)
    topic_evidence: dict[str, str] = field(default_factory=dict)
    # Edition-scoped, source-checked editorial detail; separate from card summary.
    detail_sections: list[dict[str, str]] = field(default_factory=list)
    # Set by the current editorial overrides only, never by a snapshot or a model.
    reviewed_form: tuple[str, str] | None = field(default=None, repr=False)
    reviewed_call: tuple[str, list[dict[str, str]]] | None = field(default=None, repr=False)
    # Attribution is independent of a linked page URL or the identity of an edition.
    registry_id: str = ""
    # Additional literal evidence for fields with a second, distinct citation.
    evidence_excerpts: dict[str, str] = field(default_factory=dict)

    @property
    def is_new(self) -> bool:
        """First observed in the latest (today's) scan — not on any earlier day."""
        return self.first_seen == current_date(date.today)

    @property
    def is_past(self) -> bool:
        """No longer applicable: applications are closed, the deadline has passed,
        or the event itself has already started."""
        today = current_date(date.today)
        event_start = self.status_reference_start
        if event_start is not None and event_start <= today:
            return True
        if self.deadline_status in {"closed", "not_open"}:
            return True
        if self.deadline is not None:
            return self.deadline < today
        return False

    @property
    def status_reference_start(self) -> date | None:
        """Start used when no explicit deadline exists.

        A multi-session programme remains relevant while at least one selectable
        session has not started; using the outer programme start would close it
        as soon as the first optional block begins.
        """
        if self.sessions:
            return max(session.start_date for session in self.sessions)
        return self.start_date or self.end_date

    @property
    def fully_qualified(self) -> bool:
        return not self.failed_hard_conditions and not self.failed_recommendation_conditions

    @property
    def is_online_only(self) -> bool:
        """Fully virtual — never surfaced, since the radar is for in-person events."""
        if self.mode == "online":
            return True
        return self.location.strip().lower() in {"online", "virtual"}

    @property
    def financial_summary(self) -> str:
        from .stipend_terms import stipend_terms
        from .financial_normalization import (
            board_and_travel_bursary, cohort_support, includes_lunch_and_excursions, limited_fee_discounts, paid_room_and_board,
            participant_travel_costs, registration_only_free, residential_summary, stipend_and_travel_cap, student_exemption,
            free_course, student_prices,
        )
        if award := stipend_terms(self):
            return award.en
        if support := residential_summary(self):
            return support[0]
        if student_exemption(self):
            return f"{self.fee} · Other rates not stated"
        if support := cohort_support(self):
            kind, value = support
            if kind == "partner":
                return self.funding_scope
            travel = " · Travel support available" if kind == "residential_travel" else ""
            return f"{value} stipend · Free campus housing · Weekly food allowance{travel}"
        if rates := student_prices(self):
            return rates[0]
        if limited_fee_discounts(self):
            return f"{self.fee} · A limited number of participants may receive a fee discount"
        if bursary := board_and_travel_bursary(self):
            group, sponsor = bursary
            award = f"{sponsor} travel bursaries".strip()
            return (
                "No participation fee · Accommodation and meals provided · Participants pay for travel · "
                f"Students from {group} countries may qualify for {award}"
            )
        if participant_travel_costs(self):
            included = " · Lunch and excursions included" if includes_lunch_and_excursions(self) else ""
            return f"No participation fee{included} · Travel and accommodation at your expense"
        if free_course(self):
            return "No course fee · Check travel and accommodation separately"
        if registration_only_free(self):
            return 'Registration: free · Accommodation, meals and travel support: not stated'
        package = paid_room_and_board(self)
        if package == "lodging_charge":
            return f"{self.fee} for lodging and meals"
        if package == "included_except_weekends":
            rates = self.fee.replace("per participant for one session ", "for one session, ").replace(
                "per participant for both sessions", "for both sessions per person",
            )
            return f"{rates} · Accommodation and meals included except on weekends"
        if package == "included":
            return f"{self.fee} · Accommodation and meals included · Travel to the school at your expense"
        # Preserve the official currency, tiers and conditions even when an
        # award is advertised. Never substitute an award amount for the fee.
        if (self.fee and self.funding_available is True and self.fee_eur != 0
                and self.funding_scope != "registration fee covered"
                and not self.funding_scope.startswith("Fee GBP 0 for STFC")):
            from .financial_normalization import financial_terms
            terms = financial_terms(self)
            scope = self.funding_scope or ", ".join(self.funding_type) or "Support advertised"
            if terms.support_status == "conditional" and not self.funding_scope:
                scope += " (conditional; not guaranteed)"
            return f"{self.fee} · {scope} · Apply on official page"
        if self.funding_available is not True and self.fee and any(word in self.fee.lower() for word in ('confirmed', 'includes', 'included', 'no additional')):
            return f"{self.fee} · Apply on official page"
        if self.funding_available is True:
            stipend, travel_cap = stipend_and_travel_cap(self)
            if travel_cap:
                return f"{stipend} stipend · Travel up to {travel_cap} · Campus housing provided"
            if stipend:
                if "may not qualify for on-campus housing" not in self.funding_scope:
                    return f"{stipend} stipend" + (f" · {self.funding_scope}" if self.funding_scope else "")
                return f"{stipend} stipend plus travel, housing and meal allowances · {self.funding_scope}"
            if self.funding_scope == "registration fee covered":
                if self.fee:
                    return (
                        "Registration-fee scholarship for selected participants · "
                        f"otherwise {self.fee} · Apply on official page"
                    )
                return "Registration-fee scholarship for selected participants · fee otherwise not stated"
            from .application_pay import payment_note
            if (not self.funding_scope or self.funding_scope == self.funding_evidence) and (pay := payment_note(self)):
                return pay[0]
            if self.funding_scope:
                if self.fee and self.fee_eur not in {None, 0}:
                    return f"{self.funding_scope} · otherwise {self.fee} · Apply on official page"
                fee = "Fee EUR 0" if self.fee_eur == 0 else "Fee not stated"
                return f"{fee} · {self.funding_scope}"
            funding_label = ", ".join(self.funding_type) or "Funding available"
            # A bare currency token may be a cap, a rate, an expense or one of
            # several eligibility tracks. It cannot stand in for the offer.
            amount_text = "Check award terms" if _money_amounts(self.funding_evidence) else "amount not stated"
            return f"{funding_label} · {amount_text} · Apply on official page"
        if self.fee_eur is not None:
            if self.fee_eur == 0:
                return "Fee EUR 0 · Apply on official page"
            if self.has_tiered_fee:
                return f"{self.fee} · Apply on official page"
            if "excl. vat" in self.fee.lower() or "excluding vat" in self.fee.lower():
                return f"Fee EUR {self.fee_eur:.0f} excl. VAT · Apply on official page"
            return f"Fee about EUR {self.fee_eur:.0f} · Apply on official page"
        return "Funding or fee not stated"

    @property
    def has_tiered_fee(self) -> bool:
        """Whether the official fee text carries multiple participant prices."""
        return len(_money_amounts(self.fee)) >= 2


def _money_amounts(value: str) -> list[str]:
    return re.findall(
        r"(?:(?:EUR|USD|GBP|CHF|CNY|RMB|JPY|INR|KRW|SGD|AUD|CAD)\s?\d[\d,.]*|[€$£]\s?\d[\d,.]*)",
        value,
        flags=re.IGNORECASE,
    )
