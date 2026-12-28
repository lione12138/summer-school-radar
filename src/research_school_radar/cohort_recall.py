"""Corroborate an undergraduate research call with separate student and administrative deadlines."""
from __future__ import annotations

from datetime import date, timedelta
import re

from .cohort_intake import student_intake
from .date_extraction import _all_deadlines, _date_ranges, _NAMED_DATE, _safe_parse_date
from .edition_links import visible_programme_html
from .models import Page
from .programme_scope import is_summer_research
from .utils import clean_space


_CONFLICT = re.compile(
    r"\b(?:closed|cancell?ed|postponed|withdrawn|tentative|semester|flexible dates|remote(?:ly)?|"
    r"virtual(?:ly)?|online|hybrid|corporate|company|industry internships?|high[- ]school|secondary[- ]school|"
    r"job openings?|(?:PhD|doctoral) (?:positions?|studentships?)|unpaid|stipends? (?:are |is )?(?:not|unavailable)|"
    r"subject to funding|only (?:eligible|selected)|funding (?:is )?(?:conditional|limited|unavailable)|"
    r"not (?:accepting|guaranteed|available)|no longer|applications? (?:have )?ended)\b", re.I,
)


def _student_cutoff(text: str, start: date) -> tuple[date, str] | None:
    """Leave a decision or receipt-of-letters milestone attached to its own role."""
    deadlines = _all_deadlines(text, start)
    # The closing day can omit the year if a dated review starts the next day.
    # An offer acceptance later in the season cannot extend that deadline.
    close = list(re.finditer(r"\bApplications will close on ([A-Z][a-z]+ \d{1,2}(?:st|nd|rd|th)?) "
                             r"at (?:1[0-2]|0?[1-9]):[0-5]\d(?:am|pm) [A-Za-z ]{2,32}\.", text))
    reviews = list(re.finditer(rf"\bThe application review will begin on ({_NAMED_DATE})\b", text, re.I))
    if close or reviews:
        if (len(close) != 1 or len(reviews) != 1
                or re.search(r"\b(?:housing|travel|faculty|mentor|funding|scholarship) $",
                             text[max(0, close[0].start()-25):close[0].start()], re.I)):
            return None
        review = _safe_parse_date(reviews[0][1])
        if not review or review.year != start.year or review >= start:
            return None
        cutoff = _safe_parse_date(f"{close[0][1]}, {review.year}")
        if (not cutoff or cutoff + timedelta(days=1) != review
                or not re.search(r"\bApplications for the next REU program(?:me)? cycle are now open\.", text)
                or not re.search(rf"\b(?:summer {start.year} program(?:me)? dates|projects for {start.year})\b", text, re.I)
                or any(not (review < d < start and "Acceptance " + label in text) for d, label in deadlines)):
            return None
        return cutoff, f"{close[0][0]} … {reviews[0][0]}"
    # Only the explicitly dated student call is actionable. Require the
    # letter heading and its own dated submission instruction on this page.
    call = re.findall(rf"\bSummer {start.year} [A-Z]{{2,16}} Deadline: {_NAMED_DATE}\b", text)
    if len(call) != 1 or len(deadlines) != 2 or "Letter of Recommendation" not in text:
        return None
    (cutoff, label), (reference, other) = sorted(deadlines)
    if (not call[0].endswith(label) or not other.lower().startswith("deadline for letter submission is ")
            or not (cutoff < reference < start and cutoff.year == start.year)):
        return None
    return cutoff, call[0]


def _faculty_projects(soup, text: str, start: date, span: str) -> dict:
    """Students work on assigned research at a named campus. Verify the undergraduate requirement separately."""
    campus = re.search(
        rf"\bThis year['’]s program(?:me)? will run from {re.escape(span)} on the (?:main )?"
        r"[A-Z]{2,10} campus in ([A-Z][\w'-]+(?: [A-Z][\w'-]+){0,2}, [A-Z]{2})\.", text,
    )
    if not campus or not re.search(
        r"\b(?<!no )(?<!former )students will work on (?:specific )?research projects "
        r"alongside graduate students and faculty\b", text, re.I,
    ):
        return {}
    criteria = re.findall(
        rf"\bProgram(?:me)? Requirements (Cumulative GPA [^?!]{{4,110}} Enrollment in an accredited college "
        rf"or university as an undergraduate in Fall {start.year}[^?!]{{0,80}}?) Application Components\b", text,
    )
    titles = [clean_space(h.get_text(" ")) for h in soup.select("h1")]
    if len(criteria) != 1 or len(titles) != 1 or not re.fullmatch(r"REU: [^.!?]{4,120}", titles[0]):
        return {}
    result = dict(title=titles[0], location=campus[1], mode="in-person", mode_evidence=campus[0], eligibility=criteria[0])
    links = {a["href"] for a in soup.select("a[href]") if re.fullmatch(
        r"https://etap\.nsf\.gov/award/\d+/opportunity/\d+/?", a["href"],
    )}
    if len(links) == 1 and any(
        a["href"] in links and clean_space(a.get_text(" ")).casefold() == "submit your application via the nsf etap tool"
        for a in soup.select("a[href]")
    ):
        result["application_link"] = links.pop()
    award = re.search(r"\bAll participants will receive a \$[1-9][\d,]* stipend for the summer, plus a "
                      r"stipend for travel, housing, and food allowance\.", text)
    if award:
        result.update(funding_available=True, funding_type=["stipend"], funding_evidence=award[0])
        housing = re.search(r"\bThe program covers the cost of the housing; however, [^.]{5,200}"
                            r"may not qualify for on-campus housing\.", text)
        if housing:
            result["funding_scope"] = housing[0]
    return result


def _mandatory_stay(text: str, start: date, span: str) -> dict:
    """A full-time REU with a participant research topic and required cohort arrival."""
    title = re.search(r"\b(RESEARCH EXPERIENCES FOR UNDERGRADUATES) \(REU\) (DEPARTMENT OF [A-Z ]{4,65})(?= [A-Z][a-z])", text)
    training = re.search(
        r"\b(?:One of the main purposes of participating in an REU is [^.!?]{10,100}\. )?"
        r"It is (?:essentially )?a full-time job[^.!?]{0,42}\. You will be learning new research skills "
        r"and gaining substantial knowledge about your specific research topic\.", text,
    )
    stay = re.search(r"\bYou must arrive with the cohort on the scheduled start date and participate through "
                     r"the program(?:me)?['’]s final day\.", text)
    benefits = re.search(
        rf"\bThe {start.year} program(?:me)? will run from {re.escape(span)} "
        r"(You receive a stipend of \$[1-9][\d,]* [^.!?]{4,80}\. [^.!?]{10,175}\. "
        r"Travel to/from ([A-Z][a-z]+(?: [A-Z][a-z]+){0,3}) is covered up to \$[1-9][\d,]*\. "
        r"We provide housing: [^.!?]{2,85} campus apartments\.)", text,
    )
    criteria = re.findall(r"\bELIGIBILITY (To be eligible for this research opportunity [^?!]{40,430}?"
                          r"are not eligible for this program(?:me)?)\b", text)
    exception = re.findall(r"\bHowever, there is one exception: you may graduate [^.!?]{10,260}\.", text)
    if (not title or not training or not stay or not benefits or len(criteria) != 1 or len(exception) != 1
            or f"fall {start.year}" not in exception[0] or "undergraduate" not in criteria[0]):
        return {}
    name = f"{title[1].title()} (REU) – {title[2].title()}".replace(" For ", " for ").replace(" Of ", " of ")
    return dict(title=name, mode="in-person", location=benefits[2], mode_evidence=stay[0], summary=training[0],
                eligibility=f"{criteria[0]} … {exception[0]}", funding_available=True, funding_evidence=benefits[1],
                funding_type=["stipend", "travel grant", "accommodation support"])


def confirmed_cohort(page: Page, period: tuple[date, date, str], *, as_of: date | None = None) -> dict:
    """Only a single, current, registered academic call can use this corroboration."""
    if (not page.html or page.stale_if_error or not page.source.programme_key or page.source.layer not in {"1", "1.5"}
            or page.url != page.source.url or not re.search(r"^https://[\w.-]+\.edu/", page.url)):
        return {}
    start, end, span = period
    soup = visible_programme_html(page)
    text = clean_space(soup.get_text(" "))
    if (not is_summer_research(text) or _date_ranges(text) != [period] or not 21 <= (end - start).days <= 112
            or start.year != end.year or not re.search(r"\bUniversity\b", text)):
        return {}
    from .cohort_cutoff import repeated_call
    if call := repeated_call(page, soup, text, period, as_of):
        return call
    # Never infer physical attendance from a research topic, a housing
    # allocation or a list of participating campuses.
    if intake := student_intake(page, soup, text, period, _CONFLICT, as_of):
        return intake
    if not re.search(r"\bREU\b", page.text):
        return {}
    # A question about graduates entering college, and a scientific topic,
    # are not invitations to current pupils or an alternative teaching mode.
    check = re.sub(r"\bCan I apply to the program if I am a high school student\? "
                   r"High school graduates who have been accepted at an undergraduate institution "
                   r"but who have not yet started their undergraduate study are eligible to participate\.", "", text)
    if _CONFLICT.search(re.sub(r"\bremote (?:marine )?sensing\b", "", check)):
        return {}
    cutoff = _student_cutoff(text, start)
    if not cutoff:
        return {}
    terms = _faculty_projects(soup, text, start, span) or _mandatory_stay(text, start, span)
    if not terms or any(fragment not in page.text for value in (
            cutoff[1], terms["mode_evidence"], terms["eligibility"], terms.get("funding_evidence", ""),
            terms.get("funding_scope", ""), terms.get("summary", "")) for fragment in value.split(" … ")):
        return {}
    # An application page's registry label can contain the entire programme.
    # Prefer an explicit university attribution from its document title.
    host = re.search(r"\b(?:The )?University of [A-Z][\w'-]*(?: [A-Z][\w'-]*){0,3}$", page.title)
    if host and host[0] in text:
        terms["organizer"] = host[0]
    return dict(terms, deadline=cutoff[0], deadline_evidence=cutoff[1])
