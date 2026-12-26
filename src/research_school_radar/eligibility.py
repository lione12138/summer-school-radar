"""Extract a literal programme audience without turning award rules into admission rules."""
from __future__ import annotations

import re

from .evidence_snippets import sentence_ends


_LEVEL = re.compile(
    r"\b(?:ph\.?d\.?|doctoral|postdocs?|postdoctoral|graduate|undergraduate|postgraduate|"
    r"master(?:['’]s|s)?|msc|bachelor(?:['’]s|s)?|early[- ]career|researchers?|students?|"
    r"scientists?|practitioners?|professionals?|academic staff|applicants?|participants?|candidates?|"
    r"anyone|anybody|everyone)\b", re.I,
)
_LABEL = re.compile(
    r"\b(?:eligibility(?: (?:criteria|requirements))?|eligible participants|target audience|"
    r"who (?:can apply|may apply|should apply|can participate|is eligible(?: to apply)?))"
    r"(?:\s*[:?–—-]\s*|\s+)(?!and |for |to )", re.I,
)
_INVITE = re.compile(
    r"\binvites? (?:applications from\s+|(?=(?:PhD|doctoral|undergraduate|master) students\b"
    r"[^.!?]{0,150}\bto (?:apply for|participate in|attend)\b))", re.I,
)
_AUDIENCE = re.compile(
    r"\bTo be eligible for (?:the )?[^.!?;,]{1,85}\bprogram(?:me)?, you must (?:be|have)\b|"
    r"\b(?:(?:applications?|the (?:school|course|training|program(?:me)?)) (?:is |are )?"
    r"(?:open (?:only )?to|intended for|designed (?:primarily )?for|aimed at|meant for|for)|"
    r"(?:^|(?<=school )|(?<=course )|(?<=program )|(?<=programme ))open (?:only )?to|"
    r"(?:school|program(?:me)?|course) for (?=(?:ph\.?d|doctoral|(?:post)?graduate|undergraduate)\b)|"
    r"(?:applicants?|candidates?) must (?:be|have|hold|meet)|(?:are )?eligible to apply|"
    r"(?:may|can) apply|(?:participants|students) should have)\b", re.I,
)
_UNRELATED = re.compile(
    r"\b(?:scholarships?|grants?|bursar\w+|funding|waivers?|stipends?|financial (?:aid|support)|"
    r"(?:for|under) this scheme|to receive|completion certificate|last (?:year|edition)|"
    r"were eligible|previous (?:years?|editions?|participants?|attendees)|"
    r"(?:not|never|no longer) invites?|to be (?:announced|confirmed))\b|https?://", re.I,
)
_CONTINUATION = re.compile(
    r"^(?:only|except|however|priority|preference|applicants? (?:must|should|need|are required)|"
    r"they (?:are expected to|must|should)|(?:students|participants|candidates) (?:must|should)|"
    r"(?:possess|demonstrate) (?:a |an )?(?:strong|good|working|excellent|advanced)|"
    r"(?:a |current )?(?:nomination|enrolment|enrollment|membership) (?:is|in)|"
    r"(?:[\w'-]+ ){1,5}(?:are not eligible|cannot apply|may not apply))\b", re.I,
)


def programme_audience(text: str) -> str:
    """Keep attached restrictions, including semicolon lists. Never clip at a word budget."""
    if not _LEVEL.search(text):
        return ""
    ends = [0, *sentence_ends(text), len(text)]
    sentences = [text[a:b].strip() for a, b in zip(ends, ends[1:]) if a < b]
    matches = []
    for i, sentence in enumerate(sentences):
        question = i and _LABEL.fullmatch(sentences[i - 1])
        if question:
            sentence = sentences[i - 1] + " " + sentence
        label = _LABEL.search(sentence)
        invite = _INVITE.search(sentence)
        cue = _AUDIENCE.search(sentence)
        if not (label or invite or cue):
            continue
        if _UNRELATED.search(sentence) or not _LEVEL.search(sentence):
            continue
        previous = i - 1 if question else i
        if previous and _UNRELATED.search(sentences[previous - 1]) and not (invite or re.search(
                r"\b(?:applications?|the (?:school|course|program(?:me)?)) (?:is |are )?open to\b", sentence, re.I)):
            continue
        # Preserve "only" and negations before an open-to clause.
        first = label or invite
        answer = sentence[first.end():].strip() if first else sentence
        if not first and cue and cue[0].lower().startswith(("applications ", "the ", "open ")):
            answer = sentence[cue.start():]
        if not first and cue and cue[0].lower().endswith(" for "):
            answer = sentence[cue.end():]
        if not _LEVEL.search(answer):
            continue
        for j in range(i + 1, len(sentences)):
            following = sentences[j]
            if not _CONTINUATION.match(following) or _UNRELATED.search(following):
                break
            answer += " " + following
            if len(answer) > 600:
                break
        if 12 <= len(answer) <= 600 and answer in text:
            if invite and not label:
                answer = answer.removesuffix(".")
            matches.append((2 if label else 1, answer))
    if not matches:
        return ""
    best = max(score for score, _ in matches)
    answers = {v for score, v in matches if score == best}
    # An unresolved pair of separate calls must not be joined.
    longest = max(answers, key=len)
    return longest if all(other in longest for other in answers) else ""
