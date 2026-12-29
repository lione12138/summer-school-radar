"""A call and its programme must describe the same enrollment and attendance periods."""
from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.evidence import evidence_url
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


TODAY = date(2026, 12, 28)
ENTRY = "https://training.example.edu/summer/"
GUIDE = "https://training.example.edu/guide/"
HOST = "Example Institute of Earth Science"
TITLE = "Earth Summer Program 2027"
DATES = ("Plan A: Internship Course (two months) June 8 (Tue) – August 5 (Thu), 2027 "
         "Plan B: Lecture Course (five days) July 5 (Mon) – July 9 (Fri), 2027")
HOME = f"""<main>{TITLE} The {HOST} offers research training in geology.
Applicants may apply for either or both of the following options: a two-month laboratory internship
(Plan A) in an earthquake laboratory and a five-day lecture course (Plan B).
<a href="/guide/">Apply</a> Dates {DATES}
Venue Earth Campus, 1 University Street, Kyoto, Japan.
Summer interns will work in an earth science laboratory and take part in research activities.
Applicants must be beyond high school level. Applicants must have an institutional affiliation
through the end of the Summer Program.</main>"""
CALL = f"""<main>{TITLE} Application Period Monday, November 9, 2026, 9:00 a.m. (JST)–Friday,
January 8, 2027, 9:00 AM (JST) The following information applies to both Plan A and Plan B.
Full on-site participation for the entire program period is required.
{DATES.replace('(two months)', '(2 months / On-site)').replace('(five days)', '(5 days / On-site)')}
The program will be held at Earth Campus, Kyoto, Japan.
Financial support for travel and accommodation may be considered for applicants without support.
Applicants who wish to request financial support should include a letter.</main>"""

LAB_TITLE = "Summer Internship(GEO-LAB)"
LAB = f"""<main>{LAB_TITLE} {HOST} (ESI) offers a research internship program for undergraduate students
working in earth science. Interns will conduct research under the mentorship of a laboratory investigator at ESI.
Applicants must be in their penultimate year. Other applicants are not considered.
<a href="/geo-lab/guide/">Application guide</a>
The online application system opens on December 1, 2026 and closes at noon on January 4, 2027 (JST).
The GEO-LAB2027 is not a fully-funded program. The costs will be shared between ESI and participants.
Costs supported by ESI The round-trip airfare between school and Japan (actual expenses up to 100,000 JPY)
Travel insurance Costs covered by the participants Any amount exceeding 100,000 JPY for airfare
Accommodation fee (90,000 JPY) Living and miscellaneous expenses
Internship Period June 14 – July 23, 2027
FAQ The office will be closed from December 29, 2026 to January 3, 2027.</main>"""
LAB_CALL = """<main>December 1, 2026 to noon on January 4, 2027 (JST)
The online application system will open on December 1, 2026 and will close at noon on January 4, 2027 (JST).
Online Registration for GEO-LAB Application Result announcement February 10, 2027.
June 14 to July 23: Internship Selected interns will stay at the Institute Guest House,
carry out a research project under the mentorship of their host professor.</main>"""


def _pages(title=TITLE, home=HOME, call=CALL, guide=GUIDE):
    root = ENTRY if title == TITLE else "https://training.example.edu/geo-lab/"
    source = Source("Institute", root, "1", "East Asia", "research_training_provider",
                    health_id="school", programme_key="school", follow_links=False,
                    evidence_urls={"application": guide})
    linked = replace(source, url=guide, notes=f"Linked from {root}", registry_id=source.source_id,
                     health_id="", follow_links=True)

    def page(sc, name, html):
        return Page(sc.url, name + " | " + HOST, clean_space(BeautifulSoup(html, "html.parser").get_text(" ")),
                    html, sc, TODAY)

    return page(source, title, home), page(linked, "Application guideline", call)


def _extract(pages, today=TODAY):
    with evaluation_date(today):
        return [apply_hard_filters(c, {}) for c in extract_with_programme_evidence(list(pages), {})]


def test_matching_plans_keep_their_dates_and_share_one_conditional_award():
    root, call = _pages()
    row, = _extract([call, root])
    assert row.identity_key == "school:2027" and row.registry_id == ENTRY
    assert row.deadline == date(2027, 1, 8) and row.application_opens == date(2026, 11, 9)
    assert [s.duration_days for s in row.sessions] == [59, 5]
    assert row.duration_days == 59 and all(s.application_deadline == row.deadline for s in row.sessions)
    assert row.location == "Earth Campus, Kyoto, Japan" and evidence_url(row, "location") == GUIDE
    assert row.duration_evidence in root.text and evidence_url(row, "duration") == ENTRY
    for field in ("deadline", "mode", "funding"):
        assert evidence_url(row, field) == GUIDE
        assert getattr(row, field + "_evidence") in call.text
    with evaluation_date(TODAY):
        assert public_tier(row) == "competitive"


def test_optional_materials_cannot_change_a_registered_application_pair():
    root, call = _pages()
    expected, = _extract([root, call])
    faq = ENTRY.rstrip("/") + "/materials/"
    roles = {"application": GUIDE, "materials": faq}
    root = replace(root, source=replace(root.source, evidence_urls=roles))
    call = replace(call, source=replace(call.source, evidence_urls=roles))
    unrelated = replace(call, url=faq, source=replace(call.source, url=faq),
                        text="Application deadline: January 1, 2027.", html="<main>Old instructions</main>")
    for pages in ([root, call], [root, call, unrelated]):
        actual, = _extract(pages)
        assert actual == expected


def test_named_residential_internship_keeps_caps_costs_and_application_guide():
    root, call = _pages(LAB_TITLE, LAB, LAB_CALL)
    row, = _extract([root, call])
    assert row.duration_days == 40 and not row.sessions
    assert row.start_date == date(2027, 6, 14) and row.deadline == date(2027, 1, 4)
    assert row.application_link == call.url and row.deadline_evidence in call.text
    assert row.mode_evidence in call.text and evidence_url(row, "mode") == call.url
    assert row.location == HOST and evidence_url(row, "location") == root.url
    assert row.funding_evidence in root.text and "up to 100,000 JPY" in row.funding_evidence
    assert row.evidence_excerpts["funding_scope"] in root.text
    assert "Accommodation fee" in row.funding_scope and row.fee_eur is None
    assert not row.failed_hard_conditions
    assert _extract([root, call], date(2026, 11, 30))[0].deadline_status == "not_open"
    assert _extract([root, call], date(2027, 1, 5))[0].deadline_status == "closed"


@pytest.mark.parametrize(("old", "new"), [
    ("January 4, 2027", "January 5, 2027"),
    ("July 23", "July 22"),
    ("GEO-LAB", "OTHER-LAB"),
    ("stay at", "could visit"),
    ("<main>", "<main hidden>"),
])
def test_residential_intake_rejects_unconfirmed_or_swapped_pages(old, new):
    assert not _extract(_pages(LAB_TITLE, LAB, LAB_CALL.replace(old, new)))


@pytest.mark.parametrize(("old", "new"), [
    ("exceeding 100,000", "exceeding 80,000"),
    ("Costs supported by ESI", "Costs supported by OTHER"),
    ("investigator at ESI", "investigator at another institution"),
    ("/geo-lab/guide/", "/another/guide/"),
    ("GEO-LAB2027", "GEO-LAB2026"),
    ("100,000 JPY", "0 JPY"),
    ("Internship Period", "Participants must pay 450,000 JPY. Internship Period"),
])
def test_internship_requires_consistent_host_costs_and_edition(old, new):
    assert not _extract(_pages(LAB_TITLE, LAB.replace(old, new), LAB_CALL))


@pytest.mark.parametrize(("old", "new"), [
    ("2027, 9:00", "2028, 9:00"),
    ("January 8", "January 9"),
    ("July 5", "July 6"),
    ("2 months", "five days"),
    ("Earth Campus", "North Campus"),
    ("Kyoto", "Tokyo"),
    ("Plan A:", "Plan B:"),
    ("Full on-site", "Optional on-site"),
    ("</main>", "Deadline: February 14, 2027.</main>"),
    ("</main>", "Applications closed.</main>"),
    ("</main>", "</main><aside>Applications closed.</aside>"),
    ("</main>", "Plan C: Field Course.</main>"),
])
def test_mismatched_or_ambiguous_plans_cannot_join(old, new):
    assert not _extract(_pages(call=CALL.replace(old, new)))


@pytest.mark.parametrize("warning", [
    "Applications are no longer accepted.",
    "All places have been filled.",
    "Course fee: EUR 4,000.",
    "Participants pay €4,000 on arrival.",
    "No travel or accommodation support will be offered.",
    "We do not provide travel grants.",
    "For Plan B applicants only.",
    "Financial assistance is limited to Plan A.",
    "Available only for students in Plan A.",
    "The program will be held at North Campus, Tokyo, Japan.",
    "The program will be held in a different city.",
    "Students can attend online.",
])
def test_plan_specific_terms_or_conflicts_prevent_a_shared_award(warning):
    assert not _extract(_pages(call=CALL.replace("Financial support", warning + " Financial support")))


@pytest.mark.parametrize("warning", [
    "Financial assistance is not available this year.",
    "Travel expenses will not be covered.",
    "Applications are no longer accepted.",
    "Participation fee: 900 EUR.",
])
def test_later_notices_override_an_earlier_internship_offer(warning):
    assert not _extract(_pages(LAB_TITLE, LAB, LAB_CALL + "<aside>" + warning + "</aside>"))


def test_matching_labels_still_require_the_advertised_number_of_days():
    assert not _extract(_pages(home=HOME.replace("five days", "eight days"), call=CALL.replace("5 days", "8 days")))


def test_missing_stale_duplicate_or_untrusted_application_cannot_join():
    root, call = _pages()
    for pair in [(root,), (root, call, call), (root, replace(call, stale_if_error=True)),
                 _pages(guide="https://other.example.edu/guide/"), _pages(home=HOME.replace('/guide/', '/other/'))]:
        assert not _extract(pair)
