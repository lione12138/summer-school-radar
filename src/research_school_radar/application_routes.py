"""Complete applicant statements whose qualifiers change what an invitation means."""
from __future__ import annotations

import re


# Keep the two adjacent FAQ answers together. Neither the university address
# nor the passport determines where the applicant lives.
RESIDENCE_FAQ = re.compile(
    r"Which countries ?/ ?nationalities are eligible\? We welcome applications from any country ?/ ?nationality\. "
    r"Am I eligible to apply even if my university is not in the country of my citizenship\? "
    r"Yes, the only condition is that applicants must live outside Japan at the time of application\."
)
WORLDWIDE_FAQ = re.compile(
    r"Can anyone in the world apply\? Which countries are eligible\? "
    r"Students around the world who meet the eligibility criteria are welcome to apply\."
)
MEMBER_PRIORITY = re.compile(
    r"Priority in admission will be given to PhD students from [Ii]nstitutions that belong to the ECSR\."
)
INTERNATIONAL_NOTICE = re.compile(
    r"International participants are (?:very )?welcome[!.] Please note, however, that we cannot provide "
    r"invitation letters or other visa-support documents\."
)
MEDICAL_INVITATION = re.compile(
    r"You are encouraged to apply if you: Have completed your first year of medical school \(rising M2\) "
    r"at the ([A-Z]{2,12}) School of Medicine\. Have a career interest in oncology and cancer research\. "
    r"Have identified a primary mentor and laboratory in which to conduct research\.?"
)
_EUROPE_INVITATION = re.compile(
    r"Applicants are doctoral and research students who primarily come from or study in EERA[‘’']s member "
    r"countries, all?though we welcome applicants from outside Europe as well\. Their research must relate "
    r"to educational research ?\. The summer school aims to support doctoral students [^.?!]{10,250}\. "
    r"Preferably the participant should be a PhD/Doctoral student in the first or second year of their studies "
    r"in order to most benefit from the summer school\. In some cases, people who already have their PhD "
    r"can attend the summer school - they should explain in their application how the (?:the )?summer school "
    r"would support them in their further research\."
)
_AB540 = re.compile(
    r"Must be 18 years or older U\.S\. citizens, permanent residents, AB540 eligible "
    r"Juniors, seniors, or master['’]s students interested in pursuing a Ph\.D\. or M\.F\.A\."
)


def qualified_route(text: str) -> str:
    """Return a single route only when all the conditions are present."""
    if _EUROPE_INVITATION.fullmatch(text) and not re.search(
        r"\b(?:except\w*|unless|ineligible|only|not|must be|limited to|nationality|residence|enrolled|excluded)\b", text, re.I,
    ):
        return "outside_europe_invited"
    for name, pattern in (
        ("worldwide", WORLDWIDE_FAQ),
        ("outside_japan_residence", RESIDENCE_FAQ),
        ("international_no_visa_docs", INTERNATIONAL_NOTICE),
        ("ecsr_priority", MEMBER_PRIORITY),
        ("medical_school_invitation", MEDICAL_INVITATION),
        ("us_ab540", _AB540),
    ):
        if pattern.fullmatch(text):
            return name
    return ""
