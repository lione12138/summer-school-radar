"""Public applicant restrictions must remain contiguous excerpts of the call."""
from datetime import date

import pytest

from research_school_radar.eligibility import programme_audience
from research_school_radar.run_date import evaluation_date


_ENROLLED = (
    "Applicants must be currently enrolled at a university outside Japan. "
    "Only applicants who will remain enrolled for the 2027 program are eligible to apply."
)
_REGISTERED = (
    "Full-time registered undergraduates or graduates at your home university "
    "Have completed two years of study A good knowledge of English"
)
_STUDY = (
    "The applicants must be undergraduate students who: Enrolled in universities in Asia "
    "Will return to their studies for at least one semester"
)
_WELCOME = (
    "The university welcomes undergraduates studying in Asian universities to apply to the Scholars Program. "
    "Prior research experience is preferred but not necessary."
)


@pytest.mark.parametrize(("before", "answer", "after"), [
    ("Schedule ■ Eligibility ", _ENROLLED,
     "  Applicants should have a strong interest in science. Travel grants are available."),
    ("Program Duration 6 weeks Qualifications ", _REGISTERED, " Benefits Waived fees and travel grants."),
    ("Eligibility & Requirements General Eligibility The program welcomes students. ", _STUDY,
     " The applicants must also have: A strong academic record."),
    ("", _WELCOME, " Participants will receive a stipend."),
    ("Target audience ¶ ", "The Summer School is open to PhD students in ecology.", " Travel grants ¶ Details."),
    ("Opening November 2026 Application deadline 15 January 2027 Application Who can apply? ",
     "The workshop welcomes early- and mid-career researchers in physics.", " Application deadline Details."),
])
def test_single_intake_retains_literal_requirements_without_navigation(before, answer, after):
    with evaluation_date(date(2027, 1, 1)):
        assert programme_audience(before + answer + after) == answer


@pytest.mark.parametrize("text", [
    "Scholarship Eligibility " + _ENROLLED,
    "Previous edition. Qualifications " + _REGISTERED + " Benefits",
    "2024 Eligibility " + _ENROLLED.replace("2027", "2024"),
    "Archived " + _WELCOME,
    "Grant Application Who can apply? The workshop welcomes advanced doctoral students.",
    "Qualifications " + _REGISTERED + " for a travel grant Benefits",
    "Qualifications " + _REGISTERED + " Benefits. Eligibility: doctoral students only.",
    "Qualifications " + _REGISTERED + " or equivalent training.",
])
def test_incomplete_ambiguous_archived_or_funding_rules_are_not_eligibility(text):
    with evaluation_date(date(2026, 12, 28)):
        assert not programme_audience(text)
