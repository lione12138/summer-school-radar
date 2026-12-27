from types import SimpleNamespace

from research_school_radar.eligibility import programme_audience
from research_school_radar.linked_programme import _overview_summary
from research_school_radar.llm_extract import _with_schema_defaults


QUESTION = "Who can apply and what does the application include?"
ANSWER = (
    "Applicants are doctoral students. Their research must relate to urban history. "
    "Graduates may also attend if their employer provides a letter."
)
LIST = "The application process includes: Abstract, CV and references."


def test_us_abbreviations_preserve_enrollment_and_international_requirements():
    rules = ("Applicants must have completed their second year. "
             "Applicants must study full-time at a U.S. college or university. "
             "International applicants will be required to provide authorization from their home institution.")
    assert programme_audience(f"Eligibility {rules} Funding A stipend is offered.") == rules
    rules = ("Participants must be full-time undergraduates with one term remaining. "
             "Applicants from underrepresented groups are particularly welcome and encouraged to apply. "
             "Applicants must be U.S. Citizens or permanent residents.")
    assert programme_audience(rules + " Travel is covered.") == rules


def test_us_can_end_a_sentence_and_an_attached_exception_must_survive():
    from research_school_radar.evidence_snippets import sentence_ends

    rules = ("Applicants must be: Undergraduate students* A U.S. Citizen or Permanent Resident of the U.S. "
             "*Students who are graduating from a two-year program are eligible to participate if enrolled for fall.")
    assert programme_audience("Housing: campus apartments " + rules + " Applying Apply online.") == rules
    end = "Applicants must have completed their studies in the U.S."
    assert sentence_ends(end + " The program lasts six weeks.")[0] == len(end)
    assert programme_audience(end + " Travel grants are available.") == end


def test_citizenship_and_student_requirements_are_one_block():
    from research_school_radar.eligibility import admission_section

    rules = ("U.S. citizenship or permanent residency is required. Students must be currently enrolled. "
             "Students must not have completed an undergraduate degree.")
    text = f"Eligibility {rules} Important Dates Applications open in January."
    assert admission_section(text) == rules
    assert not admission_section(text + " " + text)
    assert not admission_section(text.replace("Important Dates", "Additional restrictions apply."))


def test_doctoral_school_exception_is_attached_to_the_audience():
    from research_school_radar.eligibility import admission_section

    rules = ("The summer university is aimed at doctoral students researching economics. "
             "Second-year Master's students may also apply if they plan to continue to a doctorate.")
    assert admission_section(rules + " All lectures will be in English.") == rules


def test_application_faq_keeps_restrictions_and_exceptions_but_not_upload_requirements():
    text = f"History school. {QUESTION} {ANSWER} {LIST}"
    assert programme_audience(text) == ANSWER
    assert not programme_audience(text + " " + text)
    assert not programme_audience(text.replace(LIST, "Sign up now"))
    assert not programme_audience(text.replace("Graduates", "Scholarship recipients"))
    assert not programme_audience(text.replace(ANSWER, ANSWER * 10))


def test_eligibility_is_never_cut_off_before_a_restriction():
    def normalize(text):
        return _with_schema_defaults({"eligibility": {"value": text, "evidence_ids": ["E1"]}})["eligibility"]

    long = "Applicants must complete the following modules. " * 11 + "Only residents may apply."
    assert normalize(long)["value"] == long
    assert normalize(long)["evidence_ids"] == ["E1"]
    unavailable = normalize(long * 3)
    assert unavailable["value"] == "unknown"
    assert not unavailable["evidence_ids"]


def test_quoted_theme_heading_is_not_the_first_sentence_of_the_overview():
    statement = ("The central theme of this school is urban history. "
                 "Participants will present their research to invited historians.")
    text = f'“Cities of the future” {statement}'
    page = SimpleNamespace(html=f"<p>{text}</p>", text=text)
    assert _overview_summary(page, "") == statement
    text = f'"Cities of the future" is a research initiative. {statement}'
    page = SimpleNamespace(html=f"<p>{text}</p>", text=text)
    assert _overview_summary(page, "") == text
