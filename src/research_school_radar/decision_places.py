"""Cohort limits with explicit scope. Never treat any head count as an admission rate."""
from __future__ import annotations

import re

from .decision_selection import _FACTSHEET


_SIZE = r"([1-9][0-9]{0,2})"
_SCHOOL = r"(?:the |this )?(?:(?:summer|winter|spring|training|doctoral) )?(?:school|course|program(?:me)?|workshop)"
_PEOPLE = r"(?:students|participants|applicants|people)"
_CAPS = (
    rf"{_SCHOOL} (?:is limited to|will accept up to|can accommodate up to|is capped at) {_SIZE} {_PEOPLE}",
    rf"(?:enroll?ment|participation|attendance|class size|cohort size|registration) "
    rf"(?:is |will be )?(?:capped at|limited to) {_SIZE}(?: {_PEOPLE})?",
    rf"the (?:maximum )?number of participants is (?:limited to|set (?:at|to)) {_SIZE}(?: {_PEOPLE})?",
    rf"(?:number of participants *: limited to|maximum (?:number of participants|class size|capacity) *:) "
    rf"{_SIZE}(?: {_PEOPLE})?",
    rf"up to {_SIZE} {_PEOPLE} will be (?:accepted|admitted|selected)(?: for {_SCHOOL})?",
    rf"{_SCHOOL} (?:is )?open to a maximum of {_SIZE} {_PEOPLE}",
)
# Mode evidence sometimes includes the campus address, even a clipped street
# name. Accept only that continuation, never a second admission condition.
_WORD = r"[A-ZÀ-ÖØ-Þ][a-zA-ZÀ-ÖØ-öø-ÿ’'-]*"
_NAME = rf"(?-i:{_WORD}(?: (?:{_WORD}|a|e|di|della|delle)){{0,10}})"
_VENUE = (
    rf"\. the summer school will be held on campus(?:,? in {_NAME}){{1,2}}, at {_NAME}, "
    rf"(?:via|piazza) {_NAME}(?:, [0-9]{{1,4}} ?)?"
    r"(?:\. the program will be activated also in distance learning mode \(teams platform\))?"
)
_SESSION = re.compile(
    rf"(each session of )?{_SCHOOL} will be activated with at least {_SIZE} students?\. "
    rf"the maximum number of participants( for each session)? is set (?:to|at) {_SIZE}(?: students?)?"
    rf"(?:{_VENUE})?", re.I,
)


def places_note(text: str) -> tuple[str, str] | None:
    """Match whole excerpts so neighbouring exceptions cannot change the scope."""
    if not text or len(text) > 3500 or re.search(r"[<>]", text):
        return None
    raw = " ".join(text.split())
    if _FACTSHEET.fullmatch(raw):
        raw = re.split(r" registration:", raw, maxsplit=1, flags=re.I)[0]
    sentence = raw.removesuffix(".")
    if pair := _SESSION.fullmatch(sentence):
        first, low, second, high = pair.groups()
        if bool(first) != bool(second) or int(low) > int(high):
            return None
        if first:
            return (f"Each session needs at least {low} students and accepts at most {high}.",
                    f"每期至少 {low} 人开班，每期最多 {high} 人。")
        return (f"At least {low} students are needed to run the school. Enrolment is capped at {high}.",
                f"至少 {low} 人开班，最多招收 {high} 人。")
    for pattern in _CAPS:
        if m := re.fullmatch(pattern, sentence, re.I):
            return f"Up to {m[1]} participants.", f"最多招收 {m[1]} 人。"
    if m := re.fullmatch(rf"quota:? (?:approximately|about) {_SIZE} {_PEOPLE} in total", sentence, re.I):
        return f"About {m[1]} places in total.", f"共招收约 {m[1]} 人。"
    if m := re.fullmatch(rf"number of participants *: {_SIZE}(?: {_PEOPLE})?", sentence, re.I):
        return f"The listed cohort size is {m[1]}.", f"官网列出的学员人数为 {m[1]} 人。"
    if m := re.fullmatch(
        rf"a total of {_SIZE} {_PEOPLE} will be admitted(?:; {_SCHOOL} is conducted in english)?", sentence, re.I,
    ):
        return f"The programme will admit {m[1]} participants in total.", f"共录取 {m[1]} 人。"
    if m := re.fullmatch(
        rf"(?:in-person|f2f|face-to-face) participation is limited to {_SIZE} {_PEOPLE}"
        r"(?:\.? online participation is available via zoom)?", sentence, re.I,
    ):
        return f"Up to {m[1]} in-person participants.", f"线下名额上限为 {m[1]} 人。"
    if m := re.fullmatch(rf"(?:course )?capacity min/max: *\|? *{_SIZE} */ *{_SIZE} students", sentence, re.I):
        if int(m[1]) <= int(m[2]):
            return f"Class size ranges from {m[1]} to {m[2]} students.", f"班级人数为 {m[1]} 至 {m[2]} 人。"
    if m := re.fullmatch(
        rf"(?:following the (?:zoom )?interviews, )?{_SIZE} applicants will be selected "
        rf"to participate in {_SCHOOL}", sentence, re.I,
    ):
        return f"The programme will select {m[1]} applicants.", f"计划录取 {m[1]} 人。"
    return None
