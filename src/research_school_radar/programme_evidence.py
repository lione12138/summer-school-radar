"""Join explicitly registered evidence pages for one dated programme edition.

The registry, not a shared host or fuzzy title, authorizes this join. Each
field retains its real source URL for the final evidence audit.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from dataclasses import replace
import re

from .date_extraction import _safe_parse_date
from .extract import _deadline_status_from_text, extract_candidate
from .models import Candidate, Page
from .partner_award import partner_award
from .run_date import current_date
from .seasonal_adapters import seasonal_body
from .topic_taxonomy import classify_topics


ROLE_FIELDS = {
    "venue": ("location", "mode", "mode_evidence"),
    "programme": ("start_date", "end_date", "duration_days", "duration_evidence", "sessions"),
    "application": ("deadline", "deadline_status", "deadline_evidence", "mode", "mode_evidence",
                    "eligibility", "target_level", "application_link", "application_opens", "opening_evidence"),
    "support": ("funding_available", "funding_type", "funding_evidence", "funding_scope"),
    "fees": ("fee", "fee_eur", "fee_evidence", "funding_available", "funding_type",
             "funding_evidence", "funding_scope"),
}


def extract_with_programme_evidence(pages: list[Page], profile: dict) -> list[Candidate]:
    output = []
    grouped = defaultdict(list)
    for page in pages:
        if page.source.programme_key:
            grouped[page.source.programme_key].append(page)
        elif candidate := extract_candidate(page, profile):
            output.append(candidate)
    for key, group in grouped.items():
        # Non-registered linked pages are not evidence for this programme.
        roots = [p for p in group if p.url not in p.source.evidence_urls.values()
                 and not p.source.notes.startswith("Linked from ")]
        if len(roots) != 1:
            continue
        root = roots[0]
        primary = extract_candidate(root, profile)
        if primary is None:
            continue
        if primary.start_date is not None:
            edition = primary.start_date.year
        else:
            # Flexible research placements publish a cohort year and duration,
            # rather than one shared arrival day. Preserve that explicit edition
            # without fabricating dates or joining ambiguous/undated records.
            years = set(re.findall(r"\b20\d{2}\b", primary.title))
            if primary.type != "summer_research_programme" or len(years) != 1 or not primary.duration_days:
                continue
            edition = int(next(iter(years)))
        primary.programme_key = key
        primary.identity_key = f"{key}:{edition}"
        primary.evidence_sources = {field: root.url for fields in ROLE_FIELDS.values() for field in fields
                                    if getattr(primary, field) not in (None, "", "uncertain", [])}
        by_url = {p.url: p for p in group}
        application = by_url.get(root.source.evidence_urls.get("application"))
        if award := partner_award(primary, root, application, profile):
            output.append(award)
            continue
        if " Tutorial " in primary.title and set(root.source.evidence_urls) == {"venue", "application"}:
            from .practical_tutorial import tutorial_evidence
            venue = by_url.get(root.source.evidence_urls["venue"])
            if application and venue and (terms := tutorial_evidence(primary, application, venue)):
                address, quote, cutoff = terms
                _copy_role(primary, "venue", venue.url, {"location": address})
                primary.evidence_excerpts["location"] = quote
                _copy_role(primary, "application", application.url, {
                    "deadline": primary.deadline, "deadline_evidence": cutoff, "application_link": application.url,
                })
            else:
                primary.source_conflicts.append("Unconfirmed tutorial application or venue.")
            output.append(primary)
            continue
        for role, url in root.source.evidence_urls.items():
            page = by_url.get(url)
            if role not in ROLE_FIELDS or page is None:
                continue
            page = seasonal_body(page)
            # Validate and read the same text. Copyright years and footer
            # links must not supply either a cohort or an offer.
            page = replace(page, text=_body_text(page.text))
            if not _same_edition(page, edition):
                continue
            # A standalone salary or application notice need not describe a
            # second complete event. It still needs the same edition and role.
            if primary.flexible_research_dates and role in {"application", "support"}:
                values = _cohort_notice(page, role, edition)
                _copy_role(primary, role, page.url, values)
                continue
            donor = extract_candidate(page, profile)
            if donor is None:
                continue
            if donor.start_date and donor.start_date != primary.start_date:
                continue
            if donor.end_date and primary.end_date and donor.end_date != primary.end_date:
                continue
            if donor.deadline and primary.start_date and donor.deadline > primary.start_date:
                continue
            values = {field: getattr(donor, field) for field in ROLE_FIELDS[role]}
            if role == "fees" and donor.fee:
                values["fee_evidence"] = donor.fee_evidence or donor.fee
            _copy_role(primary, role, page.url, values)
            if role in {"programme", "application"}:
                evidence = {**primary.topic_evidence, **donor.topic_evidence}
                classification = classify_topics(primary.title, ' '.join(evidence.values()), profile.get('preferred_topics', []))
                primary.primary_topics = classification.primary
                primary.secondary_topics = classification.secondary
                primary.topic_evidence = classification.evidence
                primary.topic_keywords = classification.primary + classification.secondary
        output.append(primary)
    return output


def _copy_role(primary: Candidate, role: str, url: str, values: dict) -> None:
    for field in ROLE_FIELDS[role]:
        value = values.get(field)
        if value not in (None, "", "uncertain", []):
            setattr(primary, field, deepcopy(value))
            primary.evidence_sources[field] = url


def _cohort_notice(page: Page, role: str, edition: int) -> dict:
    if role == "support":
        # A positive statement must start a sentence or answer a question.
        # This excludes e.g. "No longer provided: a monthly salary ...".
        salary = re.search(
            r"(?:^|[?.!]\s+)(A monthly salary, which is enough to cover your daily expenses in [\w-]+)"
            r"(?=$|[.!?]|\s+Support\b)",
            page.text, re.I)
        if not salary:
            return {}
        return {"funding_available": True, "funding_type": ["salary"],
                "funding_evidence": salary[1], "funding_scope": salary[1]}

    day = r"(\d{1,2} [a-z]+ 20\d{2})"
    periods = list(re.finditer(rf"application period starts {day} and ends on {day}", page.text, re.I))
    if len(periods) != 1:
        return {}
    period = periods[0]
    opens, deadline = map(_safe_parse_date, period.groups())
    if not opens or not deadline or opens > deadline or deadline.year != edition or opens.year < edition - 1:
        return {}
    status = _deadline_status_from_text(page.text, deadline)
    if status == "open" and current_date() < opens:
        status = "not_open"
    return {"application_opens": opens, "deadline": deadline, "deadline_status": status,
            "deadline_evidence": period[0], "opening_evidence": period[0], "application_link": page.url}


def _body_text(text: str) -> str:
    return re.split(r"In order to give you a better service|All Rights Reserved|Copyright|©",
                    text, maxsplit=1, flags=re.I)[0].strip()


def _same_edition(page: Page, year: int) -> bool:
    if not re.search(rf"\b{year}\b", page.text):
        return False
    title_years = set(re.findall(r"\b20\d{2}\b", page.title + ' ' + page.url))
    if title_years and title_years != {str(year)}:
        return False
    label = r"(?:edition|(?:summer|winter|spring|autumn) (?:school|(?:student |research )?program(?:me)?))"
    edition_years = set(re.findall(rf"\b{label}\s+(20\d{{2}})\b", page.text, re.I))
    # Flattening adjacent table cells can produce "20 December 2026 Winter
    # School 18 to 29 January 2027". The first year belongs to the deadline.
    month = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
    preceding_date = re.compile(rf"\b(?:\d{{1,2}}\s+{month}|{month}\s+\d{{1,2}},?)\s+$", re.I)
    for match in re.finditer(rf"\b(20\d{{2}})\s+{label}\b", page.text, re.I):
        if not preceding_date.search(page.text[max(0, match.start() - 28):match.start()]):
            edition_years.add(match[1])
    return not edition_years or edition_years == {str(year)}
