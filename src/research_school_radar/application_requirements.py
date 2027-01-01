"""Short, source-linked preparation notes. Never infer requirements from missing fields."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from .application_documents import MATERIALS, _cutoff, document_notes
from .application_material_notes import material_notes
from .detail_content import NARRATIVE_CHECKS, edition_sections, has_navigation
from .evidence import document_key, evidence_url
from .models import Candidate
from .track_scope import account_application_track
from .urls import safe_external_url


def _sources(candidate: Candidate, evidence: dict, eligibility_url: str):
    """Keep each note with a single source. A separate portal can supply its own instructions."""
    primary = safe_external_url(candidate.source_url)
    if not primary:
        return
    for key in ("application_materials", "application_references", "application_instructions",
                "eligibility", "deadline", "funding"):
        item = evidence.get(key) or {}
        yield key, item.get("text", ""), item.get("url", "")
    if candidate.source_layer != "discovery":
        for section in edition_sections(candidate):
            if section.get("check") not in NARRATIVE_CHECKS | {"documents", "references"}:
                yield "section", section["text"], section["source_url"]
        # An unsafe or unrelated eligibility page must not be credited to a fallback page.
        original = candidate.evidence_sources.get("eligibility", primary)
        if document_key(original) == document_key(eligibility_url):
            yield "eligibility", candidate.eligibility, eligibility_url


_ADVICE = re.compile(r"\b(?:recommended|preferred|desirable|helpful|encouraged)\b", re.I)
_ENGLISH_LEVEL = re.compile(
    r"\bEnglish(?: (?:language )?(?:skills|proficiency))?(?: at)?(?: \()?\s*(?:level |CEFR )?[ABC][12]\b"
    r"|\b[ABC][12](?: \(?or (?:higher|above|better)\)?)?(?: level of)? English\b", re.I,
)


def _english(clauses: list[str]) -> tuple[str, str] | None:
    note = None
    for clause in clauses:
        if not re.search(r"\bEnglish\b", clause, re.I):
            continue
        if re.search(r"\b(?:not|no|optional|waived|exempt|unless|except|if|instead of|previously|"
                     r"last year|grants?|scholarships?|funding|improve|develop)\b", clause, re.I):
            continue
        if re.search(r"demonstrate .*?English .*?telephone interview", clause, re.I):
            return "English may be assessed by phone", "可能通过电话面试评估英语能力"
        levels = re.findall(r"\b[ABC][12](?:/[ABC][12])?\b", clause)
        if len(levels) > 1 or re.search(r"\b(?:or English|English or)\b", clause, re.I):
            continue
        if levels and _ENGLISH_LEVEL.search(clause):
            value = levels[0]
            higher = bool(re.search(r"\bor (?:higher|above|better)\b", clause, re.I))
            en, zh = value + (" or higher" if higher else ""), value + (" 或以上" if higher else "")
            if _ADVICE.search(clause):
                if re.search(r"\bevidence of\b", clause, re.I):
                    return f"Evidence of English at {en} recommended", f"建议提供英语水平证明（{zh}）"
                return f"English at {en} recommended", f"建议英语达到 {zh}"
            return f"English level {en}", f"英语水平 {zh}"
        if re.search(r"\b(?:proficien(?:t|cy) in (?:both spoken and written )?|(?:command|knowledge) of (?:the )?|"
                     r"good )English\b|\bEnglish (?:language |communication )?(?:proficiency|skills)\b", clause, re.I):
            if _ADVICE.search(clause):
                note = ("English proficiency recommended", "建议具备英语沟通能力")
            else:
                note = ("English proficiency expected", "需具备英语沟通能力")
        elif not note and re.search(
            r"\b(?:taught in|language of instruction is|(?:lectures?|discussions?|classes|courses?|sessions?) "
            r"(?:is |are |will be )?(?:conducted|held) in) English\b", clause, re.I,
        ):
            if re.search(r"\bdiscussions?\b", clause, re.I):
                note = ("Discussions in English", "讨论使用英语")
            else:
                note = ("Taught in English", "英语授课")
    return note


_ACTION = re.compile(
    r"\b(?:submit|upload(?:ing)?|include|provide|prepare|attach|enter|are due|required|mandatory|"
    r"apply\b.{0,65}\bwith|application (?:materials|requirements|documents)|selection criteria|"
    r"a complete application (?:consists of|includes)|applications will require|"
    r"obtain your referee['’]s consent)\b", re.I,
)
_EXCLUDE = re.compile(
    r"\b(?:no|not|never|without|waived|optional|if|unless|only|after (?:admission|acceptance|selection)|"
    r"admitted|successful applicants|previously|last year|may|can|encouraged|recommended|"
    r"funding|financial aid|scholarship|grant|instead of|either|or)\b", re.I,
)
_COUNTS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5"}
_NUMBER = r"(?:one|two|three|four|five|[1-9]\d*(?:,\d{3})*)"
_LETTERS = re.compile(
    rf"\b(?P<minimum>at least )?(?:(?P<count>{_NUMBER}) )?"
    r"(?:confidential )?(?P<kind>letters? of (?:recommendation|reference)|"
    r"(?:reference|recommendation) letters?|recommendations?)\b",
    re.I,
)


def _number(text: str) -> str:
    return _COUNTS.get(text.lower(), text)


def _references(clause: str) -> tuple[str, str] | None:
    if re.search(r"\breferee['’]s consent before providing contact details\b", clause, re.I):
        return "Get referee consent before sharing contact details", "提交推荐人联系方式前需先征得同意"
    contact = re.search(rf"\bcontact (?:details|information) (?:of|for) (?:({_NUMBER}) )?(?:referees?|recommenders?)\b",
                        clause, re.I)
    if contact:
        n = _number(contact[1] or "")
        return (f"Contact details for {n} referee{'s' if n != '1' else ''}", f"{n} 位推荐人的联系方式") if n else (
            "Referee contact details", "推荐人联系方式")
    match = _LETTERS.search(clause)
    if not match or re.search(r"(?:\b(?:at most|to|between \w+ and|maximum of) |\d[-–])$",
                              clause[:match.start()], re.I):
        return None
    n = _number(match["count"] or "")
    letters = "letter" in match["kind"].lower()
    if not n:
        return ("Recommendation letters", "推荐信") if letters else None
    en = "recommendation" + (" letter" if letters else "") + ("s" if n != "1" else "")
    zh = "封推荐信" if letters else "份推荐意见"
    if re.match(r" submitted directly by your recommenders\b", clause[match.end():], re.I):
        en += " submitted directly by your recommenders"
        zh += "，由推荐人直接提交"
    elif re.fullmatch(r", all of which need to be submitted electronically by or before the deadline\.?",
                      clause[match.end():], re.I):
        en += " submitted online by the application deadline"
        zh += "，最迟须在申请截止时在线提交"
    return (f"At least {n} {en}", f"至少 {n} {zh}") if match["minimum"] else (f"{n} {en}", f"{n} {zh}")


_DOCUMENTS = {
    "cv": ("CV", "简历"), "curriculum vitae": ("CV", "简历"), "résumé": ("CV", "简历"),
    "academic records": ("Academic records", "学业成绩记录"),
    "enrolment form": ("Enrolment form", "报名表"), "enrollment form": ("Enrolment form", "报名表"),
    "unofficial academic transcript": ("Unofficial transcript", "非正式成绩单"),
    "official academic transcript": ("Official transcript", "正式成绩单"),
    "transcript": ("Transcript", "成绩单"), "unofficial transcript": ("Unofficial transcript", "非正式成绩单"),
    "current unofficial transcript": ("Current unofficial transcript", "最新非正式成绩单"),
    "official transcript": ("Official transcript", "正式成绩单"),
    "personal statement": ("Personal statement", "个人陈述"),
    "personal history statement": ("Personal history statement", "个人经历陈述"),
    "statement of interest": ("Statement of interest", "兴趣陈述"),
    "research proposal": ("Research proposal", "研究计划"),
    "research statement": ("Research statement", "研究陈述"),
    "cover letter": ("Cover letter", "申请信"),
    "statement of purpose": ("Statement of purpose", "申请目的陈述"),
    "motivation statement": ("Motivation statement", "动机陈述"),
    "letter of motivation": ("Motivation letter", "动机信"), "motivation letter": ("Motivation letter", "动机信"),
    "research abstract": ("Research abstract", "研究摘要"), "statement": ("Statement", "陈述"),
    "tutorial preferences": ("Tutorial preferences", "辅导课志愿"),
}
_ITEM = re.compile(
    rf"\b(?:(?P<count>{_NUMBER}) )?(?:(?P<length>{_NUMBER})-(?P<measure>page|word|character) )?"
    rf"(?P<name>{'|'.join(_DOCUMENTS)})s?\b"
    rf"(?:(?: of up to | \((?:max\.?|up to) )(?P<limit>{_NUMBER}) (?P<unit>words?|characters?|pages?))?", re.I,
)
_UNITS = {"word": "词", "character": "字符", "page": "页"}


def _documents(clause: str) -> list[tuple[str, str]]:
    items = []
    if re.match(r"A complete application (?:consists of|includes) the online application form, ", clause, re.I):
        items.append(("Online application form", "在线申请表"))
    if re.match(r"Submit (?:a |the )?completed application form, including uploading ", clause, re.I):
        items.append(("Completed application form", "填写完整的申请表"))
    if ranked := re.match(r"Rank (two|three|four|five|[2-9]) research areas and enter a motivation statement\b",
                          clause, re.I):
        n = _number(ranked[1])
        items.append((f"Rank {n} research areas", f"按意向排列 {n} 个研究方向"))
    for item in _ITEM.finditer(clause):
        name = item["name"].lower()
        if name == "statement" and not (item["limit"] or item["length"]):
            continue
        en, zh = _DOCUMENTS[name]
        if item["count"]:
            n = _number(item["count"])
            en, zh = f"{n} {en.lower()}" + ("s" if n != "1" else ""), f"{n} 份{zh}"
        if name.endswith("transcript") and re.match(r" combined into one PDF\b", clause[item.end():], re.I):
            en += ("" if item["count"] else "s") + " in one PDF"
            zh += "（合并为一个 PDF）"
        if item["length"]:
            length, unit = _number(item["length"]), item["measure"].lower()
            en += f" ({length} {unit}{'s' if length != '1' else ''}{' each' if item['count'] else ''})"
            zh += f"（{'每份 ' if item['count'] else ''}{length} {_UNITS[unit]}）"
        if item["limit"]:
            n, unit = _number(item["limit"]), item["unit"].lower().rstrip("s")
            en += f" (up to {n} {unit}{'s' if n != '1' else ''})"
            zh += f"（不超过 {n} {_UNITS[unit]}）"
        items.append((en, zh))
    video = re.search(r"\b(\d+[–-]\d+) minute video\b", clause, re.I)
    if video:
        items.append((f"{video[1]} minute video", f"{video[1]} 分钟视频"))
    if len(items) > 1 and re.search(r"\bcombined PDF containing\b", clause, re.I):
        items = [(" + ".join(x[0] for x in items) + " in one PDF", "和".join(x[1] for x in items) + "合并为一个 PDF")]
    return items


def _deadline_notes(candidate: Candidate, text: str) -> list[tuple[str, str, str]]:
    """Preserve a complete dated request before splitting clauses at abbreviations such as a.m."""
    day = candidate.deadline
    if (candidate.source_layer != "1" or not day or candidate.sessions or candidate.source_conflicts
            or text != candidate.deadline_evidence or not (date_text := _cutoff(text, day))):
        return []
    cutoff = re.escape(date_text)
    if m := re.fullmatch(
        r"Please submit an abstract of ([1-9]\d{1,3})[-–]([1-9]\d{1,3}) words outlining your research topic, "
        r"perspective and question\(s\), and its relevance to one of the (?:thematic )?themes of the summer school "
        rf"(?:until|by) {cutoff}(?:, to the Organizing Committee)?\.?", text,
    ):
        if int(m[1]) < int(m[2]):
            return [("documents", f"Research abstract ({m[1]}–{m[2]} words) linking the topic to a school theme",
                     f"研究摘要（{m[1]}–{m[2]} 词），说明研究主题与暑校专题的关联")]
    if m := re.fullmatch(
        r"Applications, unofficial transcripts and letters of recommendation are due electronically by "
        rf"([1-9]|1[0-2]) ([ap])\.m\. \(Central Time\) {day:%A}, {cutoff}\.", text,
    ):
        hour = int(m[1]) % 12 + (12 if m[2] == "p" else 0)
        en = f"Submit electronically by {m[1]} {m[2]}.m. Central Time on {date_text}"
        zh = f"中部时间 {day.year} 年 {day.month} 月 {day.day} 日 {hour:02}:00 前以电子方式提交"
        return [("documents", f"Application and unofficial transcript · {en}", f"申请和非正式成绩单 · {zh}"),
                ("references", f"Recommendation letters · {en}", f"推荐信 · {zh}")]
    return []


def requirements(candidate: Candidate, evidence: dict, eligibility_url: str) -> list[dict]:
    """Use one attributable source per category. Never present these summaries as verbatim quotes."""
    notes = {}
    for field, text, origin in _sources(candidate, evidence, eligibility_url):
        url = safe_external_url(origin)
        if not text or not url or has_navigation(text):
            continue
        parts = urlsplit(url)
        if (parts.scheme != "https" or parts.username is not None or parts.port not in (None, 443)
                or (parts.hostname != urlsplit(candidate.source_url).hostname
                    and document_key(url) != document_key(candidate.application_link))):
            continue
        linked = material_notes(candidate, text) if field == MATERIALS else None
        if linked is not None:
            # An empty result vetoes partial parsing of dated or conditional instructions.
            if not linked or url != safe_external_url(candidate.source_url):
                continue
        elif field == "application_instructions" and (name := account_application_track(candidate, text, url)):
            linked = [("documents",
                       f"Create a u:account, then choose “{name} Link” on the application page. "
                       "Sign in with the same account to edit the form until the deadline.",
                       f"先注册 u:account，再在申请页选择「{name} Link」填写表格。截止前可用同一账号登录修改。")]
        elif field == "deadline" and url == safe_external_url(evidence_url(candidate, "deadline")):
            linked = _deadline_notes(candidate, text) or document_notes(text)
        else:
            linked = document_notes(text)
        if linked:
            for key, en, zh in linked:
                notes.setdefault(key, {"key": key, "en": en, "zh": zh, "url": url})
            continue
        # A semicolon in a single required list does not reset its verb.
        # Keep the entire statement so an exception also scopes every item.
        if text.startswith("Applications will require ") and text.count(".") == 1 and text.endswith("."):
            clauses = [text]
        else:
            clauses = [" ".join(c.split()) for c in re.split(
                r"(?<=[.!?;])\s+|\n\n|,\s+but\s+|\s+(?=(?:Support|Selection criteria|Funding|Financial aid):)", text
            )]
        documents, references = [], None
        for clause in clauses:
            # The alternative counts belong to one required action. Never
            # strip "or" from the general exclusion rule for optional choices.
            if re.fullmatch(
                r"Arrange for two or three referees to submit their letters through the application portal\.",
                clause, re.I,
            ):
                references = ("2 or 3 referees submit letters via the application portal",
                              "请 2 至 3 位推荐人通过申请系统直接提交推荐信")
                continue
            check = clause.replace("by or before the deadline", "by the deadline")
            if not _ACTION.search(clause) or _EXCLUDE.search(check):
                continue
            documents.extend(_documents(clause))
            references = references or _references(clause)
        materials = tuple(" · ".join(values) for values in zip(*dict.fromkeys(documents)))
        for key, value in (("english", _english(clauses)), ("documents", materials), ("references", references)):
            if value:
                notes.setdefault(key, {"key": key, "en": value[0], "zh": value[1], "url": url})
    return [notes[key] for key in ("english", "documents", "references") if key in notes]
