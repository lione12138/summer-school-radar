from __future__ import annotations

from datetime import date, datetime, timedelta
from urllib.parse import quote, urlencode

from .run_date import current_date
from .site_paths import slug


def _times(deadline: date, cutoff: dict[str, str] | None, *, compact: bool = True) -> tuple[str, str]:
    if cutoff:
        start = datetime.fromisoformat(cutoff["utc"].replace("Z", "+00:00"))
        fmt = "%Y%m%dT%H%M%SZ" if compact else "%Y-%m-%dT%H:%M:%SZ"
        return start.strftime(fmt), (start + timedelta(minutes=1)).strftime(fmt)
    fmt = "%Y%m%d" if compact else "%Y-%m-%d"
    return deadline.strftime(fmt), (deadline + timedelta(days=1)).strftime(fmt)


def google_calendar_url(deadline: date, title: str, url: str, *, cutoff: dict[str, str] | None = None) -> str:
    summary, description = _calendar_event(deadline, title, url, cutoff)
    start, end = _times(deadline, cutoff)
    params = {
        "action": "TEMPLATE",
        "text": summary,
        "dates": f"{start}/{end}",
        "details": description,
    }
    return "https://calendar.google.com/calendar/render?" + urlencode(params)


def outlook_calendar_url(deadline: date, title: str, url: str, *, cutoff: dict[str, str] | None = None) -> str:
    summary, description = _calendar_event(deadline, title, url, cutoff)
    start, end = _times(deadline, cutoff, compact=False)
    params = {
        "path": "/calendar/action/compose",
        "rru": "addevent",
        "subject": summary,
        "startdt": start,
        "enddt": end,
        "allday": "false" if cutoff else "true",
        "body": description,
    }
    return "https://outlook.live.com/calendar/0/deeplink/compose?" + urlencode(params)


def calendar_data_url(deadline: date, title: str, url: str, *, cutoff: dict[str, str] | None = None) -> str:
    start, end = _times(deadline, cutoff)
    stamp = current_date(date.today).strftime("%Y%m%d")
    uid = f"{deadline:%Y%m%d}-{slug(title)}@research-seasonal-school-radar"
    summary, description = map(_ics_text, _calendar_event(deadline, title, url, cutoff))
    ics = "\r\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//Summa//EN",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{stamp}T000000Z",
            f"DTSTART:{start}" if cutoff else f"DTSTART;VALUE=DATE:{start}",
            f"DTEND:{end}" if cutoff else f"DTEND;VALUE=DATE:{end}",
            f"SUMMARY:{summary}",
            f"DESCRIPTION:{description}",
            "END:VEVENT",
            "END:VCALENDAR",
            "",
        ]
    )
    return "data:text/calendar;charset=utf-8," + quote(ics)


def calendar_filename(title: str) -> str:
    return f"{slug(title) or 'deadline'}-deadline.ics"


def _calendar_event(deadline: date, title: str, url: str, cutoff: dict[str, str] | None) -> tuple[str, str]:
    summary = f"Application deadline: {title}"
    clock = " " + cutoff["official"] if cutoff else ""
    description = f"Apply by {deadline.isoformat()}{clock}." + (f" Source: {url}" if url else "")
    return summary, description


def _ics_text(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("\n", "\\n")
        .replace("\r", "")
        .replace(",", "\\,")
        .replace(";", "\\;")
    )
