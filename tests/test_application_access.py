import pytest

from research_school_radar.application_access import access_flags


@pytest.mark.parametrize(("text", "expected"), [
    ("Applicants must be U.S. citizens or permanent residents.", ["us_status"]),
    ("US citizens or permanent residents only.", ["us_status"]),
    ("You must be a permanent resident or a US citizen to apply.", ["us_status"]),
    ("Students must be: Citizens of the United States or permanent residents.", ["us_status"]),
    ("Applicants must be U.S. citizens, U.S. nationals, or permanent residents.", ["us_status"]),
    ("Applicants must currently be attending a university in the United States.", ["us_enrolment"]),
    ("Only students enrolled full-time at a U.S. university may apply.", ["us_enrolment"]),
    ("International students currently enrolled in US colleges or universities.", ["us_enrolment"]),
    ("Applicants must be enrolled in colleges or universities in Europe.", ["europe_enrolment"]),
    ("Students enrolled in universities in Asia that award a bachelor’s degree.", ["asia_enrolment"]),
    ("Students must hold a Dutch residence permit.", ["nationality_or_residence"]),
    ("Be a national of Switzerland or a member state of the European Union.", ["nationality_or_residence"]),
    ("Applicants must be enrolled at one of our partner universities.", ["partner_institution"]),
    ("PhD student at a BUP participating university.", ["partner_institution"]),
    ("Students must be nominated by their Director of Graduate Studies.", ["nomination"]),
    ("A nomination from the applicant's institution is required.", ["nomination"]),
    ("Applicants must be US citizens. Students must be enrolled at a US university. US citizenship is required.",
     ["us_enrolment", "us_status"]),
    ("Undergraduates (non-Chinese nationals) enrolled at a partner institution or an institution by invitation.",
     ["non_chinese", "partner_institution"]),
])
def test_explicit_application_requirements_are_separate_and_deduplicated(text, expected):
    assert access_flags(text) == expected


@pytest.mark.parametrize("text", [
    "", "International students are welcome.", "The school attracts researchers from all countries.",
    "There is no citizenship requirement.", "No U.S. citizenship required.",
    "Applicants do not need to be US citizens.", "U.S. citizens are not eligible.",
    "The program is open to US citizens and international students.",
    "Applicants may be US citizens or foreign nationals holding a student visa.",
    "Only US citizens or Canadian citizens may apply.",
    "Applicants must be US citizens, permanent residents or holders of a student visa.",
    "Students who are US citizens must provide a passport.",
    "US citizens or permanent residents are encouraged to apply.",
    "Students enrolled at a U.S. university are also eligible.",
    "Applicants must be enrolled in a US or foreign university.",
    "Applicants must be enrolled at a US university or a Canadian university.",
    "Students enrolled in a local university can attend a conference at a US college.",
    "Students studying abroad will visit a US university.",
    "Last year students must be nominated by their department.",
    "Students are eligible to be nominated.", "A nomination is not required.",
    "Students without a nomination are welcome.", "No preference is given to US citizens.",
    "There is no nationality preference for US citizens.",
    "Selection priority will not be given to US citizens.",
    "NSF-funded applicants must be U.S. citizens or permanent residents.",
    "NSF funding is for U.S. citizens, permanent residents or U.S. nationals.",
    "Travel grants are open only to students from partner universities.",
    "Students must be nominated for a scholarship.",
    "Students must be nominated to receive financial assistance.",
    "Scholarship applicants must be enrolled at a U.S. university.",
    "The travel scholarship is open to applicants worldwide.",
    "International students receive priority for scholarships.",
    "Open to students worldwide except students from outside the EU.",
    "The programme was open to students worldwide last year.",
])
def test_no_inference_from_preferences_exceptions_past_cohorts_or_grant_eligibility(text):
    assert access_flags(text) == []


def test_worldwide_invitation_can_coexist_with_geographic_priority():
    assert access_flags(
        "Even though the programme is open to students of any nationality, the final selection "
        "will give priority to students who have a nationality of an ESO member state."
    ) == ["nationality_priority", "worldwide"]
    assert access_flags(
        "Applications are open to students from all countries. "
        "Priority will be given to applicants from countries underrepresented in our graduate programmes."
    ) == ["nationality_priority", "worldwide"]
    assert access_flags("Preference will be given to U.S. citizens.") == ["nationality_priority"]


def test_separate_funding_clause_does_not_limit_admission():
    assert access_flags(
        "Open to students worldwide. Only students from partner universities are eligible for funding."
    ) == ["worldwide"]
    assert access_flags(
        "Applicants must be nominated. US citizenship is required for a scholarship."
    ) == ["nomination"]
    assert access_flags(
        "The school is open to students worldwide. Applicants must be enrolled at a US university."
    ) == ["us_enrolment"]


def test_exceptions_later_in_the_call_override_earlier_restrictions():
    assert access_flags(
        "Applicants must be US citizens. A limited number of positions have non-federal funding "
        "for which international students can be considered."
    ) == []
    assert access_flags(
        "Applicants must be US citizens and enrolled at a U.S. college. "
        "Students attending universities outside of the U.S. are eligible if they are U.S. citizens."
    ) == ["us_status"]


@pytest.mark.parametrize("text", [
    "Only US citizens and permanent residents are eligible to apply Applicants must be an active "
    "student enrolled in a US or foreign university Applicants should not have graduated.",
    "Cumulative GPA above 3.0 US Citizen or Permanent Resident Enrollment in an accredited college.",
    "Not be a current freshman or graduating senior Be a U.S. citizen or permanent resident "
    "Fully commit to the program Be enrolled in a four-year institution",
    "To be eligible you must be : a US citizen, US national, or US permanent resident enrolled as "
    "an undergraduate Non-US students and graduating seniors are not eligible.",
    "Applications are sought from undergraduate students who may be interested in physics, "
    "and who are either U.S. citizens, U.S. nationals, or permanent residents.",
])
def test_us_status_survives_adjacent_unrelated_list_items(text):
    assert access_flags(text) == ["us_status"]


@pytest.mark.parametrize("text", [
    "Stipend requirements GPA above 3.0 US Citizen or Permanent Resident Enrollment in a university.",
    "Applicants must be US citizens or permanent residents. Contingent on funding, international "
    "students may also apply.",
    "A U.S. citizen or permanent resident of the U.S. Contingent on funding, this site may "
    "sponsor an additional participant who does not meet this criteria with non-REU funds.",
    "There is no citizenship requirement. Be enrolled at a US accredited institution.",
    "United States citizen, permanent resident, or a foreign national holding a valid student visa.",
    "Students studying in Asian universities are especially welcome to apply.",
])
def test_do_not_treat_funding_accreditation_or_an_optional_route_as_a_requirement(text):
    assert access_flags(text) == []


@pytest.mark.parametrize(("text", "expected"), [
    ("The program is open only to students who are currently enrolled at a university in one of the "
     "countries listed on the application page.", "enrolment_list"),
    ("Applicants must be enrolled at an institution in one of the listed countries.", "enrolment_list"),
    ("Be enrolled in at one of the Circle U. European Alliance universities", "partner_institution"),
    ("Students must be enrolled at one of the North Academic Alliance institutions.", "partner_institution"),
    ("NUS welcomes undergraduates studying in Asian universities to apply to the program, "
     "especially from the surrounding SE Asia countries.", "asia_invited"),
    ("We welcome students studying in Asian universities to apply.", "asia_invited"),
    ("International students studying at US domestic institutions on a F-1 visa are eligible to apply "
     "and participate in the program. The F-1 status is required for participation.", "us_f1"),
    ("International students studying at a U.S. university on an F-1 visa are eligible to apply.", "us_f1"),
    ("Full-time at any U.S. (or U.S. territories) college or university (must not have already graduated) "
     "United States citizen, permanent resident, or a foreign national holding a valid student, exchange "
     "or permanent resident visa, including an F-1, H1, H1B, J1, PR, TC or TN visa, with approved OPT "
     "or CPT before appointment", "us_visa"),
    ("US citizen, permanent resident, or a foreign national holding a valid student visa "
     "with approved CPT or OPT before appointment.", "us_visa"),
    ("Applications are open to non-Chinese nationals only.", "non_chinese"),
])
def test_distinguish_enrolment_rules_from_invitations_and_visa_routes(text, expected):
    assert access_flags(text) == [expected]


@pytest.mark.parametrize("text", [
    "Both Chinese and non-Chinese nationals are eligible.",
    "Non-Chinese nationals are welcome to apply.",
    "Applicants should be enrolled at an Asian university.",
    "Priority given to students affiliated with Circle U.",
    "Awards are open only to students who are enrolled at a university in one of the countries listed.",
    "The scholarship welcomes undergraduates studying in Asian universities to apply.",
    "We do not welcome students studying in Asian universities to apply.",
    "International students studying at US domestic institutions on an F-1 visa are not eligible to apply.",
    "International students studying at US domestic institutions on an F-1 visa are eligible to apply for grants.",
    "Last year international students studying at US domestic institutions on an F-1 visa were eligible to apply.",
    "US citizen, permanent resident, or a foreign national holding a valid student visa without approved OPT or CPT.",
])
def test_do_not_turn_a_conditional_or_unconfirmed_route_into_an_access_flag(text):
    assert access_flags(text) == []


def test_other_benefits_and_preferences_do_not_override_admission_requirements():
    assert access_flags(
        "Applicants must be US citizens. International students can apply for scholarships."
    ) == ["us_status"]
    assert access_flags(
        "Applicants must be enrolled at a US college. Students abroad may apply for a travel grant."
    ) == ["us_enrolment"]
    assert access_flags(
        "Applicants must be U.S. citizens and priority is given to students with disabilities."
    ) == ["us_status"]
    assert access_flags(
        "Applicants must be US citizens. International students may apply for admission without funding."
    ) == []


def test_visa_exception_and_invited_institution_remain_visible():
    assert access_flags(
        "Applicants must be US citizens. International students studying at a US university "
        "on an F-1 visa are eligible to apply."
    ) == ["us_f1"]
    assert access_flags(
        "Be a current undergraduate student (non-Chinese nationals) enrolled at one of ShanghaiTech’s "
        "partner institutions or an institution by invitation."
    ) == ["non_chinese", "partner_institution"]
