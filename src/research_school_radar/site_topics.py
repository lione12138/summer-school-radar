from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from typing import Any

from .run_date import current_date
from .programme_catalog import catalogue_deadline_status
from .site_assets import render_template
from .site_components import bilingual
from .site_layout import footer_section, site_nav
from .site_localization import language_urls
from .site_programme import edition_fields, edition_order
from .site_seo import OG_IMAGE, SITE_URL, seo_head


MIN_TOPIC_PROGRAMMES = 2


@dataclass(frozen=True, slots=True)
class TopicFacet:
    key: str
    title: str
    title_zh: str
    description: str
    description_zh: str
    signals: frozenset[str]


TOPIC_FACETS = (
    TopicFacet(
        "ai-computing",
        "AI & Computing Summer Schools",
        "人工智能与计算机暑校",
        "Verified summer schools, winter schools and research training in AI, machine learning, computing, robotics and related technologies.",
        "汇总人工智能、机器学习、计算机、机器人及相关技术方向的已核实暑校、冬校与科研训练项目。",
        frozenset(
            {
                "ai",
                "artificial intelligence",
                "machine learning",
                "deep learning",
                "robotics",
                "computing",
                "computer science",
                "computer vision",
                "human-computer interaction",
                "computer graphics",
                "cybersecurity",
                "software engineering",
                "technology strategy",
                "natural language processing",
            }
        ),
    ),
    TopicFacet(
        "data-analysis",
        "Data Analysis & Statistics Schools",
        "数据分析与统计学暑校",
        "Research-training programmes in data analysis, statistics, data science, computational methods and scientific data technologies.",
        "面向数据分析、统计学、数据科学、计算方法和科研数据技术的研究训练项目。",
        frozenset(
            {
                "data analysis",
                "data science",
                "statistics",
                "data technologies",
                "computational social science",
                "scientific computing",
                "corpus linguistics",
            }
        ),
    ),
    TopicFacet(
        "social-sciences",
        "Social Science Research Schools",
        "社会科学研究暑校",
        "Verified interdisciplinary training in computational social science, policy, economics, sociology and social research methods.",
        "汇总计算社会科学、公共政策、经济学、社会学和社会研究方法方向的跨学科训练项目。",
        frozenset(
            {
                "social science",
                "computational social science",
                "economics",
                "policy",
                "sociology",
                "political science",
                "international relations",
                "international law",
                "criminal justice",
                "education research",
                "social science methods",
                "social research",
            }
        ),
    ),
    TopicFacet(
        "linguistics-language",
        "Linguistics & Language Technology Schools",
        "语言学与语言技术暑校",
        "Summer schools and research training in linguistics, computational linguistics, corpus methods and language technology.",
        "汇总语言学、计算语言学、语料库方法与语言技术方向的暑校和科研训练项目。",
        frozenset(
            {
                "linguistics",
                "computational linguistics",
                "corpus linguistics",
                "natural language processing",
                "language technology",
            }
        ),
    ),
    TopicFacet(
        "environment-earth",
        "Environment, Earth & Water Schools",
        "环境、地球与水科学暑校",
        "Research schools covering hydrology, water resources, climate, environmental science, geoscience and sustainability.",
        "汇总水文学、水资源、气候、环境科学、地球科学和可持续发展方向的研究暑校。",
        frozenset(
            {
                "hydrology",
                "flood",
                "groundwater",
                "water resources",
                "climate",
                "climate change",
                "environmental science",
                "environmental engineering",
                "geoscience",
                "geology",
                "geography",
                "oceanography",
                "atmospheric science",
                "agriculture",
                "digital agriculture",
                "sustainability",
                "ecology",
            }
        ),
    ),
    TopicFacet(
        "life-sciences",
        "Life Science Research Schools",
        "生命科学研究暑校",
        "Verified short research training in biology, bioinformatics, food systems, health and related life sciences.",
        "汇总生物学、生物信息学、食品系统、健康及相关生命科学方向的短期科研训练项目。",
        frozenset(
            {"biology", "bioinformatics", "biomedicine", "health", "food systems", "life science", "neuroscience",
             "life sciences", "public health", "epidemiology", "medicine", "biomedical research", "virology",
             "structural biology", "biophysics", "computational neuroscience", "musculoskeletal science"}
        ),
    ),
    TopicFacet(
        "mathematics", "Mathematics Research Schools", "数学研究暑校",
        "Training in mathematics, geometry, probability, dynamical systems and mathematical physics.",
        "涵盖数学、几何、概率论、动力系统和数学物理的科研训练项目。",
        frozenset({"mathematics", "applied mathematics", "probability", "mathematical physics",
                   "dynamical systems", "optimization", "geometry", "algebra", "number theory"}),
    ),
    TopicFacet(
        "physics", "Physics & Astronomy Schools", "物理与天文学暑校",
        "Research training in physics, astronomy, space science and astrophysics.",
        "涵盖物理学、天文学、空间科学和天体物理学的研究学校和短期培训。",
        frozenset({"physics", "mathematical physics", "quantum information", "astrophysics", "astronomy",
                   "cosmology", "condensed matter", "neutron science", "muon science", "statistical physics",
                   "space science", "geophysical fluid dynamics", "fluid dynamics", "biophysics",
                   "high pressure research"}),
    ),
    TopicFacet(
        "engineering", "Engineering Research Schools", "工程研究暑校",
        "Training in engineering, robotics, manufacturing and materials science.",
        "涵盖工程学、机器人、制造与材料科学的科研训练项目。",
        frozenset({"engineering", "chemical engineering", "environmental engineering", "electrical engineering",
                   "mechanical engineering", "materials science", "software engineering", "robotics",
                   "manufacturing", "additive manufacturing", "battery research"}),
    ),
    TopicFacet(
        "chemistry", "Chemistry Research Schools", "化学研究暑校",
        "Research training in chemistry, chemical engineering and green chemistry.",
        "涵盖化学、化学工程及绿色化学的科研训练项目。",
        frozenset({"chemistry", "chemical engineering", "green chemistry"}),
    ),
    TopicFacet(
        "humanities", "Humanities Research Schools", "人文学科研究暑校",
        "Study history, philosophy, archaeology, literature and digital humanities through research training.",
        "涵盖历史学、哲学、考古学、文学与数字人文的短期科研训练项目。",
        frozenset({"history", "philosophy", "archaeology", "literature", "digital humanities", "critical theory"}),
    ),
)


def available_topic_pages(
    programmes: list[dict[str, Any]],
    *,
    minimum: int = MIN_TOPIC_PROGRAMMES,
) -> list[tuple[TopicFacet, list[dict[str, Any]]]]:
    pages = []
    for facet in TOPIC_FACETS:
        matches = [programme for programme in programmes if _matches(programme, facet)]
        if len(matches) >= minimum:
            pages.append((facet, matches))
    return pages


def render_topic_page(
    facet: TopicFacet,
    programmes: list[dict[str, Any]],
    site_config: dict[str, Any],
) -> str:
    path = f"topics/{facet.key}.html"
    canonical = SITE_URL + path
    # Keep every programme in a single section. Sort verified open calls by
    # the deadline of the edition we actually link to, not the latest edition.
    rows = [(programme, _featured_edition(programme)) for programme in programmes]
    rows.sort(key=lambda row: edition_order(row[1]))
    groups = []
    for key, label, label_zh in (
        ("open", "Applications open", "申请开放"),
        ("uncertain", "Application status unconfirmed", "申请状态待核实"),
        ("closed", "Past calls", "已截止项目"),
    ):
        cards = [
            _programme_card(programme, edition) for programme, edition in rows
            if catalogue_deadline_status(edition) == key
        ]
        if cards:
            groups.append({"key": key, "label": bilingual(label, label_zh), "cards": cards})
    return render_template(
        "topic.html",
        title=facet.title,
        title_zh=facet.title_zh,
        seo_head=seo_head(
            canonical,
            facet.description,
            site_config,
            title=f"{facet.title} | Summa",
            asset_prefix="../",
            image_alt=f"{facet.title} on Summa",
            alternates=language_urls(path),
        ),
        jsonld=_topic_jsonld(facet, [programme for programme, _ in rows], path),
        nav=site_nav(home="../index.html", root="../"),
        bilingual_title=bilingual(facet.title, facet.title_zh),
        description=bilingual(facet.description, facet.description_zh),
        count=_topic_counts(programmes),
        groups=groups,
        footer=footer_section(current_date(date.today).isoformat(), root="../"),
    )


def render_topic_links(pages: list[tuple[TopicFacet, list[dict[str, Any]]]]) -> str:
    links = [
        {
            "subject": facet.key,
            "href": f"topics/{facet.key}.html",
            "title": bilingual(facet.title, facet.title_zh),
            "count": _topic_counts(programmes),
        }
        for facet, programmes in pages
    ]
    return render_template("home/topic_links.html", links=links) if links else ""


def _featured_edition(programme: dict[str, Any]) -> dict[str, Any]:
    editions = programme.get("editions") or [programme.get("latest_edition") or {}]
    return min(editions, key=edition_order)


def _topic_counts(programmes: list[dict[str, Any]]) -> str:
    # Count distinct programmes, even when several editions remain open.
    statuses = [catalogue_deadline_status(_featured_edition(programme)) for programme in programmes]
    opened, archived, uncertain = (statuses.count(state) for state in ("open", "closed", "uncertain"))
    return bilingual(
        f"{opened} open · {archived} archived" + (f" · {uncertain} unconfirmed" if uncertain else ""),
        f"开放 {opened} · 历史 {archived}" + (f" · 待核实 {uncertain}" if uncertain else ""),
    )


def _programme_card(programme: dict[str, Any], edition: dict[str, Any]) -> str:
    count = len(programme.get("editions") or [])
    return render_template(
        "topic/programme_card.html",
        href=f"../programmes/{programme['slug']}.html",
        title=bilingual(str(programme.get("title") or "Programme"), str(programme.get("title_zh") or "")),
        organizer=bilingual(
            str(programme.get("organizer") or "Organizer not stated"),
            str(programme.get("organizer_zh") or ""),
        ),
        edition_count=bilingual(f"{count} verified editions", f"已核实 {count} 届") if count > 1 else "",
        state=catalogue_deadline_status(edition),
        **edition_fields(edition),
    )


def _matches(programme: dict[str, Any], facet: TopicFacet) -> bool:
    topics = {_normalize_topic(topic) for topic in programme.get("primary_topics", programme.get("topics", []))}
    signals = {_normalize_topic(signal) for signal in facet.signals}
    return bool(topics & signals)


def _normalize_topic(value: object) -> str:
    return " ".join(str(value).strip().casefold().replace("&", "and").split())


def _topic_jsonld(
    facet: TopicFacet,
    programmes: list[dict[str, Any]],
    path: str,
) -> str:
    items = [
        {
            "@type": "ListItem",
            "position": index,
            "name": str(programme.get("title") or "Research training programme"),
            "url": SITE_URL + f"en/programmes/{programme['slug']}.html",
        }
        for index, programme in enumerate(programmes, start=1)
    ]
    payload = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": facet.title,
        "url": SITE_URL + "en/" + path,
        "description": facet.description,
        "image": OG_IMAGE,
        "mainEntity": {"@type": "ItemList", "itemListElement": items},
    }
    encoded = json.dumps(payload, ensure_ascii=False, indent=2)
    encoded = encoded.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return render_template("components/jsonld.html", payload=encoded)
