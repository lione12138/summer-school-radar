"""Official entrypoint migrations must keep attribution and publication gates."""
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup

from research_school_radar.cli import _load_sources, collect_linked_opportunity_pages
from research_school_radar.discovery_filter import discovery_url_key
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.rank import rank_candidates
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import load_yaml


def test_active_sources_have_distinct_entrypoints_and_unambiguous_programme_roots():
    sources = _load_sources(Path("config/sources.yaml"))
    roots = {}
    programmes = {}
    for source in sources:
        url = discovery_url_key(source.url)
        assert url not in roots, (url, source.name, roots.get(url))
        roots[url] = source.name
        if source.programme_key:
            key = source.programme_key
            assert key not in programmes, (key, source.name, programmes.get(key))
            programmes[key] = source.name

    # A shared document may supply several roles without being an extra entrypoint.
    for source in sources:
        for link in source.evidence_urls.values():
            owner = roots.get(discovery_url_key(link))
            assert owner is None or owner == source.name, (link, source.name, owner)


def test_parallel_research_calls_keep_department_identities_after_ranking():
    sources = {s.health_id: s for s in _load_sources(Path("config/sources.yaml"))}
    profile = load_yaml(Path("config/profile.yaml"))
    titles = {
        "uq-shrs-vacation-research": "Summer and Winter research projects",
        "uq-qaafi-summer": "Summer and Winter research program",
    }
    today = date(2026, 12, 29)
    pages = []
    for key, title in titles.items():
        source = sources[key]
        text = (f"{title}. University of Queensland Summer Research Program. "
                "Students join a research group for a supervised research project. "
                "Program details. "
                "Applications for the Summer 2027 Scholarships will open Monday 21 Sept 2026 "
                "and close at Sunday 11 Oct 2026. Application deadline: 11 October 2026. "
                "Research projects will run for 6 weeks between "
                "11 Jan – 19 Feb 2027. Undergraduate students can apply for a research project.")
        pages.append(Page(source.url, title, text, f"<main><h1>{title}</h1><p>{text}</p></main>", source, today))
    with evaluation_date(today):
        skips = {}
        rows = extract_with_programme_evidence(pages, profile, skips)
        assert len(rows) == 2, skips
        ranked = rank_candidates([apply_hard_filters(c, profile) for c in rows], profile=profile)
        assert {c.identity_key for c in ranked} == {f"{key}:2027" for key in titles}
        assert all(c.deadline_status == "closed" and not public_tier(c) for c in ranked)


def test_ait_catalogue_follows_detail_links_without_changing_source_identity_or_fee_limits(monkeypatch):
    sources = _load_sources(Path("config/sources.yaml"))
    ait, = (source for source in sources if source.name == "Asian Institute of Technology")
    assert ait.url == "https://extension.ait.ac.th/content/upcoming-courses"
    assert ait.source_id == "https://ait.ac.th/events/"
    assert sum(source.source_id == ait.source_id for source in sources) == 1
    assert ait.layer == "2" and ait.source_type == "research_training_provider"
    assert not ait.collector and ait.tls_trust == "default"

    today = date(2026, 12, 24)
    listing = """<article><h1>Upcoming Courses</h1><div>Wetland mapping</div>
        <span>15 Feb 2027 - 26 Feb 2027</span>
        <a href="/course/wetland-mapping">View Details</a>
        <div>Professional Development Course</div>
        <a href="/course/professional-development">View Details</a></article>"""
    detail = """<h1>Wetland Mapping and Monitoring</h1>
        <p>Hands-on training course in person in Thailand.</p>
        <p>Course fee: USD 2,750 per participant</p>
        <p>Registration deadline: 1st February 2027</p>
        <p>Date Range 15 - 26 Feb 2027</p>"""

    def page(source, title, html):
        text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
        return Page(source.url, title, text, html, source, today)

    def fetch(source):
        assert source.url == "https://extension.ait.ac.th/course/wetland-mapping"
        return page(source, "Wetland Mapping and Monitoring", detail)

    monkeypatch.setattr("research_school_radar.cli.fetch_source", fetch)
    with evaluation_date(today):
        pages, errors = collect_linked_opportunity_pages(
            [page(ait, "Upcoming Courses", listing)], max_links_per_source=1, max_workers=1
        )
        assert not errors and len(pages) == 1
        profile = load_yaml(Path("config/profile.yaml"))
        candidate = extract_candidate(pages[0], profile)
        assert candidate is not None and candidate.registry_id == ait.source_id
        assert candidate.start_date == date(2027, 2, 15) and candidate.end_date == date(2027, 2, 26)
        assert candidate.deadline == date(2027, 2, 1)
        assert candidate.fee_eur > 400
        assert not public_tier(apply_hard_filters(candidate, profile))


def _course_with_navigation(*, mode="", sidebar="", landmark="main"):
    source = next(s for s in _load_sources(Path("config/sources.yaml")) if s.name == "Asian Institute of Technology")
    html = f"""<header><nav><h2>User account menu</h2><a href="/other/">Webinar</a></nav></header>
        <{landmark}><h1>Wetland Mapping and Monitoring</h1>
        <h2>Course Introduction</h2><p>Hands-on training course. {mode}</p>
        <p>Course fee: USD 2,750 per participant.</p>
        <p>Registration deadline: 1st February 2027</p>
        <p>Date Range 15 - 26 Feb 2027</p></{landmark}>{sidebar}"""
    text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    return Page(source.url, "Wetland Mapping and Monitoring", text, html, source, date(2026, 12, 24))


def test_course_navigation_cannot_supply_the_title_or_mode():
    page = _course_with_navigation()
    with evaluation_date(page.fetched_at):
        row = extract_candidate(page, load_yaml(Path("config/profile.yaml")))
    assert row.title == "Wetland Mapping and Monitoring"
    assert row.mode == "uncertain"
    assert row.fee_eur > 400 and row.deadline == date(2027, 2, 1)
    assert "Webinar" in page.text and "User account menu" in page.html


def test_course_body_retains_real_online_notices_and_unscoped_pages():
    for page in (
        _course_with_navigation(mode="Fully online."),
        _course_with_navigation(sidebar="<aside>Online-only delivery</aside>"),
        _course_with_navigation(landmark="div"),
    ):
        with evaluation_date(page.fetched_at):
            row = extract_candidate(page, load_yaml(Path("config/profile.yaml")))
        assert row is None or row.mode == "online"
