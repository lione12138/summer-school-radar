"""Short notes from explicit eligibility clauses, without inferring who qualifies."""
from __future__ import annotations

import re

from .application_access import access_flags, undergraduate_routes
from .application_routes import MEDICAL_INVITATION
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
_DEGREE_PROGRESS = re.compile(
    r"^(?:The (?:(?-i:[A-Z][\w-]*) ){0,6}(?:program(?:me)?|school) is an opportunity for )?"
    r"university students from STEM fields who have not yet started a PhD program(?:me)? and have "
    r"completed at least two years of their degree by (?P<date>[a-z]+ \d{1,2}(?:st|nd|rd|th)?,? 20\d\d) ?(?=$|[.;])",
    re.I,
)
_SPRING_GRADUATION = re.compile(
    rf"{_START}Students who will graduate at the end of the spring (20\d\d) term are not eligible "
    r"for this program(?:me)?(?=$|[.;])", re.I,
)
_AFTER_SUMMER = re.compile(
    r"^(?:The (?:summer )?program(?:me)?|(?-i:[A-Z][\w@-]*)) is open to undergraduate students who "
    r"(?:are US citizens, (?:US nationals, )?or permanent residents, who )?will still be enrolled "
    r"as undergraduates after summer (20\d\d)(?=$|[.;]|, and who can take part in person )", re.I,
)
_TIMINGS = (_FALL, _CUTOFF, _REMAINING, _DEGREE_PROGRESS, _SPRING_GRADUATION, _AFTER_SUMMER)


def _timing(text: str) -> tuple[str, str] | None:
    if m := _DEGREE_PROGRESS.search(text):
        if cutoff := _safe_parse_date(m["date"]):
            return (f"STEM students who have not started a PhD · Complete at least 2 years of study by {m['date']}",
                    f"STEM 专业在读，尚未开始读博，截至 {cutoff.year} 年 {cutoff.month} 月 {cutoff.day} 日"
                    "已完成至少两年学位课程")
    if m := _SPRING_GRADUATION.search(text):
        return (f"Students graduating at the end of spring term {m[1]} are ineligible",
                f"{m[1]} 年春季学期末毕业者不可申请")
    if m := _AFTER_SUMMER.search(text):
        return f"Still enrolled as an undergraduate after summer {m[1]}", f"{m[1]} 年夏季结束后仍须本科在读"
    if m := _FALL.search(text):
        if m["degrees"]:
            return (f"Bachelor’s or associate degree enrolment in autumn {m['year']}",
                    f"{m['year']} 年秋季须在读本科或副学士课程")
        return f"Undergraduate enrolment in autumn {m['year']}", f"{m['year']} 年秋季须有本科生学籍"
    if m := _CUTOFF.search(text):
        if cutoff := _safe_parse_date(m["date"]):
            when = f"{cutoff.year} 年 {cutoff.month} 月 {cutoff.day} 日"
            when = f"{when}前（不含当日）" if m["when"].lower() == "before" else f"截至 {when}"
            en = f"Complete at least {m['n']} years at university {m['when']} {m['date']} · Still enrolled at the start"
            zh = f"{when}须已完成至少 {m['n']} 年大学学业，项目开始时仍须在读"
            # A separate track may have an experience requirement. Match all
            # the remaining clauses and retain its name and timing.
            if extra := re.fullmatch(
                r"\. Your degree must be in a Life Science or directly related field\. "
                r"The Open Program requires at least ([1-9]\d?) months of laboratory or research project "
                r"experience before you apply\.", text[m.end():],
            ):
                en += (f" · Life sciences or directly related degree · Open Program requires at least {extra[1]} "
                       "months of lab or research project experience before applying")
                zh += (f" · 生命科学或直接相关专业 · Open Program 要求申请前已有至少 {extra[1]} 个月的实验室"
                       "或科研项目经历")
            return en, zh
    if m := _REMAINING.search(text):
        if month := _safe_parse_date(f"1 {m[1]} {m[2]}"):
            return ("At least 1 undergraduate semester left after the programme · "
                    f"Graduation in {m[1]} {m[2]} or later",
                    f"项目结束后本科须至少还剩 1 个学期 · 最早于 {month.year} 年 {month.month} 月毕业")
    return None


_STUDY = (
    (r"^The program(?:me)? is open to upper-level students from around the world who are enrolled to study "
     r"natural sciences, life sciences, medicine, engineering, or related fields\.?$",
     "Upper-level students studying natural sciences, life sciences, medicine, engineering or related fields",
     "面向自然科学、生命科学、医学、工程或相关专业的高年级在读学生"),
    (r"^PhD students and early-career researchers whose work connects physics and AI\.?$",
     "PhD students and early-career researchers working on physics and AI",
     "面向从事物理与人工智能交叉研究的博士生和早期研究人员"),
    (r"^Graduate students worldwide studying rotating, stratified fluids\. Fellows must attend all eight weeks "
     r"at 40 hours per week\.?$",
     "Graduate students studying rotating, stratified fluids · Fellows must attend all 8 weeks, 40 hours a week",
     "面向研究旋转分层流体的研究生 · 获选学员须参加全部 8 周，每周 40 小时"),
    (r"^・Full-time students enrolled at one of our partner universities 協定校に在籍する正規のフルタイム学生であること "
     r"・At least two years of undergraduate study completed before the program プログラム開始までに学部2年以上を修了していること "
     r"・Must remain at least one semester in the current university after the program "
     r"プログラム終了後、引き続き現在の大学に1セメスター以上在籍予定であること$",
     "Full-time at a partner university · Complete at least 2 undergraduate years before the start · "
     "Stay at that university for at least 1 semester afterwards",
     "合作院校全日制在读，开始前须已读完至少两年本科，结束后须在原校继续就读至少 1 个学期"),
    (r"^Sophomores or juniors majoring in (?![^.]*\b(?:seniors?|freshmen|graduates?|students?)\b)"
     r"[\w, -]{2,100} \(cannot have graduated before the fellowship\)(?=$|[.;])",
     "Undergraduate year 2 or 3 · No graduation before the fellowship",
     "本科二或三年级，项目开始前尚未毕业"),
    (rf"{_START}We welcome applications from (?:mature, well-qualified )?undergraduates who have completed "
     r"their sophomore or junior year of college(?=$|[.;])",
     "Applications welcomed from undergraduates who have completed year 2 or 3",
     "欢迎已读完本科二或三年级的在读学生申请"),
    (r"^(?:To be eligible, students must be US citizens, (?:US nationals, )?or US permanent residents |"
     r"Applicants must be )enrolled/continuing in STEM undergraduate program(?:me)?s\.?$",
     "Enrolled or continuing in a STEM undergraduate programme", "在读或继续就读 STEM 本科课程"),
    (rf"(?:{_START}|, and )you must be enrolled at an undergraduate institution the summer of your internship"
     r"(?=$|[.;])", "Enrolled at an undergraduate institution during the internship summer",
     "实习当年夏季须在本科院校就读"),
    (r"^The program(?:me)? is open to undergraduate students from universities worldwide who are currently "
     r"pursuing a bachelor's degree(?=$|[.;]| in )",
     "Currently studying for a bachelor’s degree", "目前在读学士学位课程"),
    (r"^The (?:(?-i:[A-Z][\w-]*) ){0,4}(?:school|program(?:me)?) is designed for upper-level undergraduate students "
     r"and early graduate students(?=$|[.;]| interested in )",
     "Intended for upper-level undergraduates and early-stage graduate students",
     "面向本科高年级和研究生低年级学生"),
    (r"^The (?:school|program(?:me)?) is intended for final-year undergraduate students, graduate students, "
     r"and postdoctoral researchers(?=$|[.;]| in )",
     "Intended for final-year undergraduates, graduate students and postdocs",
     "面向本科最后一年学生、研究生及博士后"),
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
    (r"(?:\bapplicants must be undergraduate students who(?: are)?: [^.;]{0,170}(?:; and )?"
     r"|^Enrolled in colleges or universities in Asia that award a bachelor's degree \(or its equivalent\); and )"
     r"At (?:the )?minimum, have completed their first "
     r"year of undergraduate study at the time the (?:summer )?program(?:me)? begins(?:[;,] and)? "
     r"Are not graduating before the (?:summer )?program(?:me)? begins, and "
     r"(?P<after>after the (?:summer )?program(?:me)? ends )?will resume undergraduate studies "
     r"for at least (?:1|one) semester or (?:(?:1|one) )?quarter(?(after)| after the program(?:me)? ends)(?=$|[.;])",
     "Finish undergraduate year 1 by the start without graduating · Return for at least 1 semester or quarter afterwards",
     "开始时须已读完本科一年级且尚未毕业，结束后须继续读本科至少 1 个学期或学季"),
    (r"^Full-time registered undergraduates or graduates at your home university during your stay at "
     r"(?-i:[A-Z]{2,12})[.;]? Have completed at least two years of undergraduate studies in the relevant "
     r"major by the start of this program(?:me)?(?=$|[.;]| Excellent academic record\b)",
     "Full-time undergraduate or graduate student at your home university throughout · "
     "Complete at least 2 undergraduate years in the relevant major by the start",
     "项目期间须在原校全日制就读本科或研究生，开始时已完成至少两年相关专业本科学习"),
    (r"^Current student in good academic standing that has completed one year of undergraduate coursework "
     r"in biology or biomedical related fields(?=$|[.;]| Interested in considering a career in research\b)",
     "Current student in good standing with 1 year of undergraduate biology or biomedical coursework",
     "在读且学业状况良好，已完成一年生物学或生物医学相关本科课程"),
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


def _qualified_invitation(text: str) -> tuple[str, str] | None:
    """Keep the qualification attached to a complete invitation, never a standalone requirement."""
    if m := re.fullmatch(
        r"Applicants must be interested in life sciences and be in the prefinal-year at the time of application, "
        r"i\.e\. in the 3rd year of a 4-year bachelor's program, in the 2nd year of a 3-year bachelor's program, "
        r"in the 4th year of a 5-year program, in the 1st year of a 2-year master's program, or in the 5th year "
        r"of a 6-year program\. Students who are interested in enrolling in our PhD program at ([A-Z]{2,12}) "
        r"are encouraged to apply\. Because of a highly competitive selection process, applications from "
        r"non-prefinal students and students in a PhD course are not considered\.", text,
    ):
        return (f"Interest in life sciences · Penultimate year at application, including year 1 of a 2-year "
                f"master’s · PhD students ineligible · Those considering a PhD at {m[1]} are encouraged to apply",
                f"对生命科学感兴趣，申请时须为毕业前一年（含两年制硕士一年级）。在读博士不可申请，鼓励有意在 {m[1]} 读博者申请")
    if m := re.fullmatch(
        r"Applicants should plan to start graduate study in physics in (20\d\d) or later and know classical "
        r"and quantum mechanics before the school begins\.", text,
    ):
        return (f"Applicants should plan to begin graduate study in physics in {m[1]} or later "
                "and know classical and quantum mechanics before the school starts",
                f"申请者应计划在 {m[1]} 年或之后开始攻读物理学研究生学位，并在开课前掌握经典力学与量子力学")
    if text == ("Applicants at all career stages, from high school students to senior faculty, "
                "may apply across disciplines."):
        return ("All disciplines and career stages, from high school students to senior faculty",
                "各学科、各学习和职业阶段均可申请，从高中生到资深教师均可")
    if text == ("Undergraduate students from a variety of academic backgrounds are encouraged to apply, "
                "including biology, chemistry, engineering, environmental science, marine science, and materials science."):
        return ("Undergraduates from a range of fields are encouraged to apply, including biology, chemistry, "
                "engineering, environmental science, marine science and materials science",
                "鼓励不同专业的本科生申请，包括生物、化学、工程、环境科学、海洋科学及材料科学等")
    if text == ("The summer university is aimed at doctoral students whose thesis touches on Food Studies. "
                "Second-year Master's students may also apply if they plan to continue to a doctorate. "
                "All discussions are held in English."):
        return ("For PhD students whose thesis covers food studies · Second-year master’s students planning "
                "a doctorate may also apply",
                "面向论文涉及食物研究的博士生，计划继续读博的硕士二年级学生也可申请")
    if re.fullmatch(
        r"Applicants must be: Pursuing an undergraduate degree Graduating no sooner than December after "
        r"the summer they participate\* (?:A US Citizen or Permanent Resident of the US )?\*Students who "
        r"are graduating from a 2-year degree program(?:me)? are eligible to participate so long as they "
        r"are enrolled and will start the remaining portion of a full bachelor's degree in the fall "
        r"after their summer participation\.?", text, re.I,
    ):
        return ("No graduation before December of the programme year · Two-year degree graduates may "
                "participate if enrolled to continue a bachelor’s degree starting that autumn",
                "本科生最早于参加当年 12 月毕业。两年制学位毕业生如已注册并将在当年秋季续读本科，也可参加")
    if re.fullmatch(
        r"Undergraduates currently attending any US university and who have preferably completed their "
        r"junior year by the beginning of the summer are eligible\. Highly qualified sophomore students "
        r"will be considered as well\.?", text, re.I,
    ):
        return ("US university undergraduates · Completing year 3 by summer is preferred · "
                "Strong second-year students also considered",
                "美国大学本科在读，优先考虑夏季开始时已读完三年级者，也会考虑优秀的二年级学生")
    if m := MEDICAL_INVITATION.fullmatch(text):
        return (f"{m[1]} medical students entering year 2 with an oncology research interest, a mentor and a lab "
                "are encouraged to apply",
                f"鼓励 {m[1]} 医学院即将升入二年级、有志从事肿瘤研究且已确定主导师和实验室的学生申请")
    if re.fullmatch(r"Any PhD students or early[- ]career researchers working at the intersection of physics "
                    r"and AI may apply to the summer school\.?", text, re.I):
        return ("PhD students or early-career researchers working on physics and AI",
                "从事物理与人工智能交叉研究的博士生或早期研究人员可申请")
    if (text.startswith("Enrolled as an undergraduate student in good standing ")
            and "us_exception" in access_flags(text)):
        # The non-REU exception doesn't say that the age threshold itself can be waived.
        if "At least 18 years of age at the start of the program." in text:
            return ("Normally an undergraduate in good standing planning to graduate in the US, 18+ at the start · "
                    "One extra non-REU place possible if funded",
                    "常规要求为本科在读、学业良好、计划在美国院校完成学位，项目开始时年满 18 岁。视经费可能另设 1 个非 REU 名额")
    return None


def study_requirements(eligibility: str) -> tuple[str, str] | None:
    """Use only explicit terms. Caller checks the eligibility source and its attribution."""
    text = " ".join(eligibility.split()).replace("’", "'")
    text = re.sub(r"\bU\.S\.(?= (?:Applicants|Students|Participants) must )", "US.", text).replace("U.S.", "US")
    # A regional host directory can place the academic-year list before a
    # separate language policy and a country-definition footnote.
    if (m := re.fullmatch(
        r"(?P<study>[^*]+universities in Asia\* that award a bachelor's degree [^*]+one quarter\.) "
        r"Asia Program applicants must also have: A strong record of academic performance; and "
        r"A good working knowledge of English, [^*]+ and An interest in pursuing a Ph\.D\. "
        r"\*Eligible students must attend colleges or universities in Asia as defined in [^*]+"
        r"Click here to see the full list of Asian countries and areas\.", text,
    )) and not re.search(r"\b(?:except|waived|unless|however|no longer)\b", text, re.I):
        text = m["study"]
    if not text or has_navigation(text):
        return None
    if routes := undergraduate_routes(text):
        if cutoff := _safe_parse_date(f"1 {routes['month']} {routes['year']}"):
            return (f"Age {routes['age']}+ at the start · Graduation in {routes['month']} {routes['year']} or later "
                    "· Check separate NCA rules",
                    f"开始时须满 {routes['age']} 岁，毕业时间不早于 {cutoff.year} 年 {cutoff.month} 月。NCA 渠道另查条件")
    if m := re.fullmatch(
        r"(?:Applicants must meet the following criteria: ){1,2}"
        r"Be a rising sophomore, junior, or senior undergraduate student, or a student in their final year "
        r"at a community college\. Have a major in a STEM discipline \(science, technology, engineering, "
        r"or mathematics\)\. Be in good academic standing, with a minimum GPA of ([1-4]\.\d)\. "
        r"Be enrolled as a full-time student and not concurrently participate in summer courses or another "
        r"summer research program at [A-Z][a-z]+ or another institution during the program\. "
        r"Be available to commit ([1-9]\d?) hours per week to the research program\.", text,
    ):
        return (f"Full-time STEM, GPA ≥ {m[1]} · Entering years 2–4 or final year at community college · "
                f"{m[2]} h/week, no concurrent summer courses or research programmes",
                f"全日制 STEM 专业，GPA ≥ {m[1]}，即将升入本科二至四年级或在社区学院读最后一年。"
                f"每周 {m[2]} 小时，期间不得兼修暑课或参加其他暑研")
    if invitation := _qualified_invitation(text):
        return invitation
    # This footnote defines the region, not the continuation-of-study requirement.
    text = re.sub(r"(?<=universities in Asia)\*(?= that award a bachelor's degree)", "", text)
    if _AMBIGUOUS.search(text):
        return None
    if (m := re.match(r"(?:The )?[Pp]rogram(?:me)? is open to all current first-year (.{2,75}?) "
                      r"students interested in research", text)) and "institution_audience" in access_flags(text):
        return (f"Open to current first-year {m[1]} students interested in research",
                f"面向对科研感兴趣的 {m[1]} 一年级在读学生")
    if text.startswith(
        "Minimum qualifications: Must be at least 18 years of age by the start of the program. "
        "Must be a US citizen or permanent resident. Must be a rising second-, third- or fourth-year student "
        "currently enrolled in an undergraduate, community or technical college in the greater Seattle area, "
        "and in good standing with your institution. Applicants currently in graduate school or medical school "
        "are not eligible to apply. Post-baccs are also not eligible."
    ):
        return ("18+ at the start · In good standing at a Greater Seattle undergraduate, community or technical "
                "college, entering years 2–4 · No graduate, medical or post-baccalaureate students",
                "开始时须满 18 岁，在大西雅图地区本科、社区或技术学院就读，学业良好且将升入二至四年级。"
                "研究生、医学生和本科毕业后进修生不符合条件")
    if len(set(re.findall(r"\b20\d\d\b", text))) > 1 or sum(len(rule.findall(text)) for rule in _TIMINGS) > 1:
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
