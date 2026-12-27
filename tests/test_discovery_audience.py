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
