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


LIMITED = (
    "Applicants must be U.S. citizens or permanent residents. "
    "The majority of the summer intern positions are funded by federal grants that require participants "
    "be a U.S. citizen or hold a permanent resident visa. There are a limited number of summer intern "
    "positions with different (non-federal) funding sources for which international students can be considered."
)
EXCEPTION = (
    "Enrolled as an undergraduate student in good standing and plan to complete an undergraduate degree "
    "program at a U.S. college or university. At least 18 years of age at the start of the program. "
    "A U.S. citizen or permanent resident of the U.S. Contingent on funding, this site may sponsor "
    "one additional participant who does not meet this criteria with non-REU funds."
)
ACCREDITED = (
    "There is no citizenship requirement for REU participants. "
    "Qualified applicants will: Have a grade point average of 2.8 or above. "
    "Be enrolled at a US accredited institution."
)


@pytest.mark.parametrize(("text", "expected"), [
    (LIMITED, "us_limited"),
    (EXCEPTION, "us_exception"),
    (EXCEPTION.replace("of the U.S. Contingent", "of the US. Contingent"), "us_exception"),
    (ACCREDITED, "us_accreditation"),
    (ACCREDITED.replace("US accredited", "U.S.-accredited"), "us_accreditation"),
    ("Early-career African researchers.", "africa_audience"),
    ("The program is open to all current first-year WashU students interested in research, "
     "with special emphasis on those with prior limited exposure to research.", "institution_audience"),
    ("The programme is open to all current first-year Lakes University students interested in research.",
     "institution_audience"),
])
def test_restricted_routes_and_audiences_never_imply_global_or_guaranteed_admission(text, expected):
    assert access_flags(text) == [expected]


@pytest.mark.parametrize("text", [
    LIMITED.removeprefix("Applicants must be U.S. citizens or permanent residents. "),
    LIMITED.replace("summer intern positions with", "travel grants with"),
    LIMITED.replace("be considered.", "be considered for scholarships."),
    EXCEPTION.replace("does not meet", "meets"),
    EXCEPTION.replace("may sponsor", "cannot sponsor"),
    EXCEPTION.replace("Contingent on funding", "Last year, contingent on funding"),
    ACCREDITED.replace("REU participants", "grant recipients"),
    ACCREDITED.replace("Be enrolled", "You need not be enrolled"),
    ACCREDITED.replace("institution.", "institution or at a foreign university."),
    ACCREDITED.replace("Be enrolled", "For a scholarship, be enrolled"),
    ACCREDITED + " Only permanent residents can apply.",
    ACCREDITED + " International students are not eligible.",
    "Be enrolled at a US-accredited institution.",
    "There is no citizenship requirement for REU participants.",
    "Travel grants are available for early-career African researchers.",
    "Priority is given to early-career African researchers.",
    "The program is open to all current first-year STEM students interested in research.",
    "The program is open to all current first-year Lakes University students interested in research "
    "or students at other institutions.",
])
def test_incomplete_or_contradictory_conditions_never_supply_a_new_route(text):
    assert not set(access_flags(text)) & {
        "us_limited", "us_exception", "us_accreditation", "africa_audience", "institution_audience",
    }


@pytest.mark.parametrize("text", [
    "No, only U.S. citizens and permanent residents are eligible.",
    "You must be a US Citizen or Permanent Resident (Green Card) You must be 18 years of age or older.",
    "You must not have completed your degree before the program begins. Due to NSF funding requirements, "
    "our program is open only to U.S. citizens or permanent residents.",
    "Currently, participants must be citizens or permanent residents of the U.S. We highly value diversity "
    "among our participants; women and students from small colleges are encouraged to apply.",
    "US Citizen or permanent resident",
    "U.S. citizens or U.S. permanent residents; Undergraduate students enrolled in accredited four-year "
    "colleges or universities in the United States, Puerto Rico or other U.S. territories;",
    "Eligibility: US citizens or US permanent residents; Students enrolled in colleges in the US, "
    "Puerto Rico, or other US territories.",
    "A strong record of academic achievement Ability to commit to 8 full weeks of programming "
    "US Citizen or permanent resident",
    "Applicants must be citizens, nationals or permanent residents of the U.S. Applicants are expected "
    "to have completed at least two years of full-time college enrollment prior to June.",
])
def test_current_us_admission_statements_and_list_items(text):
    assert access_flags(text) == ["us_status"]


def test_federal_rationale_does_not_conflate_priority_and_admission():
    assert access_flags(
        "Current and incoming M.S. and Ph.D. students enrolled in U.S. institutions. "
        "Priority may be given to U.S. citizens and permanent residents for a subset of spots because "
        "this is a federally funded program that supports workforce development in the U.S. "
        "All students affiliated with U.S. institutions are eligible."
    ) == ["nationality_priority", "us_enrolment"]


def test_no_citizenship_requirement_does_not_imply_worldwide_admission():
    assert access_flags(
        "We note that both US citizens and non-US citizens are eligible to apply "
        "(citizenship is not a requirement)."
    ) == ["us_citizenship_open"]


def test_nationality_and_country_of_study_are_independent():
    assert access_flags(
        "To participate, students must fulfil the following criteria: be at least 18 years old; "
        "be a national of an ESA Member State, an ESA Associate Member or Canada* ; "
        "be enrolled in a Bachelor’s, Master’s or PhD programme."
    ) == ["nationality_or_residence"]
    assert access_flags(
        "Amgen Scholars Asia Program applicants must be undergraduate students who are: Enrolled in colleges "
        "or universities in Asia* that award a bachelor’s degree (or its equivalent); and At minimum, have "
        "completed their first year of undergraduate study at the time the summer program begins."
    ) == ["asia_enrolment"]


@pytest.mark.parametrize("text", [
    "Due to NSF funding requirements, our scholarship is open only to U.S. citizens or permanent residents.",
    "Due to NSF funding requirements, our program is open only to U.S. citizens for travel grants.",
    "Due to NSF funding requirements, participants must be US citizens for reimbursement.",
    "Priority may be given to U.S. citizens and permanent residents for a subset of scholarships "
    "because this is a federally funded program.",
    "Applicants must be citizens, nationals or permanent residents of the U.S. or Canada.",
    "Participants must be citizens or permanent residents of the U.S. to receive funding.",
    "Last year participants must be citizens or permanent residents of the U.S.",
    "Both US citizens and non-US citizens are eligible to apply for a grant (citizenship is not a requirement).",
    "NSF funding requires: US Citizen or permanent resident",
    "NSF-supported participants must be citizens or permanent residents of the U.S.",
    "Grant eligibility: US citizens or US permanent residents",
    "Eligibility for NSF funds: students must be citizens or permanent residents of the U.S.",
])
def test_grant_only_or_conditional_status_is_not_an_admission_requirement(text):
    assert access_flags(text) == []


INVITATION = (
    "The Fields Undergraduate Summer Research Program (FUSRP) welcomes carefully selected undergraduate "
    "students from around the world for a rich mathematical research experience from June to July."
)
SECURITY = (
    "Note: International students may apply but participation will be dependent on any visa, travel, "
    "or research security restrictions."
)
WORK = (
    "The UCR program welcomes applications from any individual whose citizenship or residency makes them "
    "eligible to work in the U.S."
)
EMPLOYMENT = "Eligible to be employed in the US Note: You don’t have to be a U.S. citizen to participate."


def test_invitation_to_research_is_distinct_from_an_international_exception():
    assert access_flags(INVITATION) == ["worldwide"]
    assert access_flags(
        INVITATION + " Preference will be given to US citizens."
    ) == ["nationality_priority", "worldwide"]
    assert access_flags(
        "Q. Are there additional resources for students coming from outside the country? " + SECURITY
        + " WHOI follows applicable laws and funder requirements concerning research security."
    ) == ["international_conditional"]


def test_work_authorization_does_not_imply_citizenship_a_visa_offer_or_local_enrolment():
    assert access_flags(
        WORK + " Please keep in mind that eligibility is set by regulations at the federal (U.S. government) level. "
        "International students at U.S. institutions typically participate under F-1 status through CPT. "
        "International students enrolled outside the U.S. may receive visa assistance. "
        "SFI does not sponsor H-1B visas."
    ) == ["us_work_authorization"]
    assert access_flags(
        EMPLOYMENT + " However, if you are an international student studying at a US academic institution, "
        "you must consult with your school’s international office. MHIR does not sponsor visas."
    ) == ["us_work_authorization"]


@pytest.mark.parametrize("text", [
    INVITATION.replace("Research Program", "Scholarship Program"),
    INVITATION.replace("welcomes", "welcomed"),
    INVITATION.replace("from June to July.", "from June to July 2023."),
    INVITATION.replace("students", "speakers"),
    INVITATION.replace("world for", "world except EU students for"),
    INVITATION + " Only residents of the host country may apply.",
    SECURITY.replace("may apply", "may apply for funding"),
    "International students may apply.",
    "Last year " + WORK,
    WORK.replace("eligible to work", "ineligible to work"),
    EMPLOYMENT.replace("employed", "educated"),
    "International students at US institutions typically participate under F-1 status through CPT.",
    "International students enrolled outside the US may receive visa assistance.",
])
def test_no_inference_from_historic_overseas_awards_and_visa_examples(text):
    assert access_flags(text) == []


@pytest.mark.parametrize("restriction", [
    "Applicants must be Chinese nationals.",
    "Applicants must live in France.",
    "Applicants need to reside in the UK.",
    "Applicants must attend a Canadian university.",
    "Only EU residents can apply for this funded program.",
    "Only UK citizens may apply to the fully funded school.",
])
def test_programme_restrictions_override_a_general_invitation(restriction):
    assert "worldwide" not in access_flags("The program is open to students worldwide. " + restriction)


@pytest.mark.parametrize("award", [
    "Only German nationals can receive scholarships.",
    "Applicants must live in France to receive a travel grant.",
    "Only EU residents can apply for the scholarship.",
])
def test_programme_admission_remains_worldwide_if_only_the_grant_is_restricted(award):
    assert access_flags("The program is open to students worldwide. " + award) == ["worldwide"]


IMU_AUDIENCE = (
    "schools are primarily aimed at students and teacher-researchers based in developing countries "
    "(as defined by the IMU ), but a small number of students from other countries may also attend."
)
ENROLMENT = (
    "Applicants must be currently enrolled as an undergraduate or graduate student "
    "( Bachelor’s or Master’s program) at a university outside Japan."
)
AFFILIATION = (
    "Applicants must maintain an official institutional affiliation from the time of application "
    "through the end of the Summer Program."
)
REGION = "Open to: Asia-Pacific. Postdoctoral Fellows PhD Students Master Students Bachelor Students Medical Doctors (MD)"
INVITED = (
    "The BGU Summer Archaeology Program welcomes international undergraduate and graduate students "
    "from all academic backgrounds who are interested in archaeology, history, or related fields."
)
MEMBERS = "Candidates should: Be from, or be studying in, a EURO member society country."
PRIORITY = "PhD students and postdoctoral researchers, with priority given to those affiliated with Circle U."


@pytest.mark.parametrize(("text", "expected"), [
    (IMU_AUDIENCE, "developing_country_priority"),
    (IMU_AUDIENCE + " Funding is limited to participants from developing countries.", "developing_country_priority"),
    (ENROLMENT, "outside_japan_enrolment"),
    (PRIORITY, "alliance_priority"),
    (PRIORITY + " member universities.", "alliance_priority"),
    (MEMBERS + " Preference will be given to applicants in the first two years of their PhD.", "member_country_audience"),
    (AFFILIATION, "institutional_affiliation"),
    (REGION, "asia_pacific_audience"),
    (INVITED, "international_invited"),
])
def test_distinct_audiences_are_not_universal_or_citizenship_requirements(text, expected):
    assert access_flags(text) == [expected]


@pytest.mark.parametrize("text", [
    IMU_AUDIENCE.split(", but")[0],
    IMU_AUDIENCE.replace("may also attend", "are not eligible"),
    "Only participants from developing countries (as defined by the IMU) are eligible for funding.",
    ENROLMENT.replace("outside Japan", "in or outside Japan"),
    ENROLMENT.replace("Applicants", "Scholarship applicants"),
    "Travel grants for " + PRIORITY,
    MEMBERS.replace("Be from, or be studying in", "Be studying in"),
    AFFILIATION.replace("Applicants", "Fellowship recipients"),
    "Travel award " + REGION,
    REGION.replace("Asia-Pacific", "Asia-Pacific and Europe"),
    INVITED.replace("students", "speakers"),
    "Last year " + INVITED,
    INVITED + " International students are not eligible this year.",
])
def test_do_not_promote_awards_history_or_incomplete_audience_clauses(text):
    assert access_flags(text) == []


def test_one_alternative_never_becomes_two_mandatory_us_conditions():
    assert access_flags(
        "In order to be elligible for this program, studetns must either be a current US citizen/permanent "
        "resident, or must be studying at a US-based institution."
    ) == ["us_status_or_study"]
    assert access_flags(
        "Applicants must either be a US citizen or permanent resident or be studying at a US-based institution."
    ) == ["us_status_or_study"]
    assert access_flags(
        "For funding, applicants must either be a US citizen or permanent resident or be studying "
        "at a US-based institution."
    ) == []
