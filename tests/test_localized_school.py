from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.localized_school import localized_school
from research_school_radar.extract import extract_candidate
from research_school_radar.models import Page, Source


def page(body, title="Escuela de Verano en Física 2027"):
    source = Source("Instituto", "https://example.edu/escuela", "1", "Latin America",
                    "research_training_provider", programme_key="escuela")
    html = f"<main><h1>{title}</h1><p>{body}</p></main>"
    text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    return Page(source.url, title, text, html, source, date(2026, 11, 1))


_ES = "Formación en investigación. Se realizará del 4 al 15 de enero de 2027, en modalidad presencial."
_PT = "Pós-Graduação em Matemática realiza, de 4 de janeiro a 26 de fevereiro de 2027, a escola."


def test_portuguese_evidence_and_unconverted_reais():
    p = page(_PT + " As inscrições estão abertas até 11 de dezembro de 2026. "
             "Taxa de participação: R$ 150,00.", "XXVIII Escola de Verão de Matemática")
    result = localized_school(p)
    assert result["title"] == p.title
    assert result["start_date"] == date(2027, 1, 4)
    assert result["end_date"] == date(2027, 2, 26)
    assert result["deadline"] == date(2026, 12, 11)
    assert result["fee"] == "R$ 150,00"
    assert result["fee_eur"] is None
    assert result["labelled_period"] and result["programme_confirmed"]
    assert "mode" not in result and "funding_available" not in result
    for name in ("deadline_evidence", "duration_evidence", "fee_evidence"):
        assert result[name] in p.text


def test_spanish_window_ignores_award_deadline_and_preserves_mode():
    p = page(_ES + " Período de inscripción: del 20 de octubre al 6 de diciembre de 2026. "
             "Becas hasta el 2 de noviembre de 2026. El curso es gratuito.")
    result = localized_school(p)
    assert result["deadline"] == date(2026, 12, 6)
    assert result["deadline_evidence"] in p.text
    assert result["mode"] == "in-person" and result["mode_evidence"] in p.text
    assert result["fee_eur"] == 0 and result["fee_evidence"] in p.text
    assert "funding_available" not in result


def test_repeated_programme_periods_may_agree_but_not_other_activities():
    paragraph = ("Investigación de posgrado. Fecha de realización: 22 al 26 de febrero de 2027. "
                 "Fecha de inscripción: 1 al 13 de diciembre de 2026. "
                 "Evaluaciones de admisión: 14 al 19 de diciembre de 2026. ")
    result = localized_school(page(paragraph * 2 + "Cursada del 22/2 al 26/2."))
    assert result["deadline"] == date(2026, 12, 13)
    assert result["end_date"] == date(2027, 2, 26)
    assert not localized_school(page(paragraph + "Cursada del 21/2 al 26/2."))


def test_closed_enrolment_and_seat_fee_are_distinct_from_free_online_signup():
    p = page("Inscrições encerradas em 19/11/2026. De 15 a 19 de fevereiro de 2027, a universidade "
             "sediará o evento presencial de pesquisa científica. A inscrição no portal é gratuita. "
             "É exigido o pagamento da taxa de R$ 150,00 (cento e cinquenta reais), necessária para garantir a vaga.",
             "Escola de Verão 2027")
    result = localized_school(p)
    assert result["deadline"] == date(2026, 11, 19)
    assert result["deadline_status"] == "closed"
    assert result["fee"] == "R$ 150,00" and result["fee_eur"] is None
    assert result["fee_evidence"] in p.text


@pytest.mark.parametrize("tail", [
    "Inscripción gratuita. Abono de USD 200.", "La participación es gratuita para residentes.",
    "El curso es gratuito. Cuota de material: USD 700.", "Las becas cubren los gastos de inscripción.",
    "El curso es gratuito. Se cobra una tasa adicional de €300.",
])
def test_no_inferred_waivers_or_scholarships(tail):
    result = localized_school(page(_ES + " " + tail))
    assert not result.get("funding_available") and "fee_eur" not in result


@pytest.mark.parametrize("body", [
    _ES.replace("investigación", "turismo"), _ES.replace("enero", "enero de 2026 y febrero"),
    _ES.replace("15 de enero", "32 de enero"), _ES.replace("4 al 15", "15 al 4"),
    _ES.replace("de 2027", ""), _ES.replace("de 2027", "de 2028"),
    _ES + " Se realizará del 6 al 10 de marzo de 2027.", _ES + " Sesión 2 a confirmar.",
    _ES + " Del 5 al 12 de abril de 2027.", _ES + " Inscripciones hasta el 20 de enero de 2027.",
    _ES + " Cierre de inscripciones: 15/12/2026. Cierre de inscripciones: 25/12/2026.",
    _ES + " <h2>Escuela de Verano de Ingeniería 2027</h2>",
    _ES + ' <script type="application/ld+json">{"@type":"Event","startDate":"2027-02-04"}</script>',
    _ES + " Another session: February 12-18, 2027.",
    _ES.replace("Se realizará", "La inscripción se realizará"),
    _ES.replace("Se realizará", "No se realizará"),
    f"<span hidden>{_ES}</span>", "Investigación. Fecha de inscripción: 1 al 20 de diciembre de 2026.",
])
def test_fails_closed(body):
    assert not localized_school(page(body))


def test_stale_discovery_unregistered_and_supplemental_pages_cannot_confirm():
    p = page(_ES)
    assert not localized_school(replace(p, stale_if_error=True))
    assert not localized_school(replace(p, source=replace(p.source, programme_key="")))
    assert not localized_school(replace(p, source=replace(p.source, layer="discovery")))
    assert not localized_school(replace(p, url=p.url + "/agenda"))
    assert not localized_school(replace(p, source=replace(p.source, evidence_urls={"fees": p.url})))
    assert not localized_school(replace(p, text=p.title))


def test_registered_call_preserves_evidence_and_usd_normalization():
    p = page(_ES + " Cierre de inscripciones: 10/12/2026. Costo del curso: USD 600.")
    profile = {"financial_access": {"approximate_currency_to_eur": {"USD": 0.95}}}
    candidate = extract_candidate(p, profile, as_of=date(2026, 11, 1))
    assert candidate is not None
    assert candidate.title == p.title
    assert candidate.duration_days == 12
    assert candidate.deadline == date(2026, 12, 10)
    assert candidate.fee_eur == 570
    for quote in (candidate.fee_evidence, candidate.deadline_evidence, candidate.duration_evidence):
        assert quote and quote in p.text


def _single(body, title="Escuela de Verano en Física 2027"):
    p = page(body, title)
    return replace(p, source=replace(p.source, health_id="escuela", follow_links=False))


def test_date_below_heading_does_not_reuse_scholarship_deadline():
    p = _single("11 al 15 de enero, 2027. Formación en investigación. Scholarship deadline: December 5, 2026.")
    c = extract_candidate(p, {}, as_of=date(2026, 11, 1))
    assert c and (c.start_date, c.end_date) == (date(2027, 1, 11), date(2027, 1, 15))
    assert c.duration_evidence == "11 al 15 de enero, 2027"
    assert c.deadline is None and c.deadline_status == "uncertain" and not c.deadline_evidence


def test_call_timeline_repeats_dates_and_separates_payment_cutoff():
    p = _single("21 al 26 de febrero de 2027. La escuela está dirigida a investigadores. "
                "30 de octubre de 2026: Fecha límite para presentar las postulaciones "
                "20 de diciembre de 2026: Fecha límite para confirmar la asistencia "
                "21 al 26 de febrero de 2027: ELAVIO 2027", "Escuela Latinoamericana de Verano de Investigación")
    c = extract_candidate(p, {}, as_of=date(2026, 11, 1))
    assert c and c.deadline == date(2026, 10, 30) and c.deadline_status == "closed"
    assert c.deadline_evidence in p.text and "postulaciones" in c.deadline_evidence
    assert c.duration_days == 6


def test_portuguese_yearless_signup_never_infers_a_deadline_or_full_funding():
    p = _single("O Curso de Verão em Genética já tem data para acontecer: 18 de fevereiro a 26 de fevereiro de 2027! "
                "O Curso de Verão ocorrerá presencialmente na Universidade de Pesquisa. "
                "Os trabalhos serão exibidos na seção de pôsteres física e virtual. "
                "Período de inscrição: 05/10 a 01/11", "Inscrições para o XXXII Curso de Verão em Genética")
    c = extract_candidate(p, {}, as_of=date(2026, 11, 1))
    assert c and c.title == "XXXII Curso de Verão em Genética" and c.duration_days == 9
    assert c.mode == "in-person" and c.location == "Universidade de Pesquisa"
    assert c.mode_evidence in p.text and c.duration_evidence in p.text
    assert c.deadline_status == "uncertain" and c.deadline is None
    assert c.funding_available is None and c.fee_eur is None


def test_hosted_school_and_restricted_student_cost():
    p = _single('Entre el 5 y el 9 de enero de 2027, la Escuela de Investigación realizará la Summer School '
                '"Active faults". Esta Escuela de Verano incluye visitas. Datos clave Fechas: 5 al 9 de enero de 2027 '
                'Lugar: dependencias de la Facultad de Ciencias Costo: sin costo para estudiantes de postgrado.',
                'Universidad realizará la Summer School "Active faults"')
    result = localized_school(p)
    assert result["title"] == 'Summer School "Active faults"'
    assert result["location"] == "Facultad de Ciencias"
    assert result["duration_evidence"] in p.text and result["mode_evidence"] in p.text
    assert "fee_eur" not in result and result["deadline"] is None


def test_spanish_call_preserves_explicit_four_digit_fee():
    p = _single("Se dictará del 1 al 26 de febrero de 2027. Investigación de posgrado. "
                "Se desarrolla desde el 1 al 26 de febrero de 2027. Costo de la formación: USD $2.000.",
                "La Universidad abre la convocatoria a la Escuela Internacional de Verano en Estudios Polares")
    c = extract_candidate(p, {"financial_access": {"approximate_currency_to_eur": {"USD": 0.95}}})
    assert c and c.title == "Escuela Internacional de Verano en Estudios Polares"
    assert c.duration_days == 26 and c.fee_eur == 1900 and c.fee_evidence in p.text


@pytest.mark.parametrize("body", [
    "Inscripciones del 3 al 8 de febrero de 2027.",
    "Entre el 3 y el 8 de febrero de 2027, la Universidad seleccionará a los estudiantes.",
    "3 al 8 de febrero de 2027. Se desarrolla desde el 9 al 18 de febrero de 2027.",
    "3 al 8 de febrero de 2027. Cursada del 4/2 al 8/2.",
    "3 al 8 de febrero de 2027. 30 de marzo de 2027: Fecha límite para presentar las postulaciones.",
    "3 al 8 de febrero de 2027. Cierre de inscripciones: 04/12/2026. Período de inscrição: 05/10 a 01/11.",
])
def test_unrelated_or_conflicting_announcements_fail_closed(body):
    assert not localized_school(_single(body + " Investigación de posgrado."))


def test_heading_needs_registered_single_source():
    p = _single("3 al 8 de febrero de 2027. Investigación de posgrado.")
    assert localized_school(p)
    assert not localized_school(replace(p, source=replace(p.source, health_id="")))
    assert not localized_school(replace(p, source=replace(p.source, follow_links=True)))
