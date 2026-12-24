"""Bounded links and field evidence for structured school catalogues."""
import re
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from .date_extraction import _date_ranges, _safe_parse_date
from .models import Page
from .run_date import current_date
from .utils import clean_space


_CSHL = "meetings.cshl.edu"
_SAIFR = {"www.ictp-saifr.org", "ictp-saifr.org"}
_DATE = r"[A-Za-z]+ \d{1,2}, 20\d{2}"


def school_link_score(page: Page, anchor: Tag, href: str) -> int:
    today = current_date(page.fetched_at)
    source, target = urlsplit(page.url), urlsplit(href)
    if (source.hostname in {"www.datascienceschools.org", "datascienceschools.org"}
            and target.hostname == "indico.ictp.it" and re.fullmatch(r"/event/\d+/?", target.path)):
        card = anchor.find_parent(class_="timeline-item")
        year = card.select_one(".year") if card else None
        meta = card.select_one(".meta") if card else None
        edition = re.search(r"\b20\d\d\b", year.get_text()) if year else None
        if edition and int(edition[0]) >= today.year and meta and "Summer School" in meta.get_text():
            return 6
    if source.hostname in _SAIFR and target.hostname in _SAIFR:
        calendar = re.fullmatch(r"/(20\d\d)-activities/?", source.path)
        if calendar and re.fullmatch(r"/[a-z0-9-]+" + calendar[1] + r"/?", target.path):
            section = anchor.find_previous("h3")
            if section and "International Schools" in section.get_text(" ", strip=True):
                return 6
    if source.hostname == target.hostname == _CSHL and target.path == "/courses.aspx":
        row = anchor.find_parent("tr")
        cells = row.find_all("td") if row else []
        if len(cells) == 3 and re.fullmatch(r"course=c-[a-z0-9-]+", target.query, re.I):
            label = clean_space(cells[2].get_text(" "))
            deadline = _safe_parse_date(label) if re.fullmatch(_DATE, label) else None
            if deadline and deadline >= today:
                return 6
    return 0


def saifr_school(page: Page) -> dict:
    """Use the school heading, not any subsequent workshop's schedule."""
    url = urlsplit(page.url)
    event = re.fullmatch(r"/([a-z0-9-]+(20\d\d))/?", url.path)
    if url.hostname not in _SAIFR or not event:
        return {}
    soup = BeautifulSoup(page.html, "html.parser")
    title = soup.select_one("h1")
    home = soup.select_one(".tabcontent")
    if not title or not home:
        return {}
    title = clean_space(title.get_text(" "))
    if not re.search(r"\bschool\b", title, re.I):
        return {}
    heading = next((h for h in soup.select("h3") if event[2] in h.get_text()), None)
    dates = _date_ranges(clean_space(heading.get_text(" "))) if heading else []
    venue = heading.find_next_sibling("h4") if heading else None
    venue_text = clean_space(venue.get_text(" ")) if venue else ""
    if len(dates) != 1 or not venue_text.endswith("São Paulo, Brazil"):
        return {}
    if "ICTP-SAIFR" not in title and "ICTP-SAIFR" not in venue_text:
        return {}
    text = clean_space(home.get_text(" "))
    closed = bool(re.search(r"\bapplications? (?:is |are )?(?:now )?closed\b", text, re.I))
    pending = re.search(r"online application \(opening soon\)", text, re.I)
    deadline = re.search(r"\b(?:Application )?deadline:\s*(" + _DATE + ")", text, re.I)
    end_of_call = _safe_parse_date(deadline[1]) if deadline else None
    path = "/applications/" + event[1]
    forms = {f"https://sis.ictp-saifr.org{path}", f"https://sis.ictp-saifr.org/login?redir={path}"}
    form = next((a["href"] for a in home.select("a[href]") if a["href"] in forms), "")
    if not closed and not ((form or pending) and end_of_call):
        return {}
    start, end, interval = dates[0]
    result = dict(
        programme_confirmed=True, title=title, organizer="CLAF / ICTP-SAIFR" if title.startswith("CLAF/") else "ICTP-SAIFR",
        topic_text=f"{title} {text}",
        start_date=start, end_date=end, duration_evidence=interval,
        location="São Paulo, Brazil", mode_evidence=venue_text,
        deadline=end_of_call, deadline_evidence=deadline[0] if deadline else "",
        application_link=page.url if closed or pending else form,
    )
    if closed:
        result["deadline_status"] = "closed"
    elif pending:
        result.update(deadline_status="not_open", opening_evidence=pending[0])
    paragraphs = [clean_space(node.get_text(" ")) for node in home.select("p")]
    if paragraphs and len(paragraphs[0]) >= 40:
        result["summary"] = paragraphs[0].split(". ")[0].rstrip(".") + "."
    audience = re.search(
        r"(?:The school is (?:primarily )?(?:intended for|aimed at)|Graduate students and young researchers|"
        r"The school will explore both theoretical and experimental aspects)[^.]{10,450}\."
        r"(?: Highly motivated students [^.]{10,200}\.)?", text, re.I,
    )
    if audience and "student" in audience[0].lower():
        result["eligibility"] = audience[0]
    fee = re.search(r"There is no registration fee\b[^.]*\.", text, re.I)
    if fee:
        result.update(fee="no registration fee", fee_evidence=fee[0])
        if "limited funds are available for travel and local expenses" in fee[0].lower():
            result.update(funding_available=True, funding_type=["travel support"],
                          funding_evidence=fee[0], funding_scope=fee[0])
    return result


def cshl_course(page: Page) -> dict:
    """Match the course code and edition to the application form and residential cost."""
    url = urlsplit(page.url)
    code = re.fullmatch(r"course=(c-[a-z0-9-]+)", url.query, re.I)
    if url.hostname != _CSHL or url.path != "/courses.aspx" or not code:
        return {}
    soup = BeautifulSoup(page.html, "html.parser")
    title = soup.select_one(".ctitle16")
    dates = soup.select(".cdate16")
    if not title or len(dates) < 2 or soup.select_one("#pastBox:not(.d-none)"):
        return {}
    # Responsive variants repeat the same date before the deadline block.
    calendar = clean_space(" ".join(node.get_text(" ") for node in dates))
    ranges = _date_ranges(calendar)
    match = re.search(r"Application (?:& Materials )?Deadline\s*:\s*(" + _DATE + ")", calendar, re.I)
    deadline = _safe_parse_date(match[1]) if match else None
    cost = re.search(
        r"(?:Cost \((?:includes food and housing|including board and lodging)\)|Tuition, Room & Board)"
        r"\s*:\s*\$\s*(\d+(?:,\d{3})*) USD\b", page.text, re.I,
    )
    campus = re.search(r"reside on campus for the duration of the course", page.text, re.I)
    if len(ranges) != 1 or not (deadline and cost and campus):
        return {}
    start, end, interval = ranges[0]
    for anchor in soup.select("a[href]"):
        target = urlsplit(urljoin(page.url, anchor["href"]))
        if (target.netloc == _CSHL and target.scheme == "https" and target.path == "/coursesapplication.aspx"
                and parse_qs(target.query.lower()) == {"course": [code[1].lower()], "year": [str(start.year)[2:]]}):
            return dict(
                programme_confirmed=True, title=clean_space(title.get_text(" ")), organizer="Cold Spring Harbor Laboratory",
                start_date=start, end_date=end, duration_evidence=interval,
                deadline=deadline, deadline_evidence=match[0], application_link=target.geturl(),
                mode="in-person", mode_evidence=campus[0], location="Cold Spring Harbor, NY, USA",
                fee=f"USD {cost[1]}", fee_evidence=cost[0],
                # Optional aid requests or pending proposals are not awards.
                funding_available=None, funding_type=[], funding_evidence="", funding_scope="",
            )
    return {}
