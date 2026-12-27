from datetime import date

from bs4 import BeautifulSoup
import pytest

from research_school_radar.models import Page, Source
from research_school_radar.registered_call import labelled_call
from research_school_radar.utils import clean_space


URL = "https://announcements.example.edu/summer"
TARGET = "https://institute.example.org/startech/"
HOST = "Institute for Astronomy at Example University"
AUDIENCE = ("The StarTech Summer School is designed for advanced graduate students. "
            "Individuals studying physics are invited to apply. Applicants should have prior lab experience.")
HTML = f"""<article><h1>Announcing 2027 StarTech Summer School</h1>
<p>The {HOST} is pleased to announce the 2027 <a href="{TARGET}">StarTech Summer School</a>
to be held on campus June 21-25, 2027.</p><p>{AUDIENCE}</p>
<strong>The application is open and can be found on the <a href="{TARGET}">StarTech website</a></strong>
Application deadline February 5, 2027.</article>"""


def parse(html):
    source = Source("Announcement service", URL, "1", "Europe", "research_training_provider",
                    programme_key="startech")
    text = clean_space(BeautifulSoup(html, "html.parser").get_text(" "))
    return labelled_call(Page(URL, "Announcing 2027 StarTech Summer School", text, html, source, date(2026, 12, 27)))


def test_named_school_announcement_links_to_the_application_host():
    fields = parse(HTML)
    assert fields["organizer"] == HOST
    assert fields["eligibility"] == AUDIENCE
    assert fields["application_link"] == TARGET


@pytest.mark.parametrize("html", [
    HTML.replace(TARGET, "https://different.example.org/startech/", 1),
    HTML.replace(TARGET, "javascript:void(0)"),
    HTML.replace(TARGET, "https://institute.example.org/unrelated/"),
    HTML.replace("the 2027", "the 2026"),
    HTML.replace("is open", "is closed"),
    HTML.replace("<strong>", "<strong hidden>"),
    HTML.replace("</article>", "Applications are closed.</article>"),
])
def test_conflicting_or_unverifiable_instructions_have_no_override(html):
    assert "application_link" not in parse(html)
