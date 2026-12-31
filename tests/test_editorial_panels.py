"""Edition-bound, bilingual guidance does not change reviewed facts."""
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.detail_content import edition_sections, reviewed_notes
from research_school_radar.extract import sample_candidate
from research_school_radar.record_audit import reviewed_facts
from research_school_radar.review import apply_overrides, load_overrides
from research_school_radar.run_date import evaluation_date
from research_school_radar.site_archive_detail import refresh_archive_detail
from research_school_radar.site_detail import render_opportunity_detail
from research_school_radar.site_localization import localize_html


@pytest.fixture
def edition():
    with evaluation_date(date(2026, 12, 31)):
        rules = load_overrides(Path("data/overrides.yml"))

        def build(identity):
            rule = next(r for r in rules if r.get("identity_key") == identity)
            url = rule["url"]
            note = rule["fields"]["detail_sections"][0]
            candidate = replace(
                sample_candidate({}), source_layer="1", source_url=url, registry_id=url,
                identity_key=identity, application_link=note["portal"], eligibility="", summary="",
                start_date=date.fromisoformat(note["starts"]), end_date=date(2027, 9, 1),
                deadline=date.fromisoformat(note["closes"]), deadline_status="open",
                evidence_sources={"application_link": url}, evidence_excerpts={},
            )
            original = reviewed_facts(candidate)
            result, = apply_overrides([candidate], rules)
            restored = candidate_from_mapping(candidate_to_dict(result))
            assert reviewed_facts(restored) == original
            assert len(edition_sections(restored)) == len(rule["fields"]["detail_sections"])
            return restored

        yield build


@pytest.mark.parametrize("identity,selector,kind", [
    ("missouri-neural-reu:2027", "#overview", "overview"),
    ("msk-medical-student-summer:2027", "#eligibility", "audience"),
])
def test_fill_only_empty_panel_with_one_attributed_translation(edition, identity, selector, kind):
    record = edition(identity)
    note = next(s for s in edition_sections(record) if s["check"] == kind)
    assert kind not in reviewed_notes(record)
    html = render_opportunity_detail(record)
    for lang, key in [("en", "text"), ("zh", "text_zh")]:
        page = localize_html(html, language=lang, page_path="opportunities/test.html",
                             root_prefix="../../", i18n={})
        soup = BeautifulSoup(page, "html.parser")
        panel = soup.select_one(selector)
        assert panel.select_one("a")["href"] == note["source_url"]
        assert [p.get_text(strip=True) for p in panel.select("p")] == note[key].split("\n\n")
        assert soup.get_text().count(note[key].split("\n\n")[1]) == 1
        assert soup.select_one("#programme-content-1")
        assert soup.select_one("#application-check [data-check=documents]")
    primary = replace(record, summary="Current overview.", eligibility="Current eligibility.")
    doc = BeautifulSoup(render_opportunity_detail(primary), "html.parser")
    assert "Current " in doc.select_one(selector).get_text()
    assert note["text"].split("\n\n")[1] in doc.select_one("#programme-content-1").get_text()


def test_supplement_cannot_follow_a_changed_call_or_supply_checklist_evidence(edition):
    record = edition("msk-medical-student-summer:2027")
    note = next(s for s in edition_sections(record) if s["check"] == "audience")
    for change in (dict(identity_key="another-campus"), dict(deadline=date(2027, 1, 31)),
                   dict(start_date=date(2027, 6, 15)), dict(application_link=record.source_url + "/new"),
                   dict(source_conflicts=["date"]), dict(detail_sections=[dict(note, identity="")]),
                   dict(detail_sections=[dict(note, source_url="https://another.example.edu/info")])):
        changed = replace(record, **change)
        assert not edition_sections(changed)
        assert note["text"].split("\n\n")[0] not in render_opportunity_detail(changed)
    narrative = dict(note, text="Applicants must submit a CV and two letters of recommendation.\n\nMore guidance.")
    isolated = replace(record, detail_sections=[narrative])
    assert not reviewed_notes(isolated)
    soup = BeautifulSoup(render_opportunity_detail(isolated), "html.parser")
    assert not soup.select("[data-check=documents], [data-check=references]")


def test_archived_guidance_keeps_its_citation_without_reviving_the_call(edition, tmp_path):
    record = edition("msk-medical-student-summer:2027")
    note = next(s for s in edition_sections(record) if s["check"] == "audience")
    path = tmp_path / "archived.html"
    path.write_text(render_opportunity_detail(record), encoding="utf8")
    archived = {"detail_path": "opportunities/archived.html", "deadline": record.deadline.isoformat(),
                "deadline_status": "closed", "source_url": record.source_url}
    programme = {"title": record.title, "organizer": record.organizer, "slug": "archived"}
    for _ in range(2):
        assert refresh_archive_detail(path, archived, programme)
        doc = BeautifulSoup(path.read_text(encoding="utf8"), "html.parser")
        assert doc.select_one("#eligibility a")["href"] == note["source_url"]
        assert [p.get_text(strip=True) for p in doc.select("#eligibility p .lang-zh")] == note["text_zh"].split("\n\n")
        assert not doc.select(".detail-actions, .mobile-actions, .cal")


@pytest.mark.parametrize("name", [
    "tamu-engineering-summer-reu", "osaka-science-isp", "sfi-undergraduate-complexity-research",
    "scor-estuaries-salt-intrusion", "fields-fusrp", "indiana-math-reu", "maglab-undergraduate-reu",
    "icise-sagi-summer", "northwestern-hef-summer-institute", "msk-medical-student-summer",
])
def test_submission_and_referee_instructions_stay_separate(edition, name):
    record = edition(f"{name}:2027")
    notes = reviewed_notes(record)
    assert notes["documents"] != notes["references"]
    soup = BeautifulSoup(render_opportunity_detail(record), "html.parser")
    for key in ("documents", "references"):
        row = soup.select_one(f"[data-check={key}]")
        assert notes[key][0] in row.get_text() and notes[key][1] in row.get_text()
        assert row.select_one("a")["href"] == notes[key][2]
