"""Literal Portuguese and Spanish evidence on a single registered research school."""
from __future__ import annotations

import re
from datetime import date

from .date_extraction import _date_ranges, _jsonld_events
from .edition_links import visible_programme_html
from .models import Page
from .utils import clean_space


_MONTHS = {
    name: month
    for language in (
        "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro",
        "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre",
    )
    for month, name in enumerate(language.split(), 1)
}
_MONTH = "(?:" + "|".join(_MONTHS) + ")"
_DAY = r"\d{1,2}[º°]?"
_YEAR = r"20\d{2}"
_SCHOOL = re.compile(
    r"\b(?:(?:escola|escuela|curso)(?: internacional| latinoamericana)? de (?:verão|verano|inverno|invierno|férias)"
    r"|becas de verano)\b", re.I,
)
_RESEARCH = re.compile(
    r"\b(?:pesquisa\w*|investigaci[oó]n\w*|investigadores?|p[oó]s-graduação|posgrado|"
    r"doutorandos?|doctorandos?|doctorado en|laborat[oó]rios?|iniciação científica)\b", re.I,
)
_MULTIPLE = re.compile(
    r"\b(?:semana|turma|grupo|turno|sessão|sesión|módulo) (?:\d+|[IVX]+)\b|"
    r"\b(?:duas|dos|várias|varias) (?:turmas|sessões|sesiones|ediciones|edições)\b|"
    r"\b(?:início|término): ?\d{1,2}/|\d{1,2}/\d{1,2}/\d+ (?:a|al|[-–]) \d{1,2}/",
    re.I,
)
_WINDOW = re.compile(
    rf"\b({_DAY})(?: de ({_MONTH})(?: de ({_YEAR}))?)? (?:a|al|até|[-–]|y el) "
    rf"({_DAY}) (?:de )?({_MONTH}),? (?:de )?({_YEAR})\b", re.I,
)
_SHORT_RANGE = re.compile(r"\b(\d{1,2})/(\d{1,2}) (?:a|al|[-–]) (\d{1,2})/(\d{1,2})\b")
_ENROLMENT = re.compile(
    r"\b(?:per[íi]odo de (?:inscriç[õo]es|inscripci[oó]n)|fecha de inscripci[oó]n|"
    r"inscriç[õo]es(?: estarão abertas| abertas)?|inscripciones(?: abiertas)?):? (?:del? )?$", re.I,
)
_TEACHING = re.compile(
    r"\b(?:fecha de realización|fechas del curso|datas do curso|período (?:do curso|de la pasantía)|"
    r"se realizará|será realizad[ao]|realiza|ocorrerá|acontecerá)[:,]? (?:del? )?$", re.I,
)
_ANNOUNCED = re.compile(
    r"\b(?:tem data para acontecer:|se dictar[áa] del|se desarrolla desde el|datos clave fechas:) $", re.I,
)
_HOSTED = re.compile(
    r"^ ?, la (?:Universidad [^.!?]{1,90} será sede de la Escuela de (?:Verano|Invierno)"
    r"|Escuela [^.!?]{1,135} realizará la Summer School)\b", re.I,
)
_CALL_TITLE = re.compile(
    r"^(?:Inscrições para [oa]|La .{1,60} abre la convocatoria a la) (?=(?:[IVXL]+ )?(?:Escuela|Curso) )", re.I,
)
_NON_TEACHING = re.compile(
    r"\b(?:inscriç\w*|inscripci\w*|registro|avaliação|selección|seleção|becas?|bolsas?|"
    r"entrevistas?|congreso|congresso|reunión|reunião|no|não)\b[^.!?]{0,55}$", re.I,
)
_CUTOFF = re.compile(
    r"\b(?:inscrições (?:estão abertas até|até|encerradas em)|prazo de inscrição:|"
    r"inscripciones (?:abiertas )?hasta(?: el)?|cierre de inscripciones:|fecha límite de inscripción:) "
    rf"(?:({_DAY}) de ({_MONTH}) de ({_YEAR})|(\d{{1,2}})/(\d{{1,2}})/({_YEAR}))\b", re.I,
)
_DATED_CUTOFF = re.compile(
    rf"\b({_DAY}) de ({_MONTH}) de ({_YEAR}): Fecha límite para presentar las postulaciones"
    r"(?=$|[.!]| \d{1,2} de )", re.I,
)
_ATTENDANCE = re.compile(
    r"\b(?:(?:O curso de (?:verão|inverno) ocorrerá presencialmente|Se desarrollará de manera presencial) "
    r"(?:na |no |en el |en la )|Lugar: dependencias de la )"
    r"(?P<place>[^.!?]{3,112}?)(?=[.!?]| y contará| Costo:|$)", re.I,
)
_ONSITE = re.compile(r"\b(?:modalidade?:?|curso é|evento) presencial\b", re.I)
_OTHER_MODE = re.compile(r"\b(?:online|en línea|virtual|remot[ao]|h[íi]brid[ao]|a dist[aâ]ncia)\b", re.I)
_COST = re.compile(
    r"(?:^|(?<=[.!] ))(?:Taxa de participação|Valor do curso|Costo del curso|Cuota de participación): "
    r"(?P<price>(?:R\$|BRL|EUR|USD|€) \d+(?:[.,]\d{2})?)(?=\s*[.!](?: |$)|$)|"
    r"(?:^|(?<=[.!] ))Costo de la formación: (?P<tuition>USD \$\d{1,3}(?:\.\d{3})+)(?= \(enlace de pago|\.(?: |$)|$)|"
    r"\bpagamento da taxa de (?P<required>R\$ \d+,\d{2})(?: \([^()]{1,65}\))?, "
    r"necessária para garantir a vaga\b", re.I,
)
_FREE = re.compile(
    r"(?:^|(?<=[.!] ))(?:O curso é gratuito|El curso es gratuito|La participación es gratuita|"
    r"A participação é gratuita)\.(?= |$)", re.I,
)


def _date(day: str, month: str, year: str) -> date:
    number = int(month) if month.isdigit() else _MONTHS[month.lower()]
    return date(int(year), number, int(day.rstrip("º°")))


def _schedule(text: str, heading: str = "") -> dict:
    periods, deadlines = {}, {}
    for match in _WINDOW.finditer(text):
        d1, m1, y1, d2, m2, y2 = match.groups()
        start, end = _date(d1, m1 or m2, y1 or y2), _date(d2, m2, y2)
        if start > end:
            return {}
        before = text[max(0, match.start() - 90):match.start()]
        if " y el " in match[0].lower():
            # Two named days need not be a continuous period. Require both
            # "entre" and an explicit hosting statement for the school.
            intro = re.search(r"\bentre el $", before, re.I)
            if not (heading and intro and _HOSTED.match(text[match.end():])):
                return {}
            periods[start, end] = intro[0] + match[0]
        elif label := _ENROLMENT.search(before):
            deadlines[end] = label[0] + match[0]
        elif re.search(r"Evaluaciones de admisión: $", before, re.I):
            continue
        elif label := _TEACHING.search(before) or (heading and _ANNOUNCED.search(before)):
            if _NON_TEACHING.search(before[:label.start()]):
                return {}
            periods[start, end] = label[0] + match[0]
        elif heading and text.endswith(heading + " ", 0, match.start()):
            if _NON_TEACHING.search(text[:match.start() - len(heading) - 1]):
                return {}
            periods[start, end] = match[0]
        elif heading and (start, end) in periods and text[match.end():].startswith(": "):
            # A timeline can repeat the exact already established teaching window.
            continue
        elif re.search(r"\bDe $", before) and re.match(r" ?, .{1,135} sediará o evento\b", text[match.end():]):
            periods[start, end] = match[0]
        else:
            # A second, unlabelled range can be a different session.
            return {}
    for match in _CUTOFF.finditer(text):
        parts = match.groups()
        deadlines[_date(*(parts[:3] if parts[0] else parts[3:]))] = match[0]
    if heading:
        for match in _DATED_CUTOFF.finditer(text):
            deadlines[_date(*match.groups())] = match[0]
    if len(periods) != 1 or len(deadlines) > 1:
        return {}
    (start, end), proof = next(iter(periods.items()))
    if any((first, last) != (start, end) for first, last, _ in _date_ranges(text)):
        return {}
    for m in _SHORT_RANGE.finditer(text):
        if heading and re.search(r"\bperíodo de inscrição: $", text[:m.start()], re.I):
            # A yearless signup window is not a second teaching period.
            # Its closing year cannot be inferred from the course dates.
            if deadlines:
                return {}
        elif tuple(map(int, m.groups())) != (start.day, start.month, end.day, end.month):
            return {}
    result = dict(start_date=start, end_date=end, duration_evidence=proof, labelled_period=True)
    if deadlines:
        cutoff, evidence = next(iter(deadlines.items()))
        if cutoff > start or cutoff.year < start.year - 1:
            return {}
        result.update(deadline=cutoff, deadline_evidence=evidence)
    if re.search(r"\b(?:inscrições encerradas|inscripciones cerradas)\b", text, re.I):
        result["deadline_status"] = "closed"
    return result


def localized_school(page: Page) -> dict:
    """Allow one dated teaching period, independently labelled registration and literal costs."""
    if (not page.source.programme_key or page.source.layer not in {"1", "1.5"} or page.stale_if_error
            or page.url != page.source.url or page.url in page.source.evidence_urls.values()
            or page.source.notes.startswith("Linked from ") or not page.html or not _SCHOOL.search(page.text)):
        return {}
    soup = visible_programme_html(page)
    body = soup.find("main") or soup.body or soup
    text = clean_space(body.get_text(" "))
    if not _SCHOOL.search(text) or not _RESEARCH.search(text) or _MULTIPLE.search(text):
        return {}
    direct = bool(page.source.health_id and not page.source.follow_links)
    headings = {clean_space(node.get_text(" ")) for node in body.select("h1, h2")}
    if direct:
        headings = {_CALL_TITLE.sub("", heading) for heading in headings}
    titles = {title for title in headings if _SCHOOL.match(re.sub(r"^[IVXL]+ ", "", title))}
    if direct:
        # Some Spanish calls give the formal school name in English.
        titles.update(m[1] for h in headings if (m := re.search(r'realizará la (Summer School "[^"]{4,100}")', h)))
    if not titles:
        title = re.split(r" [|–] ", page.title)[0]
        if not _SCHOOL.search(title) or title not in text:
            return {}
        titles.add(title)
    if len(titles) != 1:
        return {}
    title = titles.pop()
    try:
        result = _schedule(text, title if direct else "")
    except ValueError:
        return {}
    if not result or any(int(y) != result["start_date"].year for y in re.findall(_YEAR, title + " " + page.title)):
        return {}
    events = _jsonld_events(page.html)
    if len(events) > 1 or any(event["sessions"] or event["start_date"] != result["start_date"]
                              or event["end_date"] != result["end_date"] for event in events):
        return {}
    result.update(programme_confirmed=True, title=title)
    if direct:
        # Do not let a generic date elsewhere (e.g. financial aid) become the cutoff.
        result.setdefault("deadline", None)
        # A virtual poster gallery alone does not make the teaching remote.
        teaching = re.sub(r"pôsteres física e virtual\b", "", text, flags=re.I)
        venues = list(_ATTENDANCE.finditer(text))
        if len(venues) == 1 and not _OTHER_MODE.search(teaching):
            result.update(mode="in-person", mode_evidence=venues[0][0], location=venues[0]["place"])
    if (mode := _ONSITE.search(text)) and not _OTHER_MODE.search(text):
        result.update(mode="in-person", mode_evidence=mode[0])
    amounts = list(_COST.finditer(text))
    free = _FREE.search(text)
    if len(amounts) > 1 or (amounts and free):
        return {}
    if amounts:
        price = amounts[0]["price"] or amounts[0]["required"] or amounts[0]["tuition"]
        result.update(fee=price, fee_evidence=amounts[0][0])
        if price.upper().startswith("R$"):
            # The dollar sign here is not evidence of USD.
            result["fee_eur"] = None
    elif free and not re.search(r"[$€]|\b(?:USD|BRL|EUR|taxa|cuota|pago|custo|costo|matrícula|apenas|somente|solo)\b",
                                text, re.I):
        result.update(fee=free[0], fee_eur=0.0, fee_evidence=free[0])
    # The upstream page normalizer may have removed sections present in the HTML.
    if any(value not in page.text for key, value in result.items() if key == "title" or key.endswith("_evidence")):
        return {}
    return result
