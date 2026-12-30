import pytest

from research_school_radar.application_study import study_requirements


@pytest.mark.parametrize(("text", "en", "zh"), [
    ("Be at least 18 years old.", "At least 18", "年满 18 岁"),
    ("Must be 18 years or older U.S. citizens, permanent residents, AB540 eligible "
     "Juniors, seniors, or master’s students interested in pursuing a Ph.D.",
     "At least 18 · Juniors, seniors or master’s students", "年满 18 岁 · 本科三、四年级或硕士生"),
    ("At least 18 years old by time of program Full-time rising sophomore, junior, or senior "
     "at any U.S. college or university (must not have already graduated)",
     "At least 18 by the start · Full-time, entering years 2–4 of undergraduate study",
     "项目开始时须年满 18 岁 · 全日制本科，即将升入二至四年级"),
    ("Applicants must be at least 21 years old at the start of the programme.",
     "At least 21 by the start", "项目开始时须年满 21 岁"),
    ("Applicants must be enrolled as undergraduates in Fall 2028.",
     "Undergraduate enrolment in autumn 2028", "2028 年秋季须有本科生学籍"),
    ("You must be a U.S. citizen, national, or permanent resident, and enrolled as an undergraduate "
     "student pursuing a bachelor’s or associate’s degree in Fall 2027.",
     "Bachelor’s or associate degree enrolment in autumn 2027", "2027 年秋季须在读本科或副学士课程"),
    ("Participants must be full-time undergraduates, and have at least one academic term remaining "
     "after the program.", "Full-time undergraduates with at least 1 term left after the programme",
     "全日制本科生，项目结束后须至少还剩 1 个学期"),
    ("Applicants must have at least one semester of undergraduate study remaining after completing the "
     "REU program (graduate in or after December 2028).",
     "At least 1 undergraduate semester left after the programme · Graduation in December 2028 or later",
     "项目结束后本科须至少还剩 1 个学期 · 最早于 2028 年 12 月毕业"),
    ("Applicants must have completed their sophomore or junior year of undergraduate training before "
     "the start of the program.", "Complete undergraduate year 2 or 3 before the start",
     "项目开始前须已读完本科二年级或三年级"),
    ("The applicant must be enrolled in a programme at bachelor level, or document that the course is "
     "approved into the applicant’s current study programme.",
     "Bachelor’s students or proof of course approval for your current programme",
     "本科在读，或提供本课程获现就读项目认可的证明"),
])
def test_explicit_age_and_study_terms(text, en, zh):
    assert study_requirements(text) == (en, zh)


def test_study_completion_cutoff_is_not_an_application_deadline():
    notes = study_requirements(
        "At least 2 full years of university study completed before 30 June 2027, "
        "and still enrolled when the program starts."
    )
    assert "before 30 June 2027" in notes[0] and "仍须在读" in notes[1]
    assert "不含当日" in notes[1]
    notes = study_requirements(
        "You must have completed at least 2 full years of university study by 31 May 2027 and "
        "still be enrolled when the program begins."
    )
    assert "by 31 May 2027" in notes[0] and "截至 2027 年 5 月 31 日" in notes[1]


def test_return_to_study_keeps_the_quarter_alternative():
    notes = study_requirements(
        "Applicants must be undergraduate students who: At minimum, have completed their first year "
        "of undergraduate study at the time the summer program begins Are not graduating before the "
        "summer program begins, and after the summer program ends will resume undergraduate studies "
        "for at least 1 semester or quarter"
    )
    assert "year 1" in notes[0] and "semester or quarter" in notes[0]
    assert "一年级" in notes[1] and "学季" in notes[1]


ASIA = (
    "Asia Program applicants must be undergraduate students who are: Enrolled in colleges or universities "
    "in Asia* that award a bachelor’s degree (or its equivalent); and At minimum, have completed their "
    "first year of undergraduate study at the time the summer program begins, and Are not graduating "
    "before the summer program begins, and after the summer program ends will resume undergraduate "
    "studies for at least one semester or one quarter."
)
EXCHANGE = (
    "Full-time registered undergraduates or graduates at your home university during your stay at EXU "
    "Have completed at least two years of undergraduate studies in the relevant major by the start of "
    "this program Excellent academic record with demonstrated potential and passion for research "
    "A good knowledge of English"
)
MEDICAL = (
    "You are encouraged to apply if you: Have completed your first year of medical school (rising M2) at "
    "the ABC School of Medicine. Have a career interest in oncology and cancer research. Have identified "
    "a primary mentor and laboratory in which to conduct research."
)
EXCEPTION = (
    "Enrolled as an undergraduate student in good standing and plan to complete an undergraduate degree "
    "program at a U.S. college or university. At least 18 years of age at the start of the program. "
    "A U.S. citizen or permanent resident of the U.S. Contingent on funding, this site may sponsor one "
    "additional participant who does not meet this criteria with non-REU funds."
)


def test_eligibility_footnote_for_asia_does_not_hide_the_required_return_to_study():
    en, zh = study_requirements(ASIA)
    assert "year 1" in en and "semester or quarter" in en and "毕业" in zh and "学季" in zh
    assert study_requirements(ASIA.partition(": ")[2]) == (en, zh)


@pytest.mark.parametrize(("text", "en", "zh"), [
    (EXCHANGE, "home university", "相关专业"),
    ("Current student in good academic standing that has completed one year of undergraduate coursework "
     "in biology or biomedical related fields Interested in considering a career in research Motivated to "
     "participate in ongoing research projects at the ABC Own transportation and housing arrangements.",
     "biology", "生物医学"),
    ("The program is open to all current first-year WashU students interested in research, "
     "with special emphasis on those with prior limited exposure to research.",
     "first-year WashU", "WashU 一年级"),
    ("Any PhD students or early career researchers working at the intersection of physics and AI "
     "may apply to the summer school.", "early-career", "博士生或"),
])
def test_study_level_preserves_the_audience(text, en, zh):
    result = study_requirements(text)
    assert en in result[0] and zh in result[1]


def test_medical_invitation_is_explicitly_advisory():
    en, zh = study_requirements(MEDICAL)
    assert "encouraged" in en and "ABC" in en and "mentor" in en
    assert "鼓励" in zh and "二年级" in zh and "须" not in zh


def test_standard_route_keeps_a_possible_funding_exception():
    en, zh = study_requirements(EXCEPTION)
    assert "18" in en and "possible" in en and "non-REU" in en
    assert "项目开始" in zh and "常规" in zh and "经费" in zh


@pytest.mark.parametrize("text", [
    ASIA.replace("one quarter", "two quarters"), ASIA.replace("studies for", "studies* for"),
    ASIA + " This rule does not apply to exchange students.",
    EXCHANGE.replace("Full-time", "Part-time"), EXCHANGE + " Only for scholarships.",
    MEDICAL.replace("encouraged", "not encouraged"), MEDICAL + " Exceptions apply.",
    EXCEPTION.replace("one additional", "two additional"), EXCEPTION + " Minors may also apply.",
    "The program is open to all current first-year students interested in research.",
])
def test_unclear_scope_does_not_expand_eligibility(text):
    assert study_requirements(text) is None


def test_planned_autumn_study_is_not_a_request_for_enrolment_proof():
    en, zh = study_requirements(
        "Applicants must be citizens of the U.S. Applicants must have completed at least two years "
        "of undergraduate study by the summer of their participation and must plan to be enrolled in "
        "an undergraduate degree program during the following fall semester/quarter. Applicants must "
        "not already hold a bachelor's degree."
    )
    assert "Plan to continue" in en and "No bachelor’s yet" in en
    assert "计划秋季" in zh and "尚未取得学士学位" in zh


@pytest.mark.parametrize(("text", "expected"), [
    ("Only applicants who will remain enrolled in their current institution and academic program "
     "throughout the 2027 ISP period (13 July–24 August 2027) are eligible to apply.", "原院校"),
    ("Applicants should have completed three years in physics. Enrolment throughout the programme and "
     "full attendance are required. Applicants who already hold a master’s degree by that summer are "
     "ineligible.", "已取得硕士学位者不可申请"),
    ("Students graduating prior to the start of the internship (May 2027) are not eligible to apply.",
     "实习开始前已毕业者不可申请"),
    ("Full-time sophomore and junior undergraduate students enrolled in a US university or college "
     "at the dates of the program.", "全日制本科二或三年级"),
    ("Summer Student Fellowships are awarded to undergraduate students who will have completed their "
     "junior year at colleges or universities by the start of the fellowship period . Students who "
     "will graduate before the fellowship begins are not eligible to apply.", "且此前尚未毕业"),
    ("Must be U.S. Citizen or Permanent Resident, 18 years of age or older. Must not complete a "
     "Bachelor’s degree until after the program ends.", "年满 18 岁 · 本科毕业时间须晚于项目结束日"),
    ("Have completed at least one academic year at the home university.", "本校读满至少 1 学年"),
    ("The programme is open to Bachelor's and Master's students from different academic backgrounds.",
     "面向本科生及硕士生"),
])
def test_explicit_timing_and_level_stay_separate_from_nationality_and_advice(text, expected):
    en, zh = study_requirements(text)
    assert expected in zh
    assert "美国" not in zh and "3 年" not in zh and "physics" not in en


@pytest.mark.parametrize("text", [
    "", "Skip to main content. Applicants must be at least 18 years old.",
    "Applicants should be at least 18 years old.", "At least 18 years old preferred.",
    "Applicants must be at least 18 years old by the application deadline.",
    "Applicants must be at least 18 years old. Minors may also apply with parental consent.",
    "Applicants must be at least 18 years old. The maximum age is 21.",
    "At least 18 years of age at the start of the program. Contingent on funding, exceptions are possible.",
    "Applicants must be 18 years or older. Applicants must be 21 years or older.",
    "For scholarships, applicants must be at least 18 years old.",
    "Applicants must be enrolled as undergraduates in Fall 2027 or have graduated in May 2027.",
    "Applicants must be enrolled as undergraduates in Fall 2027. Recent graduates are also eligible.",
    "Applicants must be enrolled as undergraduates in Fall 2027. This is optional.",
    "Applicants must be enrolled as undergraduates in Fall 2027. Applicants must be enrolled as "
    "undergraduates in Fall 2028.",
    "Currently enrolled* in a degree program leading to a baccalaureate degree.",
    "At least 2 full years of university study completed before 31 June 2027, "
    "and still enrolled when the program starts.",
    "Preference will be given to those who have completed their junior year.",
    "Current undergraduate students and PhD students are encouraged to apply.",
])
def test_skip_conditional_ambiguous_or_incomplete_rules(text):
    assert study_requirements(text) is None


DEGREE_PROGRESS = (
    "The Summer Research Programme is an opportunity for university students from STEM fields who "
    "have not yet started a PhD programme and have completed at least two years of their degree "
    "by June 30th 2028 ."
)
CONTINUING = (
    "The program is open to undergraduate students who are U.S. citizens, U.S. nationals, or "
    "permanent residents, who will still be enrolled as undergraduates after summer 2028, and who "
    "can take part in person for the full program, May 24 to July 30, 2028."
)
TWO_YEAR = (
    "Applicants must be: Pursuing an undergraduate degree Graduating no sooner than December after "
    "the summer they participate* A U.S. Citizen or Permanent Resident of the U.S. *Students who "
    "are graduating from a 2-year degree program are eligible to participate so long as they are "
    "enrolled and will start the remaining portion of a full bachelor's degree in the fall after "
    "their summer participation."
)
PREFERRED = (
    "Undergraduates currently attending any U.S. university and who have preferably completed their "
    "junior year by the beginning of the summer are eligible. Highly qualified sophomore students "
    "will be considered as well."
)


def test_degree_progress_keeps_both_conditions_and_the_cutoff():
    en, zh = study_requirements(DEGREE_PROGRESS)
    assert "not started a PhD" in en and "at least 2 years" in en and "June 30th 2028" in en
    assert "尚未开始读博" in zh and "至少两年" in zh and "截至 2028 年 6 月 30 日" in zh


def test_two_year_degree_exception_requires_registration_and_autumn_continuation():
    en, zh = study_requirements(TWO_YEAR)
    assert "December" in en and "if enrolled" in en and "autumn" in en
    assert "12 月" in zh and "两年制" in zh and "已注册" in zh and "秋季续读本科" in zh


@pytest.mark.parametrize(("text", "en", "zh"), [
    (CONTINUING, "undergraduate after summer 2028", "2028 年夏季结束后仍须本科在读"),
    ("Students who will graduate at the end of the Spring 2029 term are not eligible for this program.",
     "spring term 2029 are ineligible", "2029 年春季学期末毕业者不可申请"),
    ("Sophomores or juniors majoring in chemistry or related fields (cannot have graduated before "
     "the fellowship).", "No graduation before", "项目开始前尚未毕业"),
    ("Applicants must be enrolled/continuing in STEM undergraduate programmes.", "STEM", "STEM 本科"),
    ("You must be enrolled at an undergraduate institution the summer of your internship.",
     "internship summer", "实习当年夏季"),
    ("The programme is open to undergraduate students from universities worldwide who are currently "
     "pursuing a bachelor's degree in mathematics.", "bachelor", "学士学位"),
])
def test_enrolment_dates_and_degree_stages(text, en, zh):
    note = study_requirements(text)
    assert en in note[0] and zh in note[1]


@pytest.mark.parametrize(("text", "en", "zh"), [
    (PREFERRED, "preferred", "也会考虑优秀的二年级"),
    ("The Summer School is designed for upper-level undergraduate students and early graduate "
     "students interested in engineering.", "Intended for", "研究生低年级"),
    ("The school is intended for final-year undergraduate students, graduate students, and "
     "postdoctoral researchers in physics.", "postdocs", "本科最后一年"),
    ("We welcome applications from undergraduates who have completed their sophomore or junior "
     "year of college.", "welcomed", "欢迎"),
])
def test_invited_and_preferred_stages_are_not_requirements(text, en, zh):
    note = study_requirements(text)
    assert en in note[0] and zh in note[1]
    assert "must" not in note[0] and "须" not in note[1]


@pytest.mark.parametrize("text", [
    DEGREE_PROGRESS.replace("30th", "31st"), DEGREE_PROGRESS.replace("not yet started", "started"),
    CONTINUING.replace("summer 2028", "summer 2027"), CONTINUING.replace("will still", "might still"),
    TWO_YEAR.partition("*Students")[0], TWO_YEAR.replace("in the fall", "in the spring"),
    PREFERRED.partition(". Highly")[0], PREFERRED + " Exceptions may apply.",
    "Sophomores or juniors majoring in chemistry, or seniors (cannot have graduated before the fellowship).",
    "You must be enrolled at an undergraduate institution the summer of your internship unless exempt.",
    "Undergraduate students from a variety of academic backgrounds are encouraged to apply.",
])
def test_skip_uncertain_cohorts_incomplete_exceptions_and_generic_encouragement(text):
    assert study_requirements(text) is None
