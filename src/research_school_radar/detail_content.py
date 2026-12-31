"""Validate optional, source-linked editorial sections for programme details."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from .edition_links import _usable
from .urls import safe_external_url

if TYPE_CHECKING:
    from .models import Candidate


# Reviewed restrictions and instructions can refine an existing edition.
# No section can grant funding or worldwide access.
SCOPE_CHECKS = frozenset({"us_study_or_work", "university_exclusion"})
NARRATIVE_CHECKS = frozenset({"overview", "audience", "context"})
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
        if 'check' in item:
            if (not all(isinstance(item.get(k), str) and item[k].strip()
                        for k in ('check', 'starts', 'closes', 'portal'))
                    or item['check'] not in _SECTION_CHECKS
                    or any(has_navigation(section[k]) or '\n\n' not in section[k]
                           or len(section[k].partition('\n\n')[0]) > 210 for k in ('text', 'text_zh'))):
                continue
            section.update({k: item[k].strip() for k in ('check', 'starts', 'closes', 'portal')})
            section['identity'] = item.get('identity') if isinstance(item.get('identity'), str) else ''
        result.append(section)
    return result


def _host(url: str) -> str:
    return (urlsplit(url).hostname or '') if _usable(url) else ''


def _matches_call(c: Candidate, section: dict[str, str]) -> bool:
    if (c.source_layer not in {'1', '1.5', '2'} or c.source_conflicts or c.sessions
            or not c.start_date or not c.deadline or c.deadline >= c.start_date
            or c.start_date.isoformat() != section['starts'] or c.deadline.isoformat() != section['closes']
            or c.application_link != section['portal']):
        return False
    origin, portal = _host(c.source_url), _host(c.application_link)
    source = _host(section['source_url'])
    if not (source and origin and portal):
        return False
    if section['identity'] and section['identity'] != c.identity_key:
        return False
    if section['check'] in NARRATIVE_CHECKS:
        return bool(section['identity']) and source == origin
    if source == origin:
        return True
    # Cross-host instructions must belong to this exact registered call.
    # A different posting on a shared application platform cannot qualify.
    return (c.source_layer == '1' and c.registry_id == c.source_url and bool(c.identity_key)
            and c.evidence_sources.get('application_link') == c.source_url
            and source == portal and section['check'] != 'meal_credit'
            and section['identity'] == c.identity_key
            and (section['source_url'] == c.application_link
                 or section['source_url'] == f'https://{portal}/how-to-apply/'))


def edition_sections(c: Candidate) -> list[dict[str, str]]:
    """Drop stale annotations from both the long-form page and the short list."""
    sections = normalize_detail_sections(c.detail_sections)
    return [s for s in sections if 'check' not in s or _matches_call(c, s)]


def reviewed_notes(c: Candidate) -> dict[str, tuple[str, str, str]]:
    """Use the two opening paragraphs as one bilingual, attributed note."""
    notes = {}
    ambiguous = set()
    for section in edition_sections(c):
        if (key := section.get('check')) and key not in NARRATIVE_CHECKS:
            group = 'access' if key in SCOPE_CHECKS else key
            if group in notes:
                ambiguous.add(group)
            notes[group] = (key, section)
    return {key: (s['text'].partition('\n\n')[0], s['text_zh'].partition('\n\n')[0], s['source_url'])
            for group, (key, s) in notes.items() if group not in ambiguous}
