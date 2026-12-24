"""Small official PDF notices, fetched only from hosts fixed by the collector."""
from io import BytesIO
import json
from urllib.parse import urlsplit

import requests

from .http_cache import CachedHttpResponse, HttpCache


_MAX_BYTES = 4 * 1024 * 1024
_MAX_DECODED_BYTES = 8 * 1024 * 1024
_MAX_PAGES = 4
_MAX_CHARS = 120_000


def _checked_pages(pages: list[str]) -> list[str]:
    if (not isinstance(pages, list) or not 1 <= len(pages) <= _MAX_PAGES
            or not all(isinstance(page, str) for page in pages)
            or not any(page.strip() for page in pages) or sum(map(len, pages)) > _MAX_CHARS):
        raise ValueError("Missing PDF text or page/text limit exceeded")
    return pages


def _extract(response: requests.Response, reader_type) -> list[str]:
    if response.headers.get("Content-Encoding", "identity").lower() != "identity":
        raise ValueError("Unexpected PDF transport encoding")
    if int(response.headers.get("Content-Length", 0)) > _MAX_BYTES:
        raise ValueError("PDF download size limit exceeded")
    data = BytesIO()
    for chunk in response.iter_content(65536):
        if data.tell() + len(chunk) > _MAX_BYTES:
            raise ValueError("PDF download size limit exceeded")
        data.write(chunk)
    data.seek(0)
    if data.read(5) != b"%PDF-":
        raise ValueError("Expected a PDF notice")
    data.seek(0)
    try:
        reader = reader_type(data, strict=True)
        if reader.is_encrypted or not 1 <= len(reader.pages) <= _MAX_PAGES:
            raise ValueError("Encrypted PDF or PDF page limit exceeded")
        # Keep pypdf's own per-stream decompression limits. Check the combined
        # size of page content streams before the more expensive text parsing.
        remaining = _MAX_DECODED_BYTES
        pages = []
        for page in reader.pages:
            stream = page.get_contents()
            if stream is not None:
                remaining -= len(stream.get_data())
                if remaining < 0:
                    raise ValueError("Decoded PDF content limit exceeded")
            pages.append(page.extract_text().strip())
        return _checked_pages(pages)
    except ValueError:
        raise
    except Exception as exc:  # pypdf may also raise on malformed fonts and objects.
        raise ValueError(f"Unreadable PDF ({type(exc).__name__})") from exc


def fetch_pdf_pages(
    url: str, *, allowed_hosts: frozenset[str], http_cache: HttpCache | None = None,
) -> list[str]:
    """Return text in page order. A failed validation never reuses an old notice."""
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.hostname not in allowed_hosts
            or parts.netloc.lower() not in (parts.hostname, f"{parts.hostname}:443")
            or "\\" in url or any(char.isspace() for char in url)):
        raise ValueError("PDF requires an allowed HTTPS host")
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError("PDF evidence requires pypdf") from exc

    # Keep the derived JSON separate from HTML cached at the same URL.
    key = "pdf-pages-v1:" + url
    headers = {"Accept": "application/pdf", "Accept-Encoding": "identity"}
    if http_cache:
        headers.update(http_cache.conditional_headers(key))
        http_cache._increment_stat("requests")
    try:
        with requests.get(url, headers=headers, timeout=20, stream=True, allow_redirects=False) as response:
            if response.status_code == 304 and http_cache:
                cached = http_cache.response_from_cache(key)
                if cached and cached.url == url and ("If-None-Match" in headers or "If-Modified-Since" in headers):
                    pages = _checked_pages(json.loads(cached.text))
                    http_cache.touch(key)
                    http_cache._increment_stat("hits_304")
                    return pages
            if response.status_code != 200:
                raise ValueError(f"PDF unavailable (HTTP {response.status_code})")
            pages = _extract(response, PdfReader)
            if http_cache:
                http_cache.store_response(key, CachedHttpResponse(
                    url, url, 200, json.dumps(pages, ensure_ascii=False), response.headers,
                ))
            return pages
    except requests.RequestException as exc:
        raise ValueError(f"PDF request failed ({type(exc).__name__})") from exc
