from __future__ import annotations

import re

from .localization import topic_zh
from .models import Candidate
from .site_assets import render_template


def canonical_topics(values: list[str]) -> list[str]:
    names = {}
    for raw in values:
        name = raw.strip()
        if name.casefold() in {"ai", "artificial intelligence"}:
            name = "artificial intelligence"
        if name:
            names.setdefault(name.casefold(), name)
    return list(names.values())


_COUNTRIES = {
    "Australia": "澳大利亚", "Austria": "奥地利", "Belgium": "比利时", "Canada": "加拿大",
    "China": "中国", "Denmark": "丹麦", "Finland": "芬兰", "France": "法国", "Germany": "德国",
    "Greece": "希腊", "India": "印度", "Italy": "意大利", "Japan": "日本", "Netherlands": "荷兰",
    "Norway": "挪威", "Portugal": "葡萄牙", "Singapore": "新加坡", "Spain": "西班牙",
    "Sweden": "瑞典", "Switzerland": "瑞士", "Thailand": "泰国", "Vietnam": "越南",
    "United Kingdom": "英国", "United States": "美国",
}
_LEVELS = {
    "undergraduate": ("Undergraduate", "本科生"),
    "master": ("Master’s", "硕士生"),
    "phd": ("Doctoral", "博士生"),
    "postdoc": ("Postdoctoral", "博士后"),
}
_SUPPORT = {
    "salary": ("Salary or stipend", "薪资或津贴"),
    "lodging": ("Accommodation", "住宿支持"),
    "meals": ("Meals", "餐食支持"),
    "travel": ("Travel support", "差旅支持"),
    "waiver": ("Registration grant or waiver", "注册费补助或减免"),
}


def filter_values(candidate: Candidate) -> dict[str, str]:
    # Only classify explicit participant labels and benefits. An included
    # hotel at the full self-funded price is not accommodation support.
    place = candidate.location.rsplit(",", 1)[-1].strip()
    place = {"USA": "United States", "US": "United States", "UK": "United Kingdom"}.get(place, place)
    country = place if place in _COUNTRIES else ""
    levels = re.split(r"[,;/]", candidate.target_level.casefold())
    audience = [key for key in _LEVELS if any(key in label.strip().split() for label in levels)]
    kinds = {name.casefold() for name in candidate.funding_type} if candidate.funding_available else set()
    benefits = {
        "salary": {"salary", "stipend", "fellowship"},
        "lodging": {"accommodation", "accommodation support"},
        "travel": {"travel grant", "travel support"},
        "meals": {"meals"},
        "waiver": {"registration grant", "registration fee waiver", "fee waiver", "tuition waiver"},
    }
    return {
        "country": country, "level": "|".join(audience),
        "month": candidate.deadline.strftime("%Y-%m") if candidate.deadline else "",
        "benefit": "|".join(key for key, labels in benefits.items() if kinds & labels),
    }


def render_filters(candidates: list[Candidate]) -> str:
    topics = sorted(canonical_topics([t for c in candidates for t in c.topic_keywords]), key=str.casefold)
    topic_options = [{"value": topic.lower(), "en": topic, "zh": topic_zh(topic)} for topic in topics]
    values = [filter_values(c) for c in candidates]
    options = []
    for name, en, zh, labels in [
        ("country", "Country or region", "国家或地区", {key: (key, zh) for key, zh in _COUNTRIES.items()}),
        ("level", "Study or career stage", "申请阶段", _LEVELS),
        ("month", "Deadline month", "截止月份", {}),
        ("benefit", "Support type", "资助范围", _SUPPORT),
    ]:
        present = {v for row in values for v in row[name].split("|") if v}
        choices = [(v, *labels.get(v, (v, v))) for v in sorted(present)]
        options.append((name, en, zh, choices))
    return render_template("components/filters.html", topics=topic_options, options=options)


def render_pagination() -> str:
    return render_template("components/pagination.html")
