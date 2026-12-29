"""Check public citations against visible evidence and published edition identities."""

from collections import Counter
from pathlib import Path

from bs4 import BeautifulSoup

from .site_funding_guide import TIERS
from .site_seo import SITE_URL


def validate_evidence_links(relative: str, doc: BeautifulSoup) -> list[str]:
    if not doc.body or "detail-page" not in doc.body.get("class", []):
        return []
    errors = []
    if not doc.find(id="official-source") or not doc.select_one("#application-status time[datetime]"):
        errors.append(f"missing source or status date: {relative}")
    for link in doc.select(".evidence-links a[href]"):
        anchor = link["href"].removeprefix("#")
        if not doc.find(id=anchor):
            errors.append(f"missing evidence anchor: {relative}#{anchor}")
    for quote in doc.select(".evidence-item blockquote[cite]"):
        if not quote.parent.find("a", href=quote["cite"]):
            errors.append(f"evidence source mismatch: {relative}")
    return errors


def validate_funding_guide(site_dir: Path, api: dict, current: dict) -> list[str]:
    """Every example must still be open and point to its own supporting source."""
    errors = []
    editions = {item["edition_id"]: item for item in api.get("opportunities", [])
                if isinstance(item, dict) and item.get("edition_id") in current}
    counts = Counter(current.values())
    for lang, tag in (("en", "en"), ("zh", "zh-Hans")):
        path = site_dir / lang / "funding.html"
        if not path.is_file():
            errors.append(f"missing funding guide: {lang}")
            continue
        doc = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
        for key in TIERS:
            group = doc.find("section", id=key)
            if not group or group.get("data-open-count") != str(counts[key]):
                errors.append(f"funding guide count mismatch: {lang}/{key}")
                continue
            for card in group.select("article"):
                identity = card.get("data-edition")
                record = editions.get(identity, {})
                urls = record.get("language_urls") or {}
                target = str(urls.get(tag, "")).removeprefix(SITE_URL + lang + "/") if isinstance(urls, dict) else ""
                links = {link.get("href") for link in card.find_all("a", href=True)}
                if (current.get(identity) != key or not target or target + "#official-source" not in links
                        or record.get("source_url") not in links):
                    errors.append(f"funding guide citation mismatch: {lang}/{key} {identity}")
    return errors
