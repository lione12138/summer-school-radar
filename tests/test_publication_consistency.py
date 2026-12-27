"""Cross-output regressions for the December review. All dates are local to fixtures."""
from dataclasses import replace
from datetime import date, timedelta
import json
from xml.etree import ElementTree

from bs4 import BeautifulSoup

from research_school_radar.cli import _refresh_candidate_deadline_status
from research_school_radar.extract import _summary, sample_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.publication import approved_scanner_records, public_tier
from research_school_radar.site import write_site
from research_school_radar.site_integrity import validate_site


def test_announced_opening_and_closing_boundaries():
    c = sample_candidate({})
    c.deadline_status = "not_open"
    c.start_date = c.end_date = None
    c.application_opens, c.deadline = date(2027, 1, 7), date(2027, 1, 31)
    _refresh_candidate_deadline_status(c, as_of=c.application_opens)
    assert c.deadline_status == "not_open"  # no opening evidence
    c.opening_evidence = "Application period January 7–31, 2027"
    for day, expected in [(date(2027, 1, 6), "not_open"), (c.application_opens, "open"),
                          (c.deadline, "open"), (date(2027, 2, 1), "closed")]:
        _refresh_candidate_deadline_status(c, as_of=day)
        assert c.deadline_status == expected


def test_reviewed_records_use_common_status_api_and_feed(tmp_path):
    today = date.today()
    row = dict(title="Review Summer School", type="summer school", status="confirmed",
               url="https://example.edu/school", start_date=today + timedelta(days=60),
               end_date=today + timedelta(days=69), application_deadline=today + timedelta(days=20),
               mode="in-person", location="Boston, USA", organizer="University",
               topics=["AI", "artificial intelligence"], target_level="phd",
               funding={"available": True, "type": ["salary"], "evidence": "Each student receives a salary."})
    past = dict(row, title="Closed Summer School", url="https://example.edu/past",
                application_deadline=today - timedelta(days=1))
    upcoming = dict(row, title="Future Summer School", url="https://example.edu/future",
                    application_opens=today + timedelta(days=2), opening_evidence="Opens in two days")
    online = dict(row, mode="online", title="Virtual Summer School", url="https://example.edu/web")
    write_site([], [], tmp_path, curated=[row, past, upcoming, online, row])
    assert not validate_site(tmp_path, require_publish_clean=False)
    api = json.loads((tmp_path / "api/opportunities.json").read_text(encoding="utf-8"))
    records = {r["title"]: r["application_status"] for r in api["opportunities"]}
    assert records == {row["title"]: "open", past["title"]: "closed"}
    assert [item["title"] for item in api["upcoming_calls"]] == [upcoming["title"]]
    assert not json.loads((tmp_path / "candidates.json").read_text())["scanner_opportunities"]
    home = BeautifulSoup((tmp_path / "zh/index.html").read_text(encoding="utf-8"), "html.parser")
    cards = home.select("tr[data-edition]")
    assert len(cards) == 1 and cards[0]["data-level"] == "phd"
    assert cards[0]["data-country"] == "United States" and cards[0]["data-benefit"] == "salary"
    explore = BeautifulSoup((tmp_path / "zh/explore.html").read_text(encoding="utf-8"), "html.parser")
    assert len(explore.select('#filter-topic option[value="artificial intelligence"]')) == 1
    assert len(explore.select("#filter-topic option")) == 2
    for name in ("feed.xml", "feed-funded.xml"):
        items = ElementTree.parse(tmp_path / name).findall("channel/item")
        assert len(items) == 1 and row["title"] in items[0].findtext("title")
    assert not ElementTree.parse(tmp_path / "feed-competitive.xml").findall("channel/item")
    (tmp_path / "feed-competitive.xml").write_bytes((tmp_path / "feed.xml").read_bytes())
    assert any("unauthorized edition" in err for err in validate_site(tmp_path, require_publish_clean=False))


def test_competitive_appears_once_and_scanner_fields_stay_separate(tmp_path):
    c = sample_candidate({})
    c.funding_available = True
    c.funding_evidence = "Competitive grants are available."
    c.fee = ""
    c.fee_eur = None
    apply_hard_filters(c, {})
    assert public_tier(c) == "competitive"
    write_site([c], [], tmp_path)
    assert not validate_site(tmp_path, require_publish_clean=False)
    home = BeautifulSoup((tmp_path / "en/index.html").read_text(encoding="utf-8"), "html.parser")
    assert len(home.select("tr[data-edition]")) == 1
    assert home.select_one("tr[data-edition]")["data-funding"] == "competitive"
    assert ElementTree.parse(tmp_path / "feed-competitive.xml").findtext("channel/item/category") == "Competitive funding"
    assert not approved_scanner_records([c], [])
    assert not approved_scanner_records([c], [replace(c, deadline=c.deadline + timedelta(days=2))])
    assert approved_scanner_records([c], [replace(c, summary="AI addition")])[0] is c


def test_overview_ignores_navigation_and_unrelated_html():
    text = "Students work in groups on a supervised project, present their results and discuss research methods."
    html = f"<nav>Login Register John Doe</nav><main><p>{text}</p></main>"
    assert _summary("Login Register John Doe " + text, html) == text
    assert not _summary("Login Register John Doe", html)
