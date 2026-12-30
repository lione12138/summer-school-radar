from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.application_requirements import requirements
from research_school_radar.extract import sample_candidate


HOME = "https://school.example.edu/2027"
FAQ = HOME + "/eligibility"
FORM = "https://portal.example.edu/2027/application"


@pytest.fixture
def school():
    return replace(
        sample_candidate({}), source_url=HOME, application_link=FORM, source_layer="1",
        detail_sections=[], eligibility="", evidence_sources={"eligibility": FAQ},
    )


def packet(text, url=FORM, key="application_materials"):
    return {key: {"url": url, "text": text}}


def section(text, url=HOME + "/how-to-apply"):
    return {
        "heading": "Preparing the application", "heading_zh": "申请材料", "text": text,
        "text_zh": "申请说明", "source_url": url,
    }


def test_only_explicit_conditions_and_their_respective_origins(school):
    details = section("Prepare a combined PDF containing a current CV and academic records.")
    row = replace(school, detail_sections=[details], eligibility="Have very good English language skills (level B2/C1).")
    notes = requirements(row, packet("Please upload two confidential letters of recommendation."), FAQ)
    assert [(n["key"], n["url"]) for n in notes] == [
        ("english", FAQ), ("documents", details["source_url"]), ("references", FORM),
    ]
    assert "B2/C1" in notes[0]["en"] and "B2/C1" in notes[0]["zh"]
    assert "一个 PDF" in notes[1]["zh"]
    assert notes[2]["zh"] == "2 封推荐信"


def test_nonmandatory_proof_and_mandatory_materials_stay_distinct(school):
    row = replace(school, eligibility=(
        "A statement of purposes (mandatory to the evaluation for admission). "
        "Evidence of B2 (or higher) level of English (highly recommended)."
    ))
    english, documents = requirements(row, {}, FAQ)
    assert "recommended" in english["en"] and "建议" in english["zh"]
    assert "B2 或以上" in english["zh"]
    assert documents["zh"] == "申请目的陈述"


@pytest.mark.parametrize(("text", "label"), [
    ("Taught in English.", "英语授课"),
    ("The language of instruction is English.", "英语授课"),
    ("All discussions are held in English.", "讨论使用英语"),
    ("Students must have a strong command of English.", "需具备英语沟通能力"),
    ("Applicants may be asked to demonstrate English skills in a telephone interview.", "可能通过电话面试评估英语能力"),
])
def test_no_test_scores_inferred_from_english(text, label, school):
    note, = requirements(replace(school, eligibility=text), {}, FAQ)
    assert note["zh"] == label
    assert "TOEFL" not in note["en"] and "IELTS" not in note["en"]


def test_contact_details_are_not_a_letter_request(school):
    row = replace(school, detail_sections=[section(
        "Enter a motivation statement of up to 1,000 characters. "
        "Obtain your referee’s consent before providing contact details."
    )])
    documents, references = requirements(row, {}, FAQ)
    assert "1,000 字符" in documents["zh"]
    assert "同意" in references["zh"] and "推荐信" not in references["zh"]
    contacts, = requirements(school, packet("Provide contact details for two referees."), FAQ)
    assert contacts["zh"] == "2 位推荐人的联系方式"


def test_counts_and_limits_apply_to_the_named_document(school):
    docs, refs = requirements(school, packet(
        "Apply with a CV, at least three recommendations and two one-page statements."
    ), FAQ)
    assert "2 份陈述（每份 1 页）" in docs["zh"]
    assert "At least 3 recommendations" == refs["en"]
    assert "至少 3 份推荐意见" == refs["zh"]
    docs, = requirements(school, packet(
        "Submit a statement of up to 300 words, a 3–5 minute video, a CV of up to two pages and tutorial preferences."
    ), FAQ)
    assert "陈述（不超过 300 词）" in docs["zh"] and "3–5 分钟视频" in docs["zh"]
    assert "简历（不超过 2 页）" in docs["zh"]


def test_deadline_can_name_materials_with_no_reference_count(school):
    result = requirements(school, packet(
        "Applications, unofficial transcripts and letters of recommendation are due electronically by January 22.",
        HOME + "/admissions", "deadline",
    ), FAQ)
    assert [n["zh"] for n in result] == ["非正式成绩单", "推荐信"]
    assert all(n["url"] == HOME + "/admissions" for n in result)


@pytest.mark.parametrize("text", [
    "No letters of recommendation are required.",
    "A CV is optional.",
    "Submit a CV if requesting financial aid.",
    "Submit a CV or a personal statement.",
    "Provide up to two reference letters.",
    "You may upload a motivation letter.",
    "Letters of recommendation are required after admission.",
    "We provide advice to applicants on how to resume studies.",
    "Travel recommendation for applicants. Provide proof of fee status.",
    "Applicants must have English or German language skills.",
    "Evidence of English proficiency is not required.",
    "Interviews will be conducted in English.",
    "You can improve your English skills here.",
    "We offer English language courses for all participants.",
    "Create an account on the portal to submit your application.",
    "Skip to main content. Submit your CV.",
])
def test_no_inferences_from_negations_or_unrelated_text(text, school):
    assert not requirements(school, packet(text), FAQ)


@pytest.mark.parametrize("url", ["javascript:alert(1)", "", "https://elsewhere.example.edu/course",
                                 "https://name@school.example.edu/", "https://school.example.edu:8443/course"])
def test_invalid_citations_cannot_inherit_a_valid_link(url, school):
    row = replace(school, eligibility="Good English is required.", evidence_sources={"eligibility": url},
                  detail_sections=[section("Upload a statement of purpose.", url)], summary="Please submit a CV.")
    assert not requirements(row, packet("Upload a personal statement.", url), HOME)


def test_ignore_unverified_or_untranslated_sections_and_repeated_items(school):
    row = replace(school, detail_sections=[{**section("Submit a CV."), "text_zh": ""}])
    assert not requirements(row, {}, FAQ)
    docs, = requirements(row, packet("Submit a CV. Upload a CV."), FAQ)
    assert docs["en"] == "CV"


def test_pdf_and_referee_instructions_belong_to_their_individual_items(school):
    docs, refs = requirements(school, packet(
        "Required application materials Personal statement (up to two pages) Curriculum vitae (CV) "
        "Two letters of recommendation submitted directly by your recommenders "
        "Unofficial transcripts combined into one PDF"
    ), FAQ)
    assert docs["en"] == "Personal statement (up to 2 pages) · CV · Unofficial transcripts in one PDF"
    assert docs["zh"] == "个人陈述（不超过 2 页） · 简历 · 非正式成绩单（合并为一个 PDF）"
    assert refs["zh"] == "2 封推荐信，由推荐人直接提交"
    assert docs["url"] == refs["url"] == FORM


def test_joint_submission_cutoff_does_not_imply_direct_referee_upload(school):
    docs, refs = requirements(school, packet(
        "A complete application consists of the online application form, a current unofficial transcript, "
        "and two letters of recommendation, all of which need to be submitted electronically by or before the deadline."
    ), FAQ)
    assert docs["zh"] == "在线申请表 · 最新非正式成绩单"
    assert refs["en"] == "2 recommendation letters submitted online by the application deadline"
    assert "推荐人直接" not in refs["zh"]
    docs, refs = requirements(school, packet(
        "Submit an unofficial transcript and two letters of recommendation."
    ), FAQ)
    assert docs["zh"] == "非正式成绩单" and refs["zh"] == "2 封推荐信"


def test_form_and_ranked_choices_do_not_replace_other_documents(school):
    doc, = requirements(school, packet(
        "Submit completed application form, including uploading the personal statement and transcripts, "
        "by January 25, 2027."
    ), FAQ)
    assert doc["en"] == "Completed application form · Personal statement · Transcript"
    doc, = requirements(school, packet(
        "Rank three research areas and enter a motivation statement of up to 1,000 characters."
    ), FAQ)
    assert doc["zh"] == "按意向排列 3 个研究方向 · 动机陈述（不超过 1,000 字符）"
    assert not requirements(school, packet("You may rank three research areas and enter a motivation statement."), FAQ)


ABSTRACT = (
    "Please submit an abstract of 500-800 words outlining your research topic, perspective and question(s), "
    "and its relevance to one of the thematic themes of the summer school until March 1st, 2027, "
    "to the Organizing Committee"
)
ELECTRONIC = (
    "Applications, unofficial transcripts and letters of recommendation are due electronically by "
    "8 a.m. (Central Time) Friday, Jan. 22, 2027."
)


def test_research_abstract_keeps_both_bounds_and_its_own_citation(school):
    row = replace(school, deadline=date(2027, 3, 1), deadline_evidence=ABSTRACT)
    doc, = requirements(row, packet(ABSTRACT, HOME, "deadline"), FAQ)
    assert doc["key"] == "documents" and doc["url"] == HOME
    assert "500–800 词" in doc["zh"] and "500–800 words" in doc["en"]
    assert not requirements(row, packet(ABSTRACT, HOME, "eligibility"), FAQ)
    assert not requirements(row, packet(ABSTRACT, FAQ, "deadline"), FAQ)
    assert not requirements(replace(row, deadline=date(2027, 3, 2)), packet(ABSTRACT, HOME, "deadline"), FAQ)
    for quote in (ABSTRACT.replace("500-800", "800-500"), ABSTRACT + " if applying for aid.",
                  ABSTRACT.replace("Please submit", "You may submit")):
        assert not requirements(replace(row, deadline_evidence=quote), packet(quote, HOME, "deadline"), FAQ)


@pytest.mark.parametrize(("clock", "translated"), [
    ("8 a.m.", "08:00"), ("12 a.m.", "00:00"), ("12 p.m.", "12:00"), ("8 p.m.", "20:00"),
])
def test_time_and_zone_apply_to_both_pieces_of_the_same_joint_deadline(school, clock, translated):
    quote = ELECTRONIC.replace("8 a.m.", clock)
    row = replace(school, deadline=date(2027, 1, 22), deadline_evidence=quote)
    docs, refs = requirements(row, packet(quote, HOME, "deadline"), FAQ)
    assert "非正式成绩单" in docs["zh"] and refs["zh"].startswith("推荐信")
    for note in (docs, refs):
        assert clock + " Central Time" in note["en"] and "中部时间" in note["zh"]
        assert translated in note["zh"] and note["url"] == HOME


def test_ambiguous_dates_and_clocks_do_not_add_a_cutoff_to_the_checklist(school):
    row = replace(school, deadline=date(2027, 1, 22))
    for quote in (ELECTRONIC.replace("Friday", "Sunday"), ELECTRONIC.replace("22", "21"),
                  ELECTRONIC.replace("a.m.", "a.m. or 9 p.m."), ELECTRONIC + " Separate deadline for letters."):
        notes = requirements(replace(row, deadline_evidence=quote), packet(quote, HOME, "deadline"), FAQ)
        assert all("Central Time" not in note["en"] for note in notes)


def test_registered_materials_veto_prevents_partial_fallback_and_reassigned_citation(school):
    cutoff = "The application deadline for the 2027 program is February 4, 2027."
    quote = (cutoff + " Applications must be submitted by 11:59 pm EST on February 4, "
             "but recommenders may submit their letters through February 9.")
    row = replace(school, programme_key="current", deadline=date(2027, 2, 4), deadline_evidence=cutoff,
                  start_date=date(2027, 5, 1), evidence_sources={"application_materials": HOME},
                  evidence_excerpts={"application_materials": quote})
    ref, = requirements(row, packet(quote, HOME), FAQ)
    assert ref["key"] == "references" and "2 月 9 日" in ref["zh"] and "2 月 4 日" in ref["zh"]
    assert not requirements(row, packet(quote, FAQ), FAQ)
    changed = quote + " Submit your CV."
    row = replace(row, evidence_excerpts={"application_materials": changed})
    assert not requirements(row, packet(changed, HOME), FAQ)
