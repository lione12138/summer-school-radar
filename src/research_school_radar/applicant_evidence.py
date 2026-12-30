"""Recover applicant requirements only from a registered, current call and its own documents."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

from .application_access import access_flags
from .application_routes import MEMBER_PRIORITY, RESIDENCE_FAQ
from .date_extraction import _all_deadlines, _date_ranges
from .edition_links import _usable, visible_programme_html
from .models import Candidate, Page
from .registered_audience import registered_audience
from .utils import clean_space


SCOPE = "applicant_scope"
_STALE = re.compile(r"\b(?:archive|archived|previous (?:cohort|year)|formerly|last year|superseded|no longer)\b", re.I)
_FUNDING_INTRO = "Eligibility requirements for each funding source is listed below."
_FUNDING_PATH = "criteria-and-application-requirements/"
_CHANNEL_RULES = (
    "U.S. citizens or U.S. permanent residents; "
    "Undergraduate students enrolled in accredited four-year colleges or universities in the United States, "
    "Puerto Rico or other U.S. territories; and "
    "Sophomores, juniors, or non-graduating seniors (who are returning in the fall after SSRP to continue "
    "undergraduate studies). A cumulative grade point average of 3.2 or above; and "
    "An interest in pursuing a PhD (or, in exceptional cases, those interested in the MD/PhD will also be considered)"
)


def _shared_funding_terms(quote: str) -> bool:
    """Both complete lists must still agree, including the exceptional MD/PhD route."""
    return quote.replace("’", "'") == (
        f"{_FUNDING_INTRO} All admitted scholars fully participate in the Stanford Summer Research Program, "
        "and are expected to meet all program requirements, regardless of their funding source. "
        f"SSRP-Amgen Scholars Program Eligibility: {_CHANNEL_RULES} "
        f"Stanford Medicine Dean's Office Eligibility: {_CHANNEL_RULES}"
    )


def funding_terms_origin(row: Candidate) -> str:
    url = row.evidence_sources.get("eligibility", "")
    if (row.source_layer == "1" and row.programme_key and row.registry_id == row.source_url and _usable(url)
            and url == row.source_url.rstrip("/") + "/" + _FUNDING_PATH
            and row.eligibility == row.evidence_excerpts.get("eligibility") and _shared_funding_terms(row.eligibility)):
        return url
    return ""


def _funding_channels(root: Page, doc, row: Candidate) -> str:
    # The criteria page gives the month/day only. Require the same deadline
    # and a dated programme statement on the visible parent, not footer years.
    parent = _text(visible_programme_html(root))
    text = _text(doc)
    if (not row.deadline or not row.start_date or row.deadline.year != row.start_date.year
            or _other_edition(text, row) or _STALE.search(text) or text.count("Eligibility:") != 2
            or text.count("application deadline") != 1 or parent.count(f"SSRP {row.start_date.year}") != 1
            or parent.count(row.deadline_evidence) != 1 or parent.count(row.duration_evidence) != 1
            or _date_ranges(row.duration_evidence) != [(row.start_date, row.end_date, row.duration_evidence)]
            or _all_deadlines(row.deadline_evidence, row.start_date) != [(row.deadline, row.deadline_evidence)]):
        return ""
    intros = [p for p in doc.select("p") if _text(p).endswith(_FUNDING_INTRO)]
    if len(intros) != 1:
        return ""
    blocks = intros[0].find_next_siblings(limit=8)
    if ([b.name for b in blocks] != ["p", "p", "ul", "p", "ul", "p", "p", "p"]
            or any(len(blocks[i].select("li")) != 5 for i in (2, 4))
            or not _text(blocks[5]).startswith("Students who have already completed their undergraduate work "
                                               "are ineligible for the SSRP")
            or _text(blocks[6]) != "Application Requirements and Placement"):
        return ""
    deadline = re.fullmatch(
        r"Online applications to the Stanford Summer Research Program will be accepted until the "
        r"([A-Z][a-z]+) (\d{1,2})(?:st|nd|rd|th) application deadline ?\.", _text(blocks[7]),
    )
    if not deadline or (deadline[1], int(deadline[2])) != (row.deadline.strftime("%B"), row.deadline.day):
        return ""
    quote = text[text.index(_FUNDING_INTRO):text.index(_text(blocks[5]))].strip()
    return quote if _shared_funding_terms(quote) else ""


def _text(node) -> str:
    return clean_space(node.get_text(" ")) if node else ""


def _links_to(doc, base: str, target: str) -> list:
    links = []
    for link in doc.select("a[href]"):
        try:
            if urljoin(base, link["href"]) == target and _text(link):
                links.append(link)
        except ValueError:
            continue
    return links


def _regional_rule(row: Candidate, doc, backlinks: list) -> str:
    # A regional directory needs the dates beside the exact host link.
    # A deadline elsewhere on the page could belong to the next university.
    if len(backlinks) != 1 or not row.duration_evidence or not row.deadline_evidence:
        return ""
    cell = backlinks[0].parent.find_next_sibling()
    dates = f"Program dates: {row.duration_evidence} {row.deadline_evidence}"
    if not cell or cell.find("a") or _text(cell).casefold() != dates.casefold():
        return ""
    headings = [h for h in doc.select("h2,h3") if _text(h).lower() == "eligibility"]
    if len(headings) != 1:
        return ""
    block = headings[0].parent.find_next_sibling()
    if not block or [node.name for node in block.find_all(recursive=False)] != ["p", "ul", "p", "ul", "p"]:
        return ""
    text = _text(block)
    if (re.search(r"\b(?:except|excluding|only at|depending on the host)\b", text, re.I)
            or not re.search(r"\bapplicants must be undergraduate students who are:", text, re.I)
            or not re.search(r"\*Eligible students must attend colleges or universities in\b", text, re.I)):
        return ""
    return text


def _other_edition(text: str, row: Candidate) -> bool:
    years = set(re.findall(r"\b20\d{2}\b", text))
    return bool(years and (not row.start_date or years != {str(row.start_date.year)}))


def _current_body(doc, row: Candidate) -> bool:
    for node in doc.select("nav, header, aside, form"):
        node.decompose()
    return not any(
        _STALE.search(_text(h)) or _other_edition(_text(h), row)
        for h in doc.select("title, h1, h2, h3, h4, h5, h6, [role=heading]")
    )


def _faq(doc, row: Candidate) -> str:
    # A programme-local FAQ can be undated. Keep the precise question and
    # answer together, never an old FAQ under a previous year's subdirectory.
    if _other_edition(_text(doc), row):
        return ""
    questions = [q for q in doc.select("dt") if re.search(
        r"\b(?:foreign|international) student\b.*\bam I eligible\?", _text(q), re.I,
    )]
    if len(questions) != 1:
        return ""
    question, = questions
    answer = question.find_next_sibling()
    if not answer or answer.name != "dd" or not re.fullmatch(
        r"No, only U\.S\. citizens and permanent residents are eligible\.", _text(answer), re.I,
    ):
        return ""
    other = _text(doc).replace(_text(question), "").replace(_text(answer), "")
    if re.search(r"\b(?:exception\w*|regardless of|partner universit\w+|may also apply|"
                 r"international students?|foreign students?|non[- ]?U\.?S\.? citizens?)\b", other, re.I):
        return ""
    return _text(question) + " " + _text(answer)


def _application_section(doc, row: Candidate) -> str:
    if not row.start_date or not row.end_date:
        return ""
    headings = [h for h in doc.select("h2,h3,h4") if re.fullmatch(
        r"(?:Step \d+: Review eligibility criteria and expectations|International applicants)", _text(h), re.I,
    )]
    if len(headings) != 1:
        return ""
    header, = headings
    intro = header.find_next_sibling()
    listing = intro.find_next_sibling() if intro else None
    if not listing or intro.name != "p" or listing.name != "ul":
        return ""
    after = listing.find_next_sibling()
    if _text(header).lower() == "international applicants":
        dates = f"Begins: {row.start_date:%B %d %Y} Ends: {row.end_date:%b %d %Y}"
        if (not after or after.name not in {"h2", "h3"} or _text(doc).count(dates) != 1
                or not re.search(r"\beligible to work in the U\.S\.", _text(intro))):
            return ""
    else:
        if (not after or not _text(after).startswith("Please also review details under")
                or _text(intro) != "Minimum qualifications:" or not row.deadline):
            return ""
        timeline = after.find_next_sibling()
        if not timeline or not re.match(r"Step \d+: Review timelines and deadlines", _text(timeline)):
            return ""
        period = _text(timeline.find_next_sibling())
        end = f"{row.deadline:%B} {row.deadline.day}, {row.deadline.year}"
        if not re.search(r"^Application Period: [^–]{1,75}– " + re.escape(end) + r"\b", period):
            return ""
    return _text(intro) + " " + _text(listing)


def _directory(page: Page) -> str:
    return page.url.removesuffix("index.html").rstrip("/") + "/"


def _supplement(root: Page, child: Page, row: Candidate) -> str:
    if (root.fetched_at != child.fetched_at or child.stale_if_error or not child.html
            or not _usable(child.url) or urlsplit(root.url).netloc != urlsplit(child.url).netloc
            or child.source.url != child.url or child.source.layer != "1" or not child.source.enabled
            or child.source.source_id != row.registry_id or child.source.programme_key != row.programme_key):
        return ""
    if not _links_to(visible_programme_html(root, keep_navigation=True), root.url, child.url):
        return ""
    doc = visible_programme_html(child, keep_navigation=True)
    back = _links_to(doc, child.url, root.url)
    if not back or not _current_body(doc, row):
        return ""
    if root.source.evidence_urls.get("programme") == child.url:
        # The FAQ already supplied this edition's cutoff. Keep its separate
        # international applicant answer without replacing the admissions page.
        if (row.evidence_sources.get("deadline") == child.url and row.deadline_evidence
                and _text(doc).count(row.deadline_evidence) == 1):
            answers = [_text(p) for p in doc.select("p") if re.search(
                r"\bInternational students may apply but participation will be dependent on\b", _text(p),
            )]
            return answers[0] if len(answers) == 1 else ""
        return ""
    if root.source.evidence_urls.get("eligibility") != child.url:
        return ""
    if not row.start_date or not row.duration_evidence or row.duration_evidence not in root.text:
        return ""
    if not row.deadline_evidence or row.deadline_evidence not in root.text:
        return ""
    parent = _directory(root)
    if not child.url.startswith(parent):
        return _regional_rule(row, doc, _links_to(doc, child.url, root.url))
    leaf = child.url.removeprefix(parent).strip("/")
    if "/" in leaf or not re.fullmatch(r"[\w-]+(?:\.html)?", leaf):
        return ""
    if leaf in {"faq", "faqs", "faqs.html"}:
        return _faq(doc, row)
    if leaf + "/" == _FUNDING_PATH and _FUNDING_INTRO in _text(doc):
        return _funding_channels(root, doc, row)
    return _application_section(doc, row)


def _local_scope(root: Page, row: Candidate) -> str:
    """Keep a complete FAQ or admissions paragraph tied to this edition."""
    if not row.start_date or not row.duration_evidence or root.text.count(row.duration_evidence) != 1:
        return ""
    if "Priority in admission" in root.text and row.deadline_evidence:
        doc = visible_programme_html(root)
        matches = [p for p in doc.select("p") if MEMBER_PRIORITY.fullmatch(_text(p))]
        if len(matches) != 1 or root.text.count(row.deadline_evidence) != 1:
            return ""
        node, = matches
        selection = _text(node)
        before, _, after = root.text.partition(selection)
        if (not node.find_parent(["aside", "nav", "form", "header", "footer"])
                and row.duration_evidence in before.partition(row.deadline_evidence)[0]
                and row.deadline_evidence in before and len(before.rsplit(row.deadline_evidence, 1)[1]) < 430
                and after.strip().startswith("Admission to the School is free of charge")
                and not re.search(r"\b(?:except|only open to|previously|last year|instead of|not eligible)\b",
                                  before[-450:] + after[:160], re.I)):
            return selection
    # A single intake may keep the deadline on its registration guide. The
    # programme still has to repeat the application date and internship dates.
    if ("Which countries" not in root.text or not row.deadline or not row.eligibility
            or root.source.evidence_urls.get("application") != row.application_link
            or row.evidence_sources.get("deadline") != row.application_link
            or row.evidence_sources.get("eligibility") != root.url or root.text.count(row.eligibility) != 1
            or f"closes at noon on {row.deadline:%B} {row.deadline.day}, {row.deadline.year}" not in root.text):
        return ""
    # Some FAQ interfaces collapse answers until the reader opens them.
    # Require both adjoining question controls and their own complete answers.
    from bs4 import BeautifulSoup

    doc = BeautifulSoup(root.html, "html.parser")
    pairs = []
    hidden_style = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)
    for node in doc.select("li.accordion"):
        if not _text(node).startswith("Which countries"):
            continue
        sibling = node.find_next_sibling()
        if not sibling or sibling.name != "li" or "accordion" not in sibling.get("class", []):
            continue
        if (node.find_parent(["aside", "header", "footer", "nav", "form", "template", "del", "s"])
                or node.find_parent(attrs={"hidden": True})
                or node.find_parent(attrs={"aria-hidden": "true"})
                or node.find_parent(style=hidden_style)):
            continue
        for item in (node, sibling):
            body = item.select_one(":scope > .body")
            if (item.has_attr("hidden") or item.get("aria-hidden") == "true"
                    or hidden_style.search(item.get("style", ""))
                    or not item.select_one(":scope > .head > .button")
                    or not body or not body.find("p")
                    or any(n is not body for n in item.find_all(style=hidden_style))
                    or re.search(r"visibility\s*:\s*hidden", body.get("style", ""), re.I)
                    or item.select_one("[hidden], [aria-hidden=true], del, s, template")):
                return ""
        pairs.append(_text(node) + " " + _text(sibling))
    if len(pairs) != 1 or not RESIDENCE_FAQ.fullmatch(pairs[0]) or root.text.count(pairs[0]) != 1:
        return ""
    before, _, after = root.text.partition(pairs[0])
    faq = before.partition(row.duration_evidence)[2].partition("FAQ")[2]
    if (not faq or _STALE.search(faq) or _other_edition(faq, row)
            or re.search(r"\b(?:except|nationalit\w*|citizenship|reside\w*|live in|only if)\b",
                         faq + after[:145], re.I)):
        return ""
    return pairs[0]


def _employment(root: Page, row: Candidate) -> str:
    if ("eligible to be employed in the us" not in root.text.lower() or not row.duration_evidence
            or row.duration_evidence not in root.text or not row.deadline_evidence
            or row.deadline_evidence not in root.text):
        return ""
    doc = visible_programme_html(root)
    if not _current_body(doc, row):
        return ""
    statements = [_text(li) for li in doc.select("li") if re.match(
        r"^Eligible to be employed in the US Note: You don['’]t have to be a U\.S\. citizen", _text(li),
    )]
    return statements[0] if len(statements) == 1 else ""


def scope_origin(row: Candidate) -> str:
    url = row.evidence_sources.get(SCOPE, "")
    quote = row.evidence_excerpts.get(SCOPE, "")
    if (row.source_layer == "1" and row.programme_key and row.registry_id and not row.sessions
            and not row.source_conflicts and _usable(row.source_url) and _usable(url)
            and urlsplit(row.source_url).netloc == urlsplit(url).netloc and 30 <= len(quote) <= 1000
            and not _STALE.search(quote) and not access_flags(row.eligibility) and access_flags(quote)):
        return url
    return ""


def attach_applicant_conditions(row: Candidate, pages: list[Page]) -> None:
    """Add attributable evidence before the ordinary record audit. Never replace a stated audience."""
    if (row.source_layer != "1" or not row.programme_key or not row.registry_id or row.source_conflicts
            or row.sessions or row.deadline_status != "open" or not row.deadline or not _usable(row.source_url)
            or row.start_date and row.deadline >= row.start_date or SCOPE in row.evidence_excerpts
            or access_flags(row.eligibility)):
        return
    by_url = {p.url: p for p in pages}
    root = by_url.get(row.source_url)
    if (len(by_url) != len(pages) or not root or root.stale_if_error or not root.html
            or root.source.layer != "1" or not root.source.enabled or root.source.follow_links
            or root.source.url != root.url or root.source.programme_key != row.programme_key
            or root.source.source_id != row.registry_id or not root.source.health_id
            or root.source.source_type != "research_training_provider" or root.fetched_at > row.deadline):
        return
    vacant = not (row.eligibility or row.eligibility_zh or row.evidence_excerpts.get("eligibility"))
    if vacant and (quote := registered_audience(root, row)):
        row.eligibility = quote
        row.evidence_sources["eligibility"] = root.url
        row.evidence_excerpts["eligibility"] = quote
        return
    roles = root.source.evidence_urls
    child = by_url.get(roles.get("eligibility") or roles.get("programme"))
    page = child if child and child is not root else root
    quote = _employment(root, row) if page is root else _supplement(root, page, row)
    if not quote and not roles.get("eligibility"):
        page = root
        quote = _local_scope(root, row)
    if vacant and not roles and not quote:
        from .registered_audience import visiting_scope
        if visiting := visiting_scope(root, row):
            quote, criteria = visiting
            if not (_STALE.search(quote) or _STALE.search(criteria) or access_flags(criteria)):
                row.eligibility = row.evidence_excerpts["eligibility"] = criteria
                row.evidence_excerpts[SCOPE] = quote
                row.evidence_sources["eligibility"] = row.evidence_sources[SCOPE] = root.url
            return
    if not roles and not quote and row.eligibility and "must either be" in root.text.lower():
        quote = registered_audience(root, row, supplement=True)
    if not 30 <= len(quote) <= 1600 or page.text.count(quote) != 1 or _STALE.search(quote):
        return
    if _shared_funding_terms(quote):
        if (vacant and not access_flags(quote) and row.funding_available is True
                and page.url == _directory(root) + _FUNDING_PATH):
            row.eligibility = row.evidence_excerpts["eligibility"] = quote
            row.evidence_sources["eligibility"] = page.url
        return
    if not access_flags(quote):
        return
    # A single visa or nationality answer says nothing about academic
    # requirements. Keep it separate even if the main audience is missing.
    if vacant and page.url == roles.get("eligibility") and not page.url.startswith(_directory(root)):
        row.eligibility = quote
        key = "eligibility"
    elif len(quote) <= 1000:
        key = SCOPE
    else:
        return
    row.evidence_sources[key] = page.url
    row.evidence_excerpts[key] = quote
