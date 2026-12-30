"""Join explicitly registered evidence pages for one dated programme edition.

The registry, not a shared host or fuzzy title, authorizes this join. Each
field retains its real source URL for the final evidence audit.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from dataclasses import replace
import re
from urllib.parse import urlsplit

from .date_extraction import _all_deadlines, _date_ranges, _safe_parse_date
from .edition_links import _links, _usable, visible_programme_html
from .evidence import evidence_url, verified_eligibility_parts
from .application_documents import attach_document_requirements
from .applicant_evidence import attach_applicant_conditions
from .extract import _deadline_status_from_text, extract_candidate
from .models import Candidate, Page
from .partner_award import partner_award
from .run_date import current_date
from .seasonal_adapters import seasonal_body
from .topic_taxonomy import classify_topics
from .utils import clean_space


ROLE_FIELDS = {
    "venue": ("location", "mode", "mode_evidence"),
    "programme": ("start_date", "end_date", "duration_days", "duration_evidence", "sessions"),
    "application": ("deadline", "deadline_status", "deadline_evidence", "mode", "mode_evidence",
                    "eligibility", "target_level", "application_link", "application_opens", "opening_evidence"),
    "support": ("funding_available", "funding_type", "funding_evidence", "funding_scope"),
    "fees": ("fee", "fee_eur", "fee_evidence", "funding_available", "funding_type",
             "funding_evidence", "funding_scope"),
}


def _documented_intake(root: Page, pages: dict[str, Page], primary: Candidate | None,
                       reasons: list[str], profile: dict) -> Candidate | None:
    """Recover a sparse call only as one complete, registered set of documents."""
    source = root.source
    roles = source.evidence_urls
    if (not roles or source.follow_links or not source.health_id
            or source.source_type != "research_training_provider"
            or len(pages) != 1 + len(roles) or set(pages) != {root.url, *roles.values()}):
        return None
    for page in pages.values():
        owner = page.source
        if (page.stale_if_error or not page.html or not _usable(page.url) or page.url != owner.url
                or not owner.enabled or owner.layer != "1" or owner.source_id != source.source_id
                or owner.programme_key != source.programme_key or urlsplit(page.url).netloc != urlsplit(root.url).netloc):
            return None
    details = pages.get(roles.get("programme"))
    application = pages.get(roles.get("application"))
    support = pages.get(roles.get("support"))
    if primary and set(roles) == {"application"} and "F2F" in root.text:
        from .hybrid_application import hybrid_application
        row = hybrid_application(root, application, primary)
    elif (primary and set(roles) == {"application"} and not primary.deadline
          and "Application for registration deadline" in root.text):
        from .school_timetable import registration_calendar
        row = registration_calendar(root, application, primary)
    elif primary and primary.type == "summer school" and set(roles) == {"application", "programme"}:
        from .school_timetable import school_timetable
        row = school_timetable(root, application, details, primary)
    elif (set(roles) in ({"application", "programme"}, {"application", "programme", "support"})
          and "FAQ" in details.text and "summer" in root.title.lower()
          and re.search(r"\b(?:accepting applications through|deadline for submitting the applications is)\b",
                        application.text, re.I)
          and (reasons in (["research_cohort_unconfirmed"], ["programme_type_unconfirmed"])
               or (primary and primary.type == "summer_research_programme" and not primary.deadline
                   and not primary.source_conflicts and not primary.sessions and primary.mode == "uncertain"
                   and not primary.fee and primary.fee_eur is None and primary.funding_available is None))):
        from .student_documents import student_intake
        row = student_intake(root, application, details, support, profile)
    elif primary is not None:
        if (set(roles) != {"programme"} or primary.type != "summer_research_programme"
                or primary.start_date or primary.end_date or primary.duration_days or not primary.deadline):
            return None
        from .research_stay import research_stay
        row = research_stay(root, details, primary, profile)
    elif reasons == ["multiple_periods"] and set(roles) == {"programme"}:
        from .linked_edition import current_edition
        row = current_edition(root, details, profile)
    elif (reasons in (["missing_schedule_and_deadline"], ["programme_type_unconfirmed"])
          and set(roles) == {"application", "programme"} and root.source.name.endswith(" Fellowship")):
        from .fellowship_documents import fellowship_documents
        row = fellowship_documents(root, application, details, profile)
    elif (reasons == ["programme_type_unconfirmed"] and set(roles) == {"application", "programme"}
          and "Summer Internship Program in " in root.title):
        from .cohort_documents import campus_internship
        row = campus_internship(root, application, details, profile)
    elif reasons == ["missing_schedule_and_deadline"] and set(roles) == {"application"}:
        from .linked_placement import fellowship_application
        row = fellowship_application(root, application, profile)
    elif reasons == ["research_cohort_unconfirmed"] and set(roles) == {"application", "programme", "support"}:
        from .placement_faq import placement_faq
        row = placement_faq(root, application, details, support, profile)
    elif reasons not in (["programme_type_unconfirmed"], ["missing_schedule_and_deadline"]):
        return None
    elif set(roles) == {"application", "programme", "support"}:
        from .scholar_documents import scholar_documents
        row = scholar_documents(root, application, details, profile, support)
    elif set(roles) in ({"programme"}, {"application", "support"}):
        from .reu_documents import reu_documents
        row = reu_documents(root, application, details or support, profile)
    else:
        return None
    if not row or not row.deadline or not row.duration_days or row.source_url != root.url:
        return None
    for field in ("duration_evidence", "deadline_evidence", "mode_evidence", "opening_evidence",
                  "fee_evidence", "funding_evidence", "funding_scope", "eligibility"):
        quote = getattr(row, field)
        page = pages.get(evidence_url(row, field))
        if field == "eligibility" and "\n\n" in quote and row.evidence_excerpts.get("eligibility"):
            if not page or not verified_eligibility_parts(row, page):
                return None
        elif quote and (not page or quote not in page.text):
            return None
    if row.start_date:
        edition = row.start_date.year
    elif row.flexible_research_dates and len(years := set(re.findall(r"\b20\d\d\b", row.title))) == 1:
        edition = int(next(iter(years)))
    else:
        return None
    row.programme_key = source.programme_key
    row.identity_key = f"{source.programme_key}:{edition}"
    return row


def extract_with_programme_evidence(pages: list[Page], profile: dict,
                                    skips: dict[str, list[str]] | None = None) -> list[Candidate]:
    output = []
    grouped = defaultdict(list)
    for page in pages:
        if page.source.programme_key:
            grouped[page.source.programme_key].append(page)
        elif candidate := extract_candidate(page, profile, skips=skips):
            output.append(candidate)
    for key, group in grouped.items():
        # Non-registered linked pages are not evidence for this programme.
        roots = [p for p in group if p.url not in p.source.evidence_urls.values()
                 and not p.source.notes.startswith("Linked from ")]
        if len(roots) != 1:
            if skips is not None:
                for name in {p.source.name for p in group}:
                    skips.setdefault(name, []).append("ambiguous_programme_root")
            continue
        root = roots[0]
        # Checklist documents can neither establish an intake nor amend its
        # dates or funding. Keep their original pages for the post-assembly pass.
        extras = {"materials", "eligibility"} & root.source.evidence_urls.keys()
        if extras:
            roles = {key: url for key, url in root.source.evidence_urls.items() if key not in extras}
            optional = set(root.source.evidence_urls.values()) - set(roles.values()) - {root.url}
            root = replace(root, source=replace(root.source, evidence_urls=roles))
            group = [p for p in group if p.url not in optional]
        by_url = {p.url: p for p in group}
        by_url[root.url] = root
        application = by_url.get(root.source.evidence_urls.get("application"))
        root_skips = {}
        primary = extract_candidate(root, profile, skips=root_skips)
        if root.source.evidence_urls and len(group) == len(by_url):
            intake = _documented_intake(root, by_url, primary, root_skips.get(root.source.name, []), profile)
            if intake:
                output.append(intake)
                continue
        if (primary is None and root_skips.get(root.source.name) == ["programme_type_unconfirmed"]
                and application and len(by_url) == len(group)):
            roles = set(root.source.evidence_urls)
            if len(group) == 2 and roles == {"application"}:
                from .paired_intake import paired_intake
                primary = paired_intake(root, application, profile)
            elif (len(group) == 3 and roles == {"application", "programme"}
                  and (details := by_url.get(root.source.evidence_urls["programme"]))):
                from .cohort_documents import linked_intake
                primary = linked_intake(root, application, details, profile)
            if primary and primary.start_date:
                primary.programme_key = key
                primary.identity_key = f"{key}:{primary.start_date.year}"
                output.append(primary)
                continue
        if primary is None:
            if skips is not None:
                for name, reasons in root_skips.items():
                    skips.setdefault(name, []).extend(reasons)
            continue
        if primary.start_date is not None:
            edition = primary.start_date.year
        else:
            # Flexible research placements publish a cohort year and duration,
            # rather than one shared arrival day. Preserve that explicit edition
            # without fabricating dates or joining ambiguous/undated records.
            years = set(re.findall(r"\b20\d{2}\b", primary.title))
            if primary.type != "summer_research_programme" or len(years) != 1 or not primary.duration_days:
                if skips is not None:
                    skips.setdefault(root.source.name, []).append("edition_unconfirmed")
                continue
            edition = int(next(iter(years)))
        primary.programme_key = key
        primary.identity_key = f"{key}:{edition}"
        if (set(root.source.evidence_urls) == {"application"}
                and "either face-to-face (F2F) or online participation" in root.text):
            # A generic form donor cannot establish that the physical track
            # accepts applications or that its benefits extend to remote users.
            primary.source_conflicts.append("Unverified on-site application or attendance terms.")
            output.append(primary)
            continue
        # Root excerpts (including the materials list) are not model attributes.
        # Preserve their verified origins when attributing the regular fields.
        primary.evidence_sources.update({
            field: root.url for fields in ROLE_FIELDS.values() for field in fields
            if getattr(primary, field) not in (None, "", "uncertain", [])
        })
        if (primary.type == "summer_research_programme" and not primary.flexible_research_dates
                and not primary.deadline and set(root.source.evidence_urls) == {"application", "programme"}):
            details = by_url.get(root.source.evidence_urls["programme"])
            if application and details and (terms := _paired_call(primary, root, application, details)):
                cutoff, quote, audience = terms
                _copy_role(primary, "application", application.url, {
                    "deadline": cutoff, "deadline_evidence": quote, "deadline_status": "open",
                    "application_link": application.url,
                })
                _copy_role(primary, "application", details.url, {"eligibility": audience})
            else:
                primary.source_conflicts.append("Unconfirmed programme and application instructions.")
            output.append(primary)
            continue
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
    for row in output:
        if row.programme_key in grouped and row.source_layer == "1":
            attach_document_requirements(row, grouped[row.programme_key])
            attach_applicant_conditions(row, grouped[row.programme_key])
    return output


def _paired_call(primary: Candidate, root: Page, application: Page, details: Page):
    """A sparse application and a separate eligibility page need the same dated call."""
    if (not primary.start_date or not primary.end_date or primary.sessions or primary.source_conflicts
            or primary.deadline_status in {"closed", "not_open"} or primary.eligibility
            or len({root.url, application.url, details.url}) != 3):
        return None
    year = primary.start_date.year
    bodies = []
    for page in (root, application, details):
        if (page.stale_if_error or not _usable(page.url)
                or page.source.programme_key != root.source.programme_key):
            return None
        soup = visible_programme_html(page, keep_navigation=True)
        targets = {url for url, _ in _links(page, soup=soup)}
        # Reciprocal navigation ties both registered documents to this edition.
        if not ({root.url, application.url, details.url} - {page.url}).issubset(targets):
            return None
        articles = soup.select("main")
        if len(articles) != 1:
            return None
        text = clean_space(articles[0].get_text(" "))
        if (text not in page.text or set(re.findall(r"\b20\d{2}\b", text)) != {str(year)}
                or not _same_edition(replace(page, text=text), year)
                or re.search(r"\b(?:cancelled|canceled|closed|postponed|withdrawn|sold out)\b", text, re.I)):
            return None
        bodies.append(text)
    home, call, programme = bodies
    periods = _date_ranges(home)
    opens = re.compile(rf"\bapplications are (?:now )?open for summer {year}\b", re.I)
    if (len(periods) != 1 or periods[0][:2] != (primary.start_date, primary.end_date)
            or not opens.search(home) or not opens.search(call)
            or _date_ranges(call) or _date_ranges(programme)):
        return None
    cutoffs = _all_deadlines(call, primary.start_date)
    if len(cutoffs) != 1:
        return None
    cutoff, quote = cutoffs[0]
    if (not re.match(r"^application deadline\b", quote, re.I) or str(year) not in quote
            or cutoff > primary.start_date
            or any(_deadline_status_from_text(t, cutoff) != "open" for t in bodies)):
        return None
    # A lengthy enrolment label can fall outside the short date-parser window.
    corroboration = re.findall(
        rf"\bapplication deadline for enroll?ment in the Summer {year} [\w -]{{2,45}} is "
        rf"([A-Za-z]+ \d{{1,2}}, {year})\b", programme, re.I,
    )
    audience = re.findall(r"\bEligibility (All student participants in [^?]{25,690}?) Application Materials\b",
                          programme, re.I)
    if (len(corroboration) != 1 or _safe_parse_date(corroboration[0]) != cutoff
            or any(d != cutoff for d, _ in _all_deadlines(programme, primary.start_date))
            or len(audience) != 1 or " must:" not in audience[0]):
        return None
    return cutoff, quote, audience[0]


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
