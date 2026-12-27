from __future__ import annotations

from .audience_facets import LEVELS, audience_levels
from .browse_topics import candidate_topics, canonical_topics
from .localization import topic_zh
from .models import Candidate
from .site_assets import render_template
from .venue_facets import COUNTRIES, venue_facets


SUPPORT_LABELS = {
    "salary": ("Salary or stipend", "薪资或津贴"),
    "lodging": ("Accommodation", "住宿支持"),
    "meals": ("Meals", "餐食支持"),
    "travel": ("Travel support", "差旅支持"),
    "waiver": ("Registration grant or waiver", "注册费补助或减免"),
}


def support_types(candidate: Candidate) -> list[str]:
    # Only classify explicit participant labels and benefits. An included
    # hotel at the full self-funded price is not accommodation support.
    kinds = {name.casefold() for name in candidate.funding_type} if candidate.funding_available else set()
    benefits = {
        "salary": {"salary", "stipend", "fellowship"},
        "lodging": {"accommodation", "accommodation support", "housing", "housing support", "lodging"},
        "travel": {"travel grant", "travel support"},
        "meals": {"meals", "meal support"},
        "waiver": {"registration grant", "registration fee waiver", "fee waiver", "tuition waiver", "tuition fee waiver"},
    }
    return [key for key, labels in benefits.items() if kinds & labels]


def filter_values(candidate: Candidate) -> dict[str, str]:
    return {
        "country": "|".join(venue_facets(candidate).countries), "level": "|".join(audience_levels(candidate)),
        "month": candidate.deadline.strftime("%Y-%m") if candidate.deadline else "",
        "benefit": "|".join(support_types(candidate)),
    }


def render_filters(candidates: list[Candidate]) -> str:
    by_candidate = [candidate_topics(c) for c in candidates]
    topics = sorted(canonical_topics([t for tags in by_candidate for t in tags]), key=str.casefold)
    topic_options = [{"value": topic.lower(), "en": topic, "zh": topic_zh(topic)} for topic in topics]
    if any(not tags for tags in by_candidate):
        topic_options.append({"value": "unknown", "en": "Not confirmed", "zh": "暂未核实"})
    values = [filter_values(c) for c in candidates]
    options = []
    for name, en, zh, labels in [
        ("country", "Country or region", "国家或地区", {key: (key, zh) for key, zh in COUNTRIES.items()}),
        ("level", "Study or career stage", "适用学段或职业阶段", LEVELS),
        ("month", "Deadline month", "截止月份", {}),
        ("benefit", "Support type", "资助范围", SUPPORT_LABELS),
    ]:
        present = {v for row in values for v in row[name].split("|") if v}
        choices = [(v, *labels.get(v, (v, v))) for v in sorted(present)]
        if name in {"country", "level"} and any(not row[name] for row in values):
            choices.append(("unknown", "Not confirmed", "暂未核实"))
        options.append((name, en, zh, choices))
    return render_template("components/filters.html", topics=topic_options, options=options)


def render_pagination() -> str:
    return render_template("components/pagination.html")
