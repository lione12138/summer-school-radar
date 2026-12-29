"""Short notes from explicit eligibility clauses, without inferring who qualifies."""
from __future__ import annotations

import re

from .date_extraction import _safe_parse_date
from .detail_content import has_navigation


# Do not isolate a rule from an exception, a separate funding track or an
# earlier intake. Asterisks often point to omitted transfer-student footnotes.
_AMBIGUOUS = re.compile(
    r"(?<!region)\*|…|\.\.\.|\b(?:except(?:ion)?s?|unless|however|instead|alternatively|waiv\w*|exempt\w*|"
    r"scholarships?|funding|grants?|last year|previously|optional(?! practical training)|"
    r"(?<!experience is )(?<!skills are a plus, but are )not (?:required|mandatory)|recommended|prefer(?:red|ence|ably)|"
    r"younger|under \d+|minors?|parental|maximum age|age (?:limit|cap)|no older|consent|aged? \d+|"
    r"may (?:also )?(?:apply|be considered|be eligible)|also (?:eligible|apply|welcome)|"
    r"recent graduates|transfer students|case.by.case|does not apply|no longer|if)\b", re.I,
)
_START = r"(?:^|[.;] )"
_MUST = r"(?:(?:all )?(?:applicants|participants|students|you) )?must "
_AGE = re.compile(
    rf"{_START}(?:(?:{_MUST})?be |{_MUST}be US citizens? or permanent residents?, )?"
    r"(?P<minimum>at least )?(?P<age>1[5-9]|2[0-9]|30) years(?: old| of age)?(?P<plus> or older)?"
    r"(?P<start> (?:at the start of the program(?:me)?|by (?:the )?time of (?:the )?program(?:me)?))?"
    r"(?=$|[.;]| Full-time rising | US citizens, )", re.I,
)
_FALL = re.compile(
    rf"(?:{_START}{_MUST}be enrolled as undergraduates?|"
    rf"(?:{_START}| US Citizen or Permanent Resident )"
    rf"Enrollment in an accredited college or university as an undergraduate|{_START}"
    r"(?:To be eligible for the [\w -]+ program, )?you must be a US citizen, national, or permanent resident, "
    r"and enrolled as an undergraduate student (?P<degrees>pursuing a bachelor's or associate's degree))"
    r" in (?:Fall|Autumn) (?P<year>20\d\d)(?=$|[.;]| Personal Health Insurance$)", re.I,
)
_CUTOFF = re.compile(
    rf"{_START}(?:The key rule: )?(?P<verb>{_MUST}have completed )?at least (?P<n>[2-4]) "
    r"full years of university study(?(verb)| completed) (?P<when>by|before) "
    r"(?P<date>\d{1,2} [a-z]+ 20\d\d),? and still (?:be )?enrolled "
    r"when the program(?:me)? (?:begins|starts)(?=$|[.;])", re.I,
)
_REMAINING = re.compile(
    rf"{_START}{_MUST}have at least one semester of undergraduate study remaining after completing "
    r"the (?:[\w-]+ )?program(?:me)? \(graduate in or after ([a-z]+) (20\d\d)\)(?=$|[.;])", re.I,
)


def _timing(text: str) -> tuple[str, str] | None:
    if m := _FALL.search(text):
        if m["degrees"]:
            return (f"Bachelor’s or associate degree enrolment in autumn {m['year']}",
                    f"{m['year']} 年秋季须在读本科或副学士课程")
        return f"Undergraduate enrolment in autumn {m['year']}", f"{m['year']} 年秋季须有本科生学籍"
    if m := _CUTOFF.search(text):
        if cutoff := _safe_parse_date(m["date"]):
            when = f"{cutoff.year} 年 {cutoff.month} 月 {cutoff.day} 日"
            when = f"{when}前（不含当日）" if m["when"].lower() == "before" else f"截至 {when}"
            return (f"Complete at least {m['n']} years at university {m['when']} {m['date']} · Still enrolled at the start",
                    f"{when}须已完成至少 {m['n']} 年大学学业，项目开始时仍须在读")
    if m := _REMAINING.search(text):
        if month := _safe_parse_date(f"1 {m[1]} {m[2]}"):
            return ("At least 1 undergraduate semester left after the programme · "
                    f"Graduation in {m[1]} {m[2]} or later",
                    f"项目结束后本科须至少还剩 1 个学期 · 最早于 {month.year} 年 {month.month} 月毕业")
    return None


_STUDY = (
    (rf"{_START}{_MUST}be full-time undergraduates,? and have at least one academic term remaining "
     r"after the program(?:me)?(?=$|[.;])",
     "Full-time undergraduates with at least 1 term left after the programme",
     "全日制本科生，项目结束后须至少还剩 1 个学期"),
    (rf"{_START}{_MUST}have completed their sophomore or junior year of undergraduate training before "
     r"the start of the program(?:me)?(?=$|[.;])",
     "Complete undergraduate year 2 or 3 before the start", "项目开始前须已读完本科二年级或三年级"),
    (rf"{_START}(?:the applicant|you) must be enrolled in a program(?:me)? at bachelor level, "
     r"or document that the course is approved into the applicant's current study program(?:me)?(?=$|[.;])",
     "Bachelor’s students or proof of course approval for your current programme",
     "本科在读，或提供本课程获现就读项目认可的证明"),
    (r"\bapplicants must be undergraduate students who: [^.;]{0,170}(?:; and )?"
     r"At (?:the )?minimum, have completed their first "
     r"year of undergraduate study at the time the (?:summer )?program(?:me)? begins(?:; and)? "
     r"Are not graduating before the (?:summer )?program(?:me)? begins, and "
     r"(?P<after>after the (?:summer )?program(?:me)? ends )?will resume undergraduate studies "
     r"for at least 1 semester or (?:1 )?quarter(?(after)| after the program(?:me)? ends)(?=$|[.;])",
     "Finish undergraduate year 1 by the start · Return for at least 1 semester or quarter afterwards",
     "开始时须已读完本科一年级，结束后须继续读本科至少 1 个学期或学季"),
    (rf"{_START}{_MUST}not complete a bachelor's degree until after the program(?:me)? ends(?=$|[.;])",
     "Complete your bachelor’s degree only after the programme ends", "本科毕业时间须晚于项目结束日"),
    (rf"{_START}(?:\w+ ){{0,2}}Fellowships are awarded to undergraduate students who will have completed "
     r"their junior year at colleges or universities by the start of the fellowship period ?\. "
     r"Students who will graduate before the fellowship begins are not eligible to apply(?=$|[.;])",
     "Finish undergraduate year 3 by the start · No graduation before then",
     "开始时须已读完本科三年级，且此前尚未毕业"),
    (rf"{_START}Students graduating prior to the start of the internship(?: \([a-z]+ 20\d\d\))? "
     r"are not eligible to apply(?=$|[.;])",
     "Students graduating before the internship starts cannot apply", "实习开始前已毕业者不可申请"),
    (rf"{_START}Only applicants who will remain enrolled in their current institution and academic program(?:me)? "
     r"throughout the 20\d\d [A-Z]+ period \([0-9a-z –-]+\) are eligible to apply(?=$|[.;])",
     "Stay enrolled at the same institution and in the same programme throughout",
     "项目全程须在原院校及原专业项目保持在读状态"),
    (rf"{_START}{_MUST}have completed at least two years of undergraduate study by the summer of their "
     r"participation and must plan to be enrolled in an undergraduate degree program(?:me)? during the "
     r"following fall semester/quarter\. Applicants must not already hold a bachelor's degree(?=$|[.;])",
     "At least 2 undergraduate years by summer · No bachelor’s yet · Plan to continue that autumn",
     "参加当年夏季须已读完至少两年本科，尚未取得学士学位，且计划秋季继续读本科"),
    (rf"{_START}Enrol(?:l)?ment throughout the program(?:me)? and full attendance are required\. "
     r"Applicants who already hold a master's degree by that summer are ineligible(?=$|[.;])",
     "Stay enrolled throughout · Ineligible if you hold a master’s by that summer",
     "项目全程须在读，参加当年夏季已取得硕士学位者不可申请"),
    (r"^Full-time sophomore and junior undergraduate students enrolled in a US university or college "
     r"at the dates of the program(?:me)?\.?$",
     "Full-time undergraduate in year 2 or 3 during the programme", "项目期间须为全日制本科二或三年级学生"),
    (rf"{_START}Have completed at least one academic year at the home university(?=$|[.;])",
     "At least 1 academic year completed at your home university", "须在本校读满至少 1 学年"),
    (rf"{_START}The program(?:me)? is open to bachelor's and master's students(?=$|[.;]| from )",
     "Open to bachelor’s and master’s students", "面向本科生及硕士生"),
)


def study_requirements(eligibility: str) -> tuple[str, str] | None:
    """Use only explicit terms. Caller checks the eligibility source and its attribution."""
    text = " ".join(eligibility.split()).replace("’", "'")
    text = re.sub(r"\bU\.S\.(?= (?:Applicants|Students|Participants) must )", "US.", text).replace("U.S.", "US")
    if not text or has_navigation(text) or _AMBIGUOUS.search(text):
        return None
    if sum(len(rule.findall(text)) for rule in (_FALL, _CUTOFF, _REMAINING)) > 1:
        return None
    age = None
    stage = _timing(text)
    if m := _AGE.search(text):
        if not (m["plus"] or m["minimum"]) or len(_AGE.findall(text)) > 1:
            return None
        years = m["age"]
        age = ((f"At least {years} by the start", f"项目开始时须年满 {years} 岁") if m["start"]
               else (f"At least {years}", f"年满 {years} 岁"))
        tail = text[m.end():]
        if tail.startswith(" Full-time rising sophomore, junior, or senior at ") and (
            "(must not have already graduated)" in tail
        ):
            stage = "Full-time, entering years 2–4 of undergraduate study", "全日制本科，即将升入二至四年级"
        if re.match(r" US citizens, permanent residents, (?:[\w-]+ eligible )?Juniors, seniors, or master's students ", tail):
            stage = "Juniors, seniors or master’s students", "本科三、四年级或硕士生"
    for pattern, en, zh in _STUDY:
        if re.search(pattern, text, re.I):
            if stage:
                return None
            stage = en, zh
    if age and stage:
        return f"{age[0]} · {stage[0]}", f"{age[1]} · {stage[1]}"
    return age or stage
