from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.attendance import onsite_evidence
from research_school_radar.extract import extract_candidate
from research_school_radar.models import Page, Source
from research_school_radar.utils import clean_space


DAY = date(2026, 12, 27)
START, END = date(2027, 4, 12), date(2027, 4, 16)
DATES = "12 to 16 April 2027"


def page(text, *, registered=True, html=""):
    source = Source("Department", "https://school.example.edu/course", "1", "Europe", "university",
                    programme_key="department" if registered else "")
    return Page(source.url, "Research Training School", text, html, source, DAY)


def attendance(text, cohort=False, registered=True):
    example = page(f"Research Training School. {DATES}. {text}", registered=registered)
    result = onsite_evidence(example, START, END, DATES, cohort=cohort)
    if result:
        assert result[1] in example.text
    return result


@pytest.mark.parametrize(("description", "place"), [
    (f"A school on transport, held in Granada, Spain, from {DATES}.", "Granada, Spain"),
    (f"Hosted at Example University in Halifax, Nova Scotia, Canada, from {DATES}, the summer school "
     "will include laboratory activities.", "Example University in Halifax, Nova Scotia, Canada"),
    (f"The course will be held at the Research Facility in Transinne, Belgium, from {DATES}.",
     "Transinne, Belgium"),
    (f"We welcome early-career scientists to Marseille from {DATES} at the Luminy Campus.", "Marseille"),
    ("The summer school will be held on campus in Pisa, at a research centre.", "Pisa"),
])
def test_place_is_teaching_evidence(description, place):
    assert attendance(f"{description} Submit the online application form.")[0] == place


@pytest.mark.parametrize("text", [
    "On-campus housing is included and required; twin rooms are assigned.",
    "Full-time, on-campus laboratory research and program activities.",
    "Students will be placed in the lab of a faculty advisor at one of the three partner universities. "
    "They arrange their own transportation to the University.",
])
def test_cohort_evidence_does_not_invent_a_city_or_grant(text):
    assert attendance(text, cohort=True)[0] == ""
    assert not attendance(text, cohort=False)
    assert not attendance(text, cohort=True, registered=False)


@pytest.mark.parametrize("sentence", [
    "Funding may include housing and travel support.",
    "The department is located in Granada, Spain.",
    f"The school will not be held in Granada, Spain, from {DATES}.",
    f"The school held in English, Spanish, from {DATES}.",
    f"An optional school held in Granada, Spain, from {DATES}.",
    "A school held in Granada, Spain, from 12 to 16 April 2026.",
    "Last year the school will be held on campus in Pisa.",
    "On-campus housing is included and required only for teaching staff.",
    "Travel expenses to/from Madrid. Students can arrange their own housing.",
    "The school will be held on campus in Pisa. Remote participation is possible.",
    "The school will be held on campus in Pisa. The first week is virtual.",
    "The school will be held on campus in Pisa. The course will be held on campus in Rome.",
    "The school will be held on campus in Pisa. Participants can work from home.",
    "The school will be held on campus in Pisa. Online participation is available.",
])
def test_unsupported_or_mixed_attendance_is_not_promoted(sentence):
    assert not attendance(sentence, cohort=True)
    assert not attendance(sentence)


def test_room_and_address_must_share_a_single_matching_event_block():
    def assess(html):
        text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
        return onsite_evidence(page(text, html=html), START, END, DATES, cohort=False)
    html = """
    <div class="conferenceDetails">
      <div class="date_start"><span class="datetime">12 Apr 2027</span></div>
      <div class="date_end"><span class="datetime">16 Apr 2027</span></div>
      <div class="info_line location"><div class="room">Main Lecture Hall</div>
        <div class="address">Via Test, 2 I - 34151 Trieste (Italy)</div></div>
    </div>"""
    assert assess(html) == ("Trieste, Italy", "Main Lecture Hall Via Test, 2 I - 34151 Trieste (Italy)")
    assert not assess(html * 2)
    assert not assess(html.replace("16 Apr", "19 Apr"))
    assert not assess(html.replace("Main Lecture Hall", "Zoom"))
    assert not assess(html.replace("class=\"info_line location\"", "class=\"footer\""))
    assert not assess(f"<footer>{html}</footer>")
    assert not assess(html + "Hybrid attendance available.")


def test_dates_in_an_unrelated_event_or_stale_fallback_do_not_transfer_attendance():
    text = (f"Research Training School. The school will be held on campus in Pisa. Dates: {DATES}. "
            "Application deadline: 10 February 2027.")
    def candidate(extra="", stale=False):
        example = page(text + extra)
        example.stale_if_error = stale
        return extract_candidate(example, {}, as_of=DAY)
    verified = candidate()
    assert verified.mode == "in-person" and verified.location == "Pisa"
    assert verified.mode_evidence in text
    assert not verified.funding_available
    assert candidate(stale=True).mode == "uncertain"
    assert candidate(" Another school: 12 to 16 May 2027.").mode == "uncertain"


def test_future_opening_is_not_a_live_application_deadline():
    from research_school_radar.date_extraction import labelled_application_opening
    text = (f"Research Training School. A school on transport, held in Granada, Spain, from {DATES}. "
            "Applications open : Monday, 11 January 2027 Deadline : 15 February 2027.")
    c = extract_candidate(page(text), {}, as_of=DAY)
    assert c.deadline == date(2027, 2, 15)
    assert c.application_opens == date(2027, 1, 11)
    assert c.opening_evidence in text and c.deadline_status == "not_open"
    assert extract_candidate(page(text), {}, as_of=date(2027, 1, 11)).deadline_status == "open"
    assert not labelled_application_opening("Scholarship applications open: 1 January 2027")
    assert not labelled_application_opening("Registration opens: 1 January 2027")
    conflict = page(text + " Applications open: 23 January 2027.")
    assert extract_candidate(conflict, {}, as_of=DAY).deadline_status == "uncertain"


def test_residential_cohort_needs_both_ends_of_travel_and_a_research_activity():
    trip = ("Travel days of Sunday, 11 April and Saturday, 17 April. "
            "You will begin work in your mentor's lab after orientation.")
    assert attendance(trip, cohort=True) == ("", trip.split("lab")[0]+"lab")
    assert not attendance(trip.replace("Sunday", "Tuesday"), cohort=True)
    assert not attendance(trip.replace("17 April", "24 April"), cohort=True)
    assert not attendance(trip.split("You")[0], cohort=True)
    stay = ("We provide housing in campus apartments and pay for travel to and from Pittsburgh "
            "at the beginning and end of the summer.")
    assert attendance(stay, cohort=True)[0] == "Pittsburgh"
    assert not attendance(stay.replace("beginning and end", "end"), cohort=True)
    assert not attendance(stay.replace("provide", "do not provide"), cohort=True)
    assert not attendance("Virtual lectures. " + stay, cohort=True)


def test_research_travel_requires_housing_for_the_same_placement():
    notice = ("The REU covers reasonable travel expenses to/from Madison. "
              "Students will be housed with other participants in summer research programs.")
    assert attendance(notice, cohort=True)[0] == "Madison"
    assert not attendance(notice.partition(".")[0] + ".", cohort=True)
    assert not attendance(notice.replace("covers", "does not cover"), cohort=True)
    package = ("Participants will receive free accommodations in on-campus shared apartments "
               "not far from the department. Each participant will receive reimbursement "
               "for travel expenses to and from the summer program.")
    assert attendance(package, cohort=True)
    assert not attendance(package.partition("Each")[0], cohort=True)


def test_navigation_equipment_is_not_a_hybrid_teaching_format():
    from research_school_radar.provider_content import course_body

    header = "<header><nav>Hybrid magnets. Onsite and Remote User Timeline.</nav></header>"
    main = ("<main><h1>Laboratory Summer School</h1>The summer school will be held at the "
            f"National Laboratory. Dates: {DATES}. Registration deadline: 1 February 2027.</main>")
    def content(nav):
        html = nav + main + "<aside>Travel is at your own expense.</aside>"
        example = page(clean_space(BeautifulSoup(html, "html.parser").get_text(" ")), html=html)
        example.source.source_type = "research_training_provider"
        return course_body(example)
    call = content(header)
    assert "Hybrid magnets" not in call.text
    assert "Travel is at your own expense." in call.text
    assert "cancelled" in content(header.replace("Hybrid magnets", "School cancelled")).text


def test_partner_quota_retains_membership_without_inventing_a_degree_level():
    from research_school_radar.eligibility import programme_audience
    quota = "10 places are available for ChemSchool members at the 2027 Summer School in Helsinki."
    assert programme_audience("We are pleased to announce that " + quota) == quota
    assert programme_audience("Doctoral students. Announcements. " + quota) == quota
    assert not programme_audience("We do not know whether " + quota)
    assert not programme_audience(quota + " " + quota)


def test_teaching_venue_precedes_transport_in_evidence():
    from research_school_radar.extract import _mode_evidence
    venue = "Event Venue The summer school will be held at the National Laboratory, 30 Test Rd., Sample, FL 32310, USA"
    assert _mode_evidence("Transport to the venue and most meals. " + venue + ".") == venue
