from __future__ import annotations

import argparse
import json
import posixpath
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlparse
from xml.etree import ElementTree

from bs4 import BeautifulSoup

from .application_brief import CHECK_KEYS
from .site_directory_checks import DirectoryChecks
from .site_guides import guide_markdown
from .site_localized_build import excludes_indexing, generated_pages
from .site_search_checks import GuideChecks, validate_evidence_links, validate_funding_guide
from .site_seo import PAGES_DOMAIN, SITE_URL, canonical_path, llms_txt, robots_txt


INTERNAL_ARTIFACTS = {
    "candidates.json",
    "review_queue.json",
    "translation-status.json",
    "record-audit.json",
    "semantic_chunks.json",
    "ai_extractions.json",
    "scan-manifest.json",
}
REQUIRED_LANGUAGES = {"x-default", "en", "zh-Hans"}


class SiteIntegrityError(RuntimeError):
    pass


def validate_site(site_dir: Path, *, require_publish_clean: bool = True) -> list[str]:
    errors: list[str] = []
    sitemap_paths = set(_sitemap_paths(site_dir, errors))
    for filename, expected_text in (("llms.txt", llms_txt(guide_markdown(sitemap_paths))), ("robots.txt", robots_txt())):
        path = site_dir / filename
        if not path.is_file() or path.read_text(encoding="utf-8") != expected_text:
            errors.append(f"missing or outdated {filename}")
    html_paths = generated_pages(site_dir)
    for relative in sorted(sitemap_paths.difference(html_paths)):
        errors.append(f"unexpected sitemap URL: {relative}")
    alternates_by_path: dict[str, dict[str, str]] = {}
    directories = DirectoryChecks(site_dir)
    guides = GuideChecks()
    for relative in html_paths:
        target = _target(site_dir, relative)
        if not target.is_file():
            errors.append(f"missing site page: {relative or '/'}")
            continue
        soup = BeautifulSoup(target.read_text(encoding="utf-8"), "html.parser")
        directories.observe(relative, soup)
        guides.observe(relative, soup)
        errors.extend(validate_evidence_links(relative, soup))
        canonical_relative = canonical_path(relative)
        expected = SITE_URL + canonical_relative
        if excludes_indexing(soup):
            if relative in sitemap_paths:
                errors.append(f"noindex sitemap URL: {relative or '/'}")
        elif relative != canonical_relative:
            if relative in sitemap_paths:
                errors.append(f"noncanonical sitemap URL: {relative}")
        elif relative not in sitemap_paths:
            errors.append(f"missing sitemap URL: {relative or '/'}")
        canonical = soup.select_one('link[rel="canonical"]')
        if canonical is None or unquote(str(canonical.get("href", ""))) != unquote(expected):
            errors.append(f"canonical mismatch: {relative or '/'}")
        share = soup.select_one('meta[property="og:url"]')
        if not share or unquote(str(share.get("content", ""))) != unquote(expected):
            errors.append(f"sharing URL mismatch: {relative or '/'}")
        errors.extend(_validate_structured_data(soup, relative, expected))
        alternates = {
            str(tag.get("hreflang")): str(tag.get("href"))
            for tag in soup.select('link[rel="alternate"][hreflang]')
        }
        if set(alternates) != REQUIRED_LANGUAGES:
            errors.append(f"hreflang set mismatch: {relative or '/'}")
        else:
            path = canonical_relative.removeprefix("en/").removeprefix("zh/")
            english = SITE_URL + canonical_path(path)
            if _normalized_urls(alternates) != {"en": english, "x-default": english, "zh-Hans": SITE_URL + "zh/" + path}:
                errors.append(f"hreflang URL mismatch: {relative or '/'}")
        alternates_by_path[relative] = alternates
        errors.extend(_broken_internal_references(site_dir, relative, soup))

    for relative, alternates in alternates_by_path.items():
        for language, url in alternates.items():
            target_relative = _site_relative_url(url)
            if target_relative is None or not _target(site_dir, target_relative).is_file():
                errors.append(f"hreflang target missing: {relative or '/'} -> {language} {url}")
                continue
            reciprocal = alternates_by_path.get(target_relative)
            if reciprocal is not None and _normalized_urls(reciprocal) != _normalized_urls(alternates):
                errors.append(f"hreflang is not reciprocal: {relative or '/'} -> {target_relative or '/'}")

    errors.extend(_validate_public_api(site_dir, directories, guides))
    if require_publish_clean:
        cname = site_dir / "CNAME"
        if not cname.is_file() or cname.read_bytes().splitlines() != [PAGES_DOMAIN.encode("ascii")]:
            errors.append(f"CNAME must contain only {PAGES_DOMAIN}")
        for name in sorted(INTERNAL_ARTIFACTS):
            if (site_dir / name).exists():
                errors.append(f"internal build artifact is public: {name}")
    return errors


def _validate_structured_data(soup: BeautifulSoup, relative: str, canonical: str) -> list[str]:
    errors = []
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            payload = json.loads(script.string or "")
        except json.JSONDecodeError:
            errors.append(f"invalid JSON-LD: {relative or '/'}")
            continue
        for node in payload if isinstance(payload, list) else [payload]:
            if not isinstance(node, dict) or node.get("@type") != "EducationEvent":
                continue
            if any(unquote(str(node.get(key, ""))) != canonical for key in ("url", "mainEntityOfPage")):
                errors.append(f"event URL mismatch: {relative}")
            # The current application schema has no verified public ticket purchase link.
            if "offers" in node:
                errors.append(f"unsupported event offer: {relative}")
    return errors


def require_valid_site(site_dir: Path, *, require_publish_clean: bool = True) -> None:
    errors = validate_site(site_dir, require_publish_clean=require_publish_clean)
    if errors:
        raise SiteIntegrityError("Site integrity validation failed:\n- " + "\n- ".join(errors))


def _sitemap_paths(site_dir: Path, errors: list[str]) -> list[str]:
    try:
        root = ElementTree.fromstring((site_dir / "sitemap.xml").read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ElementTree.ParseError) as exc:
        errors.append(f"invalid or missing sitemap.xml: {exc}")
        return []
    result: set[str] = set()
    for element in root.findall("{http://www.sitemaps.org/schemas/sitemap/0.9}url"):
        loc = element.findtext("{http://www.sitemaps.org/schemas/sitemap/0.9}loc", "")
        relative = _site_relative_url(loc)
        if relative is None:
            errors.append(f"sitemap URL is outside SITE_URL: {loc}")
        elif relative in result:
            errors.append(f"duplicate sitemap URL: {relative or '/'}")
        else:
            result.add(relative)
    return sorted(result)


def _broken_internal_references(site_dir: Path, page: str, soup: BeautifulSoup) -> list[str]:
    errors: list[str] = []
    for tag, attribute in (("a", "href"), ("link", "href"), ("script", "src"), ("img", "src")):
        for element in soup.find_all(tag):
            raw = str(element.get(attribute, "")).strip()
            if not raw or raw.startswith(("#", "mailto:", "data:", "javascript:")):
                continue
            parsed = urlparse(raw)
            if parsed.scheme in {"http", "https"}:
                relative = _site_relative_url(raw)
                if relative is None:
                    continue
            else:
                base = posixpath.dirname(page)
                relative = posixpath.normpath(posixpath.join(base, unquote(parsed.path)))
                if relative == ".":
                    relative = ""
            if relative.startswith("../") or not _target(site_dir, relative).exists():
                errors.append(f"broken internal reference: {page or '/'} -> {raw}")
    return errors


def _validate_public_api(site_dir: Path, directories: DirectoryChecks, guides: GuideChecks) -> list[str]:
    errors: list[str] = []
    opportunities = _read_json(site_dir / "api" / "opportunities.json", errors)
    programmes = _read_json(site_dir / "api" / "programmes.json", errors)
    for index, item in enumerate(opportunities.get("opportunities", []) if opportunities else []):
        required = {"id", "edition_id", "programme_id", "url", "language_urls", "application_status", "directory_tier"}
        if not isinstance(item, dict) or not required.issubset(item):
            errors.append(f"opportunities API record {index} does not satisfy the public schema")
    known_programmes: set[str] = set()
    for index, item in enumerate(programmes.get("programmes", []) if programmes else []):
        if not isinstance(item, dict) or not {"id", "slug", "editions"}.issubset(item):
            errors.append(f"programmes API record {index} does not satisfy the public schema")
            continue
        known_programmes.add(str(item["id"]))
        if not (site_dir / "programmes" / f"{item['slug']}.html").is_file():
            errors.append(f"programme API page is missing: {item['slug']}")
    for item in opportunities.get("opportunities", []) if opportunities else []:
        if isinstance(item, dict) and item.get("programme_id") not in known_programmes:
            errors.append(f"opportunity references unknown programme: {item.get('programme_id')}")
    if opportunities and programmes:
        errors.extend(guides.validate(opportunities))
        errors.extend(_validate_open_calls(site_dir, opportunities, programmes, directories))
    return errors


def _validate_open_calls(site_dir: Path, api: dict, catalogue: dict, directories: DirectoryChecks) -> list[str]:
    """Validate static release artifacts using their build date, even on a later CI run."""
    errors = []
    as_of = api.get("generated") or ""
    current = {}
    conditions = {}
    for item in api.get("opportunities", []):
        if not isinstance(item, dict) or item.get("application_status") != "open":
            continue
        identity = item.get("edition_id")
        deadline = item.get("application_deadline")
        if identity in current or not identity or (deadline and deadline < as_of):
            errors.append(f"duplicate or stale open edition: {identity}")
        current[identity] = item.get("funding_tier")
        access = item.get("access_flags")
        checks = item.get("application_checks")
        benefits = item.get("benefits")
        notes = {row.get("key") for row in item.get("application_brief", []) if isinstance(row, dict)}
        if (not isinstance(access, list) or not isinstance(checks, list)
                or not isinstance(benefits, list) or not all(isinstance(key, str) and key and "|" not in key
                                                             for key in access + checks + benefits)
                or bool(access) != ("access" in notes) or set(checks) != notes.intersection(CHECK_KEYS)):
            errors.append(f"applicant filters differ from checklist: {identity}")
            continue
        conditions[identity] = ("|".join(access) or "unconfirmed", "|".join(checks), "|".join(benefits))
    for programme in catalogue.get("programmes", []):
        if not isinstance(programme, dict):
            continue
        for edition in programme.get("editions", []):
            if edition.get("deadline_status") != "open":
                continue
            if edition.get("id") not in current or (edition.get("deadline") or as_of) < as_of:
                errors.append(f"stale programme status: {edition.get('id')}")
    errors.extend(directories.validate(current, conditions))
    errors.extend(validate_funding_guide(site_dir, api, current))
    homepage_ids = {}
    for lang in ("", "en", "zh"):
        path = site_dir / lang / "index.html"
        if not path.is_file():
            continue
        soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
        seen = set()
        for row in soup.select(".opportunity-tier tr[data-status]"):
            identity = row.get("data-edition")
            if (identity in seen or identity not in current or row.get("data-deadline") != "open"
                    or row.get("data-funding") != current.get(identity)):
                errors.append(f"duplicate, stale or mismatched {lang or 'root'} card: {identity}")
            seen.add(identity)
        homepage_ids[lang] = seen
    if homepage_ids.get("zh") != homepage_ids.get("en"):
        errors.append("Chinese and English homepage editions differ")
    if homepage_ids.get("") != homepage_ids.get("en"):
        errors.append("root and English homepage editions differ")
    for filename, tier in (("feed.xml", None), ("feed-funded.xml", "funded"), ("feed-competitive.xml", "competitive")):
        try:
            feed = ElementTree.parse(site_dir / filename)
        except (OSError, ElementTree.ParseError) as exc:
            errors.append(f"missing or invalid {filename}: {exc}")
            continue
        for entry in feed.findall("channel/item"):
            identity = entry.findtext("{urn:summa:edition}id")
            actual = current.get(identity)
            if not actual or actual == "unresolved" or (tier and actual != tier):
                errors.append(f"unauthorized edition in {filename}: {identity}")
    return errors


def _read_json(path: Path, errors: list[str]) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError) as exc:
        errors.append(f"invalid or missing {path.name}: {exc}")
        return None
    if not isinstance(value, dict):
        errors.append(f"{path.name} must contain a JSON object")
        return None
    return value


def _site_relative_url(url: str) -> str | None:
    if not url.startswith(SITE_URL):
        return None
    return unquote(url.removeprefix(SITE_URL)).lstrip("/")


def _normalized_urls(values: dict[str, str]) -> dict[str, str]:
    return {language: unquote(url) for language, url in values.items()}


def _target(site_dir: Path, relative: str) -> Path:
    clean = PurePosixPath(unquote(relative)).as_posix().lstrip("/")
    target = site_dir / Path(clean)
    return target / "index.html" if not target.suffix else target


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate the generated Summa public site.")
    parser.add_argument("--site-dir", type=Path, default=Path("site"))
    parser.add_argument("--allow-build-artifacts", action="store_true")
    args = parser.parse_args()
    require_valid_site(args.site_dir, require_publish_clean=not args.allow_build_artifacts)
    print(f"Site integrity validated: {args.site_dir}")


if __name__ == "__main__":
    main()
