from __future__ import annotations

import re
from urllib.parse import urldefrag, urljoin, urlparse

from bs4 import BeautifulSoup

from .listing_signals import contextual_link, dated_fellowship, unrelated_navigation
from .models import Page
from .evidence import document_key
from .run_date import current_date
from .school_listings import school_link_score
from .utils import clean_space
from .date_extraction import _all_deadlines, _date_ranges, _safe_parse_date


# The radar targets seasonal schools and short courses. Generic conference
# workshops are intentionally excluded (see is_excluded_programme).
from .programme_scope import SUMMER_RESEARCH_TERMS, excluded_semester, is_summer_research

OPPORTUNITY_TERMS = [*SUMMER_RESEARCH_TERMS, "summer training in observation",
    "summer school",
    "summerschool",
    "winter school",
    "spring school",
    "spring college",
    "autumn school",
    "fall school",
    "seasonal school",
    "training school",
    "training course",
    "doctoral school",
    "phd school",
    "field school",
    "research school",
    "summer institute",
    "winter institute",
    "short course",
    "advanced course",
    "practical course",
    "school of computing",
    "thematic school",
]

APPLICATION_TERMS = [
    "application",
    "deadline",
    "scholarship",
    "travel grant",
    "tuition waiver",
    "funding",
    "stipend",
]

DEGREE_RECRUITMENT_TERMS = [
    "phd position",
    "phd positions",
    "phd admission",
    "phd admissions",
    "doctoral admission",
    "doctoral admissions",
    "doctoral programme",
    "doctoral program",
    "graduate school enrollment",
    "apply for a phd",
]

DATA_TRAINING_TERMS = [
    "data science",
    "data analysis",
    "data integration",
    "data management",
    "data processing",
    "bioinformatics",
    "statistics",
    "machine learning",
    "scientific computing",
    "rna-seq",
    "omics",
]


LANGUAGE_COURSE_TERMS = [
    "language course",
    "language training",
    "language school",
    "english language course",
    "foreign language course",
]

# A CEFR level transition such as "B2 → C1" or "(B2+ -> C1)" is a strong,
# specific marker of a foreign-language course rather than research training.
_CEFR_TRANSITION = re.compile(
    r"\b[abc][12]\+?\s*(?:→|->|–|—|-|to)\s*[abc][12]\+?",
    flags=re.IGNORECASE,
)


def is_excluded_programme(text: str) -> bool:
    """True for programme types the radar never reports (degree recruitment,
    pure language courses)."""
    lowered = text.lower()
    if excluded_semester(text):
        return True
    # An explicit progress prerequisite can mention a degree. Leave every
    # other recruitment signal intact, including a second offer on the page.
    if re.search(r"\bdoctoral (?:summer|winter|spring|autumn) school\b", lowered):
        lowered = re.sub(r"\b(?:completed|finished) (?:at least )?(?:one|two|three|[123]) years? "
                         r"of (?:their|your) doctoral program(?:me)?\b", "", lowered)
    if re.search(r"\bphd summer school\b", lowered):
        # An applicant's home department may be a possible external payer.
        # This does not offer admission to that department or guarantee a grant.
        lowered = re.sub(r"\b(?:departments?, )?doctoral program(?:me)?s, etc\. may provide "
                         r"(?:small-scale )?grants for attending training\.", "", lowered)
    # A navigation link to "Postdoctoral Programs" is not doctoral recruitment.
    if any(re.search(r"\b" + re.escape(term), lowered) for term in DEGREE_RECRUITMENT_TERMS):
        return True
    if is_summer_research(lowered):
        # An REU can require ongoing enrolment. Keep rejecting a separate
        # offer of degree admission on the same page.
        lowered = re.sub(r"\benrolled (?:in|within) an undergraduate degree program(?:me)?\b", "", lowered)
        lowered = re.sub(r"\bwhat does it mean to be enrolled in a degree program(?:me)?\?", "", lowered)
        lowered = re.sub(
            r"\benrolled (?:as an undergraduate )?in a degree program(?:me)? "
            r"(?:\(part-time or full-time\) )?leading to a (?:baccalaureate|bachelor|associate)\b", "", lowered,
        )
        lowered = re.sub(
            r"\benrolled as an undergraduate student (?:in good standing )?and "
            r"plan to complete an undergraduate degree program(?:me)? at (?:a |an )?", "", lowered,
        )
    if re.search(r"\b(?:full[- ]time\s+)?degree programmes?\b|\b(?:full[- ]time\s+)?degree programs?\b", lowered):
        return not any(term in lowered for term in OPPORTUNITY_TERMS)
    if any(term in lowered for term in LANGUAGE_COURSE_TERMS):
        return True
    if _CEFR_TRANSITION.search(text):
        return True
    return False


def is_workshop_title(title: str) -> bool:
    """True when the title names a workshop and not a school or course, so a
    workshop page is dropped even if its body mentions a course elsewhere."""
    lowered = title.lower()
    if "workshop" not in lowered:
        return False
    return not any(term in lowered for term in OPPORTUNITY_TERMS)


def looks_like_opportunity(text: str) -> bool:
    lowered = text.lower()
    if is_excluded_programme(text):
        return False
    has_programme = has_programme_signal(lowered)
    has_application_signal = any(term in lowered for term in APPLICATION_TERMS)
    return has_programme and has_application_signal


def looks_like_opportunity_page(page: Page) -> bool:
    """A domain adapter can recognize a single course without a generic label."""
    if is_virtual_provider_course(page):
        return False
    if looks_like_opportunity(page.text) or has_provider_course_signal(page) or doctoral_training_title(page):
        return True
    if dated_fellowship(page) and not is_excluded_programme(page.text):
        return True
    from .adapters import adapter_for
    adapter = adapter_for(page.url)
    return bool(adapter and not is_excluded_programme(page.text) and adapter(page).get("programme_confirmed"))


_NON_COURSE_TITLE = re.compile(r"\b(?:conference|symposium|webinar|workshop|seminar series)\b", re.I)
_VIRTUAL_COURSE = re.compile(r"\b(?:virtual|online(?:[- ]only)?) course\b", re.I)
_COURSE_CALL = re.compile(r"\b(?:apply|applications?|registration)\b", re.I)
_DOCTORAL_HEADING = re.compile(r"^doctoral training:\s+\S", re.I)


def doctoral_training_title(page: Page) -> str:
    """A dated training session with teaching evidence, distinct from recruitment."""
    if page.source.source_type not in {"summer_school", "research_training_provider"}:
        return ""
    title = re.split(r"\s+[|–—-]\s+", page.title, maxsplit=1)[0].strip()
    if not _DOCTORAL_HEADING.match(title) or title not in page.text:
        return ""
    if _NON_COURSE_TITLE.search(title) or is_excluded_programme(page.text):
        return ""
    if (re.search(r"\btraining session\b", page.text, re.I)
            and re.search(r"\b(?:lectures|tutorials)\b", page.text, re.I)
            and len(_date_ranges(page.text)) == 1):
        return title
    return ""


def is_virtual_provider_course(page: Page) -> bool:
    """Check delivery before generic school keywords or a shared on-site footer."""
    if page.source.source_type != "research_training_provider":
        return False
    heading = re.split(r"\bcourse overview\b", page.text[:400], maxsplit=1, flags=re.I)[0]
    return bool(_VIRTUAL_COURSE.search(page.title) or _VIRTUAL_COURSE.search(heading))


def has_provider_course_signal(page: Page) -> bool:
    """Use the same narrow opt-in for fetched details and extraction.

    Course titles can consist entirely of the research subject. A course
    description, call and single schedule distinguish them from navigation.
    """
    if page.source.source_type != "research_training_provider" or _NON_COURSE_TITLE.search(page.title):
        return False
    from .provider_content import labelled_school
    if labelled_school(page) and not is_excluded_programme(page.text):
        return True
    if not re.search(r"\b(?:course overview|(?:advanced|practical|intensive) course)\b", page.text, re.I):
        return False
    return (bool(_COURSE_CALL.search(page.text)) and not is_excluded_programme(page.text)
            and len(_date_ranges(page.text)) == 1)


def has_programme_signal(text: str) -> bool:
    lowered = text.lower()
    return is_summer_research(text) or any(term in lowered for term in OPPORTUNITY_TERMS)


def candidate_links(page: Page, limit: int = 25, blocked_domains: list[str] | None = None) -> list[str]:
    if not page.source.follow_links:
        return []
    today = current_date(page.fetched_at)
    soup = BeautifulSoup(page.html, "html.parser")
    scored: list[tuple[int, str]] = []
    # HTTP does not send fragments. Local section links must not use the
    # small per-source detail-fetch budget or duplicate the source itself.
    seen = {urldefrag(page.url).url}
    home = document_key(urldefrag(page.url).url)
    for anchor in soup.find_all("a", href=True):
        label = clean_space(anchor.get_text(" "))
        href = urldefrag(urljoin(page.url, anchor["href"].strip())).url
        if href in seen or not label or not _is_fetchable_page(href, blocked_domains or []):
            continue
        if document_key(href) == home:
            continue
        lowered = f"{label} {href}".lower()
        score = sum(2 for term in OPPORTUNITY_TERMS if term in lowered)
        if not score and is_summer_research(label):
            score = 2
        score += sum(1 for term in APPLICATION_TERMS if term in lowered)
        score += school_link_score(page, anchor, href)
        if not score and contextual_link(page, anchor, label, href):
            score = 5
        if (page.source.source_type in {"summer_school", "research_training_provider"}
                and urlparse(href).netloc == urlparse(page.url).netloc):
            if _DOCTORAL_HEADING.match(label) and not is_excluded_programme(label):
                score += 4
            elif re.search(r"\b20\d{2} will (?:run|take place) from\b", label):
                spans = _date_ranges(label)
                if len(spans) == 1 and spans[0][0] > today:
                    score += 5
        # Compact event cards often label their link only "read more". Use
        # the nearest event's heading, never the surrounding calendar text.
        if label.casefold() in {"read more", "learn more", "details", "more information"}:
            card = anchor.find_parent(lambda tag: tag.name in {"article", "li"}
                                      or (tag.name == "section" and "eventItem" in tag.get("class", [])))
            heading = card.find(["h2", "h3", "h4"]) if card else None
            if heading and has_programme_signal(heading.get_text(" ")):
                score += 4
            elif _dated_school_teaser(page, anchor, href):
                score += 5
        # ICTP exposes real application dates in each card. Upcoming schools
        # with open applications must not lose the eight-link budget to old
        # events appearing earlier in the annual calendar.
        if urlparse(page.url).hostname in {"www.ictp.it", "ictp.it"} and score:
            card = anchor.find_parent("article")
            deadline_node = card.select_one(".dead-date") if card else None
            start_node = card.select_one(".start-date") if card else None
            deadline = _safe_parse_date(deadline_node.get_text(" ", strip=True)) if deadline_node else None
            start = _safe_parse_date(start_node.get_text(" ", strip=True)) if start_node else None
            if deadline and start and deadline >= today and start > today:
                score += 10
            elif (deadline and deadline < today) or (card and "Application Closed" in card.get_text(" ")):
                score -= 4
        if (urlparse(page.url).hostname in {"trisep.ca", "www.trisep.ca"}
                and re.search(r"Registration.{0,150}" + re.escape(href), page.text, re.I)
                and urlparse(href).hostname in {"events.perimeterinstitute.ca", "indico.triumf.ca", "indico.snolab.ca"}
                and re.fullmatch(r"/event/\d+/?", urlparse(href).path)):
            score += 6
        # IAHS Academy is an explicit official programme, not a global synonym
        # for schools (which would admit institutional Academy navigation).
        if (urlparse(href).hostname == "iahs.info"
                and re.search(r"iahs academy\s+20\d{2}", label, re.I)
                and "call for topics" not in label.lower()):
            score += 4
        # Detail events should outrank general fees/application instructions.
        if urlparse(href).hostname == "events.ecmwf.int" and re.search(r"/event/\d+/?$", urlparse(href).path):
            if "training course" in label.lower():
                score += 4
        if page.source.source_type == "research_training_provider":
            compact = _compact_course_card(page, anchor, label, href)
            if compact is False:
                continue
            if compact:
                score += 8
            else:
                score += _training_provider_link_score(page, anchor, label, href)
                score += sum(3 for term in DATA_TRAINING_TERMS if term in lowered)
        if score > 0 and not unrelated_navigation(label, href):
            seen.add(href)
            scored.append((score, href))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [href for _, href in scored[:limit]]


def _compact_course_card(page: Page, anchor, label: str, href: str) -> bool | None:
    """Read title, venue and dates only within a single course directory card."""
    root, target = urlparse(page.url), urlparse(href)
    path = root.path.rstrip("/") + "/"
    if (target.scheme != "https" or target.netloc != root.netloc
            or not path.endswith(("/courses/", "/courses-workshops/"))
            or not target.path.startswith(path)):
        return None
    if anchor.find_parent(["nav", "footer", "header"]):
        return False
    if anchor.parent.name != "p":
        return None
    card = anchor.parent.parent
    if card.name != "div":
        return None
    parts = card.find_all(recursive=False, limit=5)
    if (not 2 <= len(parts) <= 4 or any(p.name != "p" for p in parts)
            or any(a["href"] != anchor["href"] for a in card.select("a[href]"))):
        return None
    rows = [clean_space(p.get_text(" ")) for p in parts]
    if (any(re.match(r"(?:online|virtual|remote)\b", row, re.I) for row in rows)
            or _NON_COURSE_TITLE.search(label) or card.has_attr("hidden") or card.get("aria-hidden") == "true"
            or card.select_one('[hidden], [aria-hidden="true"]')):
        return False
    if len(rows) != 3 or rows[0] != label or not re.fullmatch(r"[^()]{3,80} \([^()]{2,40}\)", rows[1]):
        return None
    dates = _date_ranges(rows[2])
    return bool(len(dates) == 1 and dates[0][2] == rows[2] and dates[0][0] > current_date(page.fetched_at)
                and not is_excluded_programme(label) and not _VIRTUAL_COURSE.search(label))


def _dated_school_teaser(page: Page, anchor, href: str) -> bool:
    """A bare 'read more' in a div needs its own date and matching title slug."""
    target = urlparse(href)
    if target.netloc != urlparse(page.url).netloc or target.scheme != "https":
        return False
    card = anchor.find_parent("div")
    if (not card or card.has_attr("hidden") or card.get("aria-hidden") == "true"
            or len(card.select("a[href]", limit=2)) != 1 or card.select_one('[hidden], [aria-hidden="true"]')):
        return False
    titles, dates = card.select("h2, h3, h4", limit=2), card.select("time[datetime]", limit=2)
    if len(titles) != 1 or len(dates) != 1:
        return False
    title = clean_space(titles[0].get_text(" "))
    slug = re.sub(r"[\W_]+", "-", title.casefold()).strip("-")
    raw = dates[0]["datetime"]
    start = _safe_parse_date(raw) if re.fullmatch(r"20\d\d-\d\d-\d\d", raw) else None
    return bool(start and start > current_date(page.fetched_at) and has_programme_signal(title)
                and not is_excluded_programme(title) and target.path.rstrip("/").split("/")[-1] == slug)


def _dated_training_call(page: Page, anchor) -> int | None:
    """Score one dated call. None leaves ordinary links to the normal ranking."""
    card = anchor
    heading = card.find(["h2", "h3", "h4"])
    if heading is None:
        card = anchor.find_parent(["article", "li"])
        if card is None or len(card.find_all("a", href=True, limit=2)) != 1:
            return None
        heading = card.find(["h2", "h3", "h4"])
    if heading is None:
        return None
    text = clean_space(card.get_text(" "))
    if len(text) > 500 or not _COURSE_CALL.search(text):
        return None
    title = clean_space(heading.get_text(" "))
    if is_excluded_programme(text) or _NON_COURSE_TITLE.search(title) or _VIRTUAL_COURSE.search(title):
        return 0
    dates = _date_ranges(text)
    if len(dates) != 1:
        return None
    start = dates[0][0]
    deadlines = _all_deadlines(text, event_start=start)
    if len(deadlines) != 1:
        return None
    today = current_date(page.fetched_at)
    return 8 if today <= deadlines[0][0] <= start and start > today else 0


def _training_provider_link_score(page: Page, anchor, label: str, href: str) -> int:
    """Follow controlled course listings without making ``course`` a global
    opportunity term.

    Official training providers frequently title cards with only the subject
    (for example "Structural bioinformatics") and put "Course" in the card
    metadata.  This source type is an explicit registry opt-in, so inspecting
    that nearby metadata stays much narrower than broadening every source.
    """
    label_lower = label.casefold()
    if label_lower in {"more", "more info", "learn more"} and urlparse(href).path.rstrip("/").endswith("/courses"):
        return 0
    if (call := _dated_training_call(page, anchor)) is not None:
        return call
    if label_lower in {"courses", "course listing", "programme", "program"} and has_programme_signal(page.text):
        return 4
    if re.search(r"\b20\d{2}\b", label) and has_programme_signal(page.text):
        return 3
    card = anchor.find_parent(["article", "li"])
    card_text = clean_space(card.get_text(" ")) if card is not None else ""
    if re.search(r"\bcourse\b", card_text, flags=re.IGNORECASE):
        return 4
    # Some compact listings expose only event links in the initial HTML. The
    # detail-page extractor still requires an explicit course overview, so
    # conference pages reached here are deterministically discarded.
    if "/events/" in href.lower():
        return 1
    return 0


def _is_fetchable_page(url: str, blocked_domains: list[str]) -> bool:
    if "\\" in url:
        return False
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return False
    hostname = parsed.hostname or ""
    if (hostname == "list-manage.com" or hostname.endswith(".list-manage.com")) and parsed.path.startswith("/subscribe"):
        return False
    if any(hostname == domain or hostname.endswith(f".{domain}") for domain in blocked_domains):
        return False
    path = parsed.path.lower()
    blocked_suffixes = (
        ".pdf",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".ppt",
        ".pptx",
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".zip",
    )
    return not path.endswith(blocked_suffixes)
