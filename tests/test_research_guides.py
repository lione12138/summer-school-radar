from dataclasses import replace
from datetime import date
import json

from bs4 import BeautifulSoup
import pytest

from research_school_radar.extract import sample_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.guide_selection import ASIA, EUROPE, GERMANY, MATH, WORLDWIDE, select_guides
from research_school_radar.linked_tracks import split_tracks
from research_school_radar.run_date import evaluation_date
from research_school_radar.site import write_site
from research_school_radar.site_integrity import validate_site
from research_school_radar.site_paths import candidate_detail_href
from research_school_radar.site_seo import SITE_URL
from test_applicant_faq import ANSWER, QUESTION
from test_application_tracks import URL, page
from test_linked_tracks import DAY, landing
from test_track_scope import FORM_WITH_SCOPE


@pytest.fixture(autouse=True)
def build_date():
    with evaluation_date(date(2027, 1, 2)):
        yield


def school(i=1, **fields):
    url = f"https://example.edu/event-{i}"
    defaults = dict(
        identity_key=f"edition:{i}", programme_key=f"school-{i}", title=f"Hydrology Summer School {i}",
        organizer=f"University {i}", type="summer school", source_url=url, application_link=url + "/apply",
        location="Hanoi, Vietnam", start_date=date(2027, 7, 1), end_date=date(2027, 7, 11),
        deadline=date(2027, 3, 1), deadline_status="open", fee="Free registration", fee_eur=0,
        fee_evidence="Registration is free but compulsory.", funding_available=False, funding_scope="",
        funding_evidence="", funding_type=[], evidence_sources={}, evidence_excerpts={},
    )
    return apply_hard_filters(replace(sample_candidate({}), **{**defaults, **fields}), {})


def read(root, relative):
    return BeautifulSoup((root / relative).read_text(encoding="utf8"), "html.parser")


def test_guide_requires_public_fee_quote_not_just_zero(tmp_path):
    candidates = [
        school(), school(2, location="Nepal", type="research training", title="Mathematical Modelling",
                         fee_evidence="In all cases, there is no registration fee."),
        school(3, fee_evidence="No registration fee for scholarship recipients."),
        school(4, fee_evidence="The application fee is waived."),
        school(5, fee_evidence=""), school(6, location="London, United Kingdom"),
        school(7, fee="EUR 125", fee_eur=125), school(8, location="Global"),
        school(9, fee_evidence="No registration fee is waived."),
        school(10, deadline=date(2026, 12, 31), deadline_status="closed"),
    ]
    write_site(candidates, [], tmp_path)
    sitemap = (tmp_path / "sitemap.xml").read_text(encoding="utf8")
    llms = (tmp_path / "llms.txt").read_text(encoding="utf8")
    path = "guides/asia-free-registration.html"
    for lang in ("en", "zh"):
        url = SITE_URL + lang + "/" + path
        guide = read(tmp_path, lang + "/" + path)
        assert guide.select_one("link[rel=canonical]")["href"] == url
        assert url in sitemap and url in llms
        assert "2027" in guide.title.get_text()
        assert {a["data-edition"] for a in guide.select("article[data-edition]")} == {"edition:1", "edition:2"}
        assert {tag.get_text(strip=True) for tag in guide.select(".guide-format")} == (
            {"Summer school", "Research training"} if lang == "en" else {"暑校", "科研训练"}
        )
        assert len(guide.select('article a[href$="#evidence-fee"]')) == 2
        assert read(tmp_path, lang + "/index.html").find("a", href=path)
        assert read(tmp_path, lang + "/funding.html").find("a", href=path)
    assert read(tmp_path, "index.html").find("a", href="en/" + path)
    assert not validate_site(tmp_path, require_publish_clean=False)

    # Even another valid link on the same domain is not a substitute for the cited source.
    localized = tmp_path / "zh" / path
    localized.write_text(localized.read_text(encoding="utf8").replace(
        'href="https://example.edu/event-1"', 'href="https://example.edu/event-1/apply"'
    ), encoding="utf8")
    assert f"guide citation mismatch: zh/{path} edition:1" in validate_site(tmp_path, require_publish_clean=False)

    # A new build keeps the URL available, but removes stale links and thin pages from discovery.
    write_site([candidates[0]], [], tmp_path)
    assert path not in (tmp_path / "sitemap.xml").read_text(encoding="utf8")
    assert path not in (tmp_path / "llms.txt").read_text(encoding="utf8")
    assert not read(tmp_path, "zh/index.html").find("a", href=path)
    remaining = read(tmp_path, "zh/" + path)
    assert "noindex" in remaining.select_one("meta[name=robots]")["content"]
    assert len(remaining.select("article[data-edition]")) == 1
    assert not validate_site(tmp_path, require_publish_clean=False)


def test_europe_support_and_undergraduate_rules(tmp_path):
    europe = dict(location="Berlin, Germany", funding_available=True, funding_type=["travel"],
                  funding_evidence="Competitive travel grants are available.", funding_scope="Competitive travel grants.")
    ug = dict(type="summer_research_programme", title="Summer Undergraduate Research",
              target_level="undergraduate", location="Toronto, Canada")
    write_site([
        school(1, **europe), school(2, **europe, title="Spring School on Ecology"),
        school(3, **europe, type="training course", title="Hydrology course"),
        school(4, **ug, eligibility="Open to undergraduate students enrolled at Canadian universities."),
        school(5, **ug, eligibility="Applicants must already hold a bachelor's degree."),
        school(6, **ug, eligibility=""), school(7, eligibility="Open to undergraduate students."),
    ], [], tmp_path)
    eu = read(tmp_path, "zh/guides/europe-summer-schools.html")
    assert [a["data-edition"] for a in eu.select("article[data-edition]")] == ["edition:1"]
    assert eu.select_one('#competitive a[href$="#evidence-funding"]')
    assert "不保证" in eu.get_text()
    ug_page = read(tmp_path, "en/guides/undergraduate-research.html")
    assert [a["data-edition"] for a in ug_page.select("article[data-edition]")] == ["edition:4"]
    assert "Canadian universities" in ug_page.get_text()
    assert ug_page.select_one('article a[href$="#eligibility"]')
    assert not validate_site(tmp_path, require_publish_clean=False)
    api = json.loads((tmp_path / "api/opportunities.json").read_bytes())
    assert len(api["opportunities"]) > 2
    url = next(x["language_urls"]["en"] for x in api["opportunities"] if x["edition_id"] == "edition:4")
    detail = tmp_path / url.removeprefix(SITE_URL)
    detail.write_text(detail.read_text(encoding="utf8").replace('id="eligibility"', ''), encoding="utf8")
    assert f"missing guide eligibility: {url}" in validate_site(tmp_path, require_publish_clean=False)


def entry(**overrides):
    return {
        "title": "Summer School in Geometry", "type": "summer school", "primary_topics": ["mathematics"],
        "application_status": "open", "application_deadline": "2027-01-02", "funding_tier": "competitive",
        "source_url": "https://example.edu", "countries": ["Germany"], "eligibility": "Open to students worldwide.",
        "access_flags": ["worldwide"],
        **overrides,
    }


GRANT = {"funding": {"text": "A limited number of travel grants is available.", "url": "https://example.edu"}}


@pytest.mark.parametrize("text", [
    "Applications are open to students from all countries.",
    "The program is open to upper-level students from around the world who study physics.",
    "Even though the programme is open to students of any nationality, preference goes to local students.",
    "Taught in English; open to applicants worldwide.",
    "The school is open to undergraduate students from universities worldwide.",
    "Graduate students worldwide studying rotating fluids.",
])
def test_worldwide_requires_a_statement_about_applicants(text):
    assert WORLDWIDE in select_guides(entry(eligibility=text), {}, "2027-01-02")


@pytest.mark.parametrize("text", [
    "Open to international students studying in the United States.",
    "Applications are open to students worldwide except students from outside the EU.",
    "Open to students worldwide. Applicants must be enrolled in Canada.",
    "Open to applicants worldwide. Only US citizens may apply.",
    "Open to applicants worldwide, but U.S. citizenship is required.",
    "Open to applicants worldwide from US universities.",
    "The course is not open to applicants worldwide.",
    "The travel scholarship is open to applicants worldwide.",
    "The program was open to students worldwide last year.",
    "Previous cohorts included students from universities worldwide.",
    "The school has speakers from all countries.", "No program is open to students worldwide.", "",
])
def test_international_marketing_history_and_local_restrictions_are_not_global_calls(text):
    assert WORLDWIDE not in select_guides(entry(eligibility=text), GRANT, "2027-01-02")


def test_independent_country_subject_and_eligibility_gates():
    day = "2027-01-02"
    assert set(select_guides(entry(), GRANT, day)) == {GERMANY, WORLDWIDE, MATH, EUROPE}
    assert select_guides(entry(), GRANT, "2027-01-03") == []
    assert select_guides(entry(application_status="closed"), GRANT, day) == []
    assert select_guides(entry(eligibility="See programme page."), GRANT, day) == [EUROPE]
    assert GERMANY not in select_guides(entry(countries=["Germany", "Japan"]), GRANT, day)
    assert GERMANY not in select_guides(entry(countries=[], organizer="Germany"), GRANT, day)
    assert MATH not in select_guides(entry(primary_topics=["biology"], topics=["mathematics"]), GRANT, day)
    assert MATH not in select_guides(entry(funding_tier="funded"), GRANT, day)
    assert MATH not in select_guides(entry(), {"funding": {"url": "https://example.edu", "text": ""}}, day)
    fee = {"fee": {"url": "https://example.edu", "text": "No registration fee."}}
    row = entry(countries=["Nepal"], eligibility="Graduate students", fee_eur=0,
                financial_terms={"fee_status": "stated", "fee_options": []})
    assert set(select_guides(row, {**GRANT, **fee}, day)) == {MATH, ASIA}


def test_uncorroborated_discovery_summary_stays_out_of_worldwide_guide():
    assert WORLDWIDE not in select_guides(entry(access_flags=[]), {}, "2027-01-02")
    assert WORLDWIDE in select_guides(entry(access_flags=["worldwide"]), {}, "2027-01-02")


def test_worldwide_guide_round_trips_named_track_and_separate_faq(tmp_path):
    with evaluation_date(DAY):
        target, sibling = [replace(c, discovery_verified=True)
                           for c in split_tracks(landing(), page(FORM_WITH_SCOPE), {})]
        faq_url = "https://example.edu/applicant-questions"
        faq = school(
            3, eligibility="Undergraduates with physics coursework.", source_layer="1",
            registry_id="https://example.edu/event-3", deadline=target.deadline,
            start_date=target.start_date, end_date=target.end_date, duration_days=target.duration_days,
            evidence_sources={"applicant_scope": faq_url},
            evidence_excerpts={"applicant_scope": QUESTION + " " + ANSWER},
        )
        write_site([target, sibling, faq], [], tmp_path)
    for lang in ("en", "zh"):
        cards = read(tmp_path, f"{lang}/{WORLDWIDE.path}").select("article[data-edition]")
        assert {card["data-edition"]: card.select_one("a.guide-source")["href"] for card in cards} == {
            target.identity_key: URL, faq.identity_key: faq_url,
        }
        for candidate, anchor in ((target, "track-scope"), (faq, "applicant-scope")):
            detail = read(tmp_path, f"{lang}/{candidate_detail_href(candidate)}")
            assert detail.select_one(f"#evidence-{anchor} blockquote[cite]")
            assert detail.select_one(f'.related-guides a[href="../{WORLDWIDE.path}"]')
    assert not validate_site(tmp_path, require_publish_clean=False)

    # A worldwide flag alone must not replace an absent or mislabelled citation.
    detail = tmp_path / "zh" / candidate_detail_href(target)
    detail.write_text(detail.read_text(encoding="utf8").replace(
        'id="evidence-track-scope"', 'id="evidence-track_scope"'
    ), encoding="utf8")
    detail = tmp_path / "en" / candidate_detail_href(faq)
    detail.write_text(detail.read_text(encoding="utf8").replace(
        f'cite="{faq_url}"', f'cite="{faq.source_url}"'
    ), encoding="utf8")
    errors = validate_site(tmp_path, require_publish_clean=False)
    assert f"guide editions mismatch: zh/{WORLDWIDE.path}" in errors
    assert f"worldwide access source mismatch: {SITE_URL}en/{candidate_detail_href(faq)}" in errors


def test_distinct_guides_share_an_edition_and_link_to_the_right_evidence(tmp_path):
    faq = "https://example.edu/eligibility"
    opts = dict(location="Berlin, Germany", funding_available=True, funding_type=["travel"],
                funding_evidence="Competitive travel grants. Only students from the project's partner universities.",
                funding_scope="Competitive travel grants.", topic_keywords=["mathematics"],
                title="Mathematics Summer School", summary="A mathematics course in geometry and algebra.",
                eligibility="Open to students worldwide.", eligibility_zh="面向全球学生。",
                evidence_sources={"eligibility": faq})
    write_site([school(i, **opts) for i in (1, 2)], [], tmp_path)
    for lang in ("en", "zh"):
        for guide in (WORLDWIDE, MATH, GERMANY, EUROPE):
            relative = f"{lang}/{guide.path}"
            page = read(tmp_path, relative)
            assert len(page.select("#competitive article")) == 2, relative
            assert page.select_one("link[rel=canonical]")["href"] == SITE_URL + relative
            assert page.select_one('article a[href$="#evidence-funding"]')
            assert ("合作院校" if lang == "zh" else "partner universities") in page.select_one(".guide-condition").text
            if guide in (WORLDWIDE, GERMANY):
                assert page.select_one("article a.guide-source")["href"] == faq
                assert page.select_one("details.guide-requirements[open]")
            else:
                assert page.select_one("article a.guide-source")["href"].startswith("https://example.edu/event-")
            assert read(tmp_path, f"{lang}/index.html").find("a", href=guide.path)
        detail = read(tmp_path, lang + "/" + page.select_one("article h3 a")["href"].removeprefix("../"))
        assert {link["href"] for link in detail.select(".related-guides a")} == {
            "../" + guide.path for guide in (WORLDWIDE, MATH, GERMANY, EUROPE)
        }
    assert not validate_site(tmp_path, require_publish_clean=False)
