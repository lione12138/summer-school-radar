from __future__ import annotations

from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

from bs4 import BeautifulSoup

from .atomic_io import write_text_atomic
from .models import Candidate
from .site_components import public_location, public_location_zh
from .site_localization import LANGUAGES, localize_html, read_i18n_contract, write_localized_page
from .site_paths import candidate_detail_filename
from .site_seo import SITE_DESCRIPTION, SITE_TITLE, canonical_path
from .site_snippets import candidate_metadata, distinguish_titles, programme_metadata
from .site_topics import TopicFacet


MetadataBuilder = Callable[[Any, str], tuple[str, str]]


def write_localized_site(
    output_dir: Path,
    *,
    index_html: str,
    sources_html: str,
    candidates: list[Candidate],
    programmes: list[dict[str, Any]],
    topic_pages: list[tuple[TopicFacet, list[dict[str, Any]]]],
    i18n_source: str,
) -> None:
    i18n = read_i18n_contract(i18n_source)
    text_map = _jsonld_translation_map(candidates, programmes, topic_pages)
    home_metadata = {
        "en": (SITE_TITLE, SITE_DESCRIPTION),
        "zh": (
            "有资助暑校、冬校与科研训练项目 | Summa",
            "查找各学科已核实的暑校、冬校和短期科研训练项目，比较申请截止日期、费用、资助、地点与历届信息。",
        ),
    }
    sources_metadata = {
        "en": (
            "Official Research Training Sources | Summa",
            "Browse the official universities, institutes and research networks monitored by Summa.",
        ),
        "zh": (
            "科研训练官方来源 | Summa",
            "浏览 Summa 持续监测的大学、研究机构和科研网络官方来源。",
        ),
    }
    # Render the English directory in place, with paths relative to the site
    # root. This also works under a project subdirectory without JavaScript.
    write_text_atomic(
        output_dir / "index.html",
        localize_html(
            index_html, language="en", page_path="", root_prefix="", i18n=i18n,
            title=SITE_TITLE, description=SITE_DESCRIPTION, jsonld_text_map=text_map,
        ),
    )
    for language in LANGUAGES:
        title, description = home_metadata[language]
        write_localized_page(
            output_dir,
            index_html,
            language=language,
            filesystem_path="index.html",
            page_path="",
            i18n=i18n,
            title=title,
            description=description,
            jsonld_text_map=text_map,
        )
        title, description = sources_metadata[language]
        write_localized_page(
            output_dir,
            sources_html,
            language=language,
            filesystem_path="sources.html",
            page_path="sources.html",
            i18n=i18n,
            title=title,
            description=description,
            jsonld_text_map=text_map,
        )

    _localize_page_directory(
        output_dir,
        "opportunities",
        {candidate_detail_filename(candidate): candidate for candidate in candidates},
        i18n,
        text_map,
        distinguish_titles(candidates, candidate_metadata),
    )
    _localize_page_directory(
        output_dir,
        "programmes",
        {f"{programme['slug']}.html": programme for programme in programmes},
        i18n,
        text_map,
        distinguish_titles(programmes, programme_metadata),
    )
    _localize_page_directory(
        output_dir,
        "topics",
        {f"{facet.key}.html": facet for facet, _programmes in topic_pages},
        i18n,
        text_map,
        _topic_metadata,
    )


def sitemap_pages(output_dir: Path) -> list[str]:
    """Read final page directives, including notices restored from earlier releases."""
    result = []
    for path in generated_pages(output_dir):
        if canonical_path(path) != path:
            continue
        target = output_dir / (path + "index.html" if not path or path.endswith("/") else path)
        if not target.is_file():
            continue
        head = target.read_text(encoding="utf-8").partition("</head>")[0]
        if "noindex" in head.lower() and excludes_indexing(BeautifulSoup(head, "html.parser")):
            continue
        result.append(path)
    return result


def excludes_indexing(doc: BeautifulSoup) -> bool:
    return any("noindex" in str(tag.get("content", "")).lower() for tag in doc.select('meta[name="robots"]'))


def generated_pages(output_dir: Path) -> list[str]:
    """Inventory all public page families, even aliases and unlisted pages."""
    pages = ["", "sources.html", "en/", "en/sources.html", "zh/", "zh/sources.html"]
    for directory in (output_dir, *(output_dir / lang for lang in LANGUAGES)):
        for pattern in ("explore.html", "explore-[0-9]*.html", "library.html", "library-[0-9]*.html",
                        "saved.html", "funding.html", "sources-[0-9]*.html"):
            pages.extend(p.relative_to(output_dir).as_posix() for p in sorted(directory.glob(pattern)))
    for prefix in ("opportunities", "programmes", "topics", "guides"):
        pages.extend(path.relative_to(output_dir).as_posix() for path in sorted((output_dir / prefix).glob("*.html")))
        for language in LANGUAGES:
            pages.extend(
                path.relative_to(output_dir).as_posix()
                for path in sorted((output_dir / language / prefix).glob("*.html"))
            )
    return pages


def _localize_page_directory(
    output_dir: Path,
    directory: str,
    records: dict[str, Any],
    i18n: dict[str, dict[str, str]],
    text_map: dict[str, str],
    metadata_builder: MetadataBuilder,
) -> None:
    for source in sorted((output_dir / directory).glob("*.html")):
        source_html = source.read_text(encoding="utf-8")
        page_path = quote(f"{directory}/{source.name}", safe="/%")
        record = records.get(source.name)
        for language in LANGUAGES:
            title = description = None
            if record is not None:
                title, description = metadata_builder(record, language)
            write_localized_page(
                output_dir,
                source_html,
                language=language,
                filesystem_path=f"{directory}/{source.name}",
                page_path=page_path,
                i18n=i18n,
                title=title,
                description=description,
                jsonld_text_map=text_map,
            )


def _topic_metadata(facet: TopicFacet, language: str) -> tuple[str, str]:
    if language == "zh":
        return f"{facet.title_zh} | Summa", facet.description_zh
    return f"{facet.title} | Summa", facet.description


def _jsonld_translation_map(
    candidates: list[Candidate],
    programmes: list[dict[str, Any]],
    topic_pages: list[tuple[TopicFacet, list[dict[str, Any]]]],
) -> dict[str, str]:
    pairs: list[tuple[str, str]] = []
    for candidate in candidates:
        pairs.extend(
            [
                (candidate.title, candidate.title_zh),
                (candidate.organizer, candidate.organizer_zh),
                (public_location(candidate.location), public_location_zh(candidate.location)),
                (candidate.summary, candidate.summary_zh),
            ]
        )
    for programme in programmes:
        pairs.extend(
            [
                (str(programme.get("title") or ""), str(programme.get("title_zh") or "")),
                (str(programme.get("organizer") or ""), str(programme.get("organizer_zh") or "")),
                (str(programme.get("summary") or ""), str(programme.get("summary_zh") or "")),
            ]
        )
    for facet, _programmes in topic_pages:
        pairs.extend([(facet.title, facet.title_zh), (facet.description, facet.description_zh)])
    return {source: target for source, target in pairs if source and target}
