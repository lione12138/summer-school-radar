"""Validate optional, source-linked editorial sections for programme details."""
import re

from .urls import safe_external_url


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
        result.append({**{key: item[key].strip() for key in fields}, 'source_url': source})
    return result
