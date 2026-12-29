"""Extract a literal programme audience without turning award rules into admission rules."""
from __future__ import annotations

import re

from .date_extraction import _date_ranges
from .evidence_snippets import sentence_ends
from .run_date import current_date


_LEVEL = re.compile(
    r"\b(?:ph\.?d\.?|doctoral|postdocs?|postdoctoral|graduate|undergraduates?|postgraduate|"
    r"master(?:['’]s|s)?|msc|bachelor(?:['’]s|s)?|early[- ]career|researchers?|students?|"
    r"scientists?|practitioners?|professionals?|academic staff|applicants?|participants?|candidates?|"
    r"anyone|anybody|everyone)\b", re.I,
)
_LABEL = re.compile(
    r"\b(?:eligibility(?: (?:criteria|requirements))?|eligible participants|target audience|"
    r"who (?:can apply|may apply|should apply|can participate|is eligible(?: to apply)?))"
    r"(?:\s*[:?–—-]\s*|\s+)(?:¶ )?(?!and |for |to )", re.I,
)
_INVITE = re.compile(
    r"\binvites? (?:applications from\s+|(?=(?:PhD|doctoral|undergraduate|master) students\b"
    r"[^.!?]{0,150}\bto (?:apply for|participate in|attend)\b))", re.I,
)
_AUDIENCE = re.compile(
    r"\bwelcomes undergraduates studying [^.!?]{3,95} to apply to [^.!?]{1,65} program(?:me)?\b|"
    r"\bTo be eligible for (?:the )?[^.!?;,]{1,85}\bprogram(?:me)?, you must (?:be|have)\b|"
    r"\bthe (?:(?:summer|winter|spring|autumn|doctoral|training) )?school welcomes "
    r"(?=(?:master|ph\.?d|doctoral|undergraduate|graduate|postgraduate|early[- ]career)\b)|"
    r"\b(?:(?:applications?|the (?:school|course|training|program(?:me)?)) (?:is |are )?"
    r"(?:open (?:only )?to|intended for|designed (?:primarily )?for|(?:primarily )?addressed to|aimed at|meant for|for)|"
    r"(?:^|(?<=school )|(?<=course )|(?<=program )|(?<=programme ))open (?:only )?to|"
    r"(?:school|program(?:me)?|course) for (?=(?:ph\.?d|doctoral|(?:post)?graduate|undergraduate)\b)|"
    r"(?:applicants?|candidates?) must (?:be|have|hold|meet)|participants must be (?=full[- ]time undergraduates)|"
    r"(?:are )?eligible to apply|"
    r"(?:may|can) apply|(?:participants|students) should have)\b", re.I,
)
_UNRELATED = re.compile(
    r"\b(?:scholarships?|grants?|bursar\w+|funding|waivers?|stipends?|financial (?:aid|support)|"
    r"(?:for|under) this scheme|to receive|completion certificate|last (?:year|edition)|"
    r"were eligible|previous (?:years?|editions?|participants?|attendees)|"
    r"(?:not|never|no longer) invites?|to be (?:announced|confirmed))\b|https?://", re.I,
)
_CONTINUATION = re.compile(
    r"^(?:only|except|however|priority|preference|(?:admission requirements:? )?applicants? "
    r"(?:must|should|need|are required)|professionals with equivalent qualifications\b|"
    r"international (?:applicants|students) (?:must|need to|(?:are|will be) required to)|"
    r"prior research experience is|we encourage applicants to apply that have\b|"
    r"applicants from underrepresented groups are (?:particularly )?(?:welcome|encouraged)|"
    r"\*students who .{1,100}?\bare eligible (?:to|if)|"
    r"the call is open for (?:all )?applications from\b|"
    r"they (?:are expected to|must|should)|(?:students|participants|candidates) (?:must|should)|"
    r"(?:possess|demonstrate) (?:a |an )?(?:strong|good|working|excellent|advanced)|"
    r"(?:a |current )?(?:nomination|enrolment|enrollment|membership) (?:is|in)|"
    r"(?:[\w'-]+ ){1,5}(?:are not eligible|cannot apply|may not apply))\b", re.I,
)

# Flattened lists can run straight into a benefits section or language-test
# table. Require the boundary at both ends of an enrolment rule.
_ENROLMENT = re.compile(
    r"\bEligibility:? (Applicants must be currently enrolled [^!?]{10,228}?\. "
    r"Only applicants who will remain enrolled [^!?]{10,225}? are eligible to apply\.)|"
    r"\b(The applicants must be undergraduate students who: Enrolled in [^.!?]{25,485}?) "
    r"(?=The applicants must also have:)|"
    r"\bQualifications:? (Full-time registered undergraduates? or graduates? [^.!?]{20,410}?"
    r"knowledge of English) (?=Benefits\b)", re.I,
)


def _archived(text: str) -> bool:
    # Application windows can cross New Year.
    years = re.findall(r"\b20\d\d\b", text)
    return bool(re.search(r"\b(?:archived?|previously|past editions?)\b", text, re.I)
                or (years and int(max(years)) < current_date().year))


def _membership_quota(text: str) -> str:
    # Partner announcements may reserve places without specifying a degree level.
    quotas = list(re.finditer(
        r"\b[1-9]\d{0,2} (?:places|seats) are available (?:only )?for "
        r"[A-Z][\w-]*(?: [A-Z][\w-]*){0,4} members at the 20\d{2} "
        r"(?:Summer|Winter|Autumn|Spring) School\b[^.?!]{0,180}[.!?]", text,
    ))
    if len(quotas) == 1 and not re.search(
        r"\b(?:no|not|formerly|previously|whether|if)\b",
        text[max(0, quotas[0].start()-40):quotas[0].start()], re.I,
    ):
        return quotas[0][0]
    return ""


_ADMISSION_BLOCKS = (
    r"\bEligibility:? (U\.S\. citizenship or permanent residency is required\. "
    r"(?:Students must [^.!?]{8,145}\. ){1,4})(?=Important Dates\b|How to Apply\b)",
    r"\bImportant Notice: (A high proficiency in English is required to attend this course\. "
    r".{10,340}?you are required to use a Google Gmail account\.) (?=Application deadline)",
    r"\b(The (?:summer|winter) (?:school|university) is aimed at doctoral students [^.]{10,95}\. "
    r"Second-year Master['’]s students may also apply if [^.]{5,95}\.(?: All discussions are held in [^.]+\.)?)",
    r"\bWho can apply\? (The [\w-]+ program(?:me)? is open to undergraduate students who: "
    r".{50,700}? International students: .{30,340}?\.) (?=Key Dates\b)",
    r"\bCriteria for Admission (The [^.!?]{2,110} application is open to U\.S\. citizens and permanent "
    r"residents\. We welcome applications [^.!?]{10,220}\. To qualify, [^.!?]{10,180}\.)",
    r"\bWhat are the eligibility criteria for [^?]{1,95}\? (We are only considering applicants who "
    r".{10,360}?\.) (?=Beyond these eligibility criteria\b)",
    r"\bEligibility Criteria (Rising [^.]{15,230} are encouraged to apply\. U\.S\. citizenship or "
    r"permanent resident status Application Requirements A [^.]{1,35}\d\.\d and above\.)",
    r"\bRequirements (Current student in good academic standing [^.]{10,320} "
    r"Own transportation and housing arrangements\.)",
    r"\bApplications & Fees (Applications are invited from [^.]{20,280}\.) (?=If you are unsure of your eligibility)",
)


def admission_section(text: str) -> str:
    """A complete labelled answer outranks a partial match to its opening sentence."""
    answers = [m[1].strip() for pattern in _ADMISSION_BLOCKS for m in re.finditer(pattern, text, re.I)]
    if len(answers) == 1 and not _UNRELATED.search(answers[0]):
        return answers[0]
    return ""


_RESEARCH_TITLE = r"Undergraduate (?:Summer )?Research Program(?:me)?"
_CATALOGUE_INTRO = re.compile(
    rf"\b(?P<year>20\d\d) (?P<title>(?:[A-Z][\w'-]+ ){{0,5}}{_RESEARCH_TITLE}) "
    r"(?P<dates>[^.!?]{10,46}) Description:? "
    r"(?P<quote>The (?P=title) \((?P<code>[A-Z]{3,12})\) welcomes (?:carefully selected )?"
    r"undergraduate students from around the world(?: for a (?:[a-z-]+ ){0,4}research experience"
    r"(?: from [A-Z][a-z]+ to [A-Z][a-z]+)?)?\.)"
)
_CATALOGUE_LIMIT = re.compile(
    r"\b(?:only|except|unless|ineligible|eligible|eligibility|restricted|reserved|priority|preference|"
    r"citizen\w*|permanent residents?|nominated|nomination|must|cannot apply|may not apply|"
    r"required to|need to be|not open|not accept\w*|limited to|residing in|studying in)\b", re.I,
)


def _catalogue_audience(text: str) -> str | None:
    """A project supervisor's prerequisites do not describe the whole intake."""
    if "Research Projects" not in text:
        return None
    projects = re.search(r"\bResearch Projects:? Project 0?1:", text)
    if (not projects or not re.search(_RESEARCH_TITLE, text[:projects.start()])
            or not re.search(r"\bProject 0?2:", text[projects.end():])):
        return None
    # For this page structure a failed match must not fall through to the
    # sentence scorer, which would promote a single project's prerequisites.
    intros = list(_CATALOGUE_INTRO.finditer(text))
    if len(intros) != 1 or intros[0].end() > projects.start():
        return ""
    intro, = intros
    before, after = text[:projects.start()], text[projects.end():]
    if _archived(before) or _UNRELATED.search(intro["quote"]):
        return ""
    dates = _date_ranges(intro["dates"])
    if len(dates) != 1:
        return ""
    start, end, span = dates[0]
    if not (start < end and start.year == end.year == int(intro["year"]) and span == intro["dates"]):
        return ""
    sections = after.split("Student Applications ")
    if len(sections) != 2 or not sections[1].startswith(f"The {intro['code']} {intro['year']} "):
        return ""
    for section in (before, sections[1]):
        if any(cue.search(section) for cue in (_CATALOGUE_LIMIT, _LABEL, _INVITE, _AUDIENCE)):
            return ""
    return intro["quote"]


def programme_audience(text: str) -> str:
    """Keep attached restrictions, including semicolon lists. Never clip at a word budget."""
    if not _LEVEL.search(text):
        return _membership_quota(text)
    if (catalogue := _catalogue_audience(text)) is not None:
        return catalogue
    # A joint FAQ heading can introduce several eligibility conditions and
    # then a separate checklist. Keep the whole answer, including exceptions.
    faq = re.compile(
        r"\bWho (?:can|may) apply and what (?:does the application include|should I submit)\?",
        re.I,
    )
    questions = list(faq.finditer(text))
    if questions:
        if len(questions) != 1:
            return ""
        answer = re.match(
            r" (Applicants (?:are|must be) [^?]{20,1100}?[.!]) "
            r"(?=The application (?:process )?includes:|Application materials:)",
            text[questions[0].end():], re.I,
        )
        if (answer and _LEVEL.search(answer[1][len("Applicants "):])
                and not (_UNRELATED.search(answer[1]) or _LABEL.search(answer[1]))):
            return answer[1]
        return ""
    # Eligibility may span several paragraphs, including a separate condition
    # for international applicants. Do not stop at the first GPA requirement.
    sections = re.findall(
        r"\b(?:Confirm )?Eligibility:? (Applicants must .{50,1100}?[.!?]) "
        r"(?=Participation Policy|Application Procedure|How to Apply\b|Funding\b)", text,
    )
    if len(sections) == 1 and _LEVEL.search(sections[0]) and not _UNRELATED.search(sections[0]):
        return sections[0]
    ends = [0, *sentence_ends(text), len(text)]
    sentences = [text[a:b].strip() for a, b in zip(ends, ends[1:]) if a < b]
    matches = []
    for match in _ENROLMENT.finditer(text):
        answer = match[match.lastindex]
        context = text[max(0, match.start() - 110):match.start()] + " " + answer
        if _UNRELATED.search(context) or _LABEL.search(answer) or _archived(context):
            return ""
        matches.append((2, answer))
    for i, sentence in enumerate(sentences):
        question = i and (_LABEL.fullmatch(sentences[i - 1])
                          or re.search(r"\bApplication Who (?:can|may) apply\?$", sentences[i - 1], re.I))
        if question:
            sentence = sentences[i - 1] + " " + sentence
        label = _LABEL.search(sentence)
        invite = _INVITE.search(sentence)
        cue = _AUDIENCE.search(sentence)
        if not (label or invite or cue):
            continue
        if (question or "welcomes undergraduates" in sentence.lower() or "¶" in sentence) and _archived(sentence):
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
        if label and (answer.startswith("& Requirements") or _LABEL.search(answer)):
            continue
        if not first and cue and cue[0].lower().startswith(("applications ", "the ", "open ")):
            answer = sentence[cue.start():]
        if not first and cue and cue[0].lower() == "applicants must be" and sentence[cue.end():].startswith(": "):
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
        return _membership_quota(text)
    best = max(score for score, _ in matches)
    answers = {v for score, v in matches if score == best}
    # An unresolved pair of separate calls must not be joined.
    longest = max(answers, key=len)
    return longest if all(other in longest for other in answers) else ""
