"""Shared seasonal research vocabulary; generic jobs and semesters stay excluded."""
import re
from urllib.parse import urlsplit


ACADEMIC_HOST_RE = re.compile(r"(?:\.edu|\.gov|\.ac\.[a-z]{2}|\.edu\.[a-z]{2}|\.int)$")
ACADEMIC_CALL_RE = re.compile(r"\b(?:summer research internships?|fellowships? for summer research)\b", re.I)
_PERIOD = re.compile(
    r"\b(?:program(?:me)?|internship) (?:runs |lasts )(?:for )?([1-9]|1[0-6])[- ]weeks?\b"
    r"(?!\s*(?:or|to|[-–—])\s*\d)", re.I,
)


def academic_call(title: str, url: str) -> bool:
    return bool(ACADEMIC_HOST_RE.search(urlsplit(url).hostname or "") and ACADEMIC_CALL_RE.search(title)
                and not is_summer_research(title)
                and not re.search(r"\b(?:company|industry|corporate|job|high[- ]school|secondary[- ]school)\b", title, re.I))


def cohort_period(text: str) -> tuple[int, str] | None:
    matches = list(_PERIOD.finditer(text))
    if len({m[1] for m in matches}) == 1:
        return int(matches[0][1]) * 7, matches[0][0]
    return None


_LOCATION = r"[A-ZÀ-ÖØ-Þ][\w’-]*(?: [A-ZÀ-ÖØ-Þ][\w’-]*){0,3}"
_VISIT = re.compile(
    rf"(?:^|(?<=[.!?] ))(?:Students|Participants|Fellows) will (?:come|travel) to "
    rf"(?P<place>{_LOCATION}, {_LOCATION}) for (?P<weeks>[1-9]|1[0-6]) weeks "
    r"to work on a research project with (?:a |their )(?:faculty )?mentor\."
)


def research_visit(text: str, url: str) -> tuple[str, int, str] | None:
    """A single compulsory, mentored stay. No calendar dates are implied."""
    if not ACADEMIC_HOST_RE.search(urlsplit(url).hostname or ""):
        return None
    visits = list(_VISIT.finditer(text))
    if len(visits) != 1 or re.search(
        r"\b(?:remote|virtual|hybrid|online.only|flexible|optional|(?:choose|select) (?:your |their )?"
        r"(?:own )?(?:start )?dates?|(?:previous|last) (?:year|summer)|(?:track|session) [a-z12])\b", text, re.I,
    ):
        return None
    visit = visits[0]
    periods = re.findall(r"\b(\d+)[- ]weeks?\b", text, re.I)
    if set(periods) != {visit["weeks"]}:
        return None
    return visit["place"], 7 * int(visit["weeks"]), visit[0]


def supervised_cohort(text: str) -> bool:
    """Short internship titles need an explicit academic project and a shared period."""
    return bool(ACADEMIC_CALL_RE.search(text) and not excluded_semester(text)
                and not re.search(r"\b(?:company|corporate|industry|high[- ]school|secondary[- ]school) "
                                  r"(?:summer |research )*(?:internships?|students?|jobs?)\b", text, re.I)
                and not re.search(r"\b(?:choose|select|arrange) (?:their |your )?(?:own )?(?:start )?dates?\b|"
                                  r"\bflexible (?:start |internship )?dates?\b", text, re.I)
                and re.search(r"\bresearch (?:projects?|groups?|teams?)\b", text, re.I)
                and re.search(r"\b(?:faculty (?:supervision|advis[oe]rs?|mentors?)|"
                              r"supervised by (?:a |the )?professor)\b", text, re.I)
                and re.search(r"\b(?:application deadline|apply by|deadline for applications)\b", text, re.I)
                and re.search(r"\b20\d\d\b", text)
                and cohort_period(text))

# Keep acronym matching bounded. A substring such as "reu" would also match
# "reuse" and "reunion" in both search results and university menus.
_RESEARCH_NAME = (
    r"\b(?:summer (?:student(?: research)?|research(?: internship| opportunit(?:y|ies))?|undergraduate research) program(?:me)?s?"
    r"|summer (?:undergraduate )?research (?:fellowships?|studentships?)"
    r"|undergraduate summer research(?! (?:symposium|conference|poster|showcase|workshop)\b)"
    r"|research experiences? for undergraduates?"
    r"|(?:summer|NSF) REU|REU (?:site|program(?:me)?|20\d{2}))\b"
)
_RESEARCH_RE = re.compile(_RESEARCH_NAME, re.I)
PROGRAMME_RE = re.compile(
    _RESEARCH_NAME + r"|\bsummer training in observation\b|"
    r"\b(summer|winter|spring|autumn|fall|seasonal|training|field|doctoral|research) school\b|"
    r"\b(short|advanced|training|practical) course\b|\b(summer|winter) institute\b|\bspring college\b|\bphd school\b",
    flags=re.IGNORECASE,
)

SUMMER_RESEARCH_TERMS = [
    "summer student program", "summer student programme",
    "summer research program", "summer research programme",
    "summer research internship program", "summer research internship programme",
    "visiting summer research programme",
    "summer student research program", "summer research opportunities program",
    "summer undergraduate research program",
]

def is_summer_research(text: str) -> bool:
    return bool(_RESEARCH_RE.search(text))

def excluded_semester(text: str) -> bool:
    return bool(re.search(r"\bsemester (?:in biological discovery|programme|program)\b", text, re.I))


def assigned_lab_project(text: str) -> re.Match | None:
    """A mandatory supervised project, not just a list of possible mentors."""
    return re.search(
        r"\b(?:fellows|students|participants) will have mentors and projects assigned to them "
        r"(?:by the program(?:me)? committee )?and are (?:expected|required) to work in the lab(?:oratory)? "
        r"full[- ]time throughout the \d{1,2}[- ]week program(?:me)?\.", text, re.I,
    )


def lab_attendance(title: str, text: str) -> dict[str, str]:
    """Require compulsory lab work and corroborate the campus against a participant arrival."""
    project = assigned_lab_project(text)
    if not project or not is_summer_research(title) or re.search(
        r"\b(?:hybrid|remote(?:ly)?|online|virtual(?! information session)|off[- ]campus|"
        r"other campuses|multiple sites|optional lab)\b", text, re.I,
    ):
        return {}
    cities = re.findall(r"\b(?:their )?arrival in ([A-Z][\w’'-]*(?: [A-Z][\w’'-]*){0,2})\s*[.,]", text)
    if len(set(cities)) != 1 or not re.search(
        rf"\bOur campus is (?:situated|located) in [^.!?]{{0,100}}\b{re.escape(cities[0])}\.", text,
    ):
        return {}
    return {"mode": "in-person", "mode_evidence": project[0], "location": cities[0]}


_PROJECT = re.compile(
    r"\bresearch (?:groups?|teams?|projects?|assistants?)\b|"
    r"\b(?:faculty[- ]mentored research|hands-on research and mentorship|"
    r"hands-on research under (?:your|a) (?:research |faculty )?mentor[’']s direction|"
    r"collaborate closely with faculty mentors|"
    r"participants are assigned to labs|"
    r"hands-on research experience is a core requirement, students will have an assigned desk "
    r"onsite for the duration of the summer\. Daily schedules will be determined by the "
    r"research department in which each student is placed|"
    r"personalized research mentorship[^.;]{0,110}conduct laboratory research|"
    r"research questions alongside faculty and graduate-student mentors|"
    r"work with (?:one|two|a) faculty mentors? on a (?:real )?project|"
    r"independent projects are also welcome, with the support of a faculty mentor|"
    r"(?:students|interns|participants|fellows) (?:in this program(?:me)? )?(?:are|will be) (?:paired with mentors? "
    r"specializing in [^.;]{1,60} research|mentored by a [\w-]+ scientist)|"
    r"(?:students|participants) (?:will engage in research with|work closely with) "
    r"(?:a |an )?(?:[\w-]+ ){0,3}faculty mentor)\b",
    re.I,
)


def supervised_placement(title: str, text: str) -> bool:
    """Require active supervised research in a fixed academic summer placement.

    A list of previous projects or a career opportunity with a stipend is
    insufficient. The caller verifies the academic host, title and calendar.
    """
    if re.search(
        r"\b(?:company|corporate|industry|job openings?|employment opportunity|high[- ]school|"
        r"secondary[- ]school|semester|flexible dates|study abroad|choose your projects?|"
        r"optional research|(?:past|prior|former|previous) (?:participants?|students?|cohorts?|editions?)|"
        r"(?:no longer|never|not) (?:has|offers?|available|accepting)|"
        r"cancel(?:l?ed|lation)|postponed|closed|hybrid|remote|virtual (?!interviews?\b)|online[- ]only)\b",
        text, re.I,
    ):
        return False
    if re.search(r"\bundergraduate research experiences?\b", title, re.I):
        return bool(re.search(
            r"\b(?:has|offers?) (?:paid )?mentored (?:\d{1,2}[- ]week )?(?:full[- ]time )?"
            r"summer experiences? in [\w -]{3,70} research in (?:our|the) research laborator(?:y|ies)\.",
            text, re.I,
        ))
    if re.fullmatch(r"[A-Z]{3,12} Program(?:me)?", title):
        return bool(re.search(r"\bstudents will be matched with a faculty mentor\b", text, re.I)
                    and re.search(r"\bwork directly with their mentor to complete a research project\b", text, re.I))
    if not re.search(r"\bresearch internships?$", title, re.I):
        return False
    # Look for both a faculty collaboration and an academic research
    # commitment for the participants in this programme.
    faculty_research = (
        re.search(r"\bsummer undergraduate research internship\b", text, re.I)
        and re.search(r"\bto research [\w -]{4,60} with (?:[\w-]+ )?faculty members\.", text, re.I)
        and re.search(r"\bparticipating in (?:the )?(?:[\w-]+ )?academic research, interns\b", text, re.I)
    )
    lab_project = (
        re.search(r"\bstudents will be matched with [\w -]{2,70} researchers\.", text, re.I)
        and re.search(r"\bparticipants will engage in [\w -]{2,60} research with an ongoing project, "
                      r"learn new laboratory techniques\b", text, re.I)
        and re.search(r"\bthe summer program(?:me)?, students will present their summer work\b", text, re.I)
    )
    return bool(faculty_research or lab_project)


_REU_ASSIGNMENT = re.compile(
    r"\b(?:accepted (?:students|participants) will work (?:closely )?with (?:[A-Z]{2,10} )?faculty "
    r"(?:and researchers )?on research (?:problems|projects)|"
    r"(?<!not all )(?<!no )undergraduate students are paired (?:up )?with (?:preeminent )?faculty "
    r"to (?:do|conduct) (?:cutting-edge )?research|"
    r"you will begin work in your mentor['’]s lab(?:oratory)? on (?:[a-z]+day,\s*)?\d{1,2}\s+[a-z]+|"
    r"will provide undergraduate students with an? (?:engaging )?collaborative research experience)\b", re.I,
)


def _reu_assignment(text: str) -> bool:
    """An explicit instruction for a current REU, never a list of past mentors."""
    if (not re.search(r"\b(?:REU|research experiences? for undergraduates?)\b", text, re.I)
            or not (task := _REU_ASSIGNMENT.search(text))):
        return False
    if re.search(r"\b(?:past|previous|last (?:year|summer)|prior|alumni|archived?|"
                 r"company|corporate|employment|job openings?)\b", text[max(0, task.start() - 120):task.start()], re.I):
        return False
    if "collaborative research experience" in task[0].lower():
        return bool(re.search(r"\blisting at least (?:two|three|\d+) projects of interest\b", text, re.I))
    return True


_INELIGIBLE_SCHOOL = re.compile(
    r"\bhigh school students(?: and foreign nationals studying at non-U\.S\. institutions"
    r"(?: \(except [A-Z]+ candidates\))?)? are not eligible\b", re.I,
)


def research_cohort_evidence(text: str, *, registered_title: str = "") -> bool:
    named_cohort = bool(registered_title and re.search(
        r"\bsummer (?:enrichment research experience|undergraduate research institute|"
        r"undergrad research fellows|scholars program(?:me)?|program(?:me)?)\b", registered_title, re.I,
    ))
    assignment = _reu_assignment(text)
    # An explicit negative FAQ is not an invitation to school pupils.
    # Remove only that question, leaving any contradictory invitation visible.
    audience = re.sub(r"\bCan high school students apply for the (?:summer )?research program(?:me)?\? "
                      r"No\. (?=The program(?:me)? is intended for university students\b)", "", text, flags=re.I)
    return ((named_cohort if registered_title else is_summer_research(text))
            and not excluded_semester(text)
            and not re.search(
                r"\b(?:(?:high|secondary)[- ]school (?:students?|pupils?|summer|research|REU)|"
                r"(?:company|corporate|industry) (?:summer )?(?:jobs?|internships?|positions?)|"
                r"(?:phd|doctoral) (?:positions?|studentships?))\b",
                _INELIGIBLE_SCHOOL.sub("", audience) if assignment else audience, re.I,
            )
            and bool(_PROJECT.search(text) or assigned_lab_project(text) or assignment)
            and bool(re.search(r"application|apply|deadline", text, re.I))
            and bool(re.search(r"university|institute|research cent(?:er|re)|HZDR", text, re.I))
            and bool(re.search(r"\b20\d{2}\b", text))
            and bool(re.search(r"\b\d+[- ]weeks?\b|\b(?:June|July|August|September)\b|"
                               r"\bMay \d{1,2}\b", text, re.I)))
