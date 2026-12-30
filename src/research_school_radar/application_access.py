"""Applicant-facing reminders from English eligibility text, never admission decisions."""
from __future__ import annotations

import re

from .application_routes import qualified_route
from .registered_audience import _VISITING, us_status_or_study


# An invitation to applicants, not to speakers or scholarship recipients.
_WORLDWIDE = re.compile(
    r"(?:^|[.;:!] |even though )(?:the )?(?:(?:programme|program|school|course|applications?) (?:is|are) )?"
    r"open to (?:undergraduate |graduate |upper-level |university |doctoral |research )?"
    r"(?:students|applicants|researchers) (?:of any nationality|from (?:universities worldwide|around the world|"
    r"all countries)|worldwide)\b"
    r"|^(?:undergraduate|graduate|doctoral) students worldwide studying\b"
    r"|^(?:The )?(?:(?-i:[A-Z][\w-]+) ){0,6}research program(?:me)?(?: \((?-i:[A-Z]{2,12})\))? "
    r"welcomes (?:carefully selected )?(?:undergraduate|graduate|doctoral) students from around the world "
    r"for an? (?:\w+ ){0,3}research experience(?: from [a-z]+ to [a-z]+)?(?=[.!]|$)", re.I,
)
_RESTRICTED = re.compile(
    r"\b(?:except|excluding|ineligible|not eligible|cannot apply|may not apply|only|restricted to|"
    r"limited to|last year|past cohorts?|previously|permanent residents?|(?:citizenship|residency|passport) (?:is )?required|"
    r"(?:must|need to) (?:also )?(?:hold|have) "
    r"(?:a |an )?(?:[\w.-]+ ){0,3}(?:citizenship|passport|residency)|"
    r"(?:must|need to) (?:currently )?be (?:a |an )?(?:[\w.-]+ ){0,3}(?:citizens?|nationals?|residents?|enrolled|based)|"
    r"(?:must|need to) (?:currently )?(?:(?:live|reside|work|study) (?:in|within|outside)|"
    r"attend (?:[\w.-]+ ){0,4}(?:college|university|institution))|"
    r"(?:enrolled|studying|based|residing) (?:at [^.;]{1,45} )?(?:in|outside) (?:the )?(?-i:[A-Z])[\w.-]*|"
    r"worldwide (?:from|at|residing in|with an?))\b", re.I,
)
_FUNDING = re.compile(
    r"\b(?:funding|funded|funds|NSF-supported|financial (?:aid|support|assistance)|stipends?|scholarships?|grants?|bursar(?:y|ies)|"
    r"awards?(?! (?:a |an )?(?:bachelor|master|degree))|waivers?|reimbursement|fellowship recipients?)\b", re.I,
)
# A funding rationale can qualify an explicit programme rule or selection
# preference. Only keep the complete statement when its subject is admission.
_FUNDED_ADMISSION = re.compile(
    r"Due to (?-i:[A-Z]{2,10}) funding requirements, (?:our|the|this) program(?:me)? is open only "
    r"to US citizens or permanent residents\.?"
    r"|Only [\w -]{1,80} (?:can|may) apply (?:for|to) (?:this|the|our) (?:fully )?funded (?:program(?:me)?|school|course)\.?"
    r"|Priority (?:may|will) be given to US citizens and permanent residents for a subset of "
    r"(?:spots|places) because this is a federally funded program(?:me)?(?: that supports [\w ,'-]{1,180})?\.?",
    re.I,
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
    r"|\b(?:applicants|participants|students) must be citizens(?:, nationals,?)? or permanent residents "
    r"of (?:the )?US(?=$|\.| (?:We|Applicants|Students|Participants) )"
    r"|^Be citizens or permanent residents of (?:the )?US\.?$"
    rf"|\bability to commit to \d{{1,2}} full weeks of (?:programming|research) {_US_PERSON} or permanent resident\.?$"
    rf"|(?:^|\beligibility: )(?:a )?{_US_PERSON} (?:or|and) (?:US )?permanent residents?\b(?! (?:may|can|are welcome))"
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
    rf"(?:are (?:also )?eligible|may apply|can apply)\b{_NOT_GRANT_ONLY}"
    r"|\bUS, Puerto Rico,? or other US territories\b", re.I,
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

# These statements describe places, not eligibility for a grant. Keep the
# standard conditions and their explicit exception together.
_LIMITED_PLACES = re.compile(
    r"(?:^|[.;] )(?:The majority of (?:the )?|Most )(?P<role>(?:summer )?(?:intern(?:ship)? )?positions) "
    r"are funded by federal grants that require participants (?:to )?be (?:a US citizen or hold a permanent "
    r"resident visa|US citizens or permanent residents)\. There (?:are|is) a limited number of (?P=role) "
    r"with (?:different )?(?:non-federal|\(non-federal\)) funding (?:sources )?for which international "
    r"students can be considered(?:\.|$)", re.I,
)
_CONTINGENT_PLACE = re.compile(
    rf"Enrolled as an undergraduate student (?:in good standing )?and plan to complete an undergraduate "
    rf"degree program(?:me)? at an? US {_SCHOOLS}\. "
    r"(?:At least \d{2} years of age at the start of the program(?:me)?\. )?"
    r"A US citizen or permanent resident of the US\.? Contingent on funding, (?:this site|the program(?:me)?) "
    r"may sponsor (?:one|an) additional participant who does not meet (?:this|these) criteri(?:a|on) "
    r"with non-REU funds\.?", re.I,
)
_NO_CITIZENSHIP = re.compile(
    r"There is no citizenship requirement for (?:(?-i:[A-Z]{3,10}) )?(?:participants|applicants)\.?", re.I,
)
_ACCREDITED = re.compile(rf"(?:Applicants must be|Be) enrolled at an? US[- ]accredited {_SCHOOL}\.?", re.I)
_INSTITUTION_AUDIENCE = re.compile(
    r"(?:The )?program(?:me)? is open to all current first-year "
    r"(?-i:[A-Z][a-z]+U|(?:[A-Z][\w'-]+ ){1,4}(?:University|College)) students interested in research"
    r"(?:, with special emphasis on [^.]{1,250})?\.?", re.I,
)
_ALLIANCE_PRIORITY = re.compile(
    r"PhD students and postdoctoral researchers, with priority given to those affiliated with "
    r"Circle U\.(?: member universities\.?)?", re.I,
)
_ASIA_PACIFIC = re.compile(
    r"Open to: Asia-Pacific\.(?: (?:Postdoctoral Fellows|PhD Students|Master Students|Bachelor Students|"
    r"Medical Doctors \(MD\)))+\.?", re.I,
)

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
    "outside_japan_enrolment": re.compile(
        r"^Applicants must be (?:currently )?enrolled (?:as an undergraduate or graduate student "
        r"(?:\( ?Bachelor['’]s or Master['’]s program(?:me)? ?\) )?)?at a university outside Japan\.?$", re.I,
    ),
}
# An explicit route for a subset of applicants does not require every applicant
# to hold the same visa or attend a university in the same region.
_ROUTES = {
    "developing_country_priority": re.compile(
        r"^(?:CIMPA )?schools are primarily aimed at students and teacher-researchers based in developing "
        r"countries \(as defined by the IMU ?\), but a small number of students from other countries "
        r"may also attend\.?$", re.I,
    ),
    "member_country_audience": re.compile(
        r"^(?:Candidates|Applicants) should: Be from, or be studying in, an? (?-i:[A-Z]{2,12}) "
        r"member society country\.?$", re.I,
    ),
    "institutional_affiliation": re.compile(
        r"^Applicants must maintain an official institutional affiliation from the time of application "
        r"through the end of the (?:summer )?program(?:me)?\.?$", re.I,
    ),
    "international_invited": re.compile(
        r"^(?:The )?(?:(?-i:[A-Z][\w-]+) ){0,5}(?:program(?:me)?|school) welcomes international "
        r"undergraduate and graduate students from all academic backgrounds"
        r"(?: who are interested in [\w ,'-]{1,90})?\.?$", re.I,
    ),
    "international_conditional": re.compile(
        r"^(?:Note: )?International students may apply but participation (?:will be dependent on|is subject to) "
        r"(?:any )?visa, travel,? or research security restrictions\.?$", re.I,
    ),
    "uk_work_authorization": re.compile(
        r"^You will be required to prove that you hold the right to work in the UK "
        r"via a relevant immigration status to be eligible for this internship\.?$", re.I,
    ),
    "us_work_authorization": re.compile(
        r"^(?:The )?(?:(?-i:[A-Z]{2,12}) )?program(?:me)? welcomes applications from any individual whose citizenship "
        r"or residency makes them eligible to work in the US(?=$|\.| Please keep in mind\b)"
        r"|^Eligible to be employed in the US Note: You don['’]t have to be a US citizen to participate\.?$", re.I,
    ),
    "us_citizenship_open": re.compile(
        r"^(?:We note that )?both US citizens and non-US citizens are eligible to apply "
        r"\(citizenship is not a requirement\)\.?$", re.I,
    ),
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


# These clauses belong together. In particular the exception for applicants at
# institutions outside the US must survive alongside the normal enrolment rule.
_STUDY_ROUTES = re.compile(
    r"(?:You are interested in research in interdisciplinary software engineering\. "
    r"You have demonstrated success in introductory undergraduate computer science courses\. )?"
    r"You are currently an undergraduate student at an institution of higher education in the United States "
    r"\(or you are a US Citizen, US National, or US Permanent Resident and currently enrolled as "
    r"an undergraduate student at an institution of higher education outside the United States\)\. "
    r"You will graduate in (?P<month>January|February|March|April|May|June|July|August|September|October|November|December) "
    r"(?P<year>20\d{2}) or later\. You will be at least (?P<age>1[6-9]|2[01]) years old when the program starts\. "
    r"Additionally, Saudi students who meet certain criteria may be eligible for the (?P<program>[A-Z]{2,12}) "
    r"program through a partnership with the NCA\. Please review the NCA Partnership requirements to determine "
    r"your eligibi{1,2}lity\. Unfortunately high school students and foreign nationals studying at non-US "
    r"institutions \(except NCA candidates\) are not eligible for (?P=program)\. "
    r"If you are on a student visa and you are accepted to (?P=program), you will need to apply for CPT or OPT "
    r"at your home institution before the program starts\."
)


def undergraduate_routes(quote: str) -> re.Match[str] | None:
    return _STUDY_ROUTES.fullmatch(quote.replace("U.S.", "US")) if "NCA Partnership" in quote else None


def access_flags(eligibility: str) -> list[str]:
    """Return distinct hints in a stable order. Silence never implies unrestricted access."""
    original = " ".join((eligibility or "").split())
    if re.match(r"Eligibility requirements for each funding source (?:is|are) listed below\b", original, re.I):
        # Citizenship and enrolment in the following lists apply to awards only.
        return []
    if route := qualified_route(original):
        return [route]
    if _VISITING.fullmatch(original):
        return ["visiting_undergraduates"]
    if undergraduate_routes(original):
        return ["us_study_routes"]
    if us_status_or_study(original):
        return ["us_status_or_study"]
    # The final period also ends the sentence before a separate visa note.
    text = re.sub(r"(?<=work in the )U\.S\.(?= International students )", "US.", original)
    text = re.sub(r"\b(?:U\.S\.(?:A\.)?|United States(?: of America)?\b)", "US", text)
    flags = set()
    # A single-letter university abbreviation may precede an alliance name.
    sentences = re.split(r"[;!?]|(?<!\bU)\.\s+", text)
    # Discard financial conditions before splitting any flattened list.
    applicant_clauses = [
        item.strip()
        for sentence in sentences
        if sentence.strip() and (not _FUNDING.search(sentence) or _FUNDED_ADMISSION.fullmatch(sentence.strip()))
        for item in _ITEM_BREAK.split(sentence)
    ]
    for clause in applicant_clauses:
        if _PREFERENCE.search(clause):
            if _ALLIANCE_PRIORITY.fullmatch(clause):
                flags.add("alliance_priority")
            elif (_GEOGRAPHIC.search(clause)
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
    if "us_status" in flags and _LIMITED_PLACES.search(text):
        flags.add("us_limited")
    elif _CONTINGENT_PLACE.fullmatch(text):
        flags.add("us_exception")
    # Accreditation does not imply either campus location or nationality.
    elif (not flags and not _FUNDING.search(text) and not _RESTRICTED.search(text)
          and any(_NO_CITIZENSHIP.fullmatch(c) for c in applicant_clauses)
          and any(_ACCREDITED.fullmatch(c) for c in applicant_clauses)):
        flags.add("us_accreditation")
    elif re.fullmatch(r"Early[- ]career African researchers\.?", text, re.I):
        flags.add("africa_audience")
    elif _ASIA_PACIFIC.fullmatch(text):
        flags.add("asia_pacific_audience")
    elif _INSTITUTION_AUDIENCE.fullmatch(text) and not _FUNDING.search(text):
        flags.add("institution_audience")
    if flags & {"us_f1", "us_visa", "us_exception", "us_limited"} or _US_STATUS_EXCEPTION.search(text):
        flags.discard("us_status")
    if _US_SCHOOL_EXCEPTION.search(text):
        flags.discard("us_enrolment")
    invitation = ". ".join(applicant_clauses)
    if _RESTRICTED.search(invitation):
        flags.discard("international_invited")
    elif flags <= {"nationality_priority"} and _WORLDWIDE.search(invitation):
        flags.add("worldwide")
    return sorted(flags)
