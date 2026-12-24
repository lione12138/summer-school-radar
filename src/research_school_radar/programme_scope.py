"""Shared seasonal research vocabulary; generic jobs and semesters stay excluded."""
import re

# Keep acronym matching bounded. A substring such as "reu" would also match
# "reuse" and "reunion" in both search results and university menus.
_RESEARCH_NAME = (
    r"\b(?:summer (?:student(?: research)?|research(?: internship| opportunities)?|undergraduate research) program(?:me)?s?"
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

def research_cohort_evidence(text: str) -> bool:
    return (is_summer_research(text)
            and not excluded_semester(text)
            and not re.search(
                r"\b(?:(?:high|secondary)[- ]school (?:students?|pupils?|summer|research|REU)|"
                r"(?:company|corporate|industry) (?:summer )?(?:jobs?|internships?|positions?)|"
                r"(?:phd|doctoral) (?:positions?|studentships?))\b", text, re.I,
            )
            and bool(re.search(r"research (?:group|team|project)|research assistant", text, re.I))
            and bool(re.search(r"application|apply|deadline", text, re.I))
            and bool(re.search(r"university|institute|research cent(?:er|re)|HZDR", text, re.I))
            and bool(re.search(r"\b20\d{2}\b", text))
            and bool(re.search(r"\b\d+[- ]weeks?\b|\b(?:June|July|August|September)\b", text, re.I)))
