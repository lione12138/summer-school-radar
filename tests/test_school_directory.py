"""Fixture-level regression for the typed catalogue and its shared terms."""
from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar import collector_school_directory as directory
from research_school_radar.api_sources import collect_api_candidates
from research_school_radar.evidence import evidence_url
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.publication import public_tier
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space

ROOT = "https://math.example.org/apply"
FORM = "https://applications.math.example.org/"
SOURCE = Source("Math Institute", ROOT, "2", "global", "research_network", collector="school_directory")
DAY = date(2026, 12, 26)
LINK = f'<a href="{FORM}">application website</a>'
TERMS = f"""Our schools are primarily aimed at mathematics students and teachers.
Only participants from developing countries are eligible for funding. In all cases, partial funding may be granted.
In all cases, there is no registration fee. Go to the {LINK} to apply.
<h2>Map of open institute schools</h2>"""


def field(key, value):
    return f'<div class="field--name-field-{key}"><div class="field__item">{value}</div></div>'


def stamp(day, month, word):
    return f'<time datetime="2027-{month:02}-{day:02}T12:00:00Z">{day} {word} 2027</time>'


def html(i, *, detail=False):
    title = f"Mathematical Geometry {i}"
    dates = (field("country", "Italy")
             + field("dates", stamp(2, 6, "June") + " - " + stamp(10, 6, "June"))
             + field("deadline", stamp(i, 2, "February")))
    if detail:
        body = f"""<h1>{title}</h1>{field('info-address', 'University of Rome, Italy')}
        <div class="field--name-body">The research school studies the geometry of complex manifolds.
        Lectures will cover hybrid approaches to geometry.</div>
        To apply, see <a href="{ROOT}">our terms</a> and the {LINK}."""
    else:
        body = f'<h2><a href="/{i}" rel="bookmark">{title}</a></h2>' + field("city", "Rome")
    return f'<main><article class="node--type-school">{body}{dates}</article></main>'


def collect(monkeypatch, listing, transform=lambda body: body, *, today=DAY, topics=()):
    requested = []
    def fetch(source, http_cache):
        requested.append(source.url)
        if source.url == ROOT:
            markup = listing
        else:
            markup = transform(html(int(source.url.split("/")[-1]), detail=True))
        text = clean_space(BeautifulSoup(markup, "html.parser").get_text(" "))
        return Page(source.url, "Official page", text, markup, source, today)

    monkeypatch.setattr(directory, "fetch_source", fetch)
    outcomes = []
    with evaluation_date(today):
        rows, errors = collect_api_candidates({"preferred_topics": list(topics)}, [SOURCE], outcomes=outcomes)
    return requested, rows, errors, outcomes[0]


def test_nearest_deadlines_first_and_shared_rules_have_their_own_citation(monkeypatch):
    listing = TERMS + "".join(html(i) for i in range(19, 0, -1))
    visits, rows, errors, result = collect(monkeypatch, listing, today=date(2027, 2, 2))
    assert not errors and result.succeeded and len(result.evidence_pages) == len(visits) == 16
    assert [r.deadline.day for r in rows] == list(range(2, 17))
    assert len({r.identity_key for r in rows}) == 15
    first = rows[0]
    assert first.application_link == FORM and first.location == "Rome, Italy"
    assert first.duration_days == 9 and first.mode == "in-person"
    assert first.source_url.endswith("/2") and first.title.endswith("2")
    assert evidence_url(first, "deadline") == first.source_url
    assert evidence_url(first, "fee_evidence") == evidence_url(first, "funding") == ROOT
    assert first.fee_eur == 0 and "Only participants" in first.funding_evidence
    with evaluation_date(DAY):
        assert public_tier(apply_hard_filters(first, {})) == "competitive"


@pytest.mark.parametrize(("before", "after"), [
    ("2 June 2027", "3 June 2027"), ("2027-06-02", "2027-06-01"),
    ("Italy", "Belgium"), ("Mathematical Geometry 1", "Another event"),
    ("2027-02-01", "2027-02-02"), (FORM, "https://unrelated.example.org/"),
    (ROOT, ROOT + "/different"), ("To apply", "Cancelled. To apply"),
    ("To apply", "Online-only. To apply"), ("To apply", "Registration fee is €100. To apply"),
])
def test_unconfirmed_call_cannot_inherit_dates_terms_or_a_portal(monkeypatch, before, after):
    _, rows, errors, result = collect(monkeypatch, TERMS + html(1), lambda body: body.replace(before, after))
    assert not rows and errors and not result.succeeded


def test_no_guessing_from_missing_shared_terms_or_ambiguous_links(monkeypatch):
    visits, rows, errors, result = collect(monkeypatch, TERMS.replace("In all cases,", "") + html(1))
    assert visits == [ROOT] and not rows and errors and not result.succeeded
    visits, rows, _, _ = collect(monkeypatch, TERMS + html(1) + html(1) +
                                 html(2).replace('href="/2"', 'href="https://elsewhere.test/2"'))
    assert visits == [ROOT] and not rows


def test_classification_uses_overview_and_retains_independent_mentions(monkeypatch):
    def course(markup):
        return markup.replace(
            "Lectures will cover hybrid approaches to geometry.",
            "Its main applications are in mathematical physics and applied mathematics. "
            "Later we consider software architecture."
        ).replace("To apply", field("courses", "Design. Lecture on particle physics.") + "To apply")

    vocabulary = ("physics", "mathematical physics", "architecture", "design", "particle physics",
                  "mathematics", "applied mathematics")
    _, rows, _, _ = collect(monkeypatch, TERMS + html(1), course, topics=vocabulary)
    row = rows[0]
    assert row.topic_keywords == ["mathematical physics", "applied mathematics"]
    assert row.evidence_sources["topic_evidence"] == row.source_url
    assert all(value in row.summary for value in row.topic_evidence.values())

    _, rows, _, _ = collect(monkeypatch, TERMS + html(1),
                            lambda m: course(m).replace("complex manifolds", "physics and complex manifolds"),
                            topics=vocabulary)
    assert "physics" in rows[0].topic_keywords
    _, rows, _, _ = collect(monkeypatch, TERMS + html(1), course, topics=["design"])
    assert not rows[0].topic_keywords and "topic_evidence" not in rows[0].evidence_sources
    _, rows, _, _ = collect(monkeypatch, TERMS + html(1), course, topics=["mathematical geometry"])
    assert rows[0].topic_evidence == {"mathematical geometry": rows[0].title}


def test_named_organizers_require_complete_unambiguous_roles_and_exclude_contacts(monkeypatch):
    def labelled(key, label, value):
        return field(key, value).replace('<div class="field__item">',
                                         f'<div class="field__label">{label}</div><div class="field__item">')

    local = labelled("local-organizer", "Local organizer", "Jo Lee")
    external = labelled("external-organizer", "External organizer", "Alba Ruiz")
    roles = (external + labelled("affiliation-ext-org", "Affiliation external organizer", "Institute A")
             + field("email-local-organizer", "support@example.org")
             + local + labelled("affiliation-loc-org", "Affiliation local organizer", "Institute B"))

    def organizer(extra):
        _, rows, _, _ = collect(monkeypatch, TERMS + html(1), lambda m: m.replace("To apply", extra + "To apply"))
        return rows[0].organizer

    assert organizer(roles) == (
        "Math Institute · External organizer Alba Ruiz (Institute A) · Local organizer Jo Lee (Institute B)"
    )
    for ambiguous in (roles + external, roles.replace(local, ""), roles.replace("Local organizer", "Contact"),
                      roles.replace("Jo Lee", "Jo Lee contact@example.org"),
                      roles.replace("Institute B", "Institute B +12 345 6789")):
        assert organizer(ambiguous) == SOURCE.name
