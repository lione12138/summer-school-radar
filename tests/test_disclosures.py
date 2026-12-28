"""Only an explicitly reachable panel can supply new programme evidence."""
from dataclasses import replace
from datetime import date

import pytest

from research_school_radar.disclosures import disclosed_programme_html
from research_school_radar.edition_links import visible_programme_html
from research_school_radar.models import Page, Source


BUTTON = ('<button aria-controls="grant" id="show" aria-expanded="false">Support'
          '<span aria-hidden="true"></span></button>')
REGION = '<div id="grant" role="region" aria-labelledby="show" hidden>Stipend</div>'
HEADING = '<div class="acdHead"><h2>1. Benefits</h2><div class="acdOpen">Expand</div></div>'
PANEL = '<div class="acdPanel" style="display:none;">Stipend</div>'


def _page(body):
    url = "https://example.edu/research/"
    source = Source("Undergraduate Scholars Program", url, "1", "global", "research_training_provider",
                    follow_links=False, health_id="scholars", programme_key="scholars")
    return Page(url, source.name, "Stipend", body, source, date(2026, 12, 28))


@pytest.mark.parametrize("html", [BUTTON + REGION, HEADING + PANEL])
def test_registration_only_keeps_controlled_content_and_does_not_change_other_readers(html):
    page = _page(html.replace("Stipend", "Stipend <del>Revoked</del><aside hidden>Expired</aside>"))
    content = disclosed_programme_html(page).get_text(" ")
    assert "Stipend" in content and "Revoked" not in content and "Expired" not in content
    assert "Stipend" not in visible_programme_html(page).get_text()
    for untrusted in (
        replace(page, url=page.url + "other/"), replace(page, stale_if_error=True),
        replace(page, source=replace(page.source, follow_links=True)),
        replace(page, source=replace(page.source, layer="discovery")),
        replace(page, source=replace(page.source, enabled=False)),
        replace(page, source=replace(page.source, evidence_urls={"application": page.url + "apply/"})),
    ):
        assert "Stipend" not in disclosed_programme_html(untrusted).get_text(" ")


@pytest.mark.parametrize("body", [
    REGION, PANEL, BUTTON + PANEL, HEADING + REGION,
    BUTTON + REGION + '<div id="show"></div>', BUTTON + REGION + '<div id="grant"></div>',
    BUTTON + REGION + '<button aria-controls="grant">Other</button>',
    BUTTON.replace("show", "archive") + REGION, BUTTON.replace("grant", "fees") + REGION,
    BUTTON.replace("false", "true") + REGION, BUTTON.replace("Support", "") + REGION,
    BUTTON.replace("<button ", "<button disabled ") + REGION,
    BUTTON.replace("Support", "<span hidden>Support</span>") + REGION,
    BUTTON + REGION.replace("hidden", 'hidden aria-hidden="true"'),
    '<section hidden>' + HEADING + PANEL + '</section>',
    '<section inert>' + BUTTON + REGION + '</section>',
    HEADING + "<div>Unrelated</div>" + PANEL,
    HEADING.replace("Expand", "Closed") + PANEL,
    HEADING.replace("Expand", "<del>Expand</del>") + PANEL,
    HEADING.replace("acdOpen", "acdClosed") + PANEL,
    HEADING.replace("acdHead", "acdHead\" aria-disabled=\"true") + PANEL,
    HEADING + PANEL.replace("display:none;", "display:none;visibility:hidden"),
])
def test_hidden_ambiguous_disabled_and_unrelated_content_is_ignored(body):
    assert "Stipend" not in disclosed_programme_html(_page(body)).get_text(" ")
