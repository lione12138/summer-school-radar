"""Retrieval vocabulary only. A language match never qualifies a public record."""
from __future__ import annotations

import re

from .programme_scope import PROGRAMME_RE, supervised_cohort
from .evidence_signals import has_schedule_span, strong_signals


_OUT_OF_SCOPE = re.compile(
    r"^(?:home|welcome|courses|registration)\b|\b(?:conferences?|symposium|webinars?|workshops?|"
    r"congress|call for papers|jobs?|vacanc(?:y|ies)|funding|awards?|travel grants?|meetings?|"
    r"admissions?|degree program(?:me)?s?|semester|study abroad|internships?|high[- ]school|"
    r"(?:doctoral|phd|postdoctoral) (?:positions?|fellowships?|studentships?)|course catalogue|calendar)\b", re.I,
)
_TEACHING = re.compile(
    r"\b(?:lectures?|lecturers?|seminars?|tutorials?|hands[- ]on|practical sessions?|fieldwork|"
    r"laboratory sessions?|training|course|instructors?|curriculum|participants will learn)\b", re.I,
)
_PARTICIPANTS = re.compile(
    r"\b(?:students?|participants?|researchers?|postdocs?|scholars?|practitioners?|"
    r"doctoral|postdoctoral|graduates?|undergraduates?|ph\.?d|scientists?)\b", re.I,
)


def dated_training_call(title: str, text: str) -> bool:
    """Admit otherwise unrecognised course names to ranking only.

    Look for a compact teaching and participation context, not cues spread
    throughout a university site. Test the same criteria on selected text.
    """
    if not title.strip() or _OUT_OF_SCOPE.search(title) or not re.search(r"\b20\d\d\b", text):
        return False
    for offset in range(0, len(text), 2400):
        window = text[offset:offset + 4800]
        if (not _TEACHING.search(window) or not _PARTICIPANTS.search(window)
                or not has_schedule_span(window)):
            continue
        if re.search(r"\b(?:call for papers|apply for (?:the |a )?(?:job|position)|"
                     r"(?:doctoral|phd|postdoctoral) (?:positions?|studentships?)|"
                     r"(?:graduate|undergraduate) admissions|degree program(?:me)?s?)\b", window, re.I):
            continue
        fields = strong_signals(window)
        if fields & {"deadline", "fee", "funding", "application"}:
            return True
    return False


# Keep the scanner's English programme vocabulary intact. These additional
# labels let native-language blocks compete for a place in the extraction input.
_SCHOOL_RE = re.compile(
    r"\b(?:école (?:d['’](?:été|hiver|automne)|de printemps|thématique)"
    r"|(?:sommer|winter|frühjahrs|herbst)schule"
    r"|escuela de (?:verano|invierno|primavera|otoño)"
    r"|escola de (?:verão|inverno|primavera|outono)"
    r"|scuola (?:estiva|invernale|primaverile|autunnale)"
    r"|(?:summer|zomer|winter|spring|autumn)school|(?:летняя|зимняя|осенняя|весенняя) школа)\b"
    r"|(?:暑期|寒假|夏季|冬季|夏令|冬令|春季|秋季)(?:研究|研修)?(?:学校|學校|研习班|研習班|講習会|講座)"
    r"|(?:サマー|ウィンター|ウインター)スクール|(?:여름|겨울|하계|동계)\s*학교",
    re.I,
)


def has_programme_signal(text: str) -> bool:
    if PROGRAMME_RE.search(text) or _SCHOOL_RE.search(text) or supervised_cohort(text):
        return True
    # A faculty called "School of ..." and a research institute are not
    # events. Require a dated edition plus participation evidence.
    if re.search(r"\b20\d\d\b", text):
        if (re.search(r"\b(?:lectures?|hands-on tutorials?)\b", text, re.I)
                and re.search(r"\b(?:school|course)\b", text, re.I)
                and re.search(r"\b(?:students?|postdocs?|participants?)\b", text, re.I)
                and re.search(r"\b(?:registration|tuition|course) fee\b", text, re.I)
                and re.search(r"\b(?:application deadline|applications? (?:open|[a-z]{3,9} \d{1,2}))\b", text, re.I)):
            return True
        if (re.search(r"\b(?:[1-9]|[12]\d|30)[ -]day course\b", text, re.I)
                and re.search(r"\b(?:instructor|lecturer|course fee|target audience)\b", text, re.I)
                and re.search(r"\b(?:campus|venue|in[- ]person|on[- ]site)\b", text, re.I)):
            return True
        if (re.search(r"\b\d{1,3}(?:st|nd|rd|th)\s+(?:[\w'-]+\s+){0,4}school (?:of|on|in)\b", text, re.I)
                and re.search(r"\b(?:registration fee|deadline for applications|application deadline)\b", text, re.I)):
            return True
        if (re.search(r"\b(?:next|current|host|training) institute\b", text, re.I)
                and re.search(r"\b(?:tuition|course fees?)\b", text, re.I)
                and re.search(r"\b(?:participants?|attending)\b", text, re.I)
                and re.search(r"\bdates?:?\s+(?:[a-z]+ )?\d{1,2}\b", text, re.I)):
            return True
    # An academy on its own may be a school or an organisation. Require
    # course-specific participation evidence and a dated call in the same text.
    return bool(re.search(r"\b(?:academy\s+20\d\d|course in advanced \w+)\b", text, re.I)
                and re.search(r"\bcourse (?:fee|lectures|dates|runs)\b", text, re.I)
                and re.search(r"\bapplic(?:ations?|ants?)\b", text, re.I)
                and re.search(r"\b20\d\d\b", text))
