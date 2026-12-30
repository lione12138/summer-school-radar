"""Check static browsing, lazy data and the public API as one publication."""

from __future__ import annotations

import gzip
from hashlib import sha256
import json
from pathlib import Path
import re

from bs4 import BeautifulSoup

from .site_directory import PAGE_SIZE
from .site_sources_page import PAGE_SIZE as SOURCE_SIZE


def _ids(doc: BeautifulSoup, view: str) -> list[str]:
    if view == "sources":
        return [node.get_text(strip=True) for node in doc.select("tr.source-row .source-name")]
    if view == "library":
        return [a["href"] for a in doc.select(".library-card h3 a")]
    return [tr["data-edition"] for tr in doc.select("tr[data-edition]")]


def _name(view: str, page: int) -> str:
    return f"{view}-{page}.html" if page > 1 else f"{view}.html"


class DirectoryChecks:
    """Reuse documents already parsed during the sitemap walk."""

    def __init__(self, root: Path):
        self.root = root
        self.pages = {}
        self.errors = []
        self.loaded = {}

    def observe(self, relative: str, doc: BeautifulSoup) -> None:
        match = re.fullmatch(r"(?:(en|zh)/)?(explore|library|sources)(?:-(\d+))?\.html", relative)
        if not match:
            if relative in ("", "en/", "zh/"):
                path = self.root / relative / "index.html"
                if len(gzip.compress(path.read_bytes())) > 75_000 or len(doc.find_all(True)) > 2000:
                    self.errors.append(f"homepage size budget exceeded: {relative or '/'}")
            return
        lang, view, number = match.groups()
        data = doc.select_one(".source-filters") if view == "sources" else doc.body
        if not data:
            self.errors.append(f"missing directory controls: {relative}")
            return
        links = {}
        for rel in ("prev", "next"):
            a = doc.select_one(f'a[rel="{rel}"][href]')
            links[rel] = a["href"].split("#")[0] if a else ""
        self.pages[lang or "", view, int(number or 1)] = (
            data.attrs, _ids(doc, view), links, bool(doc.select_one("[data-search]")),
        )

    def _load(self, name: str):
        if not re.fullmatch(r"[a-z-]+-[0-9a-f]{16}\.json", name):
            raise ValueError("invalid index path")
        if name not in self.loaded:
            raw = (self.root / "assets/data" / name).read_bytes()
            if sha256(raw).hexdigest()[:16] != name[-21:-5]:
                raise ValueError(f"content hash mismatch for {name}")
            self.loaded[name] = json.loads(raw)
        return self.loaded[name]

    def _verify(self, view: str, current: dict, conditions: dict) -> None:
        attrs = self.pages["en", view, 1][0]
        source = view == "sources"
        size = SOURCE_SIZE if source else PAGE_SIZE
        if source and "data-index" not in attrs:
            expected = self.pages["en", view, 1][1]
            if len(expected) != int(attrs["data-total"]) or len(expected) > size:
                raise ValueError("incomplete static source list")
        else:
            index = self._load(attrs["data-index"])
            if index["page_size"] != size:
                raise ValueError("inconsistent page size")
            if source:
                expected = [row["name"] for row in index["sources"]]
                if len(expected) != int(attrs["data-total"]):
                    raise ValueError("wrong source count")
            else:
                rows = index["rows"]
                expected = [row["id"] for row in rows]
                texts = self._load(attrs["data-text"])
                if len(set(expected)) != len(rows) or set(expected) != set(texts):
                    raise ValueError("duplicate items or inconsistent search index")
                if any(row["pos"] != n or not texts[row["id"]] for n, row in enumerate(rows)):
                    raise ValueError("invalid row positions or empty search text")
                if view == "explore":
                    if {row["id"]: row["funding"] for row in rows} != current:
                        raise ValueError("open IDs or funding tiers differ from opportunities API")
                    if {row["id"]: (row["access"], row["condition"], row["benefit"]) for row in rows} != conditions:
                        raise ValueError("applicant filters differ from opportunities API")
                    for name, value in (("directory", index), ("search", texts)):
                        if json.loads((self.root / "api" / f"{name}.json").read_bytes()) != value:
                            raise ValueError(f"{name} API differs from browser data")
        total = max(1, (len(expected) + size - 1) // size)
        if not source:
            chunks = json.loads(attrs["data-chunks"])
            for lang in ("en", "zh"):
                if len(chunks[lang]) != (len(expected) + size - 1) // size:
                    raise ValueError(f"{lang} chunk count mismatch")
                for n, name in enumerate(chunks[lang]):
                    cards = self._load(name)
                    doc = BeautifulSoup("".join(cards), "html.parser")
                    if _ids(doc, view) != expected[n * size:(n + 1) * size]:
                        raise ValueError(f"{lang} chunk {n + 1} has incorrect editions")
        for lang in ("", "en", "zh"):
            for page in range(1, total + 1):
                data, ids, links, embedded = self.pages[lang, view, page]
                for key in ("data-index", "data-text", "data-chunks"):
                    if data.get(key) != attrs.get(key):
                        raise ValueError(f"{lang}/{page} inconsistent {key}")
                if ids != expected[(page - 1) * size:page * size] or embedded or int(data["data-page"]) != page:
                    raise ValueError(f"{lang}/{page} static listings differ from index")
                if (links["next"] != (_name(view, page + 1) if page < total else "")
                        or links["prev"] != (_name(view, page - 1) if page > 1 else "")):
                    raise ValueError(f"{lang}/{page} missing or wrong page links")
            if sum(1 for tree, section, _ in self.pages if tree == lang and section == view) != total:
                raise ValueError(f"{lang} wrong page count")

    def validate(self, current: dict, conditions: dict) -> list[str]:
        for view in ("explore", "library", "sources"):
            try:
                self._verify(view, current, conditions)
            except (KeyError, OSError, ValueError, TypeError) as exc:
                self.errors.append(f"invalid {view} directory: {exc}")
        return self.errors
