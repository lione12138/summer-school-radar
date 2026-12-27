"""Frozen patterns from trusted source listings, evaluated at the scan date."""
from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.parse import candidate_links, looks_like_opportunity_page
from research_school_radar.publication import public_tier


DAY = date(2026, 12, 27)
EVENT = "https://science.example.edu/event/machine-learning-summer-school-2027"


def listing(html, title="Schools", kind="community_index"):
    source = Source("Training directory", "https://research.example.edu/2027/", "1", "global", kind)
    text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    return Page(source.url, title, text, html, source, DAY)


def website(url=EVENT, dates="March 1-12, 2027", extra=""):
    return f'<div><span>{dates}</span>{extra}<a href="{url}">Website</a></div>'


def test_dated_website_beats_general_links_inside_the_existing_budget():
    page = listing('<a href="fees">Application fees</a>' + website() + website())
    assert candidate_links(page, limit=1) == [EVENT]
    assert candidate_links(page) == [EVENT, page.url + "fees"]
    assert candidate_links(page, blocked_domains=["example.edu"]) == []
    assert candidate_links(replace(page, source=replace(page.source, follow_links=False))) == []
    assert not looks_like_opportunity_page(listing(website()))


@pytest.mark.parametrize("html", [
    website(dates="June 1-12, 2026"),
    website(dates="March 1-12, 2028"),
    website(dates="") + "<div>March 1-12, 2027</div>",
    website(extra='<a href="other">Another event</a>'),
    website(extra="<span>Cancelled</span>"),
    website(extra="<span hidden>Conference</span>"),
    website(url=EVENT.replace("machine-learning-", "")),
    website(url=EVENT.replace("science.example.edu", "facebook.com")),
    website(url=EVENT.replace("science.example.edu", "localhost")),
    website(url=EVENT.replace("science.example.edu", "127.0.0.1")),
    website(url=EVENT.replace("https://", "https://me:secret@")),
    website(url=EVENT.replace("https://", "http://")),
    website(url=EVENT + "?tracking=true"),
])
def test_a_website_caption_does_not_borrow_credentials_or_other_dates(html):
    assert candidate_links(listing(html)) == []


def test_named_training_academy_referenced_in_a_dated_paragraph():
    link = '<a href="/courses/river-academy/">River Academy</a>'
    text = (f"<nav>{link}</nav><p>Following the first {link} in 2026, the training initiative "
            "returns. Dates for the 2027 River Academy are 11–17 January 2027.</p>")
    page = listing(text, "News", "scientific_society")
    assert candidate_links(page) == ["https://research.example.edu/courses/river-academy/"]
    for old, new in (("training", "award"), ("2027 River", "2026 River"), ("academy/", "society/"),
                     ("11–17", "</p><p>11–17"), ("training", "cancelled training")):
        assert not candidate_links(listing(text.replace(old, new)))
    assert not candidate_links(replace(page, fetched_at=date(2027, 1, 12)))


def test_redirected_school_needs_matching_programme_name_slug_and_lab():
    url = "https://www.example.edu/lab-nns/"
    html = ('<nav><button aria-controls="menu" aria-expanded="false">Outreach</button>'
            f'<ul aria-hidden="true" id="menu"><li><a href="{url}">Neutron Scattering School</a></li></ul></nav>')
    page = listing(html, kind="summer_school")
    source = replace(page.source, name="National Neutron Scattering School", url="https://labs.example.edu/nns")
    page = replace(page, source=source, url="https://facilities.example.edu/")
    assert candidate_links(page) == [url]
    for old, new in (("menu\"", "other\""), ("www.example.edu", "www.other.edu"), ("lab-nns", "lab-events"),
                     ("Scattering", "Science"), ('aria-hidden="true"', "hidden")):
        assert not candidate_links(replace(page, html=html.replace(old, new, 1)))
    assert not candidate_links(replace(page, url=source.url))


def test_registration_announcement_with_fellowships_is_reviewable_not_public():
    title = "Linguistics Summer Institute"
    html = (f'<h1>{title}</h1>June 27 to July 23, 2027. About 20 fellowships are available. '
            'Registration for the institute will open in February 2027. '
            '<a href="fellowships.php">Fellowships</a>')
    page = listing(html, title, "scientific_society")
    assert looks_like_opportunity_page(page)
    assert candidate_links(page) == [page.url + "fellowships.php"]
    candidate = extract_candidate(page, {}, as_of=DAY)
    assert candidate and candidate.deadline is None and not public_tier(apply_hard_filters(candidate, {}))
    assert not candidate_links(replace(page, html=html.replace('href="', 'href="../2026/')))
    for old, new in (("20 fellowships", "No fellowships"), ("will open", "is closed"), ("2027.", "2025.")):
        changed = listing(html.replace(old, new), title, "scientific_society")
        assert not looks_like_opportunity_page(changed)
        assert not candidate_links(changed)


def test_non_participant_links_do_not_exhaust_the_detail_budget():
    html = "".join(f'<a href="/it-services/systems-and-applications/tool-{n}">Software</a>' for n in range(9))
    html += """
        <a href="/election-of-officers">Election of officers application deadline</a>
        <a href="/membership-application">Membership</a>
        <a href="/project-funding/call">Funding call</a>
        <a href="/submit-a-course">Submit a Training Course</a>
        <a href="/training">Summer School on Project Funding</a>
    """
    assert candidate_links(listing(html), limit=8) == ["https://research.example.edu/training"]
