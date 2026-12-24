"""Regression cases for field coverage, exact quotations and advisory follow-up."""
import pytest

from research_school_radar.ai_followup import FollowUpCollection, build_follow_up_chunks
from research_school_radar.evidence_snippets import build_evidence_snippets
from research_school_radar.semantic import SemanticChunk

BASE = "https://school.example.edu/summer-2027/"


def _chunk(text, suffix="", index=0, score=0.9):
    return SemanticChunk(BASE + suffix, "Training", "School", index, text, score)


@pytest.mark.parametrize(("field", "text"), [
    ("date", "Course dates: 2–8 July 2027."),
    ("date", "5 April 2027 – 9 April 2027"),
    ("date", "2027年6月14日至25日"),
    ("deadline", "Application deadline: January 17, 2027."),
    ("deadline", "Applications close Jan. 17, 2027."),
    ("deadline", "Applications close 17 Jan. 2027."),
    ("deadline", "申请截止日期为2027年1月15日。"),
    ("deadline", "応募締切：2027年1月15日"),
    ("deadline", "신청 마감: 2027년 1월 15일."),
    ("deadline", "Date limite de candidature : 15 janvier 2027."),
    ("deadline", "Bewerbungsfrist: 15. Januar 2027."),
    ("deadline", "Fecha límite: 15 de enero de 2027."),
    ("deadline", "Prazo de inscrição: 01/03/2027."),
    ("deadline", "Scadenza candidature: 15 gennaio 2027."),
    ("deadline", "Aanmelddeadline: 15 januari 2027."),
    ("deadline", "Срок подачи заявок: 15 января 2027."),
    ("fee", "Fee: EUR 150."),
    ("fee", "Registration is free."),
    ("fee", "Tuition: Free"),
    ("fee", "Frais d’inscription : 150 €."),
    ("fee", "注册费：免费。"),
    ("fee", "参加費：15,000円"),
    ("funding", "Financial support is available to selected applicants."),
    ("funding", "No scholarships available."),
    ("funding", "Travel expenses are reimbursed."),
    ("funding", "提供差旅资助。"),
    ("application", "Apply online."),
    ("location", "Location: Tokyo"),
    ("eligibility", "PhD students only."),
])
def test_strong_short_evidence_has_its_own_field(field, text):
    from research_school_radar.evidence_snippets import strong_signals
    assert field in strong_signals(text)
    [snippet] = build_evidence_snippets([_chunk(text)])
    assert snippet["text"] == text and field in snippet["signals"]


@pytest.mark.parametrize("text", [
    "From A to B.", "To top", "Fees", "Online", "Read more", "Register", "Funding", "Application",
    "Scholarships", "Students", "Host institution", "Visit our site to see the latest research.", "Free newsletter",
])
def test_no_navigation_or_generic_word_counts_as_concrete_evidence(text):
    from research_school_radar.evidence_snippets import strong_signals
    assert not strong_signals(text)
    assert not build_evidence_snippets([_chunk(text)])


def test_keep_adjacent_funding_condition_and_its_original_url():
    text = "Travel grants are available. Only doctoral students from Thailand are eligible."
    [snippet] = build_evidence_snippets([_chunk(text, "funding")], max_snippets=1)
    assert snippet["text"] == text and snippet["page_url"] == BASE + "funding"


def test_registration_deadline_is_not_a_teaching_window():
    from research_school_radar.evidence_snippets import strong_signals
    assert strong_signals("Registration deadline: 2027-01-15.") == {"deadline"}
    assert not strong_signals("PhD School 2027")


@pytest.mark.parametrize("text", [
    "Registration is free for residents. All others pay EUR 700.",
    "本次课程提供资助。仅限博士生申请。",
])
def test_conditional_fee_keeps_every_applicable_tier(text):
    [item] = build_evidence_snippets([_chunk(text)], max_snippets=1)
    assert item["text"] == text


def test_keep_negative_answer_with_funding_question():
    text = "Are scholarships available? No, we cannot fund travel."
    [snippet] = build_evidence_snippets([_chunk(text)], max_snippets=1)
    assert snippet["text"] == text


def test_repeated_charges_do_not_crowd_out_other_fields_or_provenance():
    fees = " ".join(f"Course fee for group {n}: EUR {150+n}." for n in range(30))
    support = "Financial support is limited to doctoral students."
    dates = "Course dates: 2–8 July 2027."
    snippets = build_evidence_snippets([_chunk(fees), _chunk(support, "funding"), _chunk(dates, "dates")])
    assert len(snippets) == 20
    assert {support, dates} <= {snippet["text"] for snippet in snippets}
    assert all(len(s["text"]) <= 450 for s in snippets)


def test_identical_words_on_different_pages_are_distinct_citations():
    text = "The registration fee is EUR 350."
    snippets = build_evidence_snippets([_chunk(text), _chunk(text, index=1), _chunk(text, "fees")])
    assert [s["page_url"] for s in snippets] == [BASE, BASE + "fees"]


def test_long_paragraph_does_not_drop_its_trailing_evidence():
    statement = "Registration fee: USD 780."
    text = "Overview. " + "Introductory information " * 45 + statement
    snippets = build_evidence_snippets([_chunk(text)])
    assert any(statement in s["text"] for s in snippets)
    assert all(s["text"] in text and len(s["text"]) <= 450 for s in snippets)


@pytest.mark.parametrize("price", ["1500", "150.50", "150,500"])
def test_evidence_window_cannot_turn_a_larger_charge_into_eur_150(price):
    text = "A" * 437 + f" Fee: EUR {price} per attendee."
    snippets = build_evidence_snippets([_chunk(text)])
    assert any("EUR " + price in s["text"] for s in snippets)
    assert all(not s["text"].endswith("EUR 150") for s in snippets)


def test_followup_uses_slots_for_missing_fields_before_more_of_the_same():
    from types import SimpleNamespace
    pages = [SimpleNamespace(url=BASE + suffix, stale_if_error=False) for suffix in ("fees", "dates")]
    related = [_chunk("Course fee: EUR 120.", "fees"), _chunk("Course fee: EUR 260.", "fees", 1),
               _chunk("Application deadline: 21 January 2027.", "dates", score=0.65)]
    collection = FollowUpCollection(pages_by_parent={BASE: pages},
                                    missing_fields_by_parent={BASE: ["fee", "application_deadline"]})
    chunks = build_follow_up_chunks([_chunk("Our summer school.")], related, collection,
                                    max_followup_chunks_per_opportunity=2)
    assert len(chunks) == 3
    assert {s["page_url"] for s in build_evidence_snippets(chunks)} == {BASE + "fees", BASE + "dates"}


def test_stale_or_unrelated_followup_cannot_fill_a_slot():
    from types import SimpleNamespace
    pages = [SimpleNamespace(url=BASE + "fees", stale_if_error=True)]
    collection = FollowUpCollection(pages_by_parent={BASE: pages}, missing_fields_by_parent={BASE: ["fee"]})
    followups = [_chunk("Fee: EUR 150.", "fees"), _chunk("Fee: EUR 100.", "other-school/fees")]
    assert not build_follow_up_chunks([_chunk("Call.")], followups, collection,
                                      max_followup_chunks_per_opportunity=2)
