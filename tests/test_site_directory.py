"""The home shortlist cannot limit the complete public directory."""

from dataclasses import replace
import json

from bs4 import BeautifulSoup

from research_school_radar.extract import sample_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.site import write_site
from research_school_radar.site_integrity import validate_site
from research_school_radar.site_filters import ACCESS_LABELS, INTERNATIONAL_ROUTES


def test_directory_pagination_and_index_are_the_same_approved_editions(tmp_path):
    profile = {"hard_filters": {"minimum_duration_days": 3}, "preferred_topics": []}
    base = sample_candidate(profile)
    candidates = []
    for n in range(17):
        url = f"https://example.org/verified-{n}"
        c = replace(base, identity_key=f"approved:{n}", title=f"Research Training School {n}",
                    source_url=url, application_link=url, source_layer="1", location="Berlin, Germany",
                    organizer="Example Institute", funding_available=True,
                    eligibility="Open to students worldwide." if n == 16 else "",
                    funding_type=["accommodation support"], funding_evidence="Accommodation is provided.")
        c = apply_hard_filters(c, profile)
        c.recommendation_reason_zh = "internal ranking rationale"
        candidates.append(c)
    write_site(candidates, [], tmp_path)

    def page(relative):
        return BeautifulSoup((tmp_path / relative).read_text(encoding="utf-8"), "html.parser")

    data = json.loads((tmp_path / "api/directory.json").read_bytes())
    expected = [row["id"] for row in data["rows"]]
    assert len(expected) == 17
    assert {r["id"] for r in data["rows"] if r["access"] == "worldwide"} == {"approved:16"}
    assert sum(row["access"] == "unconfirmed" for row in data["rows"]) == 16
    assert set(expected) == {c.identity_key for c in candidates}
    search = json.loads((tmp_path / "api/search.json").read_bytes())
    assert set(search) == set(expected)
    assert all("德国" in text and "internal ranking rationale" not in text for text in search.values())
    for lang in ("", "en/", "zh/"):
        home = page(lang + "index.html")
        assert len(home.select("tr[data-edition]")) == 2
        assert not home.select("[data-search], [data-index], .library-card")
        first, second = page(lang + "explore.html"), page(lang + "explore-2.html")
        assert first.select_one('a[rel="next"]')["href"] == "explore-2.html"
        assert second.select_one('a[rel="prev"]')["href"] == "explore.html"
        assert len(first.select("tr[data-edition]")) == 15
        assert first.select_one('#filter-condition option[value="aid"]')
        access = first.select_one("#filter-access")
        labels = [el["value"] for el in access.select("optgroup option")]
        assert sorted(labels) == sorted(ACCESS_LABELS)
        assert access.optgroup["label"] == ("申请范围概览" if lang == "zh/" else "Application scope")
        assert access["data-international"].split("|") == list(INTERNATIONAL_ROUTES)
        assert access.select_one('option[value="international"]')["data-total"] == "1"
        assert access.select_one('option[value="unconfirmed"]')["data-total"] == "16"
        assert access.select_one('option[value="worldwide"]')["data-total"] == "1"
        assert access.select_one('option[value="us_visa"]')["data-total"] == "0"
        assert first.select_one("#access-shortcut") and first.select_one("#international-note")
        notes = [tag for doc in (first, second) for tag in doc.select(".call-checks [data-check=access]")]
        assert len(notes) == 1 and notes[0].find_parent("a")["href"].endswith("#application-check")
        assert ("面向全球申请" if lang == "zh/" else "Applications welcome worldwide") in notes[0].get_text()
        assert [row["data-edition"] for doc in (first, second)
                for row in doc.select("tr[data-edition]")] == expected

    assert not validate_site(tmp_path, require_publish_clean=False)
    # Simulate a summary claiming an unsupported invitation, and a changed
    # applicant rule with a stale directory. Both must block publication.
    path = tmp_path / "api/opportunities.json"
    original = path.read_bytes()
    api = json.loads(original)
    for item in api["opportunities"]:
        item["access_flags"] = ["us_status"] if item["access_flags"] else ["worldwide"]
    path.write_text(json.dumps(api), encoding="utf-8")
    errors = validate_site(tmp_path, require_publish_clean=False)
    assert any("applicant filters differ from checklist" in e for e in errors)
    assert any("applicant filters differ from opportunities API" in e for e in errors)
    api = json.loads(original)
    item = api["opportunities"][0]
    item["benefits"] = ["lodging"] if item["benefits"] != ["lodging"] else ["travel"]
    path.write_text(json.dumps(api), encoding="utf-8")
    errors = validate_site(tmp_path, require_publish_clean=False)
    assert any("applicant filters differ from opportunities API" in e for e in errors)
    path.write_bytes(original)

    filename = json.loads(page("zh/explore.html").body["data-chunks"])["zh"][1]
    (tmp_path / "assets/data" / filename).write_text("[]", encoding="utf-8")
    assert any("hash mismatch" in err for err in validate_site(tmp_path, require_publish_clean=False))
