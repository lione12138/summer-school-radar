"""Calls with their own named landing page or an institution's public upload form."""
from base64 import b64encode
from dataclasses import replace
import json

import pytest

from research_school_radar.discovery_input import verified_discovery_claims
from research_school_radar.publication import is_display_candidate
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet
from test_linked_programme import NAME, page, run


HOST = "https://www.river.edu"
LANDING = HOST + "/school"
FORM = "https://forms.river.edu/apps/forms/s/1234567890abcdefghijkl"
SUBMIT = "https://portal.example.org/submit/abc"
TITLE = "River Summer School Application"
MATERIALS = "Application materials: CV, letter of motivation, 1-page project idea"
DEADLINE = "Application deadline: 15 January 2027"
DATES = "28 June - 2 July 2027"


def notice(*, form=False, apply=None, extra=""):
    if form:
        heading = f"Call for Applications – {NAME}"
        link = f'<a href="{FORM}">Apply here</a>'
        body = f'<p>{MATERIALS}</p><a href="{FORM}">Insert link to application form here</a>'
    else:
        heading = f"{NAME} – applications now open"
        link = f'<a href="{LANDING}">Find out more and apply for {NAME}.</a>'
        body = f'<a href="{SUBMIT}">Applications</a>'
    return page(HOST + "/news/river-2027", f"""
        <h1>{heading}</h1><p>In-person research training hosted by River University, Lithuania.</p>
        <p>{DATES}. {DEADLINE}.</p>{body}{extra}{link if apply is None else apply}
    """)


def school(*, dates=DATES, title=NAME, url=SUBMIT, extra=""):
    return page(LANDING, f"""
        <h1>River Summer School in Advanced Research Methods 2027</h1><p>{dates}</p>
        <a href="{url}">Apply now</a><h2>{title} at a glance:</h2>{extra}
    """)


def uploads(*, token=FORM.split("/")[-1], **changes):
    def state(key, value):
        data = b64encode(json.dumps(value).encode()).decode()
        return f'<input type="hidden" id="initial-state-forms-{key}" value="{data}">'

    data = dict(title=TITLE, created=1797261178, canSubmit=True, state=0, opens=0, expires=0,
                isMaxSubmissionsReached=False, questions=[
                    {"text": text, "type": "file", "isRequired": True}
                    for text in ("CV", "Letter of motivation", "1-page project idea")
                ])
    data.update(changes)
    return page(FORM, f'<h1>Forms · {TITLE}</h1>{state("shareHash", token)}{state("form", data)}')


def test_public_upload_needs_its_own_literal_audit_quote_and_source_materials():
    parent, child = notice(form=True), uploads()
    initial, result = run([parent, child], limit=0)
    [row] = result.candidates
    assert initial[0].application_link == parent.url and row.application_link == FORM
    assert not row.discovery_verified and row.source_url == parent.url and not result.attempt_log
    assert row.evidence_excerpts["application_notice"] == MATERIALS
    assert row.evidence_sources["application_link"] == FORM
    packet = build_evidence_packet(row, [parent, child], [], RecordAuditConfig())

    def cite(text):
        item = next(e for e in packet if e["kind"] == "official_page" and text in e["text"])
        return {"verified": True, "evidence_ids": [item["id"]], "quote": text}

    claims = {"official_source": cite(parent.title), "research_training": cite(parent.title),
              "application_link": cite(TITLE)}
    passed = {"verdict": "pass", "discovery_verification": claims}
    assert verified_discovery_claims(passed, packet, row)
    missing = [{**e, "text": e["text"].replace(MATERIALS, "")} for e in packet]
    assert not verified_discovery_claims(passed, missing, row)
    claims["application_link"] = cite(parent.title)
    assert not verified_discovery_claims(passed, packet, row)


@pytest.mark.parametrize("changes", [
    {"token": "wrong"}, {"canSubmit": False}, {"state": 1}, {"expires": 100},
    {"opens": 2000000000}, {"created": 1680000000}, {"isMaxSubmissionsReached": True},
    {"title": "Other Summer School Application"}, {"questions": []}, {"questions": [None]},
    {"state": False}, {"opens": 0.0}, {"lastUpdated": 1680000000}, {"lastUpdated": 2000000000},
    {"description": "River Summer School 2026"}, {"description": "Applications are closed."},
    {"description": "Registration fee: EUR 2550."}, {"description": "Application deadline: 10 January."},
    {"description": "The course takes place 12-16 July 2027."},
])
def test_expired_unrelated_or_incomplete_form_is_not_a_route(changes):
    parent = notice(form=True)
    _, result = run([parent, uploads(**changes)], limit=0)
    [row] = result.candidates
    assert row.application_link == parent.url and row.source_conflicts
    assert not is_display_candidate(replace(row, discovery_verified=True))


def test_file_questions_belong_to_the_public_form_and_cannot_change_the_terms():
    questions = [{"text": title, "type": "file", "isRequired": True, "formId": 15}
                 for title in ("CV", "Letter of motivation", "1-page project idea")]
    parent = notice(form=True)
    _, success = run([parent, uploads(id=15, questions=questions)], limit=0)
    assert success.candidates[0].application_link == FORM
    for changes in ({"formId": 16}, {"description": "Applications open on 12 January 2027."}, {"isRequired": 1}):
        mixed = [*questions[:-1], {**questions[-1], **changes}]
        _, result = run([parent, uploads(id=15, questions=mixed)], limit=0)
        assert result.candidates[0].source_conflicts and not result.evidence


@pytest.mark.parametrize("apply", [
    "", f'<a href="{FORM}" hidden>Apply here</a>', f'<s><a href="{FORM}">Apply here</a></s>',
    f'<a href="{FORM}.other">Apply here</a>', '<a href="https://river.edu.evil.com/apps/forms/s/abc">Apply here</a>',
    f'<a href="{FORM}">Apply here</a><a href="{FORM}other">Apply here</a>',
])
def test_placeholder_alone_or_ambiguous_form_never_authorizes_a_request(apply):
    _, result = run([notice(form=True, apply=apply)])
    assert not result.attempt_log and not result.evidence and result.candidates[0].source_conflicts


def test_news_points_to_same_edition_landing_only_once(monkeypatch):
    from research_school_radar import linked_programme
    parent, target = notice(), school()
    calls = []

    def fetch(source, **opts):
        calls.append((source.url, opts))
        return target

    monkeypatch.setattr(linked_programme, "fetch_discovery_page", fetch)
    _, result = run([parent], limit=1)
    [row] = result.candidates
    assert calls == [(LANDING, {"exact_path": True})]
    assert row.application_link == LANDING and row.source_url == parent.url and not row.discovery_verified
    assert result.evidence == [target] and result.attempt_log == [LANDING]
    assert result.outcomes[0]["fields"] == ["application_link"]
    assert row.evidence_sources["duration"] == row.evidence_sources["deadline"] == parent.url
    limited = run([parent], limit=0)[1]
    assert not limited.attempt_log and limited.candidates[0].source_conflicts
    assert len(calls) == 1


@pytest.mark.parametrize("kwargs", [
    {"title": "Other Summer School 2027"}, {"title": "River Summer School 2026"},
    {"url": SUBMIT + "new"}, {"dates": "15-19 July 2027"}, {"extra": "Applications are closed."},
    {"extra": "Application deadline: 12 January 2027."},
    {"extra": "Application deadline: 10 January."},
    {"extra": "Applications open on 13 January 2027."},
    {"extra": "Applications open on 16 January 2027."},
    {"extra": "Attendance is online only."}, {"extra": "All sessions are fully online."},
    {"extra": "Registration fee: EUR 2550."},
])
def test_unconfirmed_landing_page_does_not_replace_the_notice(kwargs):
    parent = notice()
    _, result = run([parent, school(**kwargs)], limit=0)
    assert not result.evidence and result.candidates[0].application_link == parent.url
    assert result.candidates[0].source_conflicts


def test_price_confirmation_is_not_permission_to_select_one_of_several_prices():
    parent = notice(extra="<p>Registration fee: EUR 155.</p>")
    _, success = run([parent, school(extra="<p>Registration fee: EUR 155.</p>")], limit=0)
    assert success.candidates[0].application_link == LANDING
    for price in ("Registration fee: EUR 500.", "Registration fee: EUR 155. Tuition fee: EUR 500.",
                  "Registration is free."):
        _, result = run([parent, school(extra=price)], limit=0)
        assert result.candidates[0].source_conflicts and not result.evidence


def test_online_submission_and_confirming_deadlines_are_not_conflicts():
    parent = notice()
    target = school(extra="<p>Apply online only. Applications open on 1 December 2026. "
                          "Application deadline: 15 January.</p>")
    _, result = run([parent, target], limit=0)
    assert result.candidates[0].application_link == LANDING


def test_form_must_cover_the_complete_materials_list():
    parent = notice(form=True)
    text = parent.text.replace(MATERIALS, MATERIALS + " and a transcript")
    _, result = run([replace(parent, text=text), uploads()], limit=0)
    assert result.candidates[0].source_conflicts and not result.evidence


def test_ambiguous_parent_deadlines_do_not_become_one_clean_quote():
    parent = notice(extra="<p>Application deadline: 28 January 2027.</p>")
    _, result = run([parent, school()], limit=0)
    assert result.candidates[0].source_conflicts and not result.evidence


def test_exhausted_bursaries_on_official_landing_can_veto_the_older_announcement():
    parent = notice(extra="<p>Bursaries are available only to local doctoral students.</p>")
    wording = "We were offering a limited number of bursaries to current students, but these places have now been taken up."
    target = school(extra=f"<p>{wording}</p>")
    _, result = run([parent, target], limit=0)
    row = result.candidates[0]
    assert result.outcomes[0]["outcome"] == "conflict"
    assert LANDING in row.source_conflicts[0]
    assert "taken up" in row.source_conflicts[0] and not row.discovery_verified
    assert "only to local" in row.funding_evidence
