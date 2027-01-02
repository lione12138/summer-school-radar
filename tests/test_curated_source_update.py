import json
from datetime import date

import pytest

from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.curated import reviewed_candidates
from research_school_radar.programme_catalog import edition_identity
from research_school_radar.run_date import evaluation_date
from research_school_radar.site import write_site
from research_school_radar.site_evidence import _official_evidence
from research_school_radar.site_paths import candidate_detail_href


OLD = "https://qstr2027.qstr.workers.dev/"
NEW = "https://en.qualia-structure.jp/news/detail/8747"
FORM = "https://docs.google.com/forms/d/e/example/viewform"
FUNDING = "https://www.oist.jp/news-center/school"
PUBLISHED = {"detail_digest": "bcc73d1b", "edition_id": "edition:029f090aea9d2551"}
PATH = "opportunities/qualia-structure-summer-school-2027-bcc73d1b.html"


def _row(**changes):
    return {
        "status": "confirmed", "title": "Qualia Structure Summer School 2027",
        "programme_key": "oist-qualia-structure-summer-school", "type": "summer school",
        "organizer": "OIST", "location": "Okinawa, Japan", "mode": "in-person",
        "start_date": "2027-09-19", "end_date": "2027-10-01", "application_deadline": "2027-01-14",
        "duration_evidence": "from 19 September to 1 October 2027",
        "deadline_evidence": "Deadline: 14 January 2027, 23:59 Honolulu time (HST)",
        "url": NEW, "application_link": FORM, "application_info_url": FORM,
        "funding": {"available": True, "type": ["accommodation"], "url": FUNDING,
                    "scope": "OIST provides accommodation. Travel support depends on remaining funds.",
                    "evidence": "Accommodation at OIST will be provided. Travel funding is subject to availability."},
        "eligibility": "Applicants at all career stages, from high school students to senior faculty, "
                       "may apply across disciplines.",
        "summary": "A project on consciousness.", "notes_zh": "请提交陈述、视频、简历和选课意向。",
        "notes": "Submit a statement of up to 300 words, a 3–5 minute video, a CV of up to two pages "
                 "and tutorial preferences.",
        **changes,
    }


def test_curated_decision_requires_the_original_review_and_an_official_source():
    from research_school_radar.application_brief import application_brief
    from research_school_radar.record_audit import reviewed_facts

    with evaluation_date(date(2027, 1, 10)):
        base, = reviewed_candidates([_row()])
        review = dict(reviewed_facts=reviewed_facts(base), items=[dict(
            check="places", text="Up to 10 awards.", text_zh="最多十个资助名额。", source_url=NEW,
        )])
        row = _row(decision_review=review)
        c, = reviewed_candidates([row])
        assert [r["en"] for r in application_brief(c) if r["key"] == "places"] == ["Up to 10 awards."]
        assert candidate_to_dict(c) == candidate_to_dict(base)
        changed, = reviewed_candidates([dict(row, organizer="New host")])
        assert not changed.reviewed_call
        review["items"][0]["source_url"] = "https://other.example.edu/brochure"
        assert not reviewed_candidates([row])[0].reviewed_call


def test_curated_source_change_keeps_links_and_one_edition_but_replaces_evidence(tmp_path):
    moved = _row(published_identity=PUBLISHED)
    with evaluation_date(date(2027, 1, 10)):
        write_site([], [], tmp_path, curated=[_row(url=OLD, application_info_url=OLD)])
        before = json.loads((tmp_path / "api/opportunities.json").read_text("utf8"))["opportunities"][0]
        write_site([], [], tmp_path, curated=[moved])
        candidate, = reviewed_candidates([moved])
        proof = _official_evidence(candidate)

    item, = json.loads((tmp_path / "api/opportunities.json").read_text("utf8"))["opportunities"]
    programme, = json.loads((tmp_path / "api/programmes.json").read_text("utf8"))["programmes"]
    edition, = programme["editions"]
    for key in ("id", "url", "language_urls", "programme_id", "programme_language_urls", "edition_id"):
        assert item[key] == before[key]
    assert item["edition_id"] == edition["id"] == PUBLISHED["edition_id"]
    assert edition["detail_path"] == PATH
    assert item["source_url"] == edition["source_url"] == NEW
    assert item["application_url"] == FORM
    assert item["application_checks"] == ["study", "documents"]
    assert {note["key"]: note["url"] for note in item["application_brief"]} == {"study": NEW, "documents": FORM}
    assert proof["deadline"]["url"] == FORM and proof["duration"]["url"] == NEW
    assert proof["funding"]["url"] == FUNDING
    assert item["financial_terms"]["accommodation"] == "covered"
    assert item["financial_terms"]["travel_support"] == "conditional"
    for prefix in ("", "en", "zh"):
        html = (tmp_path / prefix / PATH).read_text("utf8")
        assert all(text in html for text in (NEW, FORM, FUNDING, moved["deadline_evidence"]))
        assert OLD not in html
    assert OLD not in json.dumps([item, programme])


def test_curated_identity_cannot_enter_or_be_restored_from_scanner_snapshots():
    with evaluation_date(date(2027, 1, 10)):
        moved, = reviewed_candidates([_row(published_identity=PUBLISHED)])
        default, = reviewed_candidates([_row()])
        raw = candidate_to_dict(moved)
        assert raw == candidate_to_dict(default)
        scanner = candidate_from_mapping({**raw, **PUBLISHED, "published_identity": PUBLISHED})
        assert edition_identity(scanner) == edition_identity(default) != edition_identity(moved)
        assert candidate_detail_href(scanner) == candidate_detail_href(default) != PATH


@pytest.mark.parametrize("identity", [
    {"edition_id": PUBLISHED["edition_id"]}, {**PUBLISHED, "detail_digest": "../index"},
    {**PUBLISHED, "edition_id": OLD}, {**PUBLISHED, "detail_digest": 12345678},
])
def test_reject_malformed_curated_identity_instead_of_republishing_at_a_new_path(identity):
    with evaluation_date(date(2027, 1, 10)), pytest.raises(ValueError, match="published_identity"):
        reviewed_candidates([_row(published_identity=identity)])
