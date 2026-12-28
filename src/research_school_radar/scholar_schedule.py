"""An undergraduate research period with a compulsory closing symposium."""
from __future__ import annotations

from dataclasses import replace
import re
from urllib.parse import urlsplit

from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events, _MONTH_NAME, _NAMED_DATE, _safe_parse_date
from .disclosures import disclosed_programme_html
from .edition_links import _usable, registered_single_page
from .models import Page
from .paired_intake import _AMOUNT, _AWARD_CONFLICT
from .parse import is_excluded_programme
from .stipend_terms import WEEKS
from .urls import safe_external_url
from .utils import clean_space


_TITLE = r"Scholars Program(?:me)?"
_DAY = _NAMED_DATE.replace(",?", r"\s*,?")
_OPEN = re.compile(rf"(?:Opening of the application site|Application start): ({_DAY})", re.I)
_CLOSE = re.compile(rf"Deadline for applications(?: and recommendations)?: ({_DAY})", re.I)
_STOP = re.compile(
    r"\b(?:cancelled|canceled|postponed|closed|extended|suspended|withdrawn|tentative|archived?|"
    r"no longer|not accepting|not yet open|fully booked|waiting list|waitlist|"
    r"(?:seats|slots|places|positions) (?:have been |are )?filled|"
    r"remote(?:ly)?|hybrid|virtual(?:ly)?|online(?! application)|tuition|fees?|self[- ]funded|"
    r"charges?|payments?|(?:mandatory|participation|program(?:me)?|registration) costs?|"
    r"no stipend|no funding|no support|unpaid|optional symposium|not guaranteed|only (?:available|for)|"
    r"(?:stipend|housing|funding|support|scholarships?) (?:is |are )?(?:only|not|may|subject to|competitive)|"
    r"(?:limited|restricted|available only) to|stipend (?:is )?(?:unavailable|cancelled|for)|"
    r"(?:company|corporate) internship|semester program(?:me)?|session [12])\b", re.I,
)


def _calendar(rows: list[str], text: str, raw: str) -> dict | None:
    """Only one explicitly labelled whole programme and a nested final meeting."""
    if len(rows) not in (5, 7):
        return None
    opening, deadline = _OPEN.fullmatch(rows[0]), _CLOSE.fullmatch(rows[1])
    if (not opening or not deadline or any(row not in raw for row in rows)
            or len(_OPEN.findall(raw)) != 1 or len(_CLOSE.findall(raw)) != 1):
        return None
    opens, cutoff = map(_safe_parse_date, (opening[1], deadline[1]))
    periods = _date_ranges(text)
    if (not opens or not cutoff or not opens < cutoff or not periods or periods != _date_ranges(raw)
            or any(d != cutoff for d, _ in _all_deadlines(raw))):
        return None
    meeting, finish, subquote = periods[-1]
    if not re.fullmatch(r"[\w -]{1,65}Symposium(?: at [\w -]+)?: " + re.escape(subquote), rows[-1]):
        return None
    if len(rows) == 5:
        if len(periods) != 2:
            return None
        outcome = re.fullmatch(rf"Notification of the results to applicants: ({_MONTH_NAME} 20\d\d)", rows[2])
        start, end, quote = periods[0]
        evidence = rows[3]
        if not re.fullmatch(rf"[\w -]+ {_TITLE} at the [\w -]+: {re.escape(quote)}", evidence):
            return None
    else:
        if len(periods) != 1 or not rows[2].startswith("Earliest offers: "):
            return None
        outcome = re.fullmatch(rf"Final results: by early ({_MONTH_NAME} 20\d\d)", rows[3])
        evidence = " ".join(rows[4:6])
        pair = re.fullmatch(rf"Programme start: ({_DAY}) Programme end: ({_DAY})", evidence, re.I)
        if not pair or evidence not in raw:
            return None
        start, end = map(_safe_parse_date, pair.groups())
    # A result month must fall after the application deadline and before the placement.
    decision = _safe_parse_date("1 " + outcome[1]) if outcome else None
    if (not start or not end or not decision or not cutoff < decision < start < meeting < finish == end
            or not 21 <= (end - start).days < 100 or start.year != end.year
            or cutoff.year != start.year or opens.year < start.year - 1
            or any(y != str(start.year) for row in rows[2:] for y in re.findall(r"\b20\d\d\b", row))):
        return None
    return dict(application_opens=opens, opening_evidence=opening[0], deadline=cutoff, deadline_evidence=deadline[0],
                start_date=start, end_date=end, labelled_period=True, duration_evidence=evidence + " " + rows[-1])


def _residential(text: str, page: Page, host: str, schedule: dict) -> dict | None:
    """Confirm the application portal, research location and costs on the same call."""
    portal = re.findall(rf"\bapplication portal opening on ({_DAY}) and closing on ({_DAY})\.", text, re.I)
    if len(portal) != 1 or list(map(_safe_parse_date, portal[0])) != [schedule["application_opens"], schedule["deadline"]]:
        return None
    credit = re.escape(host)
    summary = re.search(rf"The ([\w-]+ {_TITLE}) at {credit} will provide [^.!?]{{5,120}} "
                        rf"the opportunity to work on supervised research projects during an? ([a-z]+)-week "
                        rf"summer internship in {credit}\.", text)
    eligibility = re.search(r"\bApplicants to the [\w-]+ must 1\) be undergraduate students who: "
                            r".{80,1200}?Applicants must be able to attend the full program, including the symposium "
                            rf"in ([\w -]+), to be held in ({_MONTH_NAME}) 20\d\d\.", text, re.I)
    if (not summary or not eligibility or f"{summary[1]} at the {host}: " not in schedule["duration_evidence"]
            or summary[1] not in page.title
            or f"Symposium at {eligibility[1]}: {eligibility[2]} " not in schedule["duration_evidence"]
            or any(int(y) != schedule["start_date"].year for y in re.findall(r"\b20\d\d\b", eligibility[0]))):
        return None
    weeks = WEEKS.get(summary[2])
    lab = re.findall(r"\bUndertake an? (\d+) weeks intensive research project in one of the participating laboratories\.", text)
    if (not weeks or lab != [str(weeks)] or 7 * weeks >= (schedule["end_date"] - schedule["start_date"]).days + 1):
        return None
    # Keep the housing and stipend offer distinct from a capped, non-local travel reimbursement.
    support = re.search(
        r"Financial support and benefits Accommodation (Scholars will be housed in [^.]{3,85} in "
        r"([A-Z][\w-]{2,35}) \([^.]+\)[^.]*\. Financial support Scholars will receive a total stipend of "
        r"€\s?[1-9]\d{1,4} to cover living expenses\.) (?:In addition, [^.]+\. )?Travel costs "
        r"(Non-local Scholars may claim up to €\s?[1-9]\d{1,4} as travel expenses for their travel to \2\. "
        r"To receive the reimbursement of travel expenses, [^.]+\.) Health Insurance", text,
    )
    if not support or support[0] not in page.text or len(list(_AMOUNT.finditer(page.text))) != 2:
        return None
    return dict(supervised_project_evidence=summary[0], summary=summary[0], eligibility=eligibility[0],
                mode="in-person", mode_evidence=summary[0], location=support[2],
                fee="", fee_eur=None, fee_evidence="",
                funding_available=True, funding_type=["stipend", "accommodation support"],
                funding_evidence=support[1], funding_scope=support[3])


def _placements(text: str, page: Page, host: str, schedule: dict) -> dict | None:
    """A lab preference is not a confirmed campus assignment."""
    window = re.search(rf"The application period for the [\w -]+ {_TITLE} (20\d\d) is now open! "
                       rf"The application period will end ({_DAY}) at ([\d:]+ noon [A-Z]+)\.", text)
    final = re.findall(rf"Deadline for applications \(including reference letters\): ({_DAY}) at ([\d:]+ noon [A-Z]+)\.", text)
    year = schedule["start_date"].year
    if (not window or int(window[1]) != year or len(final) != 1 or window[3] != final[0][1]
            or not _safe_parse_date(window[2]) == _safe_parse_date(final[0][0]) == schedule["deadline"]
            or _AMOUNT.search(page.text) or host not in page.title):
        return None
    summary = re.search(r"\bAt some point in your application, [^.]+ choice of two preferred projects \. "
                        r"This will help the evaluation team to coordinate optimal lab placements\.", text)
    eligibility = re.search(r"\b[\w-]+ Scholars Europe Programme applicants must be undergraduate students: "
                            r".{50,1250}?English \([A-Z]\d minimum\) is required for participation in the programme\.", text)
    if not summary or not eligibility:
        return None
    years = re.findall(r"laboratories will be announcing their availability for the (20\d\d) summer", text)
    if len(years) != 1:
        return None
    conflicts = ["laboratory availability refers to another edition"] if years[0] != str(year) else []
    return dict(supervised_project_evidence=summary[0], summary=summary[0], eligibility=eligibility[0],
                attendance_unconfirmed=True, source_conflicts=conflicts, funding_available=None,
                funding_type=[], funding_evidence="", funding_scope="")


def scholar_schedule(page: Page) -> tuple[Page, dict] | None:
    source = page.source
    if (not registered_single_page(page) or not _usable(page.url)
            or not (name := re.fullmatch(rf"(.+) ([\w-]+) {_TITLE}", source.name))
            or not re.search(rf"\b{re.escape(name[2])} {_TITLE}\b", page.title)
            or _STOP.search(page.text.replace("Apply Online", "")) or _AWARD_CONFLICT.search(page.text)
            or _jsonld_events(page.html)):
        return None
    soup = disclosed_programme_html(page)
    headings = [h for h in soup.select("h2") if clean_space(h.get_text(" ")) in {"Key Application Steps", "Important dates"}]
    if len(headings) != 1 or not (block := headings[0].find_next_sibling()):
        return None
    text = clean_space(soup.get_text(" ")).partition(" Frequently Asked Questions ")[0]
    rows = [clean_space(row.get_text(" ")) for row in block.select("li, tr")]
    if (is_excluded_programme(text) or not (fields := _calendar(rows, text, page.text))
            or any(int(y) != fields["start_date"].year for y in re.findall(r"\b20\d\d\b", page.title + " " + page.url))):
        return None
    # Always link the verified HTTPS instructions. Do not forward a student to an
    # insecure application form or silently upgrade the scheme of a legacy URL.
    label = "application portal" if len(rows) == 5 else "online application form"
    links = {a["href"] for a in soup.select("a[href]") if clean_space(a.get_text(" ")).casefold() == label}
    if len(links) != 1 or not (target := safe_external_url(links.pop())):
        return None
    portal = urlsplit(target)
    domain = urlsplit(page.url).hostname.removeprefix("www.")
    if (portal.username or portal.password or portal.port or not portal.path.strip("/")
            or (len(rows) == 5 and portal.hostname != domain and not portal.hostname.endswith("." + domain))):
        return None
    resolve = _residential if len(rows) == 5 else _placements
    terms = resolve(text, page, name[1], fields)
    if not terms:
        return None
    fields.update(terms, title=source.name, organizer=name[1], programme_confirmed=True, registered_cohort=True)
    if any(q not in page.text or q not in text for k, q in fields.items() if k.endswith("_evidence") or k == "eligibility"):
        return None
    return replace(page, text=text), fields
