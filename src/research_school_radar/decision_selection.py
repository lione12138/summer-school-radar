"""Closed-vocabulary admissions notes from a single cited administrative excerpt."""
from __future__ import annotations

import re

Note = tuple[str, str]
_NON_ADMISSION = re.compile(
    r"\b(?:grant|scholarship|bursary|stipend|funding|housing|hotel|accommodation|"
    r"waiting list|waitlist|poster|room|travel|childcare|reimbursement|waiver|financial aid|discount)s?\b", re.I,
)
_PAST = re.compile(r"\b(?:formerly|archiv\w*|last year|past cohorts?|previous (?:editions?|years?))\b", re.I)


def _sentences(text: str) -> list[str]:
    # Do not turn a substring of a conditional sentence into a general rule.
    if not text or len(text) > 3500 or re.search(r"[<>…]|\.\.\.", text):
        return []
    cleaned = " ".join(text.replace("’", "'").split())
    return [s.rstrip(".") for s in re.split(r"(?<!\b[A-Za-z]\.)(?<=[.!?])\s+", cleaned)]


_EXPERIENCE = r"(?:previous|prior) research experience"
_DECISIONS = (
    (rf"(?:no {_EXPERIENCE} (?:is )?(?:required|necessary|needed)|"
     rf"{_EXPERIENCE} is not (?:required|necessary|needed)|"
     rf"it is not necessary for applicants (?:to )?have {_EXPERIENCE})",
     ("Prior research experience is not required.", "不要求已有科研经历。")),
    (rf"{_EXPERIENCE} is (?:preferred|helpful|recommended)[, ]+but not (?:required|necessary|essential)",
     ("Prior research experience is preferred but optional.", "有科研经历更受欢迎，但并非硬性要求。")),
    (rf"{_EXPERIENCE} is (?:required|necessary|mandatory)",
     ("Prior research experience is required.", "须具备科研经历。")),
    (rf"{_EXPERIENCE} is (?:a plus|preferred|an advantage)",
     ("Prior research experience is an advantage.", "有科研经历是加分项。")),
    (r"(?:selection will take place|applications (?:are|will be) (?:assessed|reviewed)) on a rolling basis",
     ("Applications are reviewed on a rolling basis.", "项目分批审核申请。")),
    (r"(?:qualified |eligible )?(?:applicants|students|participants) (?:are|will be) "
     r"(?:admitted|accepted|selected) on a first[ -]come,? first[ -]served basis",
     ("Places for eligible applicants are allocated in application order.", "符合条件者按报名先后顺序录取。")),
    (r"outstanding undergraduate students may be admitted on an exceptional basis",
     ("Exceptional undergraduate applicants may be admitted.", "表现突出的本科生有机会破格录取。")),
)

_PRIORITIES = (
    (r"(?:applicants|students) in the first two years of their (?:Ph\.?D|doctorate)",
     ("first- and second-year doctoral students", "博士一年级和二年级学生")),
    (r"students outside of the university", ("students from other universities", "外校学生")),
    (r"(?:applicants|students) from countries underrepresented in our graduate programmes?",
     ("applicants from countries underrepresented in the host's graduate programmes",
      "来自主办方研究生项目中生源较少国家的申请人")),
    (r"students who have not completed an NSF URE internship program",
     ("students who have not completed an NSF URE internship", "未完成过 NSF URE 实习的学生")),
    (r"in-person participants", ("in-person participants", "线下参加者")),
)

_FIELDS = {
    "engineering": "工程学", "physics": "物理学", "mathematics": "数学",
    "computer science": "计算机科学", "statistics": "统计学", "economics": "经济学",
}
_CV_SELECTION = ("Selection is based on a CV and motivation letter.", "评审依据为简历和动机信。")
_CV_LABEL = r"selection criteria:\s*based on (?:a )?CV and (?:a )?motivation letter"
# Some official pages collapse an entire factsheet into one line. Only allow
# aid alongside a separately labelled, complete, unqualified selection field.
_FACTSHEET = re.compile(
    r"number of participants: (?:limited to )?[1-9]\d{0,2} (?:students|participants) "
    r"registration: (?:free but )?(?:mandatory|required) "
    rf"{_CV_LABEL}(?: support: (?:travel and )?(?:housing|accommodation) costs "
    r"will be covered(?: through a travel grant)?)?"
    r"(?: further information is available on our website: ht\S*)?\.?", re.I,
)

# Only a complete list of supported criteria may be translated. A partially
# recognised list could lose a mandatory requirement or its qualifier.
_CRITERIA = {
    "academic preparation": "学术准备", "academic record": "学业成绩",
    "academic and technical preparation": "学术与技术基础", "academic background": "学术背景",
    "research interests": "研究兴趣", "scientific interests": "科研兴趣", "research aptitude": "科研潜力",
    "motivation": "参加动机", "scientific curiosity": "科研好奇心", "research experience": "科研经历",
    "lab experience": "实验室经历", "letter of recommendation": "推荐信",
    "potential to benefit from the program": "预期学习收获",
    "the anticipated educational benefit of participation": "预期学习收获",
    "the information provided in their motivation letter": "动机信内容",
}


def _selection(sentence: str) -> Note | None:
    if re.fullmatch(_CV_LABEL, sentence, re.I):
        return _CV_SELECTION
    degree = re.fullmatch(
        r"admission requirements:?\s+(?:a )?master(?:'s)? degree in ([a-z ]+)", sentence, re.I,
    )
    if degree and (field := _FIELDS.get(degree[1].lower())):
        return f"Admission requires a master's degree in {degree[1].lower()}.", f"申请须具备{field}硕士学位。"
    if re.fullmatch(r"basic knowledge of python(?: programming)? \(mandatory\)", sentence, re.I):
        return "Basic Python programming skills are required.", "须具备 Python 编程基础。"
    text = re.sub(r"^(?:other considerations|eligibility|selection criteria|A):\s*", "", sentence, flags=re.I)
    for pattern, note in _DECISIONS:
        if re.fullmatch(pattern, text, re.I):
            return note
    early = re.fullmatch(
        r"(?:please note that )?the first ([1-9]\d{0,2}) (?:eligible )?applicants will be automatically "
        r"accepted on a first[ -]come,? first[ -]served basis", text, re.I,
    )
    if early:
        return (f"The first {early[1]} eligible applicants are admitted in application order.",
                f"符合条件的申请人中，前 {early[1]} 名按报名顺序录取。")
    if priority := re.fullmatch(r"(?:preference|priority)(?: in admission)? (?:is|will be) given to (.+)", text, re.I):
        member = re.fullmatch(
            r"ph\.?d students from institutions that belong to (?:the )?((?-i:[A-Z]{2,8}))", priority[1], re.I,
        )
        if member:
            return (f"Priority goes to doctoral students from {member[1]} member institutions.",
                    f"优先考虑 {member[1]} 成员机构的博士生。")
        for pattern, (en, zh) in _PRIORITIES:
            if re.fullmatch(pattern, priority[1], re.I):
                return f"Priority goes to {en}.", f"优先考虑{zh}。"
    match = re.fullmatch(
        r"(?:applicants|students|participants|candidates|applications) (?:are|will be) "
        r"(?:chosen|evaluated|selected) based (?:on|upon) (?:their )?(.+)", text, re.I,
    )
    if match:
        criteria = re.split(r", (?:and )?", match[1].lower())
        if criteria[-1] not in _CRITERIA:
            criteria[-1:] = criteria[-1].rsplit(" and ", 1)
        if all(c in _CRITERIA for c in criteria):
            en = "Reviewers assess " + match[1] + "."
            return en, "评审依据包括" + "、".join(_CRITERIA[c] for c in criteria) + "。"
    return None


def selection_note(text: str) -> Note | None:
    """Offer one unambiguous selection fact, never turn aid priority into admission priority."""
    if text and len(text) <= 3500 and not re.search(r"[<>]", text) and _FACTSHEET.fullmatch(" ".join(text.split())):
        return _CV_SELECTION
    if _PAST.search(text) or _NON_ADMISSION.search(text) or re.search(
        r"\b(?:except|exceptions?|unless|only if|however|formerly|no longer|does not apply|ineligible|"
        r"subject to|disregard|incorrect|outdated|correction|for example)\b", text, re.I,
    ):
        return None
    matches = {note for sentence in _sentences(text) if (note := _selection(sentence))}
    if len(matches) == 1:
        en, zh = matches.pop()
        if len(en) <= 175 and len(zh) <= 90:
            return en, zh
    return None


_SMALL = "zero one two three four five six seven eight nine ten eleven twelve".split()
_COUNT = r"(?:[1-9]\d{0,5}|" + "|".join(_SMALL[1:]) + r")"
_INTAKE = rf"(?P<places>{_COUNT}) (?:highly[- ]qualified )?(?:students|applicants|participants|fellows)"
_POOL = rf"(?P<over>over |more than )?(?P<pool>{_COUNT}) (?P<unit>applications|applicants)"
_YEAR = r"(?P<year>20\d\d)"
_REPORT = re.compile(
    r"(?:(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), )?"
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
    rf" (?:[1-9]|[12]\d|3[01]), {_YEAR} (?:[A-Za-z-]+ ){{0,18}}"
    rf"(?P<host>[A-Z]{{2,8}}) welcomed (?P<places>{_COUNT}) students to the annual "
    r"(?P<school>Undergraduate|Summer|Winter) School"
    r"(?: for (?:[A-Z][a-z]+ ){1,8}\([A-Z]{2,10}\)(?: for the \d{1,2}(?:st|nd|rd|th) year running)?)?",
)
_HISTORY = (
    rf"{_INTAKE} out of {_POOL} were (?:selected|admitted|accepted) for {_YEAR}",
    rf"in {_YEAR},? {_INTAKE} were (?:selected|admitted|accepted) from {_POOL}",
    rf"in {_YEAR},? we received {_POOL} and (?:selected|admitted|accepted) (?P<places>{_COUNT})(?: students)?",
    rf"in {_YEAR},? (?P<places>{_COUNT}) (?:out )?of {_POOL} were (?:selected|admitted|accepted)",
    rf"(?P<name>(?-i:[A-Z]{{2,8}}-[A-Z]{{1,5}})) {_YEAR} welcomed {_INTAKE} selected from {_POOL}"
    r"(?: to participate in the program(?:me)?(?: at [^,;:.]+)?)?",
)
_RATE = re.compile(
    r"(?:please note (?:that )?)?(?:the )?(?:acceptance|admission) rate "
    rf"(?:(?:for|in) {_YEAR}|(?:in|over|for) the (?:previous|past|last) (?P<editions>{_COUNT}) editions) "
    r"(?:was|has been) (?P<approx>around |about |approximately )?(?P<rate>[1-9]\d?(?:\.\d{1,4})?|100)%"
    r"(?: due to great interest and limited places)?", re.I,
)


def _number(value: str) -> int:
    return int(value) if value.isdecimal() else _SMALL.index(value.lower())


def _history(sentence: str, year: int) -> Note | None:
    # The dateline belongs to the news item. It need not be the cohort year,
    # and the number welcomed is attendance, not the number of offers.
    if report := _REPORT.fullmatch(sentence):
        if int(report["year"]) >= year:
            return None
        school = {"Undergraduate": "本科生学校", "Summer": "暑校", "Winter": "冬校"}[report["school"]]
        count = _number(report["places"])
        return (f"A {report['year']} report says {report['host']} welcomed {count} students to its annual "
                f"{report['school']} School.",
                f"据 {report['year']} 年报道，{report['host']} 的年度{school}迎来了 {count} 名学生。")
    sentence = re.sub(r"^(?:the )?(20\d\d) (acceptance|admission) rate ", r"\2 rate in \1 ", sentence, flags=re.I)
    if m := _RATE.fullmatch(sentence):
        if m["year"]:
            if int(m["year"]) >= year:
                return None
            en, zh = m["year"], m["year"] + " 年"
        else:
            count = _number(m["editions"])
            if not 2 <= count <= 20:
                return None
            en, zh = f"the previous {count} editions", f"此前 {count} 届"
        rate = m["rate"] + "%"
        return (f"The acceptance rate for {en} was {'about ' if m['approx'] else ''}{rate}.",
                f"{zh}的录取率{'约' if m['approx'] else ''}为 {rate}。")
    attendance = re.fullmatch(
        rf"in {_YEAR},? (?P<places>{_COUNT}) (?:students|participants) "
        r"(?:attended|participated in) (?:the|our) (?:summer school|winter school|program(?:me)?|course)", sentence, re.I,
    )
    if attendance and int(attendance["year"]) < year:
        number = _number(attendance["places"])
        return (f"In {attendance['year']}, {number} people attended.", f"{attendance['year']} 年有 {number} 人参加。")
    for pattern in _HISTORY:
        if not (m := re.fullmatch(pattern, sentence, re.I)):
            continue
        then, places, pool = int(m["year"]), _number(m["places"]), _number(m["pool"])
        if then >= year or places > pool:
            return None
        name = m.groupdict().get("name") or ""
        unit = m["unit"].lower()
        unit_zh = "名申请人" if unit == "applicants" else "份申请"
        return (f"In {then}, {places} were selected from {'over ' if m['over'] else ''}{pool} {unit}"
                + (f" for {name}." if name else "."),
                f"{name + ' ' if name else ''}{then} 届从{'超过 ' if m['over'] else ' '}{pool} {unit_zh}中选出 {places} 人。")
    return None


def history_note(text: str, year: int) -> Note | None:
    """Keep the stated time window and qualifiers. Never calculate a rate from counts."""
    if re.search(
        r"\b(?:scholarships?|grants?|bursaries|for example|incorrect|outdated|correction|"
        r"mistake|false|myth|misleading|denies|denied|unverified|not true)\b", text, re.I,
    ):
        return None
    matches = [note for sentence in _sentences(text) if (note := _history(sentence, year))]
    return matches[0] if len(matches) == 1 else None
