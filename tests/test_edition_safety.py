"""An official URL can serve several cohorts over its lifetime."""
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from research_school_radar.extract import extract_candidate, sample_candidate
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.review import apply_overrides, load_overrides


PROFILE = {"financial_access": {"approximate_currency_to_eur": {"USD": 0.8, "GBP": 1.1}}}
AS_OF = date(2026, 12, 23)
SFI = "https://www.santafe.edu/engage/learn/programs/sfi-complex-systems-summer-school"
SALARY = "A monthly salary, which is enough to cover your daily expenses in Dresden"


def _page(url, title, body):
    source = Source("Test", url, "1", "Europe", "research_training_provider")
    return Page(url, title, body, "<main>" + body + "</main>", source, AS_OF)


def test_same_prices_do_not_prove_last_years_scholarship():
    page = _page(SFI, "Complex Systems Summer School",
                 "The 2028 Complex Systems Summer School is in person. July 4–19, 2028. "
                 "Application deadline: May 10, 2028. Tuition: $4,500 for academics and $6,000 for others. "
                 "No scholarships are available.")
    candidate = extract_candidate(page, PROFILE, as_of=AS_OF)
    assert candidate.funding_available is not True
    assert candidate.funding_type == []
    assert candidate.fee_evidence and candidate.fee_evidence in page.text
    assert candidate.funding_evidence in page.text
    assert "accommodations" not in candidate.fee


def test_sfi_uses_this_calls_prices_and_support_language():
    page = _page(SFI, "Complex Systems Summer School",
                 "Complex Systems Summer School. July 4–19, 2028. Application deadline: May 10, 2028. "
                 "Registration fee for participants from academic institutions: $4,700. "
                 "Registration fee for participants from the corporate/private sector: $6,200. "
                 "Once accepted, participants may apply for a partial scholarship.")
    candidate = extract_candidate(page, PROFILE, as_of=AS_OF)
    assert candidate.funding_available and candidate.funding_type == ["partial scholarship"]
    assert candidate.funding_evidence and candidate.funding_evidence in page.text
    assert "need" not in candidate.funding_scope
    assert "$4,700" in candidate.fee_evidence and "$6,200" in candidate.fee_evidence
    assert candidate.fee_evidence in page.text


def test_storm_repeated_prices_do_not_fix_the_cohort_or_exchange_rate():
    url = "https://ncas.ac.uk/study-with-us/summer-training-in-observation-research-and-modelling/"
    page = _page(url, "STORM",
                 "Summer Training in Observation, Research and Modelling (STORM). Dates 17-28 May 2028. "
                 "Application deadline 31 January 2028. Full Price: £1694 Educational Price: £1460. "
                 "Cancellation fee £50. Course overview. In person in Cumbria.")
    candidate = extract_candidate(page, PROFILE, as_of=AS_OF)
    assert candidate.start_date.year == 2028
    assert "2027" not in candidate.title
    assert candidate.fee_eur == 1863.4
    assert candidate.fee_evidence in page.text and "£1694" in candidate.fee_evidence
    assert "£50" not in candidate.fee


def test_aalto_does_not_invent_travel_support_or_extra_salary_details():
    page = _page("https://www.aalto.fi/en/international-summer-research-programme",
                 "Aalto University International Summer Research Programme 2027",
                 "Aalto University International Summer Research Programme 2027. Applications January 7–31, 2027. "
                 "Duration: 12 weeks June - August. Work in a research group as a research assistant. "
                 "Salary 2000 EUR/month.")
    candidate = extract_candidate(page, PROFILE, as_of=AS_OF)
    assert candidate.funding_type == ["salary"]
    for value in (candidate.funding_evidence, candidate.duration_evidence, candidate.deadline_evidence):
        assert value and value in page.text


def _hzdr_pages():
    title = "HZDR Summer Student Program 2027"
    root = _page("https://www.hzdr.de/db/Cms?pNid=2519", title,
                 title + ". Every summer, for eight weeks between July and September, "
                 "the HZDR welcomes students to join our research teams. Application information.")
    root.source.programme_key = "hzdr-summer-student"
    root.source.evidence_urls = {"application": "https://www.hzdr.de/db/Cms?pNid=2914",
                                 "support": "https://www.hzdr.de/db/Cms?pNid=2527"}
    app = replace(root, url=root.source.evidence_urls["application"], title="How to apply", html="",
                  text="The application period starts 2 November 2026 and ends on 24 January 2027.")
    support = replace(root, url=root.source.evidence_urls["support"], title="Support", html="",
                      text="Summer Student Program 2027. " + SALARY)
    return root, app, support


@pytest.mark.parametrize(("heading", "body"), [
    ("Support for 2025", "Summer Student Program 2025. " + SALARY),
    ("Support", "Summer Student Program 2025. " + SALARY + " Apply in 2027."),
    ("Support", SALARY + " © 2027"),
    ("Support", "Summer Student Program 2027. No longer provided: " + SALARY),
    ("Support", "Summer Student Program 2027. " + SALARY + " will not be provided."),
    ("Support", "Summer Student Program 2027. Copyright 2027. " + SALARY),
])
def test_registered_salary_still_needs_this_edition_and_a_positive_offer(heading, body):
    root, app, support = _hzdr_pages()
    support = replace(support, title=heading, text=body)
    candidate, = extract_with_programme_evidence([root, app, support], PROFILE)
    assert candidate.funding_available is None
    assert not candidate.funding_evidence
    assert support.url not in candidate.evidence_sources.values()
    assert candidate.deadline == date(2027, 1, 24)


def test_hzdr_changed_application_period_must_be_read_from_source():
    root, app, support = _hzdr_pages()
    app = replace(app, text="The application period starts 7 December 2026 and ends on 29 January 2027.")
    candidate, = extract_with_programme_evidence([root, app, support], PROFILE)
    assert (candidate.application_opens, candidate.deadline) == (date(2026, 12, 7), date(2027, 1, 29))
    assert candidate.opening_evidence in app.text
    assert candidate.funding_evidence in support.text
    assert candidate.duration_evidence in root.text
    assert candidate.evidence_sources["application_opens"] == app.url


@pytest.mark.parametrize("period", [
    "The application period starts 2 November 2027 and ends on 24 January 2028.",
    "The application period starts 2 November 2027 and ends on 24 January 2027.",
    "The application period starts 2 November 2026 and ends on 31 February 2027.",
    "2025 Summer Student Program. The application period starts 2 November 2026 and ends on 24 January 2027.",
])
def test_hzdr_application_period_rejects_invalid_or_ambiguous_dates(period):
    root, app, _ = _hzdr_pages()
    candidate, = extract_with_programme_evidence([root, replace(app, text=period)], PROFILE)
    assert candidate.deadline is None and candidate.application_opens is None
    assert app.url not in candidate.evidence_sources.values()


def test_reused_page_does_not_carry_old_corrections_into_new_edition():
    candidate = sample_candidate(PROFILE)
    candidate.source_url = "https://www.keele.ac.uk/astronomy-summer-school/"
    candidate.start_date = date(2028, 9, 1)
    candidate.funding_available = None
    candidate.fee = "GBP 810"
    apply_overrides([candidate], load_overrides(Path("data/overrides.yml")))
    assert candidate.funding_available is None
    assert candidate.fee == "GBP 810"


def test_identity_selector_cannot_fall_back_to_shared_url():
    candidate = sample_candidate(PROFILE)
    candidate.identity_key = "school:2028"
    candidate.fee = "EUR 500"
    apply_overrides([candidate], [{"identity_key": "school:2027", "url": candidate.source_url,
                                  "fields": {"fee": "EUR 0"}}])
    assert candidate.fee == "EUR 500"


@pytest.mark.parametrize("other", ["?content/2965", "?content/2964#track-b", "?content/2964&source=second"])
def test_override_requires_the_registered_document_even_if_titles_match(other):
    candidate = sample_candidate(PROFILE)
    candidate.source_url = "https://school.example/course?content/2964"
    candidate.fee = "EUR 500"
    rule = {"url": "https://school.example/course" + other, "title": candidate.title,
            "fields": {"fee": "EUR 0"}}
    apply_overrides([candidate], [rule])
    assert candidate.fee == "EUR 500"


def test_edition_identity_allows_repairing_incorrectly_extracted_start():
    candidate = sample_candidate(PROFILE)
    candidate.identity_key = "school:2027"
    candidate.start_date = date(2026, 6, 1)
    apply_overrides([candidate], [{"identity_key": "school:2027", "fields": {"start_date": "2027-06-01"}}])
    assert candidate.start_date == date(2027, 6, 1)


def test_strict_override_file_rejects_unversioned_funding(tmp_path):
    path = tmp_path / "overrides.yml"
    path.write_text("require_edition_scope: true\noverrides:\n"
                    "  - url: https://example.org/school\n    fields:\n      funding_available: true\n",
                    encoding="utf-8")
    with pytest.raises(ValueError, match="edition_year"):
        load_overrides(path)


def test_persistent_corrections_are_scoped_to_one_edition_except_institution_names():
    for rule in load_overrides(Path("data/overrides.yml")):
        fields = set(rule.get("fields", {}))
        if fields - {"organizer", "organizer_zh", "title_zh", "programme_key"}:
            assert rule.get("edition_year") or rule.get("identity_key"), rule.get("url") or rule.get("title_contains")
