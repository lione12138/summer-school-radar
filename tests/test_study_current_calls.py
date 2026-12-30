"""Academic conditions must retain timing, field, recommendations and exclusions."""
from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.application_conditions import application_conditions
from research_school_radar.application_study import study_requirements
from research_school_radar.extract import sample_candidate
from research_school_radar.run_date import evaluation_date


PREFINAL = (
    "Applicants must be interested in life sciences and be in the prefinal-year at the time of application, "
    "i.e. in the 3rd year of a 4-year bachelor’s program, in the 2nd year of a 3-year bachelor’s program, "
    "in the 4th year of a 5-year program, in the 1st year of a 2-year master’s program, or in the 5th year "
    "of a 6-year program. Students who are interested in enrolling in our PhD program at ABC are encouraged "
    "to apply. Because of a highly competitive selection process, applications from non-prefinal students "
    "and students in a PhD course are not considered."
)
PHYSICS = (
    "Applicants should plan to start graduate study in physics in 2029 or later and know classical "
    "and quantum mechanics before the school begins."
)
ALL = ("Applicants at all career stages, from high school students to senior faculty, "
       "may apply across disciplines.")
FIELDS = ("Undergraduate students from a variety of academic backgrounds are encouraged to apply, "
          "including biology, chemistry, engineering, environmental science, marine science, and materials science.")
PARTNER = (
    "・Full-time students enrolled at one of our partner universities 協定校に在籍する正規のフルタイム学生であること "
    "・At least two years of undergraduate study completed before the program プログラム開始までに学部2年以上を修了していること "
    "・Must remain at least one semester in the current university after the program "
    "プログラム終了後、引き続き現在の大学に1セメスター以上在籍予定であること"
)
DOCTORATE = (
    "The summer university is aimed at doctoral students whose thesis touches on Food Studies. "
    "Second-year Master's students may also apply if they plan to continue to a doctorate. "
    "All discussions are held in English."
)


def test_penultimate_year_means_when_applying_and_distinguishes_future_from_current_phds():
    en, zh = study_requirements(PREFINAL)
    assert "Penultimate year at application" in en and "year 1 of a 2-year master’s" in en
    assert "PhD students ineligible" in en and "PhD at ABC are encouraged" in en
    assert "申请时" in zh and "两年制硕士一年级" in zh and "在读博士不可申请" in zh and "鼓励" in zh


def test_future_graduate_study_is_advisory_and_the_date_is_not_a_graduation_deadline():
    en, zh = study_requirements(PHYSICS)
    assert "should plan" in en and "2029 or later" in en and "classical and quantum mechanics" in en
    assert "2029 年或之后" in zh and "开课前" in zh and "毕业" not in zh


@pytest.mark.parametrize(("text", "en", "zh"), [
    (PARTNER, "at least 2 undergraduate years before", "原校继续就读至少 1 个学期"),
    (FIELDS, "encouraged", "不同专业的本科生"),
    (ALL, "high school students to senior faculty", "从高中生到资深教师"),
    (DOCTORATE, "Second-year master’s students planning a doctorate", "计划继续读博的硕士二年级"),
    ("The programme is open to upper-level students from around the world who are enrolled to study "
     "natural sciences, life sciences, medicine, engineering, or related fields.",
     "Upper-level", "相关专业的高年级在读"),
    ("PhD students and early-career researchers whose work connects physics and AI.", "physics and AI", "博士生"),
    ("Graduate students worldwide studying rotating, stratified fluids. Fellows must attend all eight weeks "
     "at 40 hours per week.", "Fellows", "全部 8 周，每周 40 小时"),
])
def test_academic_scope_and_attendance(text, en, zh):
    note = study_requirements(text)
    assert en in note[0] and zh in note[1]


@pytest.mark.parametrize("text", [
    PREFINAL.replace("time of application", "time of arrival"), PREFINAL.replace("1st year", "2nd year"),
    PREFINAL.replace("are not considered", "are also considered"), PREFINAL.partition(" Because")[0],
    PHYSICS.replace("or later", "or earlier"), PHYSICS.replace("should", "must"),
    PARTNER.replace("1セメスター", "2セメスター"), PARTNER.replace("Full-time", "Part-time"),
    FIELDS + " Only seniors are eligible.", ALL.replace("may apply", "may not apply"),
    DOCTORATE.replace("if they plan", "even if they do not plan"),
])
def test_changed_or_incomplete_terms_do_not_keep_the_prior_note(text):
    assert study_requirements(text) is None


def test_career_stage_invitation_does_not_establish_international_access():
    with evaluation_date(date(2026, 12, 30)):
        row = replace(sample_candidate({}), source_layer="1", eligibility=ALL)
        conditions = application_conditions(row)
        assert conditions.study and not conditions.access


def test_track_experience_requires_all_quotes_from_the_same_document():
    parts = [
        "The key rule: at least 2 full years of university study completed before 30 June 2028, "
        "and still enrolled when the program starts.",
        "Your degree must be in a Life Science or directly related field.",
        "The Open Program requires at least 4 months of laboratory or research project experience before you apply.",
    ]
    url = "https://example.org/apply"
    proof = {"eligibility": {"url": url, "text": parts[0]}}
    with evaluation_date(date(2026, 12, 30)):
        quotes = dict(zip(("eligibility", "eligibility_2", "eligibility_3"), parts))
        origins = dict.fromkeys(quotes, url)
        row = replace(sample_candidate({}), source_layer="discovery", discovery_verified=True,
                      source_url=url, application_link=url, eligibility=" ".join(parts),
                      evidence_excerpts=quotes, evidence_sources=origins)
        en, zh = application_conditions(row, proof).study
        assert "before 30 June 2028" in en and "at least 4 months" in en and "before applying" in en
        assert "不含当日" in zh and "生命科学" in zh and "Open Program" in zh and "申请前已有至少 4 个月" in zh
        changed = replace(row, eligibility=row.eligibility.replace("4 months", "6 months"))
        assert not application_conditions(changed, proof).study
        mixed = replace(row, evidence_sources={**origins, "eligibility_3": url + "/other"})
        assert not application_conditions(mixed, proof).study
