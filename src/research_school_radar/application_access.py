"""Applicant-facing reminders from English eligibility text, never admission decisions."""
from __future__ import annotations

import re


# An invitation to applicants, not to speakers or scholarship recipients.
_WORLDWIDE = re.compile(
    r"(?:^|[.;:!] |even though )(?:the )?(?:(?:programme|program|school|course|applications?) (?:is|are) )?"
    r"open to (?:undergraduate |graduate |upper-level |university |doctoral |research )?"
    r"(?:students|applicants|researchers) (?:of any nationality|from (?:universities worldwide|around the world|"
    r"all countries)|worldwide)\b"
    r"|^(?:undergraduate|graduate|doctoral) students worldwide studying\b", re.I,
)
_RESTRICTED = re.compile(
    r"\b(?:except|excluding|ineligible|not eligible|cannot apply|may not apply|only|restricted to|"
    r"limited to|last year|past cohorts?|previously|permanent residents?|(?:citizenship|residency|passport) (?:is )?required|"
    r"(?:must|need to) (?:also )?(?:hold|have) "
    r"(?:a |an )?(?:[\w.-]+ ){0,3}(?:citizenship|passport|residency)|"
    r"(?:must|need to) (?:currently )?be (?:a |an )?(?:[\w.-]+ ){0,3}(?:citizens?|residents?|enrolled|based)|"
    r"(?:enrolled|studying|based|residing) (?:at [^.;]{1,45} )?in (?:the )?(?-i:[A-Z])[\w.-]*|"
    r"worldwide (?:from|at|residing in|with an?))\b", re.I,
)
_FUNDING = re.compile(
    r"\b(?:funding|funded|financial (?:aid|support|assistance)|stipends?|scholarships?|grants?|bursar(?:y|ies)|"
    r"awards?(?! (?:a |an )?(?:bachelor|master|degree))|waivers?|reimbursement|fellowship recipients?)\b", re.I,
)
_EXCEPTION = re.compile(
    r"\b(?:not(?! (?:graduating|have (?:already )?graduated|limited to [A-Z]\w+ majors))|needn't|don't|doesn't|without|"
    r"optional|waived|ineligible|excluded|cannot|previously|past cohorts?|last year|used to|"
    r"no (?:US )?(?:nomination|citizenship|residency|enrolment)|non[- ]US|(?:also|equally) eligible|alternatively|"
    r"(?:or|and) (?:a |an )?(?:foreign|international|nonresident|overseas)|AB540|encouraged|welcomes?|should be|"
    r"or (?:holders? of|nationals? of|(?:an? )?(?!(?:US|an?) )\w+ (?:citizens?|universit(?:y|ies)|institutions?))|"
    r"including students|may be(?! interested in)|were|could be|no longer|especially|preferably from)\b", re.I,
)
_PREFERENCE = re.compile(r"\b(?:priorit(?:y|ies|i[zs]ed)|preference|preferred)\b", re.I)
_GEOGRAPHIC = re.compile(
    r"\b(?:nationality|citizens?|citizenship|permanent residents?|(?:applicants|students) from "
    r"(?:\w+ ){0,2}(?:countries|nations|regions))\b", re.I,
)

_US_PERSON = r"(?:US (?:citizens?|citizenship|nationals?|permanent residents?)|citizens? of (?:the )?US)\b"
_US_STATUS = re.compile(
    rf"(?:^be |\b(?:must be|must: be|open (?:only )?to|only|restricted to|limited to)\s*:? |: be |"
    rf"\b(?:open to|only considering|sought from) [^.;]{{1,150}}?who are )"
    rf"(?:either |all |a )?{_US_PERSON}|\b{_US_PERSON} (?:is )?required\b|"
    r"\bmust be a permanent resident or a US citizen|\bmust (?:hold|have) US citizenship\b"
    rf"|^(?:a )?{_US_PERSON} (?:or|and) permanent residents?\b(?! (?:may|can|are welcome))"
    rf"|\bmust(?: be)?: [^.;]{{1,108}}?\b(?:be )?a {_US_PERSON}", re.I,
)
# Some programmes list the main eligibility rules before describing alternative
# non-federal places. Applying for funding alone does not waive admission rules.
_NOT_GRANT_ONLY = rf"(?! (?:to apply )?for (?:an? |the )?(?:travel |need-based |merit-based )?{_FUNDING.pattern})"
_US_STATUS_EXCEPTION = re.compile(
    r"\b(?:international (?:applicants|students)|foreign nationals|non-US (?:citizens|students)) "
    rf"(?:are (?:also )?eligible|can be considered|may (?:also )?apply|can apply)\b{_NOT_GRANT_ONLY}", re.I,
)
_US_SCHOOL_EXCEPTION = re.compile(
    r"\b(?:outside (?:of )?(?:the )?US|abroad|overseas) "
    rf"(?:are (?:also )?eligible|may apply|can apply)\b{_NOT_GRANT_ONLY}", re.I,
)
_NON_CHINESE = re.compile(
    r"\b(?:must be |only )non-Chinese (?:nationals|citizens)\b(?! (?:and|or) )"
    r"|\bnon-Chinese (?:nationals|citizens) only\b"
    r"|\b(?:undergraduates?|students?) \(non-Chinese (?:nationals|citizens)\)", re.I,
)
_ENROLLED = (r"\b(?:enrolled|attending|studying|must attend)\b"
             r"(?:,? (?:full|part)[- ]time(?:,? (?:\S+ )?undergraduate students?)?)?")
_SCHOOL = r"(?:colleges?|universit(?:y|ies)|institutions?)"
_SCHOOLS = rf"{_SCHOOL}(?: (?:or|and) {_SCHOOL})?"
_ENROLMENT = {
    "us_enrolment": re.compile(
        rf"{_ENROLLED} (?:in (?:an? )?(?:undergraduate )?(?:degree(?:-granting)? )?program(?:me)? )?"
        rf"(?:(?:in|at) )?(?:(?:any|a|an) )?(?:accredited )?(?:public or private )?"
        rf"(?:US {_SCHOOL}|{_SCHOOLS} (?:located )?in (?:the )?US)\b", re.I,
    ),
    "europe_enrolment": re.compile(rf"{_ENROLLED} (?:in |at )?(?:an? )?(?:European {_SCHOOL}|"
                                   rf"{_SCHOOLS} in Europe)\b", re.I),
    "asia_enrolment": re.compile(rf"{_ENROLLED} (?:in |at )?(?:an? )?(?:Asian {_SCHOOL}|"
                                 rf"{_SCHOOLS} (?:in |across )(?:the |t he )?Asia)\b", re.I),
    "enrolment_list": re.compile(
        rf"\b(?:must be|open only to students who are) (?:currently )?enrolled at an? {_SCHOOL} "
        r"in (?:, )?one of the (?:countries listed|listed countries|following countries)\b", re.I,
    ),
}
# An explicit route for a subset of applicants does not require every applicant
# to hold the same visa or attend a university in the same region.
_ROUTES = {
    "asia_invited": re.compile(
        rf"\bwelcomes? (?:undergraduates|students) studying in Asian {_SCHOOL} to apply\b"
        r"(?:(?: to (?:the )?(?:(?-i:[A-Z][\w-]+) ){0,5}program(?:me)?)?, especially\b)?", re.I,
    ),
    "us_f1": re.compile(
        rf"\binternational students studying at (?:an? )?US (?:domestic )?{_SCHOOL} "
        r"on an? F-?1 visa are eligible to apply\b", re.I,
    ),
    "us_visa": re.compile(
        r"\bUS citizen, permanent resident, or a foreign national holding a valid "
        r"(?:student|student, exchange or permanent resident) visa"
        r"(?:, including an? F-?1, [\w, -]{1,50} visa)?,? with approved "
        r"(?:CPT or OPT|OPT or CPT) before appointment\b", re.I,
    ),
}
_PARTNER = re.compile(
    rf"\b(?:enrolled (?:at|in)|(?:only|open only to) students (?:from|at)|students? at) "
    rf"(?:one of )?(?:[\w'’.-]+ ){{0,3}}(?:partner|participating) {_SCHOOL}\b"
    rf"|(?:^be|must be) enrolled (?:in )?at one of (?:the )?(?:[\w'’.-]+ ){{1,4}}alliance {_SCHOOL}\b", re.I,
)
_NOMINATION = re.compile(
    r"\b(?:(?:must|need to) be nominated|(?:nomination|nominations) (?:from [^.;]{1,55} )?"
    r"(?:is|are) (?:mandatory|required)|(?:must|need to) (?:obtain|submit) a nomination)\b", re.I,
)
_OTHER_STATUS = re.compile(
    r"\b(?:must have the nationality of|(?:must be |^be |: be )a national of|must (?:hold|have) "
    r"(?:a |an )?(?:\w+ )?(?:residence permit|citizenship|residency))\b", re.I,
)

# Some HTML lists are flattened into one paragraph. Keep admissions conditions
# apart from the next list item, e.g. "Only US citizens ... are eligible to apply
# Applicants must ... be enrolled in a US or foreign university".
_ITEM_BREAK = re.compile(
    r"(?<=eligible to apply) (?=Applicants (?:must|need to) )"
    r"|(?<=\d) (?=US (?:Citizen|National) or Permanent Resident [A-Z][a-z])"
    r"|(?<=[a-z]) (?=Be a US (?:citizen|national) or permanent resident [A-Z][a-z])"
    r"| (?=Non-US students [^.;]{0,60}are not eligible\b)"
    r"| (?i:and|but) (?=(?i:priority|preference) (?:is|will be) given)"
)


def access_flags(eligibility: str) -> list[str]:
    """Return distinct hints in a stable order. Silence never implies unrestricted access."""
    original = " ".join((eligibility or "").split())
    text = re.sub(r"\b(?:U\.S\.(?:A\.)?|United States(?: of America)?\b)", "US", original)
    flags = set()
    # A single-letter university abbreviation may precede an alliance name.
    sentences = re.split(r"[;!?]|(?<!\bU)\.\s+", text)
    # Discard financial conditions before splitting any flattened list.
    applicant_clauses = [
        item.strip()
        for sentence in sentences
        if sentence.strip() and not _FUNDING.search(sentence)
        for item in _ITEM_BREAK.split(sentence)
    ]
    for clause in applicant_clauses:
        if _PREFERENCE.search(clause):
            if (_GEOGRAPHIC.search(clause)
                    and not re.search(r"\b(?:no|not|without)\b.{0,30}(?:priority|preference)|"
                                      r"(?:priority|preference).{0,40}\bnot (?:be )?given", clause, re.I)):
                flags.add("nationality_priority")
            continue
        route = next((key for key, pattern in _ROUTES.items() if pattern.search(clause)), None)
        if route:
            if not _EXCEPTION.search(_ROUTES[route].sub("", clause)):
                flags.add(route)
            continue
        if _EXCEPTION.search(clause):
            continue
        if _US_STATUS.search(clause):
            flags.add("us_status")
        elif _NON_CHINESE.search(clause):
            flags.add("non_chinese")
        elif _OTHER_STATUS.search(clause):
            flags.add("nationality_or_residence")
        flags.update(key for key, pattern in _ENROLMENT.items() if pattern.search(clause))
        if _PARTNER.search(clause):
            flags.add("partner_institution")
        if _NOMINATION.search(clause):
            flags.add("nomination")
    if flags & {"us_f1", "us_visa"} or _US_STATUS_EXCEPTION.search(text):
        flags.discard("us_status")
    if _US_SCHOOL_EXCEPTION.search(text):
        flags.discard("us_enrolment")
    invitation = ". ".join(applicant_clauses)
    if flags <= {"nationality_priority"} and _WORLDWIDE.search(invitation) and not _RESTRICTED.search(invitation):
        flags.add("worldwide")
    return sorted(flags)
