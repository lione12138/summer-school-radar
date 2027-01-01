"""Check public citations against visible evidence and published edition identities."""

from collections import Counter
import json
from pathlib import Path
from urllib.parse import unquote

from bs4 import BeautifulSoup

from .guide_selection import GUIDES, WORLDWIDE, select_guides
from .site_cutoff import shared_session_clock
from .site_evidence import EVIDENCE_FIELDS
from .site_funding_guide import TIERS
from .site_seo import SITE_URL


# detail.html converts field names to URL fragments, e.g. track_scope
# becomes evidence-track-scope. Only canonical evidence IDs can support a guide.
_EVIDENCE_KEYS = {"evidence-" + key.replace("_", "-"): key for key, _, _ in EVIDENCE_FIELDS}


class GuideChecks:
    """Compare each guide with the citations actually rendered on the edition pages."""

    def __init__(self):
        self.pages = {}
        self.evidence = {}
        self.related = {}
        self.checklists = {}
        self.cutoffs = {}

    def observe(self, relative: str, doc: BeautifulSoup) -> None:
        if relative.startswith(("guides/", "en/guides/", "zh/guides/")):
            self.pages[relative] = doc
        elif relative.startswith(("en/opportunities/", "zh/opportunities/")):
            self.related[relative] = Counter(a["href"] for a in doc.select(".related-guides a[href]"))
            evidence = {}
            for quote in doc.select(".evidence-item[id] blockquote[cite]"):
                if key := _EVIDENCE_KEYS.get(quote.parent["id"]):
                    evidence[key] = {"text": quote.get_text(strip=True), "url": quote["cite"]}
            eligibility = doc.find(id="eligibility")
            if eligibility:
                source = eligibility.select_one("a.eligibility-source[href]")
                evidence["eligibility_link"] = source["href"] if source else ""
            self.evidence[relative] = evidence
            clock = doc.select_one(".deadline-value time.deadline-clock")
            if clock:
                self.cutoffs[relative] = (clock.get("datetime"), clock.get_text(" ", strip=True))
            else:
                self.cutoffs.pop(relative, None)
            self.checklists[relative] = [
                (row["data-check"], row.dt.get_text(strip=True) if row.dt else "",
                 value.get_text(strip=True) if (value := row.select_one("dd > span")) else "",
                 row.a.get("href") if row.a else "")
                for row in doc.select("#application-check [data-check]")
            ]

    def validate(self, api: dict) -> list[str]:
        errors = []
        related = {}
        for prefix, tag in (("", "en"), ("en/", "en"), ("zh/", "zh-Hans")):
            expected = {guide: {} for guide in GUIDES}
            for item in api.get("opportunities", []):
                if not isinstance(item, dict) or item.get("application_status") != "open":
                    continue
                try:
                    url = item["language_urls"][tag]
                    if prefix:
                        checks = item.get("application_brief", [])
                        translated = [
                            (row["key"], row["label_zh" if tag == "zh-Hans" else "label"],
                             row["zh" if tag == "zh-Hans" else "en"], row["url"]) for row in checks
                        ]
                        if translated != self.checklists.get(unquote(url.removeprefix(SITE_URL)), []):
                            errors.append(f"application checklist mismatch: {url}")
                    evidence = self.evidence.get(unquote(url.removeprefix(SITE_URL)), {})
                    if prefix:
                        cutoff = item.get("application_cutoff")
                        rendered = self.cutoffs.get(unquote(url.removeprefix(SITE_URL)))
                        if cutoff:
                            utc = cutoff["utc"]
                            label = ("北京时间 " + cutoff["beijing"][5:] if tag == "zh-Hans"
                                     else utc[5:16].replace("T", " ") + " UTC")
                            if (rendered != (utc, cutoff["official"] + " " + label)
                                    or not evidence.get("deadline", {}).get("url")
                                    or item.get("sessions") and not shared_session_clock(item, evidence["deadline"])):
                                errors.append(f"application cutoff mismatch: {url}")
                        elif rendered or "application_cutoff" in item:
                            errors.append(f"unexpected application cutoff: {url}")
                    for guide in select_guides(item, evidence, api["deadline_refresh_date"]):
                        if guide.anchor == "eligibility":
                            if "eligibility_link" not in evidence:
                                errors.append(f"missing guide eligibility: {url}")
                            proof = evidence.get("eligibility_link") or item["source_url"]
                            if guide == WORLDWIDE:
                                # A separate country FAQ can be the only source
                                # for worldwide access. Compare its visible quote
                                # with both the applicant checklist and guide.
                                if "applicant_scope" in evidence:
                                    proof = evidence["applicant_scope"]["url"]
                                access = [n["url"] for n in item.get("application_brief", []) if n["key"] == "access"]
                                if access != [proof]:
                                    errors.append(f"worldwide access source mismatch: {url}")
                        else:
                            proof = evidence[guide.anchor.removeprefix("evidence-")]["url"]
                        funded = item["funding_tier"] in {"funded", "competitive"}
                        needs_funding = funded and bool(evidence.get("funding", {}).get("url"))
                        expected[guide][item["edition_id"]] = (item, proof, needs_funding)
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
                indexable = len({row["programme_id"] for row, _, _ in rows.values()}) >= 2
                if indexable == bool(doc.select_one('meta[name=robots][content*="noindex"]')):
                    errors.append(f"guide indexing mismatch: {path}")
                urls = []
                for card in cards:
                    item, proof, needs_funding = rows[card["data-edition"]]
                    url = item["language_urls"][tag]
                    if prefix and indexable:
                        detail = unquote(url.removeprefix(SITE_URL))
                        related.setdefault(detail, Counter())["../" + guide.path] += 1
                    urls.append(url)
                    target = "../" + url.removeprefix(SITE_URL + ("zh/" if tag == "zh-Hans" else "en/"))
                    links = {link.get("href") for link in card.find_all("a", href=True)}
                    deadline = card.select_one(".edition-deadline time")
                    source = card.select_one("a.guide-source[href]")
                    if (not {target, target + "#" + guide.anchor} <= links
                            or not source or source["href"] != proof
                            or (needs_funding and target + "#evidence-funding" not in links)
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
        for detail in sorted(self.related.keys() | related.keys()):
            if self.related.get(detail, {}) != related.get(detail, {}):
                errors.append(f"related guides mismatch: {detail}")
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
