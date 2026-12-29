from dataclasses import replace
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
import pytest

from research_school_radar.evidence import evidence_url
from research_school_radar.filter import apply_hard_filters
from research_school_radar.financial_normalization import financial_terms
from research_school_radar.localization import financial_summary_zh
from research_school_radar.models import Page, Source
from research_school_radar.programme_evidence import extract_with_programme_evidence
from research_school_radar.publication import public_tier
from research_school_radar.record_audit import RecordAuditConfig, build_evidence_packet
from research_school_radar.run_date import evaluation_date
from research_school_radar.utils import clean_space, load_yaml

DAY = date(2026, 12, 29)
PROFILE = load_yaml(Path("config/profile.yaml"))
ROOT = "https://fellows.example.edu/"
HOME = """<title>Summer Undergraduate Research Fellow | Example University</title>
<main><h2>Summer Undergraduate Research Fellowship (SURF)</h2>
<p>The SURF program is located on EU’s West Campus, in the center of the city.</p>
<h3>Program Dates</h3><p>The SURF program runs for 10 weeks, starting on Tuesday, June 1, 2027
and ending on Friday, August 6, 2027.</p>
<h3>SURF Program Description</h3>
<p>Students will work on independent research projects in the laboratories of their faculty mentors.
SURF participants will receive compensation of $5,000 for the 10 week period.
The SURF program will pay for travel to/from EU at the beginning/end of the summer.</p>
<h3>The 2027 Application Cycle is OPEN! Applicants can expect to hear by email by April 15, 2027.</h3>
<a href="/apply/">Apply</a></main>"""
GUIDE = """<title>Apply | Summer Undergraduate Research Fellow | Example University</title>
<main><h2>2027 SURF Application</h2>Eligibility Requirements
<ul><li>Sophomores or juniors majoring in chemistry.</li>
<li>GPA of 3.2 or higher on a 4.0 scale.</li>
<li>Students must be available for the full 10 weeks of the program.</li>
<li>The program is open to all US Citizens and Permanent Residents.</li></ul>
<a href="https://forms.example.edu/submit">Application form</a>
<ul><li>Submit completed application form, including uploading the personal statement and transcripts,
by January 25, 2027.</li>
<li>Request that your letters of references are e-mailed to research@example.edu by January 25, 2027.</li></ul>
<h2>Notification</h2>All efforts will be made to notify applicants no later than April 15, 2027.</main>"""


def pages(home=HOME, name="Example University Pharmacy Summer Undergraduate Research Fellowship", **guides):
    guides = guides or {"application": ("apply/", GUIDE)}
    roles = {role: ROOT + path for role, (path, _) in guides.items()}
    source = Source(name, ROOT, "1", "North America", "research_training_provider",
                    programme_key="fellows", health_id="fellows", follow_links=False, evidence_urls=roles)
    result = []
    for path, html in [("", home), *guides.values()]:
        soup = BeautifulSoup(html, "html.parser")
        owner = replace(source, url=ROOT + path, registry_id=ROOT) if path else source
        result.append(Page(owner.url, soup.title.get_text(), clean_space(soup.get_text(" ")), html, owner, DAY))
    return result


def scan(group, day=DAY):
    with evaluation_date(day):
        return [apply_hard_filters(row, PROFILE) for row in extract_with_programme_evidence(group, PROFILE)]


def test_registered_guide_supplies_the_submission_deadline_not_the_notification_day():
    group = pages()
    row, = scan(group)
    assert row.identity_key == "fellows:2027" and row.duration_days == 67
    assert row.application_link == group[1].url and row.deadline == date(2027, 1, 25)
    assert row.location == "EU’s West Campus" and row.organizer == "Example University"
    assert "Permanent Residents" in row.eligibility and "3.2" in row.eligibility
    assert evidence_url(row, "eligibility") == evidence_url(row, "deadline") == group[1].url
    assert evidence_url(row, "funding") == ROOT
    assert public_tier(row) == "funded"
    assert not public_tier(scan(group, date(2027, 1, 26))[0])


def test_placement_compensation_does_not_establish_residence_support():
    row, = scan(pages())
    assert "$5,000" in row.financial_summary and "往返" in financial_summary_zh(row)
    terms = financial_terms(row)
    assert terms.accommodation == terms.meals == "unknown" and terms.travel_support == "covered"


def test_mentored_project_keeps_the_subject_and_participant_activities_from_its_paragraph():
    intro = "SURF program is for undergraduate students interested in biomedical research."
    activity = "Students present their projects at a symposium."
    group = pages(HOME.replace("Students will", f"{intro} Students will")
                  .replace("SURF participants", f"{activity} SURF participants"))
    row, = scan(group)
    assert row.summary.startswith(intro) and row.summary.endswith(activity)
    assert row.summary in group[0].text and "biomedical research" in row.topic_keywords


@pytest.mark.parametrize("old,new", [
    ("Tuesday", "Friday"), ("10 weeks, starting", "9 weeks, starting"),
    ("2027 SURF Application", "2026 SURF Application"), ("EU’s West Campus", "Other Campus"),
    ("form, including", "form for housing, including"), ("Application form", "Financial aid form"),
    ("Submit completed", "Priority deadline. Submit completed"), ("January 25", "August 25"),
    ("research@example.edu by January 25", "research@example.edu by January 24"),
    ("2027 Application Cycle is OPEN", "2027 Application Cycle is closed"),
    ("will work on", "may work on"), ("will pay for travel", "may pay for travel"),
    ("Notification", "Application portal closes January 7, 2027. Notification"),
    ("Notification", "Application deadline January 7, 2027. Notification"),
    ("2027 SURF Application", "2027 SURF Application for 2026 only"),
    ("Program Dates", "Program Dates. Students are now required to pay their own lodging."),
    ("January 25, 2027", "January 25, 2026"),
    ("Notification", "Applicants must pay for travel. Notification"),
    ("Notification", "The program is remote. Notification"),
    ("$5,000", "$5,000 or $2,000"), ("program runs", "program no longer runs"),
    ('href="/apply/"', 'href="/other/"'), ("Citizens", "Citizens only. Priority application deadline is January 1, 2027. US Citizens"),
])
def test_incomplete_or_conflicting_guides_do_not_establish_a_call(old, new):
    assert old in HOME + GUIDE
    assert not scan(pages(HOME.replace(old, new), application=("apply/", GUIDE.replace(old, new))))


def accordion(index, question, reply):
    return f"""<div><button id="q{index}" aria-expanded="false">Q: {question}</button>
    <div role="region" aria-labelledby="q{index}" data-state="closed">
    <div aria-hidden="true" inert>A: {reply}</div></div></div>"""


FAQ = (
    accordion(1, "When is the program scheduled?",
              "The program will begin on Sunday, May 30, 2027, when participants move into their housing, "
              "and end on Friday, August 6, 2027.")
    + accordion(2, "What are the eligibility requirements for the program?",
                "To be eligible for consideration for SRIP, an applicant must: Be an undergraduate college student "
                "Be a U.S. citizen or hold a permanent resident visa Submit supporting materials by the application deadline")
    + accordion(3, "What type of support is available to participants?",
                "Financial support is provided to participants as a stipend or wage in the amount of $5,700 "
                "(pre-tax dollars) for research work during the 10-week experience. In addition, housing is "
                "provided at no cost to the participant. We also arrange the most economical roundtrip travel to the program.")
    + accordion(4, "Is Health Insurance required to participate in the program?",
                "Yes, all participants in laboratory research must have health insurance.")
    + accordion(5, "I am an international student abroad. Am I eligible to apply for your program?",
                "The majority of positions require permanent residence. There are a limited number of positions "
                "for which international students can be considered.")
    + accordion(6, "I have graduated from college recently. Am I still eligible to apply?",
                "Recent degree recipients are eligible.")
)
CALL = """The School offers a ten-week research internship to qualified undergraduates.
<a href="about/">About</a><a href="faq/">FAQ</a><a href="apply/">How To Apply</a>
SRIP Application Applications are now open for Summer 2027, with a deadline of February 1, 2027.
<a href="https://apply.example.edu/form">Apply to SRIP</a>"""
ABOUT = """Join us for the Summer Research Internship Program (SRIP) at the University of Lakes School of Medicine
for a ten-week research experience. SRIP Offers
An immersive, ten-week, hands-on research experience investigating problems under the guidance of a faculty member.
Housing on UL Grounds, within easy walking distance to the research facilities and the Health System.
Roundtrip travel to Lakeside. Be an undergraduate college student Be a U.S. citizen or hold a permanent resident visa"""
APPLY = """Completed <a href="https://apply.example.edu/form">online application</a> by February 1st, 11:59 PM deadline
Two letters of recommendation from faculty or advisors (due 7 days after the application deadline)"""


def internship(call=CALL, about=ABOUT, faq=FAQ, guide=APPLY):
    programme = "Summer Research Internship Program"

    def document(title, text):
        return f"<title>{title}</title><main><h1>{title}</h1><h2>{programme}</h2>{text}</main>"

    return pages(document(programme, call), "University of Lakes Biomedical Sciences " + programme,
                 application=("apply", document("How To Apply", guide)), programme=("about", document("About", about)),
                 support=("faq", document("FAQ", faq)))


def test_registered_faq_keeps_residency_exceptions_and_answers_in_their_own_evidence():
    group = internship()
    row, = scan(group)
    assert row.duration_days == 69 and row.deadline == date(2027, 2, 1)
    assert row.location == "Lakeside" and row.application_link == ROOT + "apply"
    assert row.identity_key == "fellows:2027" and public_tier(row) in {"funded", "competitive"}
    assert "税前" in financial_summary_zh(row) and "$5,700" in row.financial_summary
    assert evidence_url(row, "funding") == evidence_url(row, "duration") == ROOT + "faq"
    packet = build_evidence_packet(row, group, None, RecordAuditConfig())
    assert all(s["text"] in next(p.text for p in group if p.url == s["source_url"]) for s in packet)
    assert any(s["text"] == row.summary and s["source_url"] == ROOT + "about" for s in packet)
    assert sum(s["text"] == row.mode_evidence for s in packet) == 1
    for item in ("permanent resident", "limited number", "health insurance", "Recent degree recipients"):
        assert item in row.eligibility
        assert any(item in s["text"] and s["source_url"] == ROOT + "faq" for s in packet)


@pytest.mark.parametrize("section,old,new", [
    ("faq", "May 30", "May 31"),
    ("faq", "Friday, August 6", "Friday, August 20"),
    ("faq", "when participants move", "when some participants may move"),
    ("faq", "10-week", "9-week"),
    ("faq", "is provided at no cost", "may be provided at no cost"),
    ("faq", 'aria-labelledby="q1"', 'aria-labelledby="q3"'),
    ("faq", 'id="q1"', 'hidden id="q1"'),
    ("faq", 'id="q3"', 'disabled id="q3"'),
    ("faq", "Recent degree recipients are", "Recent degree recipients are not"),
    ("faq", "limited number", "significant number"),
    ("guide", "11:59 PM", "25:00 PM"),
    ("guide", "February 1st", "February 2nd"),
    ("guide", "online application", "international application"),
    ("guide", "https://apply.example.edu/", "https://other.example.edu/"),
    ("about", "Lakeside", "Lakeside. Housing is not included"),
    ("about", "ten-week research", "nine-week research"),
    ("about", "faculty member", "doctoral student"),
    ("call", "now open", "now closed"),
    ("call", "Summer 2027", "Summer 2026"),
    ("call", 'href="faq/"', 'href="other/"'),
    ("call", "Apply to SRIP", "Apply to SRIP. Applications close on January 1, 2027"),
    ("call", "SRIP Application", "Deadline extended to February 7, 2027. SRIP Application"),
    ("call", "SRIP Application", "Applications are no longer being accepted. SRIP Application"),
    ("call", "SRIP Application", "Applications close on January 10, 2027. SRIP Application"),
])
def test_ambiguous_or_unrelated_placement_pages_stay_out_of_the_directory(section, old, new):
    value = dict(call=CALL, about=ABOUT, faq=FAQ, guide=APPLY)[section]
    assert old in value
    assert not scan(internship(**{section: value.replace(old, new)}))


def test_stale_missing_mislabeled_and_duplicate_answers_never_support_an_application():
    group = internship()
    assert not scan(group[:-1])
    assert not scan(group + [group[-1]])
    for page in group:
        assert not scan([replace(p, stale_if_error=True) if p is page else p for p in group])
    row, = scan(group)
    altered = replace(row, eligibility=row.eligibility + " Anyone can participate.")
    for example in (altered, replace(row, programme_key="other")):
        packet = build_evidence_packet(example, group, None, RecordAuditConfig())
        assert all(item["kind"] != "eligibility_extract" for item in packet)
