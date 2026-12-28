"""Keep site navigation out of single-course evidence on training portals."""
from dataclasses import replace
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .course_information import course_enrolment, course_information
from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events
from .models import Page
from .urls import safe_external_url
from .utils import clean_space


def multiple_training_cards(page: Page) -> bool:
    """Identical cutoff dates on different cards must not create a single call."""
    if page.source.source_type != "research_training_provider":
        return False
    text = page.text.casefold()
    return all(text.count(label) > 1 for label in ("start date:", "end date:", "application deadline:"))


def _participant_costs(text: str) -> dict:
    """Keep the complete labelled list, including limits outside the list."""
    offer = re.search(
        r"What costs are covered for participants\?(?: (?:Travel|Meals|School fees|Local Transportation|"
        r"Accommodation)(?: \(for (?:international|local) students\))?){1,6}(?= How to apply\?)", text, re.I,
    )
    if not offer or re.search(r"\b(?:self-funded|not covered|not provided|own expenses?|no support)\b", text, re.I):
        return {}
    limit = re.search(r"\bSelected participants receive support [^.]{2,150}\.", text, re.I)
    if not limit and "(" not in offer[0]:
        # An unqualified list cannot resolve restrictions in surrounding prose.
        return {}
    scope = limit[0] if limit else f"Some benefits are conditional. {offer[0]}"
    return dict(funding_available=True, funding_evidence=offer[0], funding_scope=scope,
                funding_type=["financial support"])


def labelled_school(page: Page) -> dict:
    """One provider detail with explicit application, teaching and delivery labels."""
    if details := course_information(page) or course_enrolment(page):
        return details
    if (page.source.source_type != "research_training_provider" or "Location (Format):" not in page.text
            or not re.search(r"\bschool\b", page.title, re.I) or page.stale_if_error
            or re.search(r"\b(?:either or both|plan [AB]|online.only|applications? (?:are )?closed)\b", page.text, re.I)
            or _all_deadlines(page.text)):
        return {}
    dates = _date_ranges(page.text)
    calls = _date_ranges(page.text, application_window=True)
    if len(dates) != 1 or len(calls) != 1:
        return {}
    start, end, teaching = dates[0]
    opening, closing, window = calls[0]
    if not opening < closing <= start <= end:
        return {}
    if any((event["start_date"], event["end_date"]) != (start, end) for event in _jsonld_events(page.html)):
        return {}
    soup = BeautifulSoup(page.html, "html.parser")
    for block in soup.select('[hidden], [aria-hidden="true"], template, del, s, script, style, noscript'):
        block.decompose()
    for block in soup.find_all(style=re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)):
        block.decompose()
    titles = [clean_space(h.get_text(" ")) for h in soup.select("h1")]
    titles = [t for t in titles if t and t in page.title and t in page.text]
    if len(titles) != 1:
        return {}
    labels = {"Overview:", "Applications:", "Apply", "Event dates:", "Location (Format):", "Open to:", "Status:"}
    values = {}
    for node in soup.select("span, dt, th, strong"):
        label = clean_space(node.get_text(" "))
        if label not in labels:
            continue
        value = node.find_next_sibling()
        if not value or label in values:
            return {}
        values[label] = clean_space(value.get_text(" "))
        if f"{label} {values[label]}" not in page.text:
            return {}
        if label == "Apply":
            anchors = value.select("a[href]")
            if len(anchors) != 1:
                return {}
            try:
                target = safe_external_url(urljoin(page.url, anchors[0]["href"]))
            except ValueError:
                return {}
            if not target.startswith("https://") or target.partition("#")[0] == page.url.partition("#")[0]:
                return {}
    if (labels != values.keys() or values["Applications:"] != window or values["Event dates:"] != teaching
            or values["Status:"] != "Open" or not re.search(r"\bschool\b", values["Overview:"], re.I)):
        return {}
    place = re.fullmatch(r"([^:;()]{4,90}) \((In-Person|Hybrid)\)", values["Location (Format):"], re.I)
    visible = clean_space(soup.get_text(" "))
    audience = visible.rpartition("Who can apply? ")[2].partition(" What costs are covered for participants?")
    if (not place or not audience[1] or not 10 <= len(audience[0]) <= 800
            or f"Who can apply? {audience[0]}{audience[1]}" not in page.text):
        return {}
    costs = _participant_costs(visible)
    if costs and costs != _participant_costs(page.text):
        return {}
    return dict(title=titles[0], programme_confirmed=True, summary=values["Overview:"],
                application_opens=opening, opening_evidence=f"Applications: {window}",
                deadline=closing, deadline_evidence=f"Applications: {window}",
                location=place[1], mode=place[2].lower(), mode_evidence=f"Location (Format): {place[0]}",
                eligibility=f"Open to: {values['Open to:']}. {audience[0]}", **costs)


def _exclude_old_event_news(page: Page, soup: BeautifulSoup) -> Page:
    """A neighbouring event's registration announcement is not the school's call."""
    if not page.source.programme_key or page.stale_if_error or not re.search(r"news-?card", page.html, re.I):
        return page
    articles = soup.select("main article, main .article")
    if len(articles) != 1 or articles[0].find_parent("aside"):
        return page
    article = articles[0]
    heading = article.find(["h1", "h2"])
    body = clean_space(article.get_text(" "))
    if not heading or not re.search(r"\bschool\b", heading.get_text(" "), re.I) or body not in page.text:
        return page
    periods = _date_ranges(body)
    deadlines = _all_deadlines(body)
    if len(periods) != 1 or len(deadlines) != 1 or deadlines[0][0] > periods[0][0]:
        return page

    text = page.text
    for card in article.parent.select(":scope > aside a.newsCard[href], :scope > aside a.news-card[href]"):
        label = card.find(["h2", "h3", "h4", "h5", "h6"])
        if not label or not re.search(r"\b(?:congress|conference|symposium)\b", label.get_text(" "), re.I):
            continue
        try:
            target = safe_external_url(urljoin(page.url, card["href"]))
        except ValueError:
            continue
        notice = clean_space(card.get_text(" "))
        years = re.findall(r"\b20\d{2}\b", notice)
        if (not target or target.partition("#")[0] == page.url.partition("#")[0]
                or not years or int(max(years)) >= deadlines[0][0].year or text.count(notice) != 1
                or not re.search(r"\bregistration for\b", notice, re.I)
                or re.search(r"\b(?:school|training|course|tuition|fees?|funding|closed|cancelled|postponed)\b",
                             notice, re.I)):
            continue
        text = clean_space(text.replace(notice, " "))
        card.decompose()
    return replace(page, html=str(soup), text=text) if text != page.text else page


_UNRELATED_MENU_LABEL = re.compile(
    r"(?:(?:dual[- ]|double |full |undergraduate |graduate )?degree program(?:me)?s?|"
    r"doctoral program(?:me)?s?|language courses?)", re.I,
)
_COMBINED_DEGREE_LABEL = re.compile(r"\bdoctoral program(?:me)?s and cent(?:res|ers)\b", re.I)


def _remove_menu_labels(page: Page, soup: BeautifulSoup) -> Page:
    """Remove standalone navigation labels without losing any adjacent notices."""
    if (not page.source.programme_key or page.stale_if_error
            or not _UNRELATED_MENU_LABEL.search(page.text)
            or not re.search(r"\b(?:application|registration|apply)\b", page.text, re.I)):
        return page
    if clean_space(soup.get_text(" ")) != page.text:
        return page
    # Preserve everything else, including visible warnings, sidebars and
    # any occurrences of the same label in recruitment text in the article.
    course = _COMBINED_DEGREE_LABEL.search(page.text) and course_information(page)
    for node in soup.select('nav li, header li, [role="navigation"] li, .nav-menu .nav-menu__list-item, '
                            'ul.menu > li.main-menu li'):
        if (not node.parent or node.find_parent(["main", "article"])
                or node.find_parent(attrs={"role": "main"})):
            continue
        for label in node.select(":scope > a, :scope > button, :scope > span, :scope > .link-wrapper > span"):
            phrase = clean_space(label.get_text(" "))
            if not _UNRELATED_MENU_LABEL.fullmatch(phrase) and not (course and _COMBINED_DEGREE_LABEL.fullmatch(phrase)):
                continue
            label.decompose()
    visible = clean_space(soup.get_text(" "))
    if visible == page.text:
        return page
    return replace(page, html=str(soup), text=visible)


def course_body(page: Page) -> Page:
    if page.source.source_type != "research_training_provider" or not page.html:
        return page
    soup = BeautifulSoup(page.html, "html.parser")
    page = _exclude_old_event_news(page, soup)
    page = _remove_menu_labels(page, soup)
    menus = soup.select("header nav, header [role=navigation]")
    roots = soup.select("main, [role=main]")
    if not menus or len(roots) != 1 or len(roots[0].select("h1")) != 1:
        return page
    body = clean_space(roots[0].get_text(" "))
    # A facility's menu can mention hybrid technology and remote users
    # while the single training call has a specific physical teaching venue.
    venue = page.source.programme_key and re.search(
        r"\b(?:school|course) will be held at (?:the )?[^.!?]{2,90}\b(?:university|campus|laboratory|institute)\b",
        body, re.I,
    )
    if not ((venue or re.search(r"\bcourse (?:introduction|overview)\b", body, re.I))
            and re.search(r"\b(?:apply|registration|applications?)\b", body, re.I)
            and len(_date_ranges(body)) == 1):
        return page

    # Retain sidebars, JSON-LD and notices outside main. A provider can put
    # prices and delivery conditions there. Only drop external header menus.
    for menu in reversed(menus):
        if venue and re.search(r"\b(?:closed|cancelled|postponed|online[- ]only|fully online)\b", menu.get_text(" "), re.I):
            continue
        if roots[0] not in menu.parents and menu not in roots[0].parents:
            menu.decompose()
    return replace(page, html=str(soup), text=clean_space(soup.get_text(" ")))
