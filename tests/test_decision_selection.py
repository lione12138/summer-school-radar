"""Selection decisions are limited to explicit, complete statements in a cited excerpt."""

import pytest

from research_school_radar.decision_selection import history_note, selection_note


@pytest.mark.parametrize(("text", "en", "zh"), [
    ("No previous research experience is required.", "not required", "不要求"),
    ("Eligibility: Prior research experience is a plus.", "advantage", "加分项"),
    ("Prior research experience is preferred but not necessary.", "optional", "非硬性"),
    ("Prior research experience is required.", "is required", "须具备"),
    ("Selection will take place on a rolling basis.", "rolling", "分批"),
    ("Applicants are admitted on a first-come, first-served basis.", "order", "先后"),
    ("The first 25 applicants will be automatically accepted on a first come, first served basis.",
     "first 25", "前 25 名"),
    ("Priority will be given to students outside of the university.", "other universities", "外校"),
    ("Preference will be given to applicants in the first two years of their PhD.", "doctoral", "二年级"),
    ("Priority in admission will be given to PhD students from institutions that belong to the ECSR.",
     "ECSR member institutions", "ECSR 成员机构的博士生"),
    ("Basic knowledge of calculus, linear algebra and statistics (suggested). "
     "Basic knowledge of Python Programming (mandatory).", "Python", "须具备 Python"),
    ("Admission Requirements Master Degree in Engineering.", "degree in engineering", "工程学硕士学位"),
    ("Admission requirements: A Master’s degree in Mathematics.", "mathematics", "数学硕士学位"),
    ("Selection criteria: Based on a CV and motivation letter.", "CV and motivation letter", "简历和动机信"),
    ("Students are chosen based upon their academic record, motivation and letter of recommendation.",
     "motivation", "推荐信"),
    ("Participants will be selected based on the information provided in their motivation letter.",
     "motivation letter", "动机信"),
    ("Applications are evaluated based on academic and technical preparation, research aptitude, "
     "motivation, research interests, and the anticipated educational benefit of participation.",
     "research aptitude", "科研潜力"),
])
def test_explicit_selection(text, en, zh):
    result = selection_note(text)
    assert result and en in result[0] and zh in result[1]
    assert len(result[0]) <= 175 and len(result[1]) <= 90


def test_labelled_selection_beside_separately_labelled_support():
    text = ("Number of participants: Limited to 18 students Registration: Free but mandatory "
            "Selection criteria: Based on a CV and motivation letter "
            "Support: Travel and housing costs will be covered through a travel grant "
            "Further information is available on our website: ht...")
    assert selection_note(text) == ("Selection is based on a CV and motivation letter.", "评审依据为简历和动机信。")
    assert selection_note(text.replace("Support:", "for shortlisted applicants Support:")) is None
    assert selection_note(text.replace("Selection criteria:", "Grant selection criteria:")) is None
    assert selection_note(text.replace("ht...", "ht... However, this rule no longer applies.")) is None


@pytest.mark.parametrize("text", [
    "No previous research experience is required except for first-year students.",
    "No prior research experience is needed. Exceptions apply to first-year applicants.",
    "Prior research experience is required. Prior research experience is not required.",
    "Prior research experience may be required.",
    "Priority may be given to students outside of the university.",
    "Single rooms are available on a first come, first served basis.",
    "Priority is given to in-person participants. Only for childcare grants.",
    "Registration fee waivers are allocated on a first-come, first-served basis.",
    "Last year, candidates entered a lottery. Applicants are admitted on a first-come, first-served basis.",
    "Applicants are selected based on motivation, grades, and unverified claims.",
    "Priority is given to PhD students from institutions that belong to the ECSR for scholarships.",
    "Admission Requirements Master Degree in Engineering or equivalent experience.",
    "Basic knowledge of Python programming (suggested).",
    "Selection criteria: Based on a CV and motivation letter and two references.",
    "Travel bursaries. Selection criteria: Based on a CV and motivation letter.",
    "Selection criteria: Based on a CV and motivation letter. This covers financial aid only.",
    "The priority deadline is 1 May. Applicants may state a preference.",
    "Grants are reviewed on a rolling basis.",
    "<span>No prior research experience required.</span>",
    "An example of a misleading claim. No prior research experience required...",
])
def test_no_partial_or_conflicting_selection(text):
    assert selection_note(text) is None


@pytest.mark.parametrize(("text", "en", "zh"), [
    ("Six highly-qualified students out of over 300 applications were selected for 2026.",
     "6 were selected from over 300 applications", "超过 300 份申请"),
    ("ESEP-G 2026 welcomed 19 students selected from 259 applicants to participate in the program.",
     "259 applicants", "259 名申请人"),
    ("In 2025, we received 350 applications and admitted 20 students.", "20 were selected", "20 人"),
    ("In 2026, 10 of 155 applicants were selected.", "155 applicants", "155 名申请人"),
    ("In 2026, 12 students were accepted from 250 applications.", "12 were selected", "12 人"),
    ("In 2025, 27 students attended the summer school.", "27 people attended", "27 人参加"),
])
def test_counts_and_scope_preserved_without_inferring_admission_rate(text, en, zh):
    result = history_note(text, 2027)
    assert result and en in result[0] and zh in result[1]
    assert all("%" not in value for value in result)


def test_dated_news_reports_attendance_and_never_infers_cohort_year_or_offers():
    headline = ("Friday, June 13, 2025 Early exposure gives undergrads an edge in quantum information science "
                "IQC welcomed 27 students to the annual Undergraduate School")
    en, zh = history_note(headline, 2027)
    assert "2025 report" in en and "IQC welcomed 27" in en and "selected" not in en
    assert "2025 年报道" in zh and "27 名学生" in zh and "录取" not in zh
    assert history_note(headline + " for Experimental Quantum Information Processing (USEQIP) "
                        "for the 16th year running.", 2027) == (en, zh)
    assert history_note(headline, 2025) is None
    assert history_note(headline.replace("IQC welcomed", "In 2020 IQC welcomed"), 2027) is None
    assert history_note(headline.replace("IQC welcomed", "False claim IQC welcomed"), 2027) is None
    assert history_note(headline + " as online visitors.", 2027) is None


def test_prior_rates_preserve_period_and_uncertainty():
    en, zh = history_note("The acceptance rate in the previous three editions has been around 30%.", 2027)
    assert "3 editions" in en and "about 30%" in en
    assert "此前 3 届" in zh and "约为 30%" in zh
    en, zh = history_note("The 2026 acceptance rate was 12.5%.", 2027)
    assert "2026" in en and "12.5%" in en and "12.5%" in zh and "约" not in zh


@pytest.mark.parametrize("text", [
    "In 2027, 30 students were selected from 380 applicants.",
    "The acceptance rate for 2028 was 20%.",
    "Applicants above the median score of 80% are considered.",
    "The acceptance rate was 10%.",
    "In 2026, 40 students were selected from 30 applicants.",
    "The acceptance rate in 2025 was 10%. The acceptance rate in 2026 was 12%.",
    "In 2025, 8 students attended the course. In 2026, 6 students attended the course.",
    "In 2025, 6 students were selected from 30 applicants for scholarships.",
    "In 2026, 25 students attended the course online.",
    "The acceptance rate for 2025 was 120%.",
    "The acceptance rate for 2025 was 1." + "0" * 180 + "%.",
    "In 2026, we received 100 applications.",
    "Applicants without a prior internship receive preference.",
])
def test_no_history_from_partial_or_unscoped_facts(text):
    assert history_note(text, 2027) is None
