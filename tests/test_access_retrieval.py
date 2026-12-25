"""Offline calls can supply leads and exact evidence, never publication authority."""
from datetime import date

import pytest

from research_school_radar.ai_page_filter import llm_page_rejection_reason
from research_school_radar.discovery_filter import filter_discovery_results, resolution_plan
from research_school_radar.eligibility import programme_audience
from research_school_radar.evidence_signals import strong_signals
from research_school_radar.evidence_snippets import build_evidence_snippets
from research_school_radar.extract import extract_candidate
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.programme_scope import cohort_period
from research_school_radar.publication import is_display_candidate
from research_school_radar.retrieval_language import dated_training_call, has_programme_signal
from research_school_radar.search import SearchResult
from research_school_radar.semantic import SemanticChunk

from test_linked_programme import DAY, PROFILE, page


def test_resolution_shares_capacity_and_drops_generic_or_duplicate_names():
    titles = [
        "Summer School dates 2027", "Exchange/International Mobility (Summer School)",
        "Other Field School Opportunities", "Summer School for Students",
        "Atlas Winter School 2027", "Alpine Winter School 2027", "Crystal Winter School 2027",
        "Field School in Prague", "Earth Summer Research Internship 2027",
    ]
    hits = [SearchResult(title, "https://www.google.com/goto?opaque", "private", "site:ac.uk courses")
            for title in titles]
    leads = [SearchResult(f"{name} Winter School 2027", "https://study.eu/course", "", "catalogue")
             for name in ["ATLAS", "Southern", "Central", "West", "North", "Eastern", "Coastal"]]
    catalogue, named = resolution_plan(hits, leads, DAY)
    assert len(catalogue) == len(named) == 4
    assert all("ATLAS" not in q for q in catalogue)
    assert [q.split()[0] for q in named] == ["Atlas", "Alpine", "Crystal", "Earth"]
    assert len(resolution_plan(hits, [], DAY)[1]) == 5
    assert all("opaque" not in q and "private" not in q for q in named)


@pytest.mark.parametrize("body, expected", [
    ("Who can apply? Doctoral researchers in Asia. Applicants must be nominated by their university.",
     "Doctoral researchers in Asia. Applicants must be nominated by their university."),
    ("Eligibility: Ph.D. students and postdoctoral researchers; a nomination is required. "
     "Only students at partner universities may apply. Course fee: €100.",
     "Ph.D. students and postdoctoral researchers; a nomination is required. "
     "Only students at partner universities may apply."),
    ("Winter School Open to PhD candidates worldwide. Funding is available.",
     "Open to PhD candidates worldwide."),
    ("Travel grants. Eligibility: postgraduate students only.", ""),
    ("The university no longer invites applications from doctoral students.", ""),
    ("Eligibility: PhD students. Applicants must have previous experience in data analysis.",
     "PhD students. Applicants must have previous experience in data analysis."),
    ("Only PhD students may apply for funding.", ""),
    ("PhD candidates are not eligible for this scheme.", ""),
    ("Other activities are open to them. PhD course management page.", ""),
    ("The course is open to doctoral students. The course is open to undergraduate students.", ""),
    ("Eligibility: doctoral students " + "from the university " * 34 + "only.", ""),
])
def test_programme_restrictions_are_contiguous_and_separate_from_awards(body, expected):
    assert programme_audience(body) == expected
    assert expected in body


@pytest.mark.parametrize("text, field", [
    ("The course is open to anybody with research experience.", "eligibility"),
    ("Students pay a contribution of €500 towards board and lodging.", "fee"),
    ("The grant will pay for a maximum of two courses.", "funding"),
    ("Applications deadline: 12 th July 2027.", "deadline"),
    ("Application deadline: June 8th, 2027.", "deadline"),
])
def test_short_access_signals(text, field):
    assert field in strong_signals(text)


def test_a_newsletter_in_the_footer_is_not_a_scholarship_offer():
    assert "funding" not in strong_signals("Research scholarships Contact us to receive our weekly updates.")


def test_qualifications_and_roman_numerals_survive_budgeted_splitting():
    requirements = ("Participants should have experience with field sampling. "
                    "They are expected to be familiar with statistical methods.")
    scope = ("Scholarship rules: I. One grant per person; II. Ph.D. students must attend in person; "
             "III. Applicants must be registered in Italy.")
    body = ("Field work " * 39) + requirements + " " + scope
    evidence = build_evidence_snippets([{"page_url": "https://lab.edu", "text": body}])
    assert all(any(q in item["text"] for item in evidence) for q in (requirements, scope))
    assert all(item["text"] in body and len(item["text"]) <= 450 for item in evidence)


def test_new_retrieval_names_require_additional_training_signals():
    assert has_programme_signal("Alpine Summerschool")
    assert has_programme_signal("3rd North School of Data 2027. Application deadline: 31 May.")
    assert has_programme_signal("A 5-day course with instructor-led sessions. Venue: Paris, 2027.")
    assert not has_programme_signal("School of Data 2027. Application deadline: 31 May.")
    assert not has_programme_signal("Host institute 2027. New tuition rates.")
    assert not has_programme_signal("5-day course. Instructor biographies. 2027.")


TRAINING = ("Our instructors will give lectures and hands-on tutorials for graduate students. "
            "Dates: 5-12 June 2027. Application deadline: 23 March 2027.")


def test_unknown_programme_names_can_reach_ranking_with_a_dated_course_and_call():
    title = "Mapping Urban Heat"
    assert not has_programme_signal(title + " " + TRAINING)
    assert dated_training_call(title, TRAINING)
    assert not dated_training_call(title, TRAINING.replace("5-12", "12"))
    assert not dated_training_call(title, TRAINING.split("Application")[0])
    assert not dated_training_call(title, "PhD positions available. " + TRAINING)
    assert not dated_training_call(title, TRAINING.replace("Dates:", " " + ("More news. " * 550) + "Dates:"))
    url = "https://institute.edu/urban"
    blocks = [SemanticChunk(url, title, "", 0, TRAINING, 0.88)]
    assert llm_page_rejection_reason(url, blocks, [], today=DAY) == ""
    assert llm_page_rejection_reason("https://institute.edu/calendar/", blocks, [], today=DAY)


@pytest.mark.parametrize("title", [
    "Urban Climate Conference", "Environmental Symposium", "PhD Positions", "Webinar series",
    "International workshop", "Undergraduate admissions", "Doctoral degree programme",
    "Travel grants for science", "Summer internships", "Jobs", "High-school geography",
])
def test_course_material_in_an_excluded_call_does_not_open_the_rescue_path(title):
    assert not dated_training_call(title, TRAINING)
    url = "https://institute.edu/contact-us"
    blocks = [SemanticChunk(url, title, "", 0, TRAINING, 0.8)]
    assert llm_page_rejection_reason(url, blocks, [], today=DAY)


URL = "https://computing.example.edu.sg/events/training"
TITLE = "Computing Summer Research Internship 2027"
BODY = f"""<h1>{TITLE}</h1>
<p>Application Deadline: 15 <sup>th</sup> January 2027.</p>
<p>Applications are open to students from all countries. Priority will be given to first-time applicants.</p>
<p>Duration and Scholarship: The programme runs for 10 weeks, starting in May.</p>
<p>Selected students receive a scholarship of SGD 500 per week, subject to compliance with programme requirements.</p>
<p>Advisor Allocation: Advisors are assigned to participants.</p>
<p>Students work on research projects under faculty supervision.</p>"""


def test_only_academic_supervised_cohorts_can_supply_a_fixed_duration():
    hit = SearchResult(TITLE, URL, "Application deadline 15 January 2027", "query")
    company = SearchResult(TITLE, "https://company.com/jobs", hit.snippet, hit.query)
    board = SearchResult("Research Fellowship", "https://www.aspirova.org/programme/1", hit.snippet, hit.query)
    assert filter_discovery_results([hit, company, board], today=DAY).accepted == [hit]
    candidate = extract_candidate(page(URL, BODY), PROFILE, as_of=DAY)
    assert candidate.type == "summer_research_programme" and candidate.title == TITLE
    assert candidate.deadline == date(2027, 1, 15)
    assert candidate.duration_days == 70 and candidate.duration_evidence in page(URL, BODY).text
    assert not candidate.start_date and not candidate.end_date and not candidate.location
    assert "all countries" in candidate.eligibility and "Priority" in candidate.eligibility
    assert "SGD 500" in candidate.funding_evidence and "subject to" in candidate.funding_evidence
    assert financial_terms(candidate).support_status == "conditional"
    assert not candidate.discovery_verified and not is_display_candidate(candidate)
    blocks = [SemanticChunk(URL, TITLE, "", 0, "Application deadline: 15 January 2027.", 0.9)]
    assert llm_page_rejection_reason(URL, blocks, [], today=DAY) == "listing_or_generic_page"
    assert llm_page_rejection_reason(URL, blocks, [candidate], today=DAY) == ""
    for missing in ("research projects", "faculty supervision", "Application Deadline", "10 weeks"):
        assert extract_candidate(page(URL, BODY.replace(missing, "")), PROFILE, as_of=DAY) is None
    for text in (BODY.replace("faculty supervision", "Another University Summer Research Programme in July"),
                 BODY + "<p>Students choose their own start dates.</p>",
                 BODY + "<p>Only high-school students may apply.</p>"):
        assert extract_candidate(page(URL, text), PROFILE, as_of=DAY) is None
    assert not cohort_period("The programme runs for 6 weeks or 8 weeks.")
    assert not cohort_period("The programme runs for 6 weeks. The programme lasts 8 weeks.")
