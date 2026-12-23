from dataclasses import replace
from datetime import date

from bs4 import BeautifulSoup

from research_school_radar import lead_recovery
from research_school_radar.discovery_filter import aggregator_discovery_leads, filter_discovery_results
from research_school_radar.extract import extract_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.models import Page, Source
from research_school_radar.publication import is_display_candidate
from research_school_radar.search import SearchResult


AS_OF = date(2026, 10, 21)
PROGRAMME = (
    "Princeton Winter School in Behavioral Science for Climate Action. "
    "In-person at Princeton, USA. Dates: 19-23 January 2027. "
    "Application deadline: 15 November 2026. Registration fee: 0 EUR."
)


def page(html, url="https://opportunitiesforyouth.org/princeton-winter-school-2027"):
    soup = BeautifulSoup(html, "html.parser")
    source = Source("Lead publisher", url, "1", "global", "research_institute")
    return Page(url, "Featured", soup.get_text(" ", strip=True), html, source, AS_OF)


def lead(*urls, prefix=""):
    links = "".join(f'<a href="{url}">Official website</a>' for url in urls)
    return page(f"<main>{prefix}<h1>Featured</h1><p>{PROGRAMME}</p>{links}</main>")


def test_featured_lead_follows_only_programme_content_links():
    source = lead(
        "https://www.princetonclimateschool.com/#apply",
        "https://www.princetonclimateschool.com/#overview",
        "https://school.example.edu/apply",
        "https://third.example.edu/ignored",
        prefix='<nav><a href="https://publisher.example.org">Official website</a></nav>',
    )
    assert lead_recovery.recovery_links(source) == [
        "https://www.princetonclimateschool.com/", "https://school.example.edu/apply",
    ]


def test_recovery_rejects_social_aggregator_same_host_and_active_urls():
    source = lead(
        "https://opportunitiesforyouth.org/another-school",
        "https://www.opportunitydesk.org/school",
        "https://linkedin.com/posts/school",
        "javascript:alert(1)",
        "https://official.example.edu/school",
    )
    assert lead_recovery.recovery_links(source) == ["https://official.example.edu/school"]
    assert lead_recovery.recovery_links(page('<a href="https://example.edu">Official website</a>')) == []


def test_recovery_preserves_discovery_trust_and_does_not_recurse(monkeypatch):
    original = lead("https://school.example.edu/school")
    fetched_sources = []

    def fetch(source):
        fetched_sources.append(source)
        html = f'<h1>Climate Winter School</h1><p>{PROGRAMME}</p><a href="https://another.edu">Official website</a>'
        return replace(page(html, source.url), source=source)

    monkeypatch.setattr(lead_recovery, "fetch_discovery_page", fetch)
    recovered, errors = lead_recovery.recover_lead_pages([original])
    assert len(fetched_sources) == len(recovered) == 1
    assert errors == []
    assert fetched_sources[0].layer == "discovery"
    assert original.source.layer == "1"
    candidate = extract_candidate(recovered[0], {}, as_of=AS_OF)
    assert candidate is not None and candidate.source_layer == "discovery"
    assert not candidate.discovery_verified
    assert not is_display_candidate(apply_hard_filters(candidate, {}))


def test_recovery_budget_counts_failed_attempts_and_deduplicates(monkeypatch):
    pages = [lead(f"https://school{i}.example.edu/course", "https://duplicate.example.edu/course") for i in range(12)]
    fetched = []

    def fetch(source):
        fetched.append(source.url)
        raise ValueError("Unreachable or unsafe destination")

    monkeypatch.setattr(lead_recovery, "fetch_discovery_page", fetch)
    recovered, errors = lead_recovery.recover_lead_pages(pages)
    assert recovered == []
    assert len(fetched) == len(set(fetched)) == len(errors) == 8


def test_recovery_never_calls_network_for_already_fetched_urls(monkeypatch):
    url = "https://official.example.edu/course"
    source = lead(url + "#apply")
    existing = page("<h1>Climate Winter School</h1>" + PROGRAMME, url)

    def unexpected_fetch(source):
        raise AssertionError("Already fetched page must not be requested again")

    monkeypatch.setattr(lead_recovery, "fetch_discovery_page", unexpected_fetch)
    assert lead_recovery.recover_lead_pages([source, existing]) == ([], [])


def test_opportunities_for_youth_is_a_search_lead_not_public_evidence():
    result = SearchResult(title="Princeton Winter School 2027", url="https://opportunitiesforyouth.org/school",
                          snippet="Fully subsidized research training", query="winter school", provider="serper")
    assert aggregator_discovery_leads([result], today=AS_OF) == [result]
    assert filter_discovery_results([result], today=AS_OF).rejected == {"aggregator_domain": 1}


def test_named_partner_announcement_recovers_explicit_school_url_without_following_forms_or_navigation():
    html = f"""<main><h1>Climate Winter School 2027</h1><p>{PROGRAMME}</p>
      <nav><a href="https://other.edu/summer-school-2027">Official website</a></nav>
      <p>Further information and registration:
      <a href="https://lab.example.edu/apply-climate-winter-school-2027/">More</a></p>
      <p><a href="https://forms.gle/example">Apply here</a></p></main>"""
    partner = page(html, "https://partner.edu/announcement")
    assert lead_recovery.recovery_links(partner) == []
    discovered = replace(partner, source=replace(partner.source, layer="discovery"))
    assert lead_recovery.recovery_links(discovered) == ["https://lab.example.edu/apply-climate-winter-school-2027/"]


def test_discovery_accepts_education_levels_without_accepting_degree_recruitment():
    course = SearchResult(title="ICTP Spring College 2027", url="https://indico.ictp.it/event/11412",
                          snippet="For masters and PhD students. Official application deadline.", query="spring college")
    degree = SearchResult(title="Masters degree admissions 2027", url="https://example.edu/admissions",
                          snippet="Includes a summer school and scholarships.", query="summer school")
    filtered = filter_discovery_results([course, degree], today=AS_OF)
    assert filtered.accepted == [course]
    assert filtered.rejected == {"excluded_programme_type": 1}


def school_landing(extra=""):
    original = page(f"""<main><h1>River Institute Summer School</h1>
        <p>Research scholarships. Call now open. Closes 11 January.</p>
        {extra}<a href="/how-to-apply/">How to Apply</a>
        <p>Eligibility details on the <a href="/how-to-apply/#details">How to Apply</a> page.</p>
        </main>""", "https://training.example.edu/summer-school/")
    return replace(original, source=replace(original.source, layer="discovery"))


def test_discovery_school_recovers_only_its_explicit_application_instructions(monkeypatch):
    landing = school_landing("""
        <nav><a href="/other/how-to-apply/">How to Apply</a></nav>
        <a href="https://[invalid/how-to-apply/">How to Apply</a>
        <a href="https://other.example.edu/how-to-apply/">How to Apply</a>
        <a href="http://training.example.edu/how-to-apply/">How to Apply</a>
        <a href="/phd/">How to Apply</a>
        <a href="/how-to-apply/?target=archive">How to Apply</a>
        <a href="/else/how-to-apply/">Application form</a>""")
    expected = "https://training.example.edu/how-to-apply/"
    assert lead_recovery.recovery_links(landing) == [expected]
    assert not lead_recovery.recovery_links(replace(landing, source=replace(landing.source, layer="1")))
    assert not lead_recovery.recovery_links(replace(
        landing, html=landing.html.replace("River Institute ", ""), text=landing.text.replace("River Institute ", "")
    ))
    calls = []

    def fetch(source):
        calls.append(source.url)
        html = """<main><h3>How to Apply</h3>
        <p>River Institute Summer School. In-person in Vienna, Austria. Registration fee: 0 EUR.
        Application deadline: 11 January 2027. Full attendance required: 1 July – 31 August 2027.</p>
        <a href="/more/how-to-apply/">How to Apply</a></main>"""
        return replace(page(html, source.url), source=source, title="How to Apply")

    monkeypatch.setattr(lead_recovery, "fetch_discovery_page", fetch)
    recovered, errors = lead_recovery.recover_lead_pages([landing, lead("https://other.edu/")], limit=1)
    assert calls == [expected] and not errors
    assert len(recovered) == 1 and recovered[0].source.notes == f"Lead: {landing.url}"
    candidate = extract_candidate(recovered[0], {}, as_of=AS_OF)
    assert candidate and candidate.title == "River Institute Summer School"
    assert candidate.source_url == expected and candidate.source_layer == "discovery"
    assert not candidate.discovery_verified and candidate.duration_days == 62
    assert not is_display_candidate(apply_hard_filters(candidate, {}))


def test_same_host_recovery_rejects_two_tracks_unrelated_calls_and_external_redirects(monkeypatch):
    landing = school_landing()
    # A generic browser title can accompany the actual name at the top of the school page.
    landing.html = landing.html.replace("h1>", "div>")
    landing.title = "Summer School"
    assert lead_recovery.recovery_links(landing) == ["https://training.example.edu/how-to-apply/"]
    body = """<h3>How to Apply</h3><p>River Institute Summer School welcomes applications.
        Deadline: 11 January 2027.</p><h3>Open Program — Am I eligible?</h3>
        <p>Full attendance is a firm requirement: 1 July – 31 August 2027.</p>"""
    tracks = """<h3>Restricted Program — Am I eligible?</h3>
        <p>Full attendance is a firm requirement: 1 June – 31 August 2027.</p>"""
    for html, redirect in (
        (body + tracks, ""),
        (body + tracks.replace("June", "July"), ""),
        (body.replace("River Institute", "Other Institute"), ""),
        (body, "https://other.edu/how-to-apply/"),
    ):
        def fetch(source):
            return replace(page(html, redirect or source.url), source=source, title="How to Apply")

        monkeypatch.setattr(lead_recovery, "fetch_discovery_page", fetch)
        recovered, _ = lead_recovery.recover_lead_pages([landing])
        assert not recovered
