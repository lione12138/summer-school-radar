"""Keep a doctoral school's local team, teaching and participant costs in their own paragraphs."""
from __future__ import annotations

import re

from .edition_links import visible_programme_html
from .fee_extraction import _COUNTRY_PRICE
from .financial_evidence import FREE_PARTICIPATION, MIXED_BOARD_OFFER
from .models import Page
from .utils import clean_space


_SCHOOL = re.compile(r"\bdoctoral (?:(?:summer|winter|spring|autumn) )?school\b", re.I)
_LOCAL_TEAM = re.compile(r"(?i:Local organi[sz]ers?: )([^.!?]{5,210})\.?")
_LOGISTICS = re.compile(
    r"\bregarding (?:travel|accommodation|venue)(?:, (?:travel|accommodation|venue))? "
    r"and (?:travel|accommodation|venue)\.", re.I,
)
_TEACHING = re.compile(
    r"[^.!?@]{3,110}\bwill (?:give|deliver|lead) lectures and workshops\b[^.!?@]{0,140}\. "
    r"[^.!?@]{0,100}\bstudents to discuss their (?:dissertation|thesis) projects\b[^.!?@]{0,170}\.", re.I,
)


def _local_team(text: str, paragraphs: list[str]) -> str:
    """Only a standalone list of names qualifies. Keep the local role in the quote."""
    if len(re.findall(r"\borgani[sz](?:ers?\s*:|ed by\b)", text, re.I)) != 1:
        return ""
    for paragraph in paragraphs:
        if not (credit := _LOCAL_TEAM.fullmatch(paragraph)):
            continue
        if re.search(r"\b(?:University|School|College|Institute|Office|Department|Contact|Email|Phone|Tel|"
                     r"Association|Academy|Foundation|Council|Centre|Center|Group|Team|Committee)\b", credit[1], re.I):
            return ""
        names = credit[1].split(", ")
        for name in names:
            words = name.split()
            if not 2 <= len(words) <= 5 or not all(
                word[0].isupper() and re.fullmatch(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", word) for word in words
            ):
                return ""
        return paragraph
    return ""


def _board_and_travel(text: str, paragraphs: list[str]) -> dict:
    """A limited travel bursary must stay attached to the ordinary self-payment rule."""
    offers = list(MIXED_BOARD_OFFER.finditer(text))
    if not offers:
        return {}
    board = offers[0][0]
    fees = list(FREE_PARTICIPATION.finditer(text))
    if not fees:
        return {}
    joint = f"{fees[0][0]} {board}"
    # A contact for practical questions makes no payment claim.
    other = _LOGISTICS.sub("", text.replace(joint, ""))
    if (len(fees) != 1 or len(offers) != 1
            or not any(p.startswith(joint) or ". " + joint in p for p in paragraphs)
            or re.search(r"\b(?:accommodation|lodging|meals?|travel|bursaries|bursary|scholarships?|"
                         r"fees?|waivers?|subject to|except for|only for|if approved|exhausted|no longer|"
                         r"applies (?:only )?to|selected (?:students|participants) only)\b", other, re.I)
            or re.search(_COUNTRY_PRICE, other, re.I)):
        return {"source_conflicts": ["Cannot confirm the scope of the accommodation and travel offer."]}
    return dict(fee="free of charge", fee_eur=0.0, fee_evidence=fees[0][0], funding_available=True,
                funding_type=["accommodation support", "meals", "bursary"],
                funding_evidence=board, funding_scope=board)


def doctoral_school_details(page: Page, audience: str, organizer: str) -> dict:
    """Read only a single dated doctoral call with an explicit graduate audience."""
    if (not _SCHOOL.search(page.title) or not re.search(r"\b(?:postgraduate|doctoral|PhD) students\b", audience, re.I)
            or len(re.findall(r"\b(?:school|course) dates?\s*:", page.text, re.I)) != 1
            or len(re.findall(r"\bcall for applications\b", page.text, re.I)) != 1):
        return {}
    soup = visible_programme_html(page)
    paragraphs = [clean_space(p.get_text(" ")) for p in soup.select("p")]
    paragraphs = [p for p in paragraphs if p and p in page.text]
    result = _board_and_travel(page.text, paragraphs)
    if not organizer and (team := _local_team(page.text, paragraphs)):
        result.update(organizer=team, organizer_evidence=team)
    # Where the invitation itself says "conference", retain the literal
    # teaching and doctoral feedback sentences separately from eligibility.
    teaching = []
    for paragraph in paragraphs:
        _, found, body = paragraph.partition(audience + ". ")
        if found and _TEACHING.fullmatch(body):
            teaching.append(body)
    if len(teaching) == 1:
        result.update(summary=teaching[0], topic_text=f"{audience}. {teaching[0]}")
    return result
