"""Current study stage labels for public browsing, never an eligibility decision."""
from __future__ import annotations

import re

from .models import Candidate


LEVELS = {
    "undergraduate": ("Undergraduate", "本科生"),
    "graduate": ("Graduate (degree unspecified)", "研究生（未区分硕博）"),
    "master": ("Master’s", "硕士生"),
    "phd": ("Doctoral", "博士生"),
    "postdoc": ("Postdoctoral", "博士后"),
    "early-career": ("Early-career researcher", "早期研究人员"),
}

_STAGE = {
    "undergraduate": r"undergrad(?:uate)?s?|bachelor(?:['’]?s)?|b\.?sc",
    "graduate": r"(?:post)?graduate",
    "master": r"master(?:['’]?s)?|m\.?\s?sc|m\.a",
    "phd": r"ph\.?\s?d|doctoral|doctorate",
    "postdoc": r"post[- ]?doc(?:s|toral)?",
    "early-career": r"early[- ]career",
}
_PATTERNS = {key: re.compile(rf"(?<![\w-])(?:{value})\b", re.I) for key, value in _STAGE.items()}
_EXCLUSION = re.compile(
    r"(?:\b(?:not|never|no|excluding|except|without|ineligible)\b[^.;:,]{0,55}|"
    r"\b(?:prior to|before|after|pursue|pursuing|intend to start|interested in|planning|"
    r"prepare for|preparation for|applying for|apply for|admission to|future|completed|hold|have obtained|"
    r"received|earned|already have|mentored by|taught by|under the guidance of)\b[^.;:,]{0,30})$",
    re.I,
)
_NOT_APPLICANT = re.compile(
    r"\.?(?:\s+(?:students?|candidates?|researchers?|fellows?|scholars?|applicants?))?"
    r"\s+(?:(?:are|is|will be|may|can)\s+)?(?:ineligible|excluded|not\b|cannot|mentors?|instructors?)\b",
    re.I,
)
_NEXT_STAGE = r"(?:undergraduate|graduate|postgraduate|master(?:['’]s)?|ph\.?d\.?|doctoral|postdoctoral)"
_AUDIENCE_LABEL = re.compile(
    rf"(?:\.|['’]s|-)?(?:(?:\s+(?:and|or)\s+|/){_NEXT_STAGE})?(?:[- ]level)?"
    r"\s+(?:students?|candidates?|researchers?|fellows?|scholars?|applicants?)\b", re.I,
)
_INVITATION = re.compile(
    r"\b(?:open to|for|intended for|serve|welcomes?|offers?|invites?|provides?|train|targeting|"
    r"aims to (?:introduce|bring together)|designed to introduce)"
    r"\s+(?:[\w-]+ ){0,4}$", re.I,
)
_STUDYING = re.compile(r"\b(?:enrolled (?:in|as)|students pursuing) (?:an? )?$", re.I)
_PLURAL = {"undergraduates", "postdocs", "post-docs"}


def _excluded(match: re.Match) -> bool:
    left = match.string[max(0, match.start() - 75):match.start()]
    right = match.string[match.end():match.end() + 60]
    if _NOT_APPLICANT.match(right):
        return True
    # A ban on *completed* degrees is compatible with enrolled students at
    # that level. It should neither add nor remove a separately listed stage.
    if re.search(r"\balready hold (?:an? )?$", left, re.I) and re.match(r" degree\b", right, re.I):
        return False
    return bool(_EXCLUSION.search(left))


def _role(key: str, match: re.Match, *, summary: bool) -> bool:
    left = match.string[max(0, match.start() - 75):match.start()]
    right = match.string[match.end():match.end() + 60]
    studying = _STUDYING.search(left) and re.match(r" (?:degree|student|program(?:me)?)\b", right, re.I)
    if _excluded(match) and not studying:
        return False
    if summary:
        # A lecturer's career stage or a prior cohort appearing in an overview
        # is not evidence about who can apply this year.
        return bool(_INVITATION.search(left) and (_AUDIENCE_LABEL.match(right) or match[0].casefold() in _PLURAL))
    if key == "graduate":
        return bool(_AUDIENCE_LABEL.match(right))
    return bool(studying or _AUDIENCE_LABEL.match(right) or match[0].casefold() in _PLURAL)


def audience_levels(candidate: Candidate) -> list[str]:
    """Prefer qualified statements over the legacy keyword-derived target_level.

    A prior degree, a future aspiration and enrolment at the time of the
    programme are different facts. Do not expand 'graduate' to MSc and PhD.
    """
    accepted = []
    for key, pattern in _PATTERNS.items():
        occurrences = list(pattern.finditer(candidate.eligibility))
        explicit = bool(pattern.search(candidate.target_level))
        stated = any(_role(key, m, summary=False) for m in occurrences)
        if occurrences and not stated:
            # A stated exception is stronger than a title or a loose keyword.
            if any(_excluded(m) for m in occurrences):
                continue
            if key == "master" and re.search(r"\bmaster(?:['’]?s)? degree (?:in|required)", candidate.eligibility, re.I):
                continue
        if explicit or stated:
            accepted.append(key)
        elif key == "undergraduate" and re.search(
            r"\b(?:for undergraduates?|undergraduate (?:summer|research|students?))\b", candidate.title, re.I,
        ):
            accepted.append(key)
        elif any(_role(key, m, summary=True) for m in pattern.finditer(candidate.summary)):
            accepted.append(key)
    if "graduate" in accepted and ("master" in accepted or "phd" in accepted):
        accepted.remove("graduate")
    return accepted
