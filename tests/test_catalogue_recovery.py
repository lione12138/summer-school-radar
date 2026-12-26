"""A discovery listing may spend two one-hop slots. It cannot supply child facts."""
from dataclasses import replace
from datetime import date

import pytest

from research_school_radar import lead_recovery
from research_school_radar.discovery_content import prepare_discovery_page
from research_school_radar.extract import extract_candidate
from research_school_radar.models import Page, Source


DAY = date(2027, 12, 12)
ROOT = "https://research.example.edu/"
INDEX = ROOT + "schools/"
RIVER = ROOT + "schools/river-summer-school-2028/"
FOREST = ROOT + "schools/forest-winter-school-2028/"
ICE = ROOT + "schools/ice-summer-school-2028/"
CARDS = """
<article><h2>River Summer School 2028</h2>
<p>Registration is free, with travel and accommodation grants for all students.</p>
<a href="/schools/river-summer-school-2028/">Read more</a></article>
<article><h2><a href="/schools/forest-winter-school-2028/">Forest Winter School 2028</a></h2>
<p>Applications open now. Apply by January 1, 2028.</p></article>"""
EXTRA = '<li><a href="/schools/ice-summer-school-2028/">Ice Summer School 2028</a></li>'


def prepare(url, body, source=None, *, stale=False):
    source = source or Source("Discovery", url, "discovery", "global", "search_result")
    return prepare_discovery_page(Page(url, "", "", f"<main>{body}</main>", source, DAY, stale))


def catalogue(cards=CARDS, url=INDEX, **kwargs):
    return prepare(url, "<h1>Research schools</h1>" + cards, **kwargs)


def detail(name, date_range="12–18 March 2028", cutoff="January 25, 2028"):
    return f"""<h1>{name}</h1><p>On-site at Research University. School dates: {date_range}.
        Application deadline: {cutoff}. Registration fee EUR 300.</p>"""


def test_catalogue_supplies_only_links_and_uses_each_childs_own_evidence(monkeypatch):
    parent = catalogue(CARDS + EXTRA)
    assert not parent.text and not parent.html and not extract_candidate(parent, {}, as_of=DAY)
    assert lead_recovery.recovery_links(parent) == [RIVER, FOREST]
    calls = []

    def fetch(source, *, exact_path):
        assert exact_path
        calls.append(source.url)
        body = (detail("River Summer School 2028") if source.url == RIVER
                else detail("Forest Winter School 2028", "2–8 February 2028", "January 15, 2028"))
        return prepare(source.url, body + EXTRA, source)

    monkeypatch.setattr(lead_recovery, "fetch_discovery_page", fetch)
    pages, errors = lead_recovery.recover_lead_pages([parent])
    assert calls == [RIVER, FOREST] and not errors
    assert all(p.source.notes == f"Lead: {INDEX}" for p in pages)
    rows = [extract_candidate(p, {}, as_of=DAY) for p in pages]
    assert [r.deadline for r in rows] == [date(2028, 1, 25), date(2028, 1, 15)]
    assert [r.start_date for r in rows] == [date(2028, 3, 12), date(2028, 2, 2)]
    assert all(r.source_layer == "discovery" and not r.discovery_verified and r.fee == "EUR 300"
               and not r.funding_available for r in rows)


def test_events_support_dated_slugs_and_labelled_card_start_year():
    # One common institute listing puts the year on the slug alone.
    index = prepare(ROOT + "events", """<h1>Upcoming Events</h1>
        <a href="/events/physics-winter-school-at-unit-hill-2028">Physics Winter School at Unit Hill</a>
        <a href="/events/physics-winter-school-at-unit-river-2028">Physics Winter School at Unit River</a>""")
    assert lead_recovery.recovery_links(index) == [
        ROOT + f"events/physics-winter-school-at-unit-{unit}-2028" for unit in ("hill", "river")
    ]
    courses = catalogue("""<li><a href="/courses/arbitration-training-course">
        <strong>Arbitration Training Course</strong><dl><dt>Start date</dt><dd>20-06-2028</dd></dl></a></li>""" + EXTRA,
                        url="https://institute.nl/courses")
    assert lead_recovery.recovery_links(courses) == [
        "https://institute.nl/courses/arbitration-training-course",
        "https://institute.nl/schools/ice-summer-school-2028/",
    ]


def test_past_and_conflicting_dates_in_a_single_card_do_not_consume_budget():
    archived = """<li><h2><a href="/schools/river-summer-school-2027">River Summer School 2027</a></h2>
    <p>The school will take place from 11–22 January 2027.</p></li>"""
    for year in ("2027", "2028"):
        parent = catalogue(archived.replace("school-2027", "school-" + year).replace("School 2027", "School " + year)
                           + CARDS + EXTRA)
        assert lead_recovery.recovery_links(parent) == [RIVER, FOREST]


@pytest.mark.parametrize("before,after", [
    ("/schools/river-summer-school-2028/", "https://other.edu/river-summer-school-2028/"),
    ("/schools/river-summer-school-2028/", "//example.net/river-summer-school-2028/"),
    ("/schools/river-summer-school-2028/", "/apply/"),
    ("/schools/river-summer-school-2028/", "/schools/river-summer-school-2026/"),
    ("/schools/river-summer-school-2028/", "/schools/river-summer-school-2028.pdf"),
    ("/schools/river-summer-school-2028/", "/schools/river-summer-school-2028/?key=opaque"),
    ("/schools/river-summer-school-2028/", "/schools/river-summer-school-2028/#apply"),
    ("River Summer School 2028", "Online only River Summer School 2028"),
    ("River Summer School 2028", "River Summer School 2026"),
    ("River Summer School 2028", "River Summer School 2028 applications closed"),
    ("Read more</a>", 'Read more</a><a href="/schools/river-summer-school-2028-copy/">Read more</a>'),
    ("<article><h2>River", "<article hidden><h2>River"),
    ("<article><h2>River", '<article role="complementary"><h2>River'),
    ("<article><h2>River", '<article><h2 aria-hidden="true">River'),
    ("<article><h2>River", '<article><dl><dt>Start date</dt><dd>2027-07-22</dd></dl><h2>River'),
])
def test_unsafe_ambiguous_or_closed_cards_cannot_use_a_slot(before, after):
    parent = catalogue(CARDS.replace(before, after) + EXTRA)
    assert lead_recovery.recovery_links(parent) == [FOREST, ICE]


@pytest.mark.parametrize("body", [
    detail("Forest Winter School 2028"),
    detail("River Summer School 2029"),
    detail("River Summer School 2028", "12–18 March 2029"),
    detail("River Summer School 2028", cutoff="October 1, 2027"),
    detail("River Summer School 2028") + "<p>4–13 April 2028</p>",
    detail("River Summer School 2028") + "<p>Applications have closed.</p>",
    detail("River Summer School 2028") + "<p>Application deadline: January 18, 2028.</p>",
    detail("River Summer School 2028") + "<h2>Forest Winter School 2028</h2>",
    "<h1>Research Schools</h1>" + CARDS,
])
def test_fetched_page_must_prove_its_own_call_and_edition(monkeypatch, body):
    monkeypatch.setattr(lead_recovery, "fetch_discovery_page",
                        lambda source, **kw: prepare(source.url, body, source))
    assert lead_recovery.recover_lead_pages([catalogue()], limit=1) == ([], [])


def test_existing_pages_prior_attempts_and_redirects_never_become_new_evidence(monkeypatch):
    calls = []

    def fetch(source, *, exact_path):
        calls.append(source.url)
        return prepare(FOREST, detail("River Summer School 2028"), source)

    monkeypatch.setattr(lead_recovery, "fetch_discovery_page", fetch)
    assert lead_recovery.recover_lead_pages([catalogue()], limit=1) == ([], [])
    assert calls == [RIVER]
    parent = catalogue()
    existing = prepare(FOREST, detail("Forest Winter School 2028"))
    assert lead_recovery.recover_lead_pages([parent, existing], attempted_urls=[RIVER]) == ([], [])
    assert calls == [RIVER]


def test_budget_rotates_parents_and_charges_failures(monkeypatch):
    calls = []

    def fetch(source, **kw):
        calls.append(source.url)
        raise ValueError("unavailable")

    monkeypatch.setattr(lead_recovery, "fetch_discovery_page", fetch)
    second = catalogue(EXTRA + CARDS, ROOT + "courses")
    _, errors = lead_recovery.recover_lead_pages([catalogue(), second], attempted_urls=["https://elsewhere.edu/"] * 6)
    assert calls == [RIVER, ICE] and len(errors) == 2


def test_do_not_replace_a_detail_or_use_a_stale_catalogue():
    body = detail("Alpine Research School 2028") + "<aside>" + CARDS + "</aside>"
    original = prepare(ROOT + "alpine", body)
    assert original.title == "Alpine Research School 2028" and not lead_recovery.recovery_links(original)
    assert not lead_recovery.recovery_links(catalogue(stale=True))
    assert not lead_recovery.recovery_links(replace(catalogue(), stale_if_error=True))


def test_one_named_programme_or_ambiguous_versions_do_not_authorize_guesses():
    repeat = CARDS.split("<article><h2><a")[0]
    assert not lead_recovery.recovery_links(catalogue(repeat + repeat))
    ambiguous = catalogue(CARDS + repeat.replace("/schools/", "/other/") + EXTRA)
    assert lead_recovery.recovery_links(ambiguous) == [FOREST, ICE]
    decorative = catalogue(CARDS.replace("Read more", 'Read more<span aria-hidden="true"></span>'))
    assert lead_recovery.recovery_links(decorative) == [RIVER, FOREST]
