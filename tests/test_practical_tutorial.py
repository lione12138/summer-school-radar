"""A conference tutorial, unrelated form or postal address cannot establish a training call."""
from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 26)
ROOT = "https://example.edu/tutorial"
APPLICATION = ROOT + "/apply"
VENUE = ROOT + "/logistics"
DEADLINE = "The deadline to apply is Monday, February 8, 2027 at 11:59 PM Mountain Time."
SUMMARY = "The ESM Tutorial will consist of lectures on climate science and practical sessions on simulating data."
SUPPORT = "Some travel support may be available to selected applicants."
ADDRESS = "123 River Street, Silver Bay, MN 55614"
CALL = f"""<title>ESM Tutorial 2027 | Earth System Model</title>
<main><h1>ESM Tutorial 2027</h1><span>Jul. 12 to Jul. 16, 2027</span>
<a href="/tutorial/apply">Apply</a><p>{SUMMARY}</p>
<p>We welcome applications from students, postdocs, research scientists, and faculty members.</p>
<h2>Format</h2><p>The 2027 ESM Tutorial is an in-person event, July 12-16, 2027.</p>
<h2>Cost</h2><p>There is no cost to apply or to attend the tutorial. {SUPPORT}</p>
<h2>Deadline</h2><p>{DEADLINE}</p><a href="/tutorial/logistics">Logistics</a></main>
<footer>Postal address: 500 Road, New York</footer>"""
FORM = f"""<main><a href="/tutorial">ESM Tutorial 2027</a><h1>ESM Tutorial Application</h1><p>{DEADLINE}</p>
<form method="post"><input type="email"><button type="submit">Apply</button></form></main>"""
PLACE = f"""<main><h1>ESM Tutorial 2027</h1><h4>Tutorial Location</h4>
<p>The 2027 ESM Tutorial will take place at {ADDRESS}</p></main>"""


def _extract(call=CALL, form=FORM, place=PLACE, stale=""):
    source = Source("Tutorial", ROOT, "1.5", "global", "research_training_provider",
                    programme_key="esm", follow_links=False, evidence_urls={"venue": VENUE, "application": APPLICATION})
    pages = []
    for url, title, html in ((ROOT, "ESM Tutorial 2027 | Earth System Model", call),
                             (APPLICATION, "ESM Tutorial Application", form), (VENUE, "Logistics", place)):
        if not html:
            continue
        pages.append(Page(url, title, clean_space(BeautifulSoup(html, "html.parser").get_text(" ")),
                          html, replace(source, url=url), DAY, stale_if_error=stale == url))
    with evaluation_date(DAY):
        return [apply_hard_filters(c, {}) for c in extract_with_programme_evidence(pages, {})]


def test_lectures_and_practical_work_are_a_single_dated_course_with_explicit_costs():
    [row] = _extract()
    assert not row.failed_hard_conditions
    assert row.title == "ESM Tutorial 2027" and row.organizer == "Earth System Model"
    assert row.start_date == date(2027, 7, 12) and row.duration_days == 5
    assert row.deadline == date(2027, 2, 8) and row.deadline_evidence == DEADLINE
    assert row.summary == SUMMARY and "postdocs" in row.eligibility
    assert row.mode == "in-person" and row.location == ADDRESS
    assert row.fee_eur == 0 and row.fee_evidence in CALL
    assert row.funding_scope == row.funding_evidence == SUPPORT
    assert row.application_link == row.evidence_sources["deadline_evidence"] == APPLICATION
    assert row.evidence_sources["location"] == VENUE and row.evidence_sources["mode"] == ROOT
    assert row.identity_key == "esm:2027" and public_tier(row) == "competitive"


@pytest.mark.parametrize("changes", [
    {"call": CALL.replace("practical sessions", "discussions")},
    {"call": CALL.replace("in-person", "online")},
    {"call": CALL.replace("ESM Tutorial", "ESM Conference Tutorial")},
    {"call": CALL.replace("Jul. 16", "Jul. 19")},
    {"call": CALL.replace("12-16", "12-13")},
    {"call": CALL.replace("travel support", "financial support for instructors")},
    {"call": CALL.replace(" or to attend the tutorial", "")},
    {"call": CALL.replace('/tutorial/apply', 'https://other.edu/apply')},
    {"call": CALL.replace('href="/tutorial/logistics"', 'hidden href="/tutorial/logistics"')},
    {"form": ""}, {"place": ""},
    {"form": FORM.replace("February 8", "February 9")},
    {"form": FORM.replace("11:59", "10:00")},
    {"form": FORM.replace("2027", "2026", 1)},
    {"form": FORM.replace('href="/tutorial"', 'href="/other"')},
    {"form": FORM.replace('type="submit"', 'type="submit" disabled')},
    {"form": FORM.replace('type="submit"', 'type="submit" style="display:none"')},
    {"form": FORM.replace('</main>', 'Registration has now closed.</main>')},
    {"form": FORM.replace('</main>', 'No travel support can be provided.</main>')},
    {"form": FORM.replace('type="submit"', 'type="button"')},
    {"form": FORM.replace("</main>", "Applications closed.</main>")},
    {"form": FORM.replace("</main>", "Registration fee: EUR 750.</main>")},
    {"place": PLACE.replace("The 2027", "The 2026")},
    {"place": PLACE.replace("will take place", "was held")},
    {"place": PLACE.replace(ADDRESS, "an online venue")},
    {"stale": ROOT}, {"stale": APPLICATION}, {"stale": VENUE},
])
def test_ambiguous_or_incomplete_tutorial_is_never_public(changes):
    assert all(c.failed_hard_conditions and not public_tier(c) for c in _extract(**changes))


def test_audit_includes_verified_venue_in_the_original_budget():
    [row] = _extract()
    config = RecordAuditConfig(max_evidence_snippets=8)
    evidence = row.evidence_excerpts["location"]
    venue = Page(VENUE, "Logistics", evidence, PLACE,
                 Source("Venue", VENUE, "1.5", "global", "research_training_provider"), DAY)
    packet = build_evidence_packet(row, [venue], [], config)
    assert len(packet) == 8
    assert any(i["kind"] == "location_evidence" and i["source_url"] == VENUE and i["text"] == evidence for i in packet)
    assert any(i["kind"] == "deadline_evidence" and i["source_url"] == APPLICATION for i in packet)
    for other in (replace(venue, url=ROOT), replace(venue, text="Postal address: " + ADDRESS),
                  replace(venue, stale_if_error=True)):
        assert not any(i["kind"] == "location_evidence" for i in build_evidence_packet(row, [other], [], config))
