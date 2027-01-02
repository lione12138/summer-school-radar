"""Validate optional, source-linked editorial sections for programme details."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlsplit

from .edition_links import _usable
from .residential_costs import matches_project_costs
from .urls import safe_external_url

if TYPE_CHECKING:
    from .models import Candidate


# Reviewed restrictions and instructions can refine an existing edition.
# No section can grant funding or worldwide access.
SCOPE_CHECKS = frozenset({"us_study_or_work", "university_exclusion"})
NARRATIVE_CHECKS = frozenset({"overview", "audience", "context", "project_costs"})
_SECTION_CHECKS = SCOPE_CHECKS | NARRATIVE_CHECKS | {"references", "documents", "meal_credit"}


def has_navigation(text: str) -> bool:
    return bool(re.search(
        r"\b(?:john doe|skip to (?:main )?content|my playlists?|login register|"
        r"your browser does not support|cookie (?:settings|policy)|home research news about)\b"
        r"|登录 注册|我的播放列表|浏览器不支持|首页 研究 新闻|菜单 关于 讲者",
        text, re.I,
    ))


def normalize_detail_sections(value: object) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        if not isinstance(item, dict):
            continue
        fields = ('heading', 'heading_zh', 'text', 'text_zh', 'source_url')
        if not all(isinstance(item.get(key), str) and item[key].strip() for key in fields):
            continue
        source = safe_external_url(item['source_url'])
        if not source:
            continue
        if len(item['text'].strip().split('\n\n')) != len(item['text_zh'].strip().split('\n\n')):
            continue
        section = {**{key: item[key].strip() for key in fields}, 'source_url': source}
        if 'session_schedule' in item:
            schedule = item['session_schedule']
            if 'check' not in item or not isinstance(schedule, str) or not schedule.strip():
                continue
            section['session_schedule'] = schedule.strip()
        if 'check' in item:
            if (not all(isinstance(item.get(k), str) and item[k].strip()
                        for k in ('check', 'starts', 'closes', 'portal'))
                    or item['check'] not in _SECTION_CHECKS
                    or any(has_navigation(section[k]) or '\n\n' not in section[k]
                           or len(section[k].partition('\n\n')[0]) > 210 for k in ('text', 'text_zh'))):
                continue
            section.update({k: item[k].strip() for k in ('check', 'starts', 'closes', 'portal')})
            section['identity'] = item.get('identity') if isinstance(item.get('identity'), str) else ''
            if item['check'] == 'project_costs':
                anchors = ('ends', 'fee_quote', 'costs_quote')
                if not all(isinstance(item.get(k), str) and item[k].strip() for k in anchors):
                    continue
                section.update({k: item[k].strip() for k in anchors})
        result.append(section)
    return result


def _host(url: str) -> str:
    return (urlsplit(url).hostname or '') if _usable(url) else ''


def _call_host(c: Candidate, url: str, *, portal: bool = False) -> str:
    """Keep exact audited form IDs and language selectors, never a redirect URL."""
    if host := _host(url):
        return host
    if (c.source_layer != "1" or not c.identity_key or c.registry_id != c.source_url
            or url not in (c.source_url, c.application_link) or not safe_external_url(url)
            or c.evidence_sources.get("application_link") not in (c.source_url, c.application_link)):
        return ""
    parts = urlsplit(url)
    # SlideRoom routes by fragment. Keep the full program ID for the exact
    # portal comparison, and never treat this route as a source of evidence.
    if (portal and c.source_url != url and c.evidence_sources.get("application_link") == c.source_url
            and re.fullmatch(r"https://[a-z0-9]+(?:-[a-z0-9]+)*\.slideroom\.com/"
                             r"#/permalink/program/[1-9][0-9]*", url)):
        return parts.hostname or ""
    if (parts.fragment or not re.fullmatch(
            r"(?:pNid=\d+|id=[A-Za-z0-9_-]+(?:&route=shorturl)?|lang=[a-z]{2}|RF=[A-Z]+)", parts.query)):
        return ""
    # A university slug may include a percent-encoded non-ASCII character.
    path = unquote(parts.path)
    if not re.fullmatch(r"[\w./-]+", path) or path.count("/") != parts.path.count("/"):
        return ""
    return _host(parts._replace(path=path, query="").geturl())


def duration_binding(c: Candidate) -> str:
    timing = "flexible" if c.flexible_research_dates else "undated"
    return f"{timing} {c.duration_days} days: {c.duration_evidence}"


def matches_undated_notes(c: Candidate, rule: dict) -> bool:
    """Without a fixed start, bind only editorial copy to the exact duration quote."""
    fields = rule.get("fields")
    year = rule.get("edition_year")
    if (not isinstance(fields, dict) or not fields.keys() <= {"title_zh", "detail_sections"}
            or rule.get("note") or rule.get("status", "update") != "update" or c.start_date or c.end_date
            or not c.deadline or year != c.deadline.year or not c.identity_key.endswith(f":{year}")
            or rule.get("identity_key") != c.identity_key or rule.get("url") != c.source_url):
        return False
    items = normalize_detail_sections(fields.get("detail_sections"))
    return bool(items and len(items) == len(fields["detail_sections"])
                and all(s.get("check") and _matches_call(c, s) for s in items))


def session_schedule(c: Candidate) -> str:
    """Keep each selectable block, including the absence of a per-block deadline."""
    return "\n".join(f"{s.name} | {s.start_date} | {s.end_date} | {s.application_deadline or '-'}"
                     for s in c.sessions)


def _matches_sessions(c: Candidate, section: dict[str, str]) -> bool:
    # A shared checklist is safe only when all blocks use the same call.
    if (c.source_layer != "1" or c.registry_id != c.source_url or not c.identity_key
            or section["identity"] != c.identity_key or len(c.sessions) < 2
            or section["check"] not in {"audience", "context", "documents", "references"}
            or section.get("session_schedule") != session_schedule(c)
            or section["source_url"] not in (c.source_url, c.application_link)):
        return False
    origins = c.evidence_sources
    return (all(origins.get(k) == c.source_url for k in ("start_date", "end_date", "sessions", "duration_days"))
            and all(origins.get(k) in (c.source_url, c.application_link) and
                    _host(origins[k]) == _host(c.source_url) for k in ("deadline", "application_link"))
            and {s.application_deadline for s in c.sessions} in ({None}, {c.deadline})
            and all(s.duration_days > 0 for s in c.sessions)
            and min(s.start_date for s in c.sessions) == c.start_date
            and max(s.end_date for s in c.sessions) == c.end_date
            and max(s.duration_days for s in c.sessions) == c.duration_days)


def _matches_call(c: Candidate, section: dict[str, str]) -> bool:
    if (c.source_layer not in {'1', '1.5', '2'} or c.source_conflicts
            or not c.deadline or c.deadline.isoformat() != section['closes']
            or c.application_link != section['portal']):
        return False
    if c.start_date:
        if c.deadline >= c.start_date or c.start_date.isoformat() != section['starts']:
            return False
    elif (c.end_date or c.source_layer != "1" or c.registry_id != c.source_url
          or not c.duration_days or not c.duration_evidence.strip()
          or not c.identity_key.endswith(f":{c.deadline.year}") or section['identity'] != c.identity_key
          or section['starts'] != duration_binding(c)
          or section['check'] not in NARRATIVE_CHECKS | {"documents", "references"}):
        return False
    origin = _call_host(c, c.source_url)
    portal = _call_host(c, c.application_link, portal=True)
    source = _call_host(c, section['source_url'])
    if not (source and origin and portal):
        return False
    if section['identity'] and section['identity'] != c.identity_key:
        return False
    if c.sessions or "session_schedule" in section:
        return source == origin and _matches_sessions(c, section)
    if section['check'] == 'project_costs':
        return bool(section['identity']) and matches_project_costs(c, section)
    if section['check'] in NARRATIVE_CHECKS:
        return bool(section['identity']) and source == origin
    if source == origin:
        return True
    if (c.reviewed_form == (c.source_url, section["source_url"])
            and section["check"] in {"documents", "references"}
            and c.source_layer == "1" and c.registry_id == c.source_url == c.application_link
            and c.evidence_sources.get("application_link") == c.source_url
            and c.start_date and c.identity_key and section["identity"] == c.identity_key):
        return True
    # Cross-host instructions must belong to this exact registered call.
    # A different posting on a shared application platform cannot qualify.
    return (c.source_layer == '1' and c.registry_id == c.source_url and bool(c.identity_key)
            and c.evidence_sources.get('application_link') == c.source_url
            and source == portal and section['check'] != 'meal_credit'
            and section['identity'] == c.identity_key
            and (section['source_url'] == c.application_link
                 or (_usable(c.application_link) and section['source_url'] == f'https://{portal}/how-to-apply/')))


def edition_sections(c: Candidate, *, include_short: bool = False) -> list[dict[str, str]]:
    """Drop stale annotations from both the long-form page and the short list."""
    sections = normalize_detail_sections(c.detail_sections)
    current = [s for s in sections if 'check' not in s or _matches_call(c, s)]
    if c.reviewed_call:
        from .call_notes import current_call_notes
        current.extend(current_call_notes(c, include_short=include_short))
    return current


def reviewed_notes(c: Candidate) -> dict[str, tuple[str, str, str]]:
    """Use the two opening paragraphs as one bilingual, attributed note."""
    notes = {}
    ambiguous = set()
    for section in edition_sections(c, include_short=True):
        if (key := section.get('check')) and key not in NARRATIVE_CHECKS:
            group = 'access' if key in SCOPE_CHECKS else key
            if group in notes:
                ambiguous.add(group)
            notes[group] = (key, section)
    return {key: (s['text'].partition('\n\n')[0], s['text_zh'].partition('\n\n')[0], s['source_url'])
            for group, (key, s) in notes.items() if group not in ambiguous}
