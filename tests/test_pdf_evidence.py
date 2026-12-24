from io import BytesIO
import sys

import pytest
import requests
import responses

from research_school_radar import pdf_evidence
from research_school_radar.http_cache import HttpCache


HOSTS = frozenset({"www.example.edu"})
URL = "https://www.example.edu/schools/call.pdf"


def _pdf(*lines: str) -> bytes:
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    for line in lines:
        page = writer.add_blank_page(width=240, height=160)
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        })
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 11 Tf ({line}) Tj ET".encode("ascii"))
        page[NameObject("/Contents")] = stream.flate_encode()
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@responses.activate
def test_pdf_pages_cache_only_extracted_text_and_require_revalidation(tmp_path):
    cache = HttpCache(tmp_path)
    pages = ["Summer school", "Applications close on 31 March 2027"]
    responses.get(URL, body=_pdf(*pages), headers={"ETag": '"v1"'}, content_type="application/pdf")
    responses.get(URL, status=304)
    responses.get(URL, status=503)
    for _ in range(2):
        assert pdf_evidence.fetch_pdf_pages(URL, allowed_hosts=HOSTS, http_cache=cache) == pages
    assert responses.calls[1].request.headers["If-None-Match"] == '"v1"'
    saved = next(tmp_path.glob("*.json")).read_text(encoding="utf-8")
    assert "Summer school" in saved and "%PDF" not in saved
    with pytest.raises(ValueError, match="503"):
        pdf_evidence.fetch_pdf_pages(URL, allowed_hosts=HOSTS, http_cache=cache)
    assert cache.stats == {"requests": 3, "stores": 1, "hits_304": 1, "stale_fallbacks": 0}


@pytest.mark.parametrize("url", [
    "http://www.example.edu/a.pdf", "https://www.example.edu.invalid/a.pdf",
    "https://user@www.example.edu/a.pdf", "https://www.example.edu:8080/a.pdf",
])
@responses.activate
def test_pdf_rejects_unlisted_destinations_before_request(url):
    with pytest.raises(ValueError):
        pdf_evidence.fetch_pdf_pages(url, allowed_hosts=HOSTS)
    assert not responses.calls


@responses.activate
def test_redirects_are_not_followed_and_304_cannot_create_evidence():
    responses.get(URL, status=302, headers={"Location": URL + "?redirected"})
    responses.get(URL, status=304)
    for status in ("302", "304"):
        with pytest.raises(ValueError, match=status):
            pdf_evidence.fetch_pdf_pages(URL, allowed_hosts=HOSTS)
    assert len(responses.calls) == 2


@responses.activate
def test_pdf_bounds_streamed_size_pages_and_inflated_content(monkeypatch):
    body = _pdf("Page 1", "Page 2")
    for invalid in (b"<html>login</html>", b"%PDF-broken", _pdf(""), _pdf(*(["hi"] * 5))):
        responses.get(URL, body=invalid, content_type="application/pdf")
        with pytest.raises(ValueError):
            pdf_evidence.fetch_pdf_pages(URL, allowed_hosts=HOSTS)
    for limit in ("_MAX_BYTES", "_MAX_DECODED_BYTES"):
        with monkeypatch.context() as patch:
            patch.setattr(pdf_evidence, limit, 32)
            responses.get(URL, body=body, content_type="application/pdf")
            with pytest.raises(ValueError, match="limit"):
                pdf_evidence.fetch_pdf_pages(URL, allowed_hosts=HOSTS)


def test_pdf_timeout_and_missing_dependency_are_local_failures(monkeypatch):
    def timeout(url, **kwargs):
        assert kwargs["stream"] and not kwargs["allow_redirects"] and kwargs["timeout"]
        raise requests.Timeout

    monkeypatch.setattr(requests, "get", timeout)
    with pytest.raises(ValueError, match="Timeout"):
        pdf_evidence.fetch_pdf_pages(URL, allowed_hosts=HOSTS)
    monkeypatch.setitem(sys.modules, "pypdf", None)
    with pytest.raises(ValueError, match="pypdf"):
        pdf_evidence.fetch_pdf_pages(URL, allowed_hosts=HOSTS)
