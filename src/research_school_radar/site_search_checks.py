"""Check public citations against visible evidence and published edition identities."""

from collections import Counter
import json
from pathlib import Path
from urllib.parse import unquote

from bs4 import BeautifulSoup

from .guide_selection import GUIDES, select_guide
from .site_funding_guide import TIERS
from .site_seo import SITE_URL


class GuideChecks:
    """Compare each guide with the citations actually rendered on the edition pages."""

    def __init__(self):
        self.pages = {}
        self.evidence = {}

    def observe(self, relative: str, doc: BeautifulSoup) -> None:
        if relative.startswith(("guides/", "en/guides/", "zh/guides/")):
            self.pages[relative] = doc
        elif relative.startswith(("en/opportunities/", "zh/opportunities/")):
            evidence = {}
            for quote in doc.select(".evidence-item[id] blockquote[cite]"):
                key = quote.parent["id"].removeprefix("evidence-")
                evidence[key] = {"text": quote.get_text(strip=True), "url": quote["cite"]}
            if not doc.find(id="eligibility"):
                evidence["missing-eligibility"] = True
            self.evidence[relative] = evidence

    def validate(self, api: dict) -> list[str]:
        errors = []
        for prefix, tag in (("", "en"), ("en/", "en"), ("zh/", "zh-Hans")):
            expected = {guide: {} for guide in GUIDES}
            for item in api.get("opportunities", []):
                if not isinstance(item, dict) or item.get("application_status") != "open":
                    continue
                try:
                    url = item["language_urls"][tag]
                    evidence = self.evidence.get(unquote(url.removeprefix(SITE_URL)), {})
                    guide = select_guide(item, evidence, api["deadline_refresh_date"])
                    if guide:
                        if guide.anchor == "eligibility" and "missing-eligibility" in evidence:
                            errors.append(f"missing guide eligibility: {url}")
                        field = guide.anchor.removeprefix("evidence-")
                        proof = evidence.get(field, {}).get("url") or item["source_url"]
                        expected[guide][item["edition_id"]] = (item, proof)
                except (KeyError, TypeError, AttributeError):
                    errors.append(f"invalid guide data: {item.get('edition_id')}")
            for guide, rows in expected.items():
                path = prefix + guide.path
                doc = self.pages.get(path)
                if not doc:
                    errors.append(f"missing research guide: {path}")
                    continue
                cards = doc.select("article[data-edition]")
                if Counter(card["data-edition"] for card in cards) != Counter(rows.keys()):
                    errors.append(f"guide editions mismatch: {path}")
                    continue
                indexable = len({row["programme_id"] for row, _ in rows.values()}) >= 2
                if indexable == bool(doc.select_one('meta[name=robots][content*="noindex"]')):
                    errors.append(f"guide indexing mismatch: {path}")
                urls = []
                for card in cards:
                    item, proof = rows[card["data-edition"]]
                    url = item["language_urls"][tag]
                    urls.append(url)
                    target = "../" + url.removeprefix(SITE_URL + ("zh/" if tag == "zh-Hans" else "en/"))
                    links = {link.get("href") for link in card.find_all("a", href=True)}
                    deadline = card.select_one(".edition-deadline time")
                    if (not {target, target + "#" + guide.anchor, proof} <= links
                            or not card.find_parent("section", id=item["funding_tier"])
                            or not deadline or deadline.get("datetime") != item["application_deadline"]
                            or deadline.get_text(strip=True) != item["application_deadline"]):
                        errors.append(f"guide citation mismatch: {path} {item['edition_id']}")
                if indexable:
                    try:
                        data = json.loads(doc.select_one('script[type="application/ld+json"]').string)
                        if [link["url"] for link in data["mainEntity"]["itemListElement"]] != urls:
                            errors.append(f"guide list mismatch: {path}")
                    except (AttributeError, TypeError, KeyError, ValueError):
                        errors.append(f"invalid guide list: {path}")
        return errors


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
