"""Optional offline browser regression checks for a generated Summa site.

Requires Playwright. Checks the supplied site and controlled fixtures (including
long bilingual titles and more than one page of results); never fetches sources.
"""
from __future__ import annotations

import argparse
import json
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, timedelta
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright
import yaml

from research_school_radar.extract import sample_candidate
from research_school_radar.filter import apply_hard_filters
from research_school_radar.site import write_site
from research_school_radar.site_directory import PAGE_SIZE


@contextmanager
def serve(directory: Path):
    class QuietHandler(SimpleHTTPRequestHandler):
        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(directory)))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def fixtures(directory: Path) -> None:
    profile = yaml.safe_load((Path(__file__).parents[1] / "config/profile.yaml").read_text(encoding="utf-8"))
    base = sample_candidate(profile)
    candidates = []
    for index in range(17):
        candidate = replace(
            base,
            title=f"Research School on Advanced Scientific Methods and International Collaboration {index}",
            title_zh=f"跨学科科学研究方法与国际合作高级训练学校第{index}期",
            organizer=f"International Centre for Research, Science, Technology and Academic Collaboration {index}",
            organizer_zh=f"国际科学技术与学术合作研究中心、联合研究委员会和高等教育联盟{index}",
            identity_key=f"ui-check:{index}", programme_key=f"ui-check-{index}",
            source_url=f"https://example.org/school-{index}",
            application_link=f"https://example.org/school-{index}",
            deadline=date.today() + timedelta(days=30), deadline_status="open",
            location="Allan, Jordan", location_zh="约旦阿兰",
            eligibility=("Open to students worldwide." if index == 16 else
                         "Applicants must be enrolled at a US university."),
            eligibility_zh="面向全球学生申请。" if index == 16 else "申请人须在美国高校就读。",
            source_layer="1", funding_available=True, funding_type=["stipend"],
            funding_evidence="Participants receive a stipend of $5,000.", funding_scope="",
            fee="", fee_evidence="", fee_eur=None,
        )
        if index == 14:
            candidate = replace(
                candidate,
                funding_evidence="UCR participants receive a $7,000 stipend over the course of the program, "
                                 "along with housing and meals provided at no cost during their residential stay.",
                evidence_sources={"application_materials": candidate.source_url, "funding": candidate.source_url},
                evidence_excerpts={"application_materials": "Please submit a CV and two recommendation letters."},
            )
        candidates.append(apply_hard_filters(candidate, profile))
    assert all(c.fully_qualified for c in candidates)
    archived = replace(candidates[0], identity_key="ui-check:archive", programme_key="ui-check-archive",
                       title="Archived Research School", title_zh="历届科研训练学校",
                       source_url="https://example.org/archive", application_link="https://example.org/archive",
                       deadline=date.today() - timedelta(days=3), deadline_status="closed")
    candidates.append(apply_hard_filters(archived, profile))
    sources = [
        {"name": "Healthy university", "url": "https://example.org/healthy", "enabled": True,
         "health": {"status": "healthy", "consecutive_failures": 0, "last_success": date.today().isoformat()}},
        {"name": "Failing university", "url": "https://example.org/failing", "enabled": True,
         "health": {"status": "failed", "consecutive_failures": 7}},
    ]
    sources.extend(
        {**sources[0], "name": f"Healthy university {i}", "url": f"https://example.org/healthy-{i}"}
        for i in range(51)
    )
    write_site(candidates, [], directory, sources=sources)


def check_width(page) -> None:
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"Horizontal overflow: {page.url}"


def check_lazy_load(page) -> None:
    requests = page.evaluate(
        """performance.getEntriesByType("resource")
            .filter(r => /\\/(assets\\/data|api)\\//.test(r.name)).map(r=>r.name)"""
    )
    assert not requests, f"Unexpected data requests before interaction on {page.url}: {requests}"


def contrast(page) -> None:
    colors = page.locator(".button.primary:visible").first.evaluate(
        "e => [getComputedStyle(e).color, getComputedStyle(e).backgroundColor]"
    )
    def luminance(rgb):
        values = [float(value.strip()) / 255 for value in rgb[rgb.index("(") + 1:rgb.index(")")].split(",")[:3]]
        values = [value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4 for value in values]
        return sum(value * factor for value, factor in zip(values, [.2126, .7152, .0722]))
    first, second = sorted(map(luminance, colors))
    assert (second + .05) / (first + .05) >= 4.5, f"Low button contrast: {colors}"


def capture(page, output: Path | None, label: str, name: str) -> None:
    width = page.viewport_size["width"]
    if output and width in (390, 1440):
        page.screenshot(path=str(output / f"{label}-{width}-{name}.png"), full_page=name == "home")


def check_row(page) -> None:
    width = page.viewport_size["width"]
    row = page.locator("tr[data-status]").first
    minimum = width * .6 if width <= 720 else 240
    assert row.locator(".call-title").bounding_box()["width"] > minimum, page.url
    assert row.locator(".card-status").inner_text().strip()
    if width <= 920 and page.locator(".filter-sidebar").count():
        sidebar = page.locator(".filter-sidebar").bounding_box()
        assert row.bounding_box()["y"] >= sidebar["y"] + sidebar["height"], "Filters overlap results"
    if width == 390:
        assert row.bounding_box()["y"] < 740, f"Results start too far below the fold: {page.url}"


def check_home(page, root: str, output: Path | None, label: str) -> None:
    page.goto(root)
    check_width(page)
    check_lazy_load(page)
    expect(page.locator(".links > a.toggle")).to_be_visible()
    menu = page.locator(".menu-links a").first
    summary = page.locator(".nav-menu > summary")
    if page.viewport_size["width"] <= 720:
        expect(summary).to_be_visible()
    if summary.is_visible():
        summary.click()
        expect(menu).to_be_visible()
        page.keyboard.press("Escape")
        expect(menu).to_be_hidden()
        expect(page.locator(".nav-menu > summary")).to_be_focused()
    else:
        expect(menu).to_be_visible()
    expect(page.locator(".entry-search")).to_be_visible()
    expect(page.locator("#opportunities")).to_be_visible()
    assert not page.locator("#programme-library, #filter-search").count()
    rows = page.locator("tr[data-status]")
    if rows.count():
        check_row(page)
        for tier in rows.evaluate_all("rows => rows.map(r=>r.dataset.funding)"):
            assert tier in {"funded", "competitive"}, f"Unexpected featured tier: {tier}"
    capture(page, output, label, "home")
    # The first interaction navigates to a shareable filtered URL.
    page.locator(".entry-search input").fill("ZZZ no such school")
    page.locator(".entry-search button").click()
    expect(page.locator("#filter-empty")).to_be_visible()
    assert "explore.html?" in page.url
    page.reload()
    expect(page.locator("#filter-empty")).to_be_visible()
    expect(page.locator("#filter-search")).to_have_value("ZZZ no such school")


def check_page_two(page, total: int, selector: str) -> None:
    rows = page.locator(selector)
    expect(rows).to_have_count(min(total, PAGE_SIZE))
    if total <= PAGE_SIZE:
        return
    first = rows.first.inner_text()
    page.locator("#pagination-next").click()
    expect(rows).to_have_count(min(total - PAGE_SIZE, PAGE_SIZE))
    assert rows.first.inner_text() != first
    page.reload()
    expect(page.locator("#pagination-previous")).to_be_enabled()
    page.locator("#pagination-previous").click()
    expect(rows.first).to_have_text(first, use_inner_text=True)
    check_width(page)


def check_explore(page, root: str, output: Path | None, label: str) -> tuple[str, int]:
    page.goto(root + "explore.html")
    check_width(page)
    check_lazy_load(page)
    total = int(page.locator('[data-view="open"] .view-count').inner_text())
    if total:
        check_row(page)
    capture(page, output, label, "explore")
    check_page_two(page, total, "tr[data-status]")
    if not total:
        return "", 0
    if label.startswith("fixture"):
        page.goto(root + "explore.html?condition=references&benefit=meals")
        expect(page.locator("tr[data-status]")).to_have_count(1)
        checks = page.locator("#result-rows .call-checks")
        expect(checks.locator('[data-check="references"]')).to_be_visible()
        expect(checks.locator('[data-check="documents"]')).to_contain_text("简历" if "/zh/" in root else "CV")
        expect(checks).to_contain_text("驻校期间提供免费餐食" if "/zh/" in root else "Free meals during")
        expect(page.locator('#filter-condition option[value="documents"]')).to_contain_text("(1)")
        expect(page.locator('#filter-benefit option[value="lodging"]')).to_contain_text("(1)")
        check_width(page)
        page.goto(root + "explore.html")
        shortcut = page.locator("#access-shortcut")
        expect(shortcut.locator("strong")).to_have_text("1")
        shortcut.click()
        expect(page.locator("#international-note")).to_be_visible()
        expect(page.locator("tr[data-status]")).to_have_count(1)
        expect(page.locator("[data-tier=funded] strong")).to_have_text("1")
        shortcut.click()
        expect(page.locator("#filter-access")).to_have_value("worldwide")
        page.locator("[data-tier=funded]").click()
        expect(page.locator("#filter-access")).to_have_value("worldwide")
        expect(page.locator("#filter-funding")).to_have_value("funded")
        expect(page.locator("tr[data-status]")).to_have_count(1)
        page.goto(root + "explore.html?access=worldwide&month=2000-01")
        expect(page.locator("#filter-empty")).to_be_visible()
        expect(page.locator("#filter-month")).to_have_value("2000-01")
        page.locator("#active-filters button").filter(has_text="2000-01").click()
        expect(page.locator("tr[data-status]")).to_have_count(1)
        page.goto(root + "explore.html")
    if page.viewport_size["width"] <= 920:
        page.locator("#filter-mobile-toggle").click()
        expect(page.locator("#filter-topic")).to_be_visible()
        page.locator("#filter-mobile-toggle").click()
    page.locator("#sort").select_option("deadline")
    expect(page.locator("#result-rows")).not_to_have_attribute("aria-busy", "true")
    rows = page.locator("tr[data-status]")
    dates = rows.evaluate_all("rows=>rows.map(r=>r.dataset.date)")
    assert dates and dates == sorted(dates)
    if total > PAGE_SIZE:
        page.locator("#pagination-next").click()
        expect(page.locator("#result-rows")).not_to_have_attribute("aria-busy", "true")
        address = page.url
        title = rows.first.locator(".call-title a")
        target = title.get_attribute("href")
        title.click()
        back = page.locator(".detail-links .detail-back").first
        expect(back).to_have_attribute("href", address)
        back.click()
        expect(page).to_have_url(address)
        expect(title).to_have_attribute("href", target)
        expect(title).to_be_focused()
        page.locator("#pagination-previous").click()
        expect(page.locator("#result-rows")).not_to_have_attribute("aria-busy", "true")
    check_width(page)
    detail = rows.first.locator(".card-actions a").first.get_attribute("href")
    count = min(total, 2)
    for index in range(count):
        button = rows.nth(index).locator("[data-save-edition]")
        button.focus()
        page.keyboard.press("Space")
        expect(button).to_have_attribute("aria-pressed", "true")
    funding = rows.first.get_attribute("data-funding")
    if not page.locator("#filter-funding").is_visible():
        page.locator("#filter-mobile-toggle").click()
    if label.startswith("fixture"):
        access = page.locator("#filter-access")
        access.select_option("us_enrolment")
        expect(page.locator("#active-filters button")).to_have_count(1)
        expect(rows.first.locator('.call-checks [data-check="access"]')).to_be_visible()
        page.locator("#filter-condition").select_option("aid")
        expect(page.locator("#filter-empty")).to_be_visible()
        page.reload()
        expect(page.locator("#filter-empty")).to_be_visible()
        expect(access).to_have_value("us_enrolment")
        expect(page.locator("#filter-condition")).to_have_value("aid")
        page.locator("#active-filters button").last.click()
        expect(rows).to_have_count(min(total, PAGE_SIZE))
        page.locator("#active-filters button").click()
        expect(access).to_have_value("")
        if not page.locator("#filter-funding").is_visible():
            page.locator("#filter-mobile-toggle").click()
    page.locator("#filter-funding").select_option(funding)
    expect(page.locator("[data-save-filter]")).to_be_visible()
    page.locator("[data-save-filter]").click()
    assert set(rows.evaluate_all("rows=>rows.map(r=>r.dataset.funding)")) == {funding}
    page.reload()
    expect(page.locator("[data-save-filter]")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#result-rows")).not_to_have_attribute("aria-busy", "true")
    filtered_url = page.url
    first_link = rows.first.locator(".call-title a")
    first_link.click()
    back = page.locator(".detail-links .detail-back").first
    expect(back).to_be_visible()
    assert back.evaluate("a => a.href") == filtered_url
    back.click()
    expect(first_link).to_be_focused()
    expect(page.locator("#filter-funding")).to_have_value(funding)
    page.locator("#filter-search").fill("ZZZ no such school")
    expect(page.locator("#filter-empty")).to_be_visible()
    expect(rows).to_have_count(0)
    expect(page.locator(".library-card")).to_have_count(0)
    page.locator("#filter-reset").click()
    expect(rows).to_have_count(min(total, PAGE_SIZE))
    return detail, count


def check_library(page, output: Path | None, label: str) -> None:
    page.locator('[data-view="library"]').click()
    expect(page.locator("#programme-library")).to_be_visible()
    expect(page.locator("#opportunities")).to_be_hidden()
    check_lazy_load(page)
    total = int(page.locator('[data-view="library"] .view-count').inner_text())
    check_page_two(page, total, ".library-card")
    page.locator("#library-search").fill("ZZZ no such school")
    expect(page.locator("#library-empty")).to_be_visible()
    page.reload()
    expect(page.locator("#library-empty")).to_be_visible()
    page.locator("#library-reset").click()
    if total:
        expect(page.locator(".library-card .card-actions a").first).to_be_visible()
    check_width(page)
    capture(page, output, label, "library")
    page.locator('[data-view="open"]').click()
    expect(page.locator("#opportunities")).to_be_visible()
    page.go_back()
    expect(page.locator("#programme-library")).to_be_visible()
    page.go_forward()
    expect(page.locator("#opportunities")).to_be_visible()


def check_funding_guide(page, root: str) -> None:
    """The answers and their supporting quotations must work without JavaScript."""
    page.goto(root + "funding.html")
    check_width(page)
    expect(page.locator("main [data-open-count]")).to_have_count(5)
    guides = page.locator(".research-guides a").evaluate_all("links => links.map(a => a.href)")
    link = page.locator('article a[href$="#official-source"]').first
    if link.count():
        link.click()
        expect(page.locator("#official-source")).to_be_visible()
        expect(page.locator("#application-status time[datetime]")).to_be_visible()
        check_width(page)
        jump = page.locator(".evidence-links a").first
        if jump.count():
            target = jump.get_attribute("href")
            jump.click()
            expect(page.locator(target + " blockquote")).to_be_visible()
            check_width(page)
    for url in guides:
        page.goto(url)
        check_width(page)
        expect(page.locator("h1")).to_be_visible()
        eligibility = page.locator(".guide-requirements summary").first
        if eligibility.count():
            eligibility.click()
            check_width(page)
        citation = page.locator('article a[href*=".html#"]').first
        fragment = citation.get_attribute("href").split("#")[1]
        citation.click()
        expect(page.locator("#" + fragment)).to_be_visible()
        check_width(page)


def check_detail(page, url: str, output: Path | None, label: str) -> None:
    page.goto(url)
    check_width(page)
    expect(page.locator("[data-save-edition]")).to_have_attribute("aria-pressed", "true")
    if label.startswith("fixture"):
        page.locator('.detail-jumps a[href="#application-check"]').click()
        access = page.locator('#application-check [data-check="access"]')
        expect(access).to_be_visible()
        expect(access.locator("a")).to_have_attribute("href", page.locator("#official-source > a").get_attribute("href"))
    evidence = page.locator(".evidence-item").first
    if evidence.count():
        summary = evidence.locator("summary")
        if evidence.get_attribute("open") is not None:
            summary.click()
        expect(evidence.locator("blockquote")).to_be_hidden()
        summary.click()
        expect(evidence.locator("blockquote")).to_be_visible()
        assert evidence.locator("blockquote").inner_text().strip()
        check_width(page)
    for theme in ("light", "dark"):
        if page.locator("html").get_attribute("data-theme") != theme:
            page.locator("#theme-toggle").click()
        contrast(page)
        capture(page, output, label, "detail-" + theme)
    page.locator(".cal:visible > summary").first.click()
    expect(page.locator(".cal-menu:visible a")).to_have_count(3)
    check_width(page)


def check_planner(page, root: str, count: int, output: Path | None, label: str) -> None:
    page.goto(root + "saved.html")
    expect(page.locator("#saved-list article h3 a")).to_have_count(count)
    check_width(page)
    capture(page, output, label, "saved")
    if count == 2:
        page.locator('.planner [href="#compare"]').click()
        choices = page.locator("#compare-choices input")
        choices.nth(0).check()
        choices.nth(1).check()
        expect(page.locator("#compare-result thead a")).to_have_count(2)
        if label.startswith("fixture"):
            pay = page.locator('#compare-result [data-check="pay"] td a')
            expect(pay).to_have_count(2)
            expect(pay.first).to_have_text("津贴 $5,000" if label.endswith("-zh") else "$5,000 stipend")
            # The linked pay row already contains this amount. Do not repeat
            # the same summary under the funding tier in either language.
            expect(page.locator('#compare-result tbody')).to_contain_text("$5,000")
            assert page.locator('#compare-result tbody').inner_text().count("$5,000") == 2
            links = page.locator('#compare-result [data-check="access"] td a')
            expect(links).to_have_count(2)
            for idx in range(2):
                title_link = page.locator("#compare-result thead a").nth(idx)
                expect(links.nth(idx)).to_have_attribute("href", title_link.get_attribute("href") + "#application-check")
                expect(links.nth(idx)).to_have_text("要求在美国院校就读" if label.endswith("-zh")
                                                  else "Enrolment at a US institution")
        check_width(page)
        capture(page, output, label, "compare")
    page.locator('.planner [href="#subscriptions"]').click()
    expect(page.locator("#subscription-list article")).to_have_count(1)
    if label.startswith("fixture"):
        expect(page.locator("#subscription-list strong").first).to_be_attached()
        page.locator("#subscription-list button").first.click()
        expect(page.locator("#subscription-list strong")).to_have_count(0)
    page.locator('.planner [href="#calendar"]').click()
    expect(page.locator("#calendar-scope")).to_have_value("saved")
    check_width(page)
    if label.startswith("fixture"):
        page.locator("#calendar-alarm").select_option("3")
        with page.expect_download() as download:
            page.locator("#calendar-export").click()
        calendar = download.value.path().read_text(encoding="utf-8")
        assert calendar.count("BEGIN:VEVENT") == calendar.count("TRIGGER:-P3D") == count
    capture(page, output, label, "calendar")
    page.locator('.planner [href="#transfer"]').click()
    with page.expect_download() as download:
        page.locator("#save-backup").click()
    file = download.value.path()
    data = json.loads(file.read_text(encoding="utf-8"))
    assert len(data["editions"]) == count and len(data["searches"]) == 1
    page.locator('.planner [href="#saved"]').click()
    page.locator("#saved-list button").first.click()
    expect(page.locator("#saved-total")).to_have_text(str(count - 1))
    page.locator('.planner [href="#transfer"]').click()
    page.locator("#open-backup").set_input_files(file)
    expect(page.locator("#transfer-review")).to_be_visible()
    expect(page.locator("#saved-total")).to_have_text(str(count - 1))
    page.locator("#merge-backup").click()
    expect(page.locator("#saved-total")).to_have_text(str(count))


def check_sources(page, root: str, output: Path | None, label: str) -> None:
    page.goto(root + "sources.html")
    check_width(page)
    check_lazy_load(page)
    rows = page.locator(".source-row")
    filters = page.locator(".source-filters")
    total = int(filters.get_attribute("data-total"))
    size = int(filters.get_attribute("data-size"))
    expect(rows).to_have_count(min(total, size))
    if total > size:
        first = rows.first.inner_text()
        page.locator('.source-pagination [rel="next"]').first.click()
        expect(filters).to_have_attribute("data-page", "2")
        expect(rows).to_have_count(min(total - size, size))
        assert rows.first.inner_text() != first
        check_width(page)
    page.locator("#source-search").fill("ZZZ no such source")
    expect(page.locator("#source-empty")).to_be_visible()
    page.locator("#source-reset").click()
    expect(rows).to_have_count(min(total, size))
    page.locator("#source-state").select_option("attention")
    expect(page.locator('.source-row:not([data-source-state="attention"])')).to_have_count(0)
    if rows.count():
        page.locator(".source-row summary").first.click()
        check_width(page)
    capture(page, output, label, "sources")


def check_fallback(browser, base: str) -> None:
    """Both an inaccessible index and disabled JS must leave real navigable HTML."""
    root = base + "zh/"
    checks = [
        ("explore", "tr[data-edition]", "#pagination-next", "#filter-search", "#filter-empty"),
        ("library", ".library-card", "#pagination-next", "#library-search", "#library-empty"),
        ("sources", ".source-row", '.source-pagination [rel="next"]', "#source-search", "#source-empty"),
    ]
    for scripts in (False, True):
        context = browser.new_context(java_script_enabled=scripts, viewport={"width": 390, "height": 900})
        page = context.new_page()
        page.set_default_timeout(5000)
        page.goto(root)
        if not scripts:
            toggle = page.locator(".nav-menu > summary")
            expect(page.locator(".menu-links a").first).to_be_hidden()
            toggle.click()
            expect(page.locator(".menu-links a").first).to_be_visible()
            toggle.click()
            expect(page.locator(".menu-links a").first).to_be_hidden()
        expect(page.locator("#opportunities")).to_be_visible()
        for name, selector, pager, search, empty in checks:
            page.goto(root + name + ".html")
            rows = page.locator(selector)
            count = rows.count()
            link = page.locator(pager).first
            can_page = bool(link.count() and link.get_attribute("href"))
            if scripts:
                if name == "sources" and not can_page:
                    continue  # Without pagination, sources use the local table.
                page.route("**/assets/data/*.json", lambda route: route.abort())
                page.locator(search).fill("ZZZ no such school or source")
                error = page.locator("#source-offline" if name == "sources" else "#load-error")
                expect(error).to_be_visible()
                expect(rows).to_have_count(count)
                page.unroute("**/assets/data/*.json")
                if can_page:
                    suffix = "#source-title" if name == "sources" else ""
                    assert link.evaluate("a => a.href") == root + name + "-2.html" + suffix
                error.locator("button").click()
                expect(page.locator(empty)).to_be_visible()
                expect(error).to_be_hidden()
            elif can_page:
                link.click()
                expect(rows.first).to_be_visible()
                assert name + "-2.html" in page.url
                check_width(page)
        context.close()


def check_site(browser, base: str, output: Path | None, label: str) -> None:
    for language in ("en", "zh"):
        context = browser.new_context(java_script_enabled=False, viewport={"width": 360, "height": 900})
        check_funding_guide(context.new_page(), base + language + "/")
        context.close()
        for width in (360, 390, 768, 1440):
            context = browser.new_context(viewport={"width": width, "height": 900})
            page = context.new_page()
            page.set_default_timeout(5000)
            errors, indexes = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda req: indexes.append(req.url) if "/assets/data/" in req.url else None)
            root = base + language + "/"
            name = f"{label}-{language}"
            print(f"Checking {name} at {width}px", flush=True)
            check_home(page, root, output, name)
            assert indexes, "Searching must load the directory index"
            detail, count = check_explore(page, root, output, name)
            check_library(page, output, name)
            if detail:
                check_detail(page, root + detail, output, name)
                check_planner(page, root, count, output, name)
            check_sources(page, root, output, name)
            check_funding_guide(page, root)
            assert not errors, errors
            context.close()
    check_fallback(browser, base)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site-dir", type=Path, required=True)
    parser.add_argument("--browser-executable")
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright, TemporaryDirectory(prefix="summa-ui-") as temp:
        browser = playwright.chromium.launch(headless=True, executable_path=args.browser_executable)
        with serve(args.site_dir.resolve()) as base:
            check_site(browser, base, args.screenshots, "snapshot")
        fixtures(Path(temp))
        with serve(Path(temp)) as base:
            check_site(browser, base, args.screenshots, "fixture")
        browser.close()
    print("UI checks passed: snapshot + fixtures, EN/ZH, 360/390/768/1440px, navigation, filters, "
          "pagination, evidence, dark contrast, sources, planner, no JS and index fallback.")


if __name__ == "__main__":
    main()
