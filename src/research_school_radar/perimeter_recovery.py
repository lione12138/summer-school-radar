"""Verify a recent Perimeter school page against its own live application notice."""
from datetime import date, datetime, timedelta, timezone
import re

from bs4 import BeautifulSoup
import requests

from .run_date import current_date
from .collect import DEFAULT_TIMEOUT, _HEADERS
from .date_extraction import _date_ranges, _safe_parse_date
from .http_cache import HttpCache
from .models import Page, Source
from .utils import clean_space


_SCHOOL = "https://perimeterinstitute.ca/training/undergraduate-summer-programs/undergraduate-summer-school"
_JOB = re.compile(r"https://academicjobsonline\.org/ajo/jobs/([0-9]+)")


def _live_match(job: str, start: date, end: date, deadline: date) -> bool:
    try:
        response = requests.get(job, headers=_HEADERS, timeout=DEFAULT_TIMEOUT, allow_redirects=False)
    except requests.RequestException:
        return False
    if response.status_code != 200 or response.url != job:
        return False
    soup = BeautifulSoup(response.text, "html.parser")
    text = clean_space(soup.get_text(" "))
    # This notice also advertises a longer paid internship. Match only the
    # school's date sentence and never import remuneration or dates from it.
    if (
        f"Program ID: PI-Academic Programs-{start.year}UNDER [#{job.rsplit('/', 1)[1]}]" not in text
        or f"Program Title: {start.year} Undergraduate Summer Programs" not in text
        or "Perimeter Institute for Theoretical Physics" not in text
        or re.findall(r"Appl Deadline:\s*(\d{4}/\d{2}/\d{2})\b", text) != [deadline.strftime("%Y/%m/%d")]
        or re.search(r"\b(?:closed|expired|withdrawn|cancelled|canceled)\b", text, re.I)
        or not any(a.get_text(strip=True) == "Apply" for a in soup.find_all("a", href=job + "/apply"))
    ):
        return False
    dates = re.findall(r"in-person summer school in theoretical physics ([A-Za-z]+ \d{1,2}[-–]\d{1,2})\.", text)
    ranges = _date_ranges(f"{dates[0]}, {start.year}") if len(dates) == 1 else []
    return len(ranges) == 1 and ranges[0][:2] == (start, end)


def recover_perimeter(
    pages: list[Page], sources: list[Source], http_cache: HttpCache | None, collection_errors: list[str],
) -> list[Page]:
    """Return only extra evidence pages. Never change the original failed attempt."""
    source = next((s for s in sources if s.enabled and s.url == _SCHOOL), None)
    if not source or not http_cache or any(page.url == _SCHOOL for page in pages):
        return []
    if not any(error.startswith(f"{source.name}: 403 ") and error.endswith(_SCHOOL) for error in collection_errors):
        return []
    entry = http_cache.get(_SCHOOL)
    if (not entry or entry.get("status_code") != 200 or entry.get("requested_url") != _SCHOOL
            or entry.get("final_url") != _SCHOOL or not isinstance(entry.get("text"), str)):
        return []
    try:
        fetched = datetime.fromisoformat(str(entry.get("fetched_at")))
    except ValueError:
        return []
    if not fetched.tzinfo or not timedelta() <= datetime.now(timezone.utc) - fetched <= timedelta(
        days=min(14, http_cache.stale_if_error_max_age_days)
    ):
        return []
    soup = BeautifulSoup(entry["text"], "html.parser")
    body = soup.select_one(".block-field-block--node--landing-page--body .field--body")
    jobs = {a["href"] for a in soup.select("a[href]") if _JOB.fullmatch(a["href"])}
    if len(jobs) != 1 or not body:
        return []
    text = clean_space(soup.get_text(" "))
    course = clean_space(body.get_text(" "))
    ranges = _date_ranges(course)
    due = re.findall(r"Applications are now OPEN Deadline: ([A-Za-z]+ \d{1,2}, \d{4})", text)
    if "Perimeter Institute will host a two-week undergraduate school" not in course or len(ranges) != 1 or len(due) != 1:
        return []
    start, end, _ = ranges[0]
    deadline = _safe_parse_date(due[0])
    if not deadline or not current_date(date.today) <= deadline < start or not _live_match(jobs.pop(), start, end, deadline):
        return []
    cached = http_cache.response_on_error(_SCHOOL, reason="403_perimeter_application_verified")
    if not cached or cached.text != entry["text"]:
        return []
    title = clean_space(soup.title.get_text(" ")) if soup.title else source.name
    return [Page(_SCHOOL, title, text, entry["text"], source, fetched.date())]
