"""Keep a literal, short checklist from one registered, dated application page."""
from __future__ import annotations

from datetime import date
import re

from .edition_links import _usable, registered_single_page, visible_programme_html
from .models import Candidate, Page
from .utils import clean_space


_ITEM = re.compile(
    r"\b(?:CV|curriculum vitae|transcripts?|personal (?:history )?statement|statement of (?:interest|purpose)|"
    r"motivation (?:letter|statement)|cover letter|research (?:proposal|abstract)|"
    r"letters? of (?:recommendation|reference)|(?:recommendation|reference) letters?)\b", re.I,
)
_LABEL = re.compile(r"(?:required (?:application )?(?:documents|materials)|application (?:requirements|materials)):?",
                    re.I)
_CHECKLIST = re.compile(
    r"(?:^|\. )(?:please note that )?((?:applicants must|you (?:must|will be asked to)|please) "
    r"(?:submit|upload|provide) the following documents:)$", re.I,
)
_DIRECT = re.compile(
    r"(?:(?:the )?(?:program(?:me)? )?application (?:requirements|materials)(?: include|:)|"
    r"(?:(?:the )?applicants (?:must|are required to)|please) (?:submit|upload|provide|include)|"
    r"(?:your )?application must include) ", re.I,
)
_UNRELATED = re.compile(
    r"\b(?:optional|grants?|funding|bursar\w+|scholarships?|financial aid|previous|last year|not|if|unless|"
    r"archive\w*|cancell?ed|withdrawn|past (?:calls?|years?)|only|conditional|admitted|accepted|"
    r"after (?:selection|admission)|track [A-Z0-9])\b", re.I,
)
_MULTIPLE = re.compile(r"\b(?:two|multiple|both|different|separate) (?:tracks|sessions|cohorts|programmes?)\b", re.I)
# Restrict public quotes to document-list vocabulary. A free-form sentence can
# contain a person's name, contact details, a portal link or an exception.
_WORDS = frozenset("""
    a an the of for to in and your their you are at least one two three four five
    must submit upload provide include submitted directly by required application applicants requirements
    will be asked please following
    program programme materials documents document completed current form personal history statement interest
    purpose motivation letter letters cover reference recommendation recommenders confidential research proposal
    abstract cv curriculum vitae transcript transcripts academic unofficial official records grades school
    high diploma equivalent home university enrolment enrollment identity pdf max page pages up words
    characters short combined into file complete includes consists applications require
    recent describing motivation participating areas interests copy as through online
    before deadline electronically all which need will this
""".split())


def _material_list(text: str) -> bool:
    # Preserve the complete qualification in the quote. It applies only to the
    # identity document and must not turn into a general passport requirement.
    words = re.sub(r"Identity Document \(\*?PASSPORT in case you are a foreign student\*?\)", "", text, flags=re.I)
    words = re.sub(r"transcript\(s\)", "transcripts", words, flags=re.I)
    words = words.replace("by or before the deadline", "by the deadline")
    return bool(10 <= len(text) <= 300 and _ITEM.search(text)
                and re.fullmatch(r"[A-Za-z0-9 ,:;.*()\-]+", text)
                and not re.search(r"\d{5}|\d+[ -]\d+|20\d\d", text)
                and set(re.findall(r"[a-z]+", words.lower())) <= _WORDS)


def application_materials(page: Page, candidate: Candidate, ranges: list[tuple[date, date, str]],
                          deadlines: list[tuple[date, str]], events: list[dict]) -> str:
    """Use the extractor's date matches; no fuzzy attachment to a neighbouring call."""
    if (not registered_single_page(page) or not _usable(page.url)
            or candidate.source_layer != "1" or candidate.source_url != page.url
            or candidate.registry_id != page.source.source_id or candidate.source_conflicts
            or candidate.sessions or candidate.deadline_status != "open"
            or len(ranges) != 1 or len(deadlines) != 1 or len(events) > 1 or not _ITEM.search(page.text)):
        return ""
    start, end, schedule = ranges[0]
    deadline, cutoff = deadlines[0]
    if ((deadline, start, end) != (candidate.deadline, candidate.start_date, candidate.end_date)
            or not page.fetched_at <= deadline < start <= end or str(start.year) not in schedule
            or any(event.get("sessions") or (event["start_date"], event["end_date"]) != (start, end)
                   for event in events)):
        return ""
    soup = visible_programme_html(page)
    visible = clean_space(soup.get_text(" "))
    if (not schedule or not cutoff or schedule not in visible or cutoff not in visible
            or len(soup.select("h1")) > 1 or _MULTIPLE.search(visible)):
        return ""
    for heading in [page.title, *(clean_space(h.get_text(" ")) for h in soup.select("h1,h2,h3,h4,h5,h6"))]:
        if _UNRELATED.search(heading) and _LABEL.search(heading):
            return ""
        if (heading == page.title or re.fullmatch(r"20\d\d:?", heading)
                or re.search(r"\b(?:applications?|summer|school|program(?:me)?|cohort|materials?|documents?)\b",
                             heading, re.I)):
            if any(year != str(start.year) for year in re.findall(r"\b20\d\d\b", heading)):
                return ""

    quotes = set()
    for node in soup.select("p, ul, ol, li"):
        text = clean_space(node.get_text(" "))
        if not _ITEM.search(text) or node.find_parent(["aside", "header", "form", "address"]):
            continue
        heading = node.find_previous(["h1", "h2", "h3", "h4", "h5", "h6"])
        if heading and _UNRELATED.search(heading.get_text(" ")):
            continue
        previous = node.find_previous_sibling()
        label = clean_space(previous.get_text(" ")) if previous else ""
        if _LABEL.fullmatch(label):
            text = f"{label} {text}"
        elif (lead := _CHECKLIST.search(label)) and not _UNRELATED.search(label):
            text = f"{lead[1]} {text}"
        elif not _DIRECT.match(text) or _UNRELATED.search(label):
            continue
        # An earlier FAQ answer can end with "enrolled students only". The
        # following question and complete answer start a separate requirement.
        intro = visible.partition(text)[0][-90:]
        if re.search(r"\bwhat are the application requirements\?\s*$", intro, re.I):
            intro = ""
        if (_material_list(text) and text in page.text and visible.count(text) == 1
                and not _UNRELATED.search(intro)):
            quotes.add(text)
    # A paragraph can also contain portal instructions or contact details.
    # Keep only the complete, declarative statement and its qualifiers.
    for node in soup.select("p"):
        if node.find_parent(["aside", "header", "form", "address"]):
            continue
        heading = node.find_previous(["h1", "h2", "h3", "h4", "h5", "h6"])
        if heading and _UNRELATED.search(heading.get_text(" ")):
            continue
        for sentence in re.split(r"(?<=[.!?]) ", clean_space(node.get_text(" "))):
            if (re.match(r"^(?:A complete application (?:consists of|includes)|Applications will require) ", sentence, re.I)
                    and sentence.endswith(".") and sentence in page.text and visible.count(sentence) == 1
                    and not _UNRELATED.search(visible.partition(sentence)[0][-90:]) and _material_list(sentence)):
                quotes.add(sentence)
    return next(iter(quotes)) if len(quotes) == 1 else ""
