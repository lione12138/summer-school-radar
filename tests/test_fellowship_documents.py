from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.candidate_io import candidate_from_mapping, candidate_to_dict
from research_school_radar.evidence import evidence_url
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import fee_options, financial_terms
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.programme_sessions import duration_bounds_fields, programme_duration_label
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet, deterministic_record_issues
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space, load_yaml


TODAY = date(2026, 12, 29)
PROFILE = load_yaml(Path("config/profile.yaml"))
BASE = "https://www.coast.example.edu/fellowship/"
GUIDE = BASE + "admissions/"
FAQ = BASE + "faq/"
NAME = "Summer Student Fellowship"
HOST = "Coastal Research Institute"
BANNER = "The application for Summer 2027 is now open! Apply by February 1."
HOME = f"""<p>{BANNER}</p>
A research project is at the heart of the Summer Student Fellowship program.
All Fellows work on a project selected in collaboration with their sponsor(s) for one summer.
Project topics include ocean sciences and marine engineering. Fellowship recipients conduct original research.
<h3>Here is what some past fellows had to say:</h3>In 2021 the programme was remote."""
ADMISSIONS = f"""{BANNER}
Summer Student Fellowships are awarded to undergraduate students completing their junior year.
Students who will graduate before the fellowship begins are not eligible to apply.
Students must be interested in the ocean sciences.
<h3>Requirements</h3>Completed applications must be submitted by 11:59pm EST, February 1 .
<a href="https://apply.coast.example.edu/apply/">Summer Student Fellowship on-line application platform</a>"""
DETAILS = """Q. When is the application deadline? February 1, 2027 (11:59 PM EST).
Q. When does the program start? The start and end dates are flexible, however students should arrive in
Bay City between late May and June, depending on their availability and that of their advisor.
Q. How long is the program? The program duration is a minimum of 10 weeks and a maximum of 12 weeks.
Q. Do I get a stipend? Yes, Summer Student Fellowship awards provide a weekly stipend for the ten- to
twelve-week program. The stipend for the summer of 2027 is $710 per week.
A travel allowance of up to $650 is also provided.
Q. Is housing available? Institution housing is provided for all Fellowship recipients."""


def _page(source, title, html):
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return Page(source.url, title, text, html, source, TODAY)


def _pages(home=HOME, guide=ADMISSIONS, details=DETAILS):
    source = Source(f"{HOST} {NAME}", BASE, "1", "North America", "research_training_provider",
                    health_id="coast", programme_key="coast", follow_links=False,
                    evidence_urls={"application": GUIDE, "programme": FAQ})
    links = f'<a href="{BASE}">{NAME}</a><a href="{GUIDE}">Admissions</a><a href="{FAQ}">FAQs</a>'
    pages = []
    for url, label, body in ((BASE, NAME, home), (GUIDE, "Admissions", guide), (FAQ, "FAQs", details)):
        owner = source if url == BASE else replace(source, url=url, registry_id=BASE, health_id="",
                                                   notes=f"Linked from {BASE}", follow_links=True)
        pages.append(_page(owner, f"{label} | {HOST}", f"{links}<h1>{label}</h1><article>{body}</article>"))
    return pages


def test_flexible_fellowship_retains_real_field_origins_and_bounds():
    pages = _pages()
    with evaluation_date(TODAY):
        row, = extract_with_programme_evidence(pages, PROFILE)
        row = apply_hard_filters(candidate_from_mapping(candidate_to_dict(row)), PROFILE)
        assert public_tier(row) == "funded" and row.identity_key == "coast:2027"
        assert row.start_date is row.end_date is None and row.location == "Bay City"
        assert row.duration_days == 70 and programme_duration_label(row) == "10–12 weeks"
        assert duration_bounds_fields(row) == {"duration_min_days": 70, "duration_max_days": 84}
        assert row.deadline == date(2027, 2, 1) and row.application_link == GUIDE
        assert row.eligibility.endswith("interested in the ocean sciences.")
        assert not deterministic_record_issues(row)
        assert "$710 weekly" in row.financial_summary and "交通补助最高 $650" in financial_summary_zh(row)
        assert financial_terms(row).accommodation == "covered" and financial_terms(row).meals == "unknown"
        assert financial_terms(row).travel_support == "offered"
        packet = build_evidence_packet(row, pages, None, RecordAuditConfig())
        for field in ("duration_evidence", "deadline_evidence", "funding_evidence", "mode_evidence", "eligibility"):
            url = GUIDE if field == "eligibility" else FAQ
            assert evidence_url(row, field) == url
            assert any(x["source_url"] == url and getattr(row, field) in x["text"] for x in packet)
    with evaluation_date(date(2027, 2, 2)):
        row, = extract_with_programme_evidence(pages, PROFILE)
        assert not public_tier(apply_hard_filters(row, PROFILE))


@pytest.mark.parametrize("index,old,new", [
    (1, "February 1", "February 2"), (0, "Summer 2027", "Summer 2028"),
    (1, "apply.coast.example.edu", "apply.other.example.edu"), (1, "href=\"https://apply.", "disabled href=\"https://apply."),
    (2, "of 2027", "of 2026"), (2, "12 weeks", "14 weeks"), (2, "12 weeks", "6 weeks"),
    (2, "a minimum", "an estimated minimum"), (2, "arrive in", "work remotely in"),
    (2, "is provided", "is not provided"), (2, "for all", "for some"),
    (2, "Summer Student Fellowship awards", "Graduate Fellowship awards"),
    (2, "Do I get a stipend", "Subject to funding. Do I get a stipend"),
    (2, "Admissions</a>", "Old Guide</a>"), (1, "FAQs</a>", "Old FAQ</a>"),
    (0, "All Fellows", "Some Fellows"), (1, "now open", "closed"),
    (0, "<article>", "<article>Fee: $250. "), (2, "<article>", "<article>Applications closed. "),
    (2, "<article>", "<article>Application deadline: March 2, 2027. "),
    (1, "EST, February 1", "EST, January 20"), (1, "11:59pm", "4:00pm"),
    (1, "EST,", "PST,"), (1, "<article>", "<section>Applications closed for 2027.</section><article>"),
    (0, "</article>", "<p>Applications closed.</p></article>"),
])
def test_do_not_cross_join_unverified_calls(index, old, new):
    pages = _pages()
    p = pages[index]
    assert old in p.html
    pages[index] = _page(p.source, p.title, p.html.replace(old, new))
    with evaluation_date(TODAY):
        assert not extract_with_programme_evidence(pages, PROFILE)


def test_document_set_is_atomic_and_fresh():
    a, b, c = _pages()
    for bundle in ([a, b], [a, b, c, c], [a, b, replace(c, stale_if_error=True)],
                   [a, replace(b, source=replace(b.source, registry_id=FAQ)), c]):
        with evaluation_date(TODAY):
            assert not extract_with_programme_evidence(bundle, PROFILE)


def test_application_charge_is_added_once_and_never_a_separate_rate():
    price, = fee_options("Course fee 600 EUR + application fee of 25 EUR")
    assert price.currency == "EUR" and price.amount == 625
    assert len(fee_options("600 EUR regular / 25 EUR discounted")) == 2
