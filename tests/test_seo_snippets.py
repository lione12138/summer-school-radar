from dataclasses import replace
from datetime import date

from research_school_radar.extract import sample_candidate
from research_school_radar.models import ProgrammeSession
from research_school_radar.site_snippets import candidate_metadata, distinguish_titles, programme_metadata


def _school():
    return replace(
        sample_candidate({}),
        title="Hydrology School", title_zh="水文学暑校",
        organizer="Example Institute", organizer_zh="示例研究所",
        location="Germany", location_zh="德国",
        start_date=date(2027, 7, 1), end_date=date(2027, 7, 10), deadline=date(2026, 12, 1),
        summary="Overlong introduction. " * 50, summary_zh="过长的项目简介。" * 50,
        funding_available=True, funding_evidence="Limited grants for selected participants.",
    )


def test_snippet_prioritizes_exact_dates_and_conditional_support_in_both_languages():
    item = _school()
    title, description = candidate_metadata(item, "en")
    assert title == "Hydrology School 2027 | Summa"
    assert "Germany · 2027-07-01 to 2027-07-10 · Application deadline 2026-12-01" in description
    assert "Funding is conditional, not guaranteed" in description
    assert "Overlong" not in description
    title, description = candidate_metadata(replace(item, title_zh="2027年水文学暑校"), "zh")
    assert title == "2027年水文学暑校 | Summa"
    assert "德国 · 2027年7月1日至2027年7月10日 · 申请截止 2026年12月1日" in description
    assert "资助有条件，不保证获得" in description
    assert "过长" not in description


def test_registration_waiver_does_not_imply_funding_or_an_open_application():
    item = replace(
        _school(), funding_available=False, funding_evidence="", funding_type=[], funding_scope="",
        fee_eur=0, fee="Free registration", fee_evidence="Registration is free but compulsory.",
        deadline=None, deadline_status="closed",
    )
    _, en = candidate_metadata(item, "en")
    _, zh = candidate_metadata(item, "zh")
    assert "Free registration" in en and "Funding offered" not in en and "Applications closed" in en
    assert "申请已截止" in zh and "注册免费，食宿和差旅支持未说明" in zh


def test_sessions_do_not_share_a_deadline_or_continuous_range():
    item = replace(_school(), sessions=[
        ProgrammeSession("I", date(2027, 7, 1), date(2027, 7, 4), date(2026, 11, 1)),
        ProgrammeSession("II", date(2027, 7, 7), date(2027, 7, 10), date(2026, 12, 1)),
    ])
    _, en = candidate_metadata(item, "en")
    assert "2 sessions" in en and "individual session deadlines" in en
    assert "2026-12-01" not in en and "2027-07-01 to 2027-07-10" not in en
    item = replace(item, sessions=[], start_date=None, end_date=None, flexible_research_dates=True)
    assert "2026" not in candidate_metadata(item, "en")[0]


def test_only_duplicate_localized_titles_include_organizers():
    one = _school()
    two = replace(one, title_zh="河流研究暑校", organizer="Another Institute")
    build = distinguish_titles([one, two], candidate_metadata)
    assert "Example Institute" in build(one, "en")[0]
    assert "Another Institute" in build(two, "en")[0]
    assert "示例研究所" not in build(one, "zh")[0]
    assert build(one, "zh") == candidate_metadata(one, "zh")


def test_history_uses_recorded_edition_years_without_guessing_missing_editions():
    programme = {
        "title": "Hydrology School", "title_zh": "水文学暑校", "organizer": "Example Institute",
        "edition_count": 12,
        "editions": [{"start_date": value} for value in ("2027-01-01", "2025-07-01", "2027-08-02", None)],
    }
    title, en = programme_metadata(programme, "en")
    assert title == "Hydrology School — Programme history | Summa"
    assert "Example Institute" in en and "2025, 2027" in en and "12" not in en
    title, zh = programme_metadata(programme, "zh")
    assert title == "水文学暑校 — 项目档案 | Summa"
    assert "2025、2027年" in zh and "12" not in zh


def test_retained_announcement_uses_the_programme_name_and_whole_facts():
    long_name = "Research School " * 12
    programme = {
        "title": "Call for applications: " + long_name, "title_zh": "申请征集：水文学暑校",
        "organizer": "Example Institute", "editions": [{"start_date": "2025-07-01"}],
    }
    title, en = programme_metadata(programme, "en")
    assert title.startswith("Research School") and len(en) <= 160
    assert "Example Institute" in en and "2025" in en
    assert programme_metadata(programme, "zh")[0] == "水文学暑校 — 项目档案 | Summa"
