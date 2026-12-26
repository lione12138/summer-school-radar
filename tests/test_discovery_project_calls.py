from datetime import date

import pytest

from research_school_radar.date_extraction import _all_deadlines, _date_ranges, application_opening
from research_school_radar.discovery_content import discovery_overrides, prepare_discovery_page
from research_school_radar.eligibility import programme_audience
from research_school_radar.models import Page, Source
from research_school_radar.programme_scope import research_cohort_evidence


def page(title, body):
    source = Source("Search", "https://university.edu/school", "discovery", "global", "search_result")
    return prepare_discovery_page(Page(source.url, "", "", f"<main><h1>{title}</h1>{body}</main>",
                                       source, date(2026, 12, 26)))


def test_prune_nested_link_menus_but_keep_real_programme_sections_and_forms():
    menu = "".join(f'<li class="submenu-link"><a href="/other/{i}">Deep Learning {i}</a></li>' for i in range(9))
    call = page("Development Economics", f"""<ul><li>Calendar<ul>{menu}</ul></li></ul>
        <h2>Skills</h2><ul><li>Economics</li><li>Policy Evaluation</li></ul>
        <a href="/form">Apply here</a>""")
    assert "Deep Learning" not in call.text
    assert "Economics Policy Evaluation" in call.text
    assert 'href="/form"' in call.html
    ordinary = page("Other", f'<ul>{menu.replace("submenu-link", "modules")}</ul>')
    assert "Deep Learning" in ordinary.text
    small = page("Other", '<ul><li class="menu"><a href="/fee">Tuition Fees</a></li></ul>')
    assert "Tuition Fees" in small.text


def test_teaching_text_beats_department_names_and_degree_restrictions_stay_attached():
    teaching = ("The PhD Summer School in MCDA will bring together emerging researchers for an intensive "
                "academic program devoted to contemporary developments in multiple criteria decision analysis.")
    audience = ("The school is primarily addressed to Ph.D. candidates, while a limited number of outstanding "
                "Master’s students and early-career researchers may also be admitted.")
    call = page("Decision Summer School 2027", f"<p>Who should apply? {teaching} {audience} "
                "List of Lecturers Economics Department, Artificial Intelligence Institute.</p>")
    overrides = discovery_overrides(call)
    assert overrides["topic_text"] == teaching
    assert overrides["eligibility"] == audience
    assert not programme_audience("The bursary is primarily addressed to Ph.D. candidates.")


COHORT = "University Summer Undergraduate Research Program 2027. Applications open for a 10-week program. "
ASSIGNMENT = ("Fellows will have mentors and projects assigned to them by the program committee and "
              "are expected to work in the laboratory full-time throughout the 10-week program.")


def test_assigned_projects_require_concrete_supervision_and_full_term_lab_work():
    assert research_cohort_evidence(COHORT + ASSIGNMENT)
    for partial in ("Mentors and projects are available.", ASSIGNMENT.replace("mentors and ", ""),
                    ASSIGNMENT.replace("full-time", "occasionally"), "Company summer jobs. " + ASSIGNMENT):
        assert not research_cohort_evidence(COHORT + partial)


def test_accepted_through_uses_the_application_date_not_move_in_or_decision():
    text = ("Applications will be accepted through February 15, 2027. Offers sent on March 15, 2027. "
            "Arrive May 15, 2027 Program dates Monday, May 17, 2027 - Friday, July 23, 2027 "
            "Move out July 24, 2027.")
    assert _all_deadlines(text) == [(date(2027, 2, 15), text.split(".")[0])]
    assert _date_ranges(text)[0][:2] == (date(2027, 5, 17), date(2027, 7, 23))


@pytest.mark.parametrize("other", [
    "Grant applications", "Scholarship applications", "Application materials", "Travel applications",
    "No applications", "Applications for a travel grant", "Late applications",
])
def test_other_deadlines_are_not_promoted(other):
    assert not _all_deadlines(other + " will be accepted through February 15, 2027.")


def test_dotted_days_with_named_month_are_event_dates_not_a_registration_window():
    span = "5. – 9. April 2027"
    assert _date_ranges("Spring School " + span) == [(date(2027, 4, 5), date(2027, 4, 9), span)]
    assert not _date_ranges("Registration period: " + span)


def test_fee_navigation_followed_by_deadline_is_not_a_participant_price():
    from research_school_radar.fee_extraction import _extract_fee

    assert not _extract_fee("Fees Tuition Fees and Payment Application deadline August 09, 2027 Apply here")
    assert not _extract_fee("Tuition Fees and Payment Registration deadline 9 May 2027")
    assert "850" in _extract_fee("Registration fee: EUR 850 Application deadline June 21, 2027")


def test_repeated_opening_requires_same_day_and_same_process():
    deadline = date(2027, 2, 15)
    notice = "Application will open on November 1, 2026"
    assert application_opening(notice + ". Application opens November 1, 2026", deadline) == (
        date(2026, 11, 1), notice,
    )
    for other in ("Application opens November 8, 2026", "Registration opens November 1, 2026"):
        assert application_opening(f"{notice}. {other}", deadline) is None


CALL = "Summer Undergraduate Research Program (SURP)"
TERMS = ("Applicants must have completed their second year. Good academic performance is important. "
         "Applicants must be enrolled at a local university. International applicants must provide work authorization.")
FUNDING = ("A stipend of at least $4,000 will typically be paid in 2 installments. "
           "Travel expenses will be reimbursed (see FAQs for additional information). "
           "Students will be responsible for their own meals and other expenses.")
BODY = (f"May 17, 2027 - July 23, 2027. Confirm Eligibility {TERMS} Participation Policy {ASSIGNMENT} "
        "SURP is administered through the Office of Graduate Studies in the Central School of Medicine. "
        f"Our campus is situated in the historic district of Denver. Plan for arrival in Denver. {FUNDING}")


def test_residential_lab_call_preserves_all_restrictions_and_responsibilities():
    result = discovery_overrides(page(CALL, BODY))
    assert result["location"] == "Denver" and result["mode"] == "in-person"
    assert result["mode_evidence"] == ASSIGNMENT
    assert result["organizer"] == "Office of Graduate Studies in the Central School of Medicine"
    assert result["eligibility"] == TERMS
    assert result["funding_evidence"] == FUNDING


@pytest.mark.parametrize("body", [
    BODY.replace("arrival in Denver", "arrival in Boston"), BODY + " Hybrid participation available.",
    BODY + " Remote projects are available.", BODY.replace(ASSIGNMENT, ""),
    BODY + " Venue: New York.", BODY + " Other session: May 7, 2027 - July 13, 2027.",
])
def test_do_not_infer_lab_attendance_from_ambiguous_context(body):
    assert "mode" not in discovery_overrides(page(CALL, body))
    assert not discovery_overrides(page(CALL.replace("SURP", "SRDP"), body))["organizer"]


def test_project_proof_is_fetched_text_and_competes_with_faq_in_the_same_budget():
    from research_school_radar.extract import extract_candidate
    from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet

    filler = "Information about classes and campus. " * 45
    faq = "Deadline, application, fee and registration. " * 140
    source = page(CALL, f"University {BODY.replace(ASSIGNMENT, ASSIGNMENT + filler)} {filler} {faq}")
    row = extract_candidate(source, {}, as_of=source.fetched_at)
    config = RecordAuditConfig(max_chars_per_snippet=450)
    packet = build_evidence_packet(row, [source], [], config)
    windows = [item["text"] for item in packet if item["kind"] == "official_page"]
    assert len(windows) <= 3 and all(t in source.text and len(t) <= 450 for t in windows)
    assert any(ASSIGNMENT in text for text in windows)
    assert row.organizer and any(row.organizer in text for text in windows)
    row.organizer = "Another University"
    assert not any(row.organizer in item["text"] for item in build_evidence_packet(row, [source], [], config))
