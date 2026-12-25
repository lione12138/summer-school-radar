"""Multilingual retrieval cues. A hit is never a parsed value or publication decision."""
from __future__ import annotations

import re


def _pattern(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.I)


SIGNAL_PATTERNS = {
    "deadline": _pattern(
        r"\b(?:deadlines?|apply by|applications? (?:close|due)|submit by|closing date|call closes|closes on|"
        r"date limite|clôture des candidatures|bewerbungsfrist|anmeldeschluss|fecha límite|plazo de solicitud|"
        r"prazo (?:de|para)|scadenza|aanmelddeadline|aanmeldingsdeadline|срок подачи заявок)\b|"
        r"截止|締切|締め切り|마감"
    ),
    "fee": _pattern(
        r"\b(?:fees?|tuition|costs?|rates?|prices?|charge|no fee|waived|frais|gebühren|teilnahmegebühr|"
        r"(?:pay (?:a |the )?|nominal |participant |financial )contribution|"
        r"teilnahmekosten|cuota|matrícula|taxa de inscrição|quota di iscrizione|deelnamekosten|стоимость|"
        r"(?:registration|participation|course|school|programme) (?:is )?(?:not )?free|free registration)\b|"
        r"报名费|注册费|学费|课程费|参加費|受講料|学費|등록비|참가비|免费注册"
    ),
    "funding": _pattern(
        r"\b(?:scholarships?|bursar(?:y|ies)|grants?|funding|fellowships?|financial (?:support|aid|assistance)|waivers?|"
        r"stipends?|funded|travel support|will pay for|reimburs\w*|bourses?|stipendi(?:um|en)|becas?|bolsas?|borse di studio|"
        r"beurzen|стипенди\w*|(?:pay for|cover) (?:their |your )?own travel)\b|"
        r"\b(?:accommodation|travel|lodging|meals)\b[^.;!?]{0,100}\b(?:not included|covered|provided|"
        r"own (?:\([^)]+\) )?expense|self[- ]funded)\b|"
        r"\b(?:employer|home institute|home university)\b[^.;!?]{0,48}\bcovers? (?:their |your )?(?:registration|travel)\b|"
        r"资助|奖学金|补助|报销|奨学金|旅費支援|장학금"
    ),
    "date": _pattern(
        r"\b(?:dates?|held on|takes place|starts|ends|scheduled for|duration|event period|"
        r"termine|fechas|datas|durée|dauer|duración)\b|日期|时间|起止|開催期間|開催日|일정"
    ),
    "location": _pattern(
        r"\b(?:location|venue|campus|hosted in|takes place in|city|country|online|hybrid|in[- ]person|"
        r"on[- ]site|lieu|veranstaltungsort|lugar|sede)\b|地点|举办地|会場|開催地|장소"
    ),
    "eligibility": _pattern(
        r"\b(?:eligible|eligibility|applicants?|participants?|ph\.?d|doctoral|master|msc|postdocs?|"
        r"open to (?:anyone|anybody|everybody|everyone|(?:both |all )?(?:\w+ ){0,2}(?:scientists|researchers|students|scholars))|"
        r"early[- ]career|students|researchers|target audience|designed (?:primarily )?for|"
        r"éligibilité|doctorants?|voraussetzungen|doktorand\w*|"
        r"requisitos|doctorandos?|dottorandi)\b|资格|博士|硕士|研究生|本科生|応募資格|지원 자격"
    ),
    "application": _pattern(
        r"\b(?:apply|applications?|registration|submit|register|candidature|bewerbung|inscripción|inscrição|"
        r"iscrizione|aanmelden|подать заявку)\b|申请|报名|注册|応募|申し込み|지원 방법"
    ),
}

_MONTH = (
    r"jan(?:uary|vier|uar|eiro|uari)?|feb(?:ruary|ruar|rero|braio|ruari)?|mar(?:ch|s|zo|t)?|"
    r"apr(?:il|ile)?|may(?:o)?|jun(?:e|i|io|ho)?|jul(?:y|i|io|ho)?|aug(?:ust|ustus)?|"
    r"sep(?:t|tember|tembre|tiembre)?|oct(?:ober|obre|ubre)?|nov(?:ember|embre|iembre|embro)?|"
    r"dec(?:ember)?|févr(?:ier)?|avr(?:il)?|mai|juin|juil(?:let)?|août|déc(?:embre)?|"
    r"märz|okt(?:ober)?|dez(?:ember|embro)?|enero|abril|agosto|diciembre|fevereiro|março|"
    r"set(?:embro|tembre)?|outubro|gennaio|maggio|giugno|luglio|ottobre|dicembre|"
    r"января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря"
)
_CALENDAR = _pattern(
    rf"\b(?:\d{{1,2}}(?:\s?(?:st|nd|rd|th)|\.)?\s+(?:de )?(?:{_MONTH})\b|"
    rf"(?:{_MONTH})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b)|"
    r"(?<!\d)(?:20\d\d[-./]\d{1,2}[-./]\d{1,2}|\d{1,2}[-./]\d{1,2}[-./]20\d\d)(?!\d)|"
    r"\d{1,2}\s*(?:月|월)\s*\d{1,2}\s*(?:日|일)"
)
_SPAN = _pattern(
    rf"\b(?:{_MONTH})\s*(?:[-–—]|to\b|through\b)\s*(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day\s+)?\d|"
    r"\d(?:st|nd|rd|th)?\s*(?:[–—~]|to\b|through\b|au\b|bis\b|al\b)\s*(?:\d|[a-z]{3})|"
    r"[\d日일]\s*[至到～〜–—]\s*\d|(?<![\d-])\d{1,2}\s*-\s*\d{1,2}(?![\d-])|"
    r"\d\s+-\s+(?:\d|[a-z]{3})"
)
_DURATION = _pattern(r"(?:^|duration\s*:?\s+|(?:program(?:me)?|internship) (?:runs|lasts) (?:for )?)\d{1,2}\s+(?:days?|weeks?)\b")
_PRICE = _pattern(
    r"(?:[€$£¥￥₩₹]|\b(?:eur|usd|gbp|chf|jpy|cad|aud|sek|nok|cny|thb|inr))\s*\d|"
    r"\d\s*(?:[€$£¥￥₩₹元円원]|(?:eur|usd|gbp|chf|jpy|cad|aud|sek|nok|cny|thb|inr|euros?)\b)|"
    r"\b(?:free|no (?:registration |tuition |course )?fees?|waived|gratuit\w*|kostenlos|gratis)\b|免费|無料|무료"
)
_AID = _pattern(
    r"\b(?:no|not|cannot|available|offered|provided|apply for|limited|competitive|eligible|"
    r"receive(?!\b[^.;!?]{0,48}\b(?:updates?|newsletters?|e?news|alerts?)\b)|"
    r"covered|cover|covers|awarded|funded|granted|reimburs\w*|support for|will pay for|own expense|self[- ]funded|disponibles?|proposées?|"
    r"verfügbar|angeboten|disponíveis|disponibili)\b|提供|不含|可申请|不提供|发放|支給|지원"
)
_AUDIENCE = _pattern(
    r"\b(?:(?:ph\.?d\.?|doctoral|master(?:['’]s|s)?|msc|undergraduate|(?:post)?graduate|early[- ]career) "
    r"(?:students?|candidates?|researchers?|scholars?|only|level)|postdocs?|"
    r"doctorants?|doktorand\w*|doctorandos?|dottorandi|eligible to apply|open to|applicants? must|"
    r"target audience|(?:participants|students) (?:must|should) have|"
    r"(?:aimed at|designed (?:primarily )?for|meant for) (?:postgraduates?|students?|researchers?|[\w-]+ (?:staff|practitioners)))\b|"
    r"博士|硕士|研究生|本科生|仅限|対象者|応募資格|지원 자격"
)
_ATTENDANCE = _pattern(
    r"\b(?:in[- ]person|on[- ]site|online only|hybrid|hosted in|takes place in|"
    r"(?:location|venue|lieu|veranstaltungsort|lugar|sede)\s*[:：]\s*\w+)|(?:地点|举办地|会場|開催地|장소)\s*[:：]\s*\w+"
)
_ROUTE = _pattern(
    r"\b(?:apply (?:now|here|online|by|at|through|via)|(?:applications?|registration) "
    r"(?:form|portal|(?:is |are )?(?:open|closed))|register (?:here|now|online)|"
    r"submit (?:an? |your )?application|postuler en ligne|jetzt bewerben|inscríbete)\b|"
    r"立即申请|在线申请|申请入口|报名入口|报名已截止|オンライン応募"
)


def has_schedule_span(text: str) -> bool:
    """Keep the calendar and range cues close together for unnamed courses."""
    if _DURATION.search(text):
        return True
    return any(_SPAN.search(text[max(0, m.start() - 40):m.end() + 40]) for m in _CALENDAR.finditer(text))


def _schedule(text: str, labels: set[str]) -> bool:
    return bool(_DURATION.search(text) or (_CALENDAR.search(text) and (
        "date" in labels or _SPAN.search(text)
        or ("deadline" not in labels and len(text) <= 28 and re.search(r"20\d\d", text))
    )))


def strong_signals(text: str) -> set[str]:
    """Identify concrete evidence worth reserving space for, including denials."""
    labels = {key for key, pattern in SIGNAL_PATTERNS.items() if pattern.search(text)}
    strong = set()
    if "deadline" in labels and _CALENDAR.search(text):
        strong.add("deadline")
    if _schedule(text, labels):
        strong.add("date")
    if "fee" in labels and _PRICE.search(text):
        strong.add("fee")
    if "funding" in labels and (_AID.search(text) or _PRICE.search(text)):
        strong.add("funding")
    if "location" in labels and _ATTENDANCE.search(text):
        strong.add("location")
    if "eligibility" in labels and _AUDIENCE.search(text):
        strong.add("eligibility")
    if "application" in labels and _ROUTE.search(text):
        strong.add("application")
    return strong


def detect_signals(text: str) -> list[str]:
    signals = [key for key, pattern in SIGNAL_PATTERNS.items() if pattern.search(text)]
    if "date" not in signals and _schedule(text, set(signals)):
        signals.append("date")
    return signals
