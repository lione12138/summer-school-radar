"""Attribute an explicit country exception to the named route on a shared form."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from .application_tracks import ApplicationTrack, _TRACK
from .edition_links import _usable, _words, visible_programme_html
from .evidence import is_discovery_track
from .models import Candidate, Page
from .utils import clean_space, content_hash


_REDIRECT = re.compile(
    r"If your country is not on this list, please apply to the ([\w][\w &’'-]{2,60}?) "
    r"instead [—–-] it has no country restrictions?\."
)
_RESTRICTION = re.compile(
    r"\b(?:countr(?:y|ies)|national(?:s|ity|ities)?|residen\w*|citizen\w*|domestic|passport|"
    r"restricted|limited to|only (?:open|for|applicants|students)|open only|(?:live|based|universit(?:y|ies)) in|"
    r"visas?|locals? only|applicants? from|students from (?!around the world))\b", re.I,
)


def track_key(url: str, programme: str, track: str) -> str:
    return content_hash(f"{url.rstrip('/')}|{_words(programme)}|{_words(track)}")


def named_track_scope(parent: Page, form: Page, tracks: tuple[ApplicationTrack, ...]) -> dict[str, str]:
    """Use the complete standalone referral, never the adjacent list of eligible countries."""
    hits = list(_REDIRECT.finditer(form.text))
    if len(tracks) != 2 or len(hits) != 1:
        return {}
    hit, = hits
    target = next((t for t in tracks if t.name == hit[1]), None)
    if not target:
        return {}
    sibling = next(t for t in tracks if t != target)
    if not any("following countries" in c and "open only to" in c for c in sibling.eligibility_evidence):
        return {}
    doc = visible_programme_html(form)
    root = doc.select_one("main, [role=main]") or doc.body or doc
    nodes = [p for p in root.select("p") if clean_space(p.get_text(" ")) == hit[0]]
    if len(nodes) != 1 or nodes[0].find_parent(["form", "aside", "header", "blockquote"]):
        return {}
    tags = re.compile(r"h[1-6]")
    if not any(clean_space(h.get_text(" ")) == target.heading for h in root.find_all(tags)):
        return {}
    question = "Is my country eligible?"
    heading = nodes[0].find_previous(tags)
    if not heading or clean_space(heading.get_text(" ")) != question:
        return {}
    # Confirm both the DOM owner and the plain-text bounds used for evidence.
    previous = heading.find_previous(tags)
    if not previous or clean_space(previous.get_text(" ")) != sibling.heading:
        return {}
    prefix = form.text[:hit.start()].rpartition(sibling.heading)[2].strip()
    following = nodes[0].find_next(tags)
    if (not prefix.startswith(question) or "following countries" not in prefix
            or target.heading in prefix or re.search(
                r"\b(?:formerly|previous\w*|prior years?|last year|except\w*|unless|20\d\d)\b", prefix, re.I)
            or not following or not (label := clean_space(following.get_text(" ")))
            or not form.text[hit.end():].strip().startswith(label)):
        return {}
    body = form.text.partition(target.heading)[2].split(sibling.heading)[0]
    if _RESTRICTION.search(body):
        return {}
    # An explicit restriction elsewhere on either document defeats the referral.
    conflict = re.compile(
        rf"\b{re.escape(target.name)}\b(?: is| remains| applications? (?:are|is))? "
        r"(?:open only|only|limited|restricted|requires? (?:residence|citizenship)|excludes?|"
        r"(?:is )?not (?:open|available)|has (?:a |some )?country restrictions?)\b", re.I,
    )
    if conflict.search(parent.text) or conflict.search(form.text):
        return {}
    return {target.name: hit[0]}


def _verified_track(candidate: Candidate) -> str:
    """Match a named track to its audited form without inferring eligibility."""
    quotes, sources = candidate.evidence_excerpts, candidate.evidence_sources
    url = candidate.application_link
    if (not is_discovery_track(candidate) or not candidate.discovery_verified or candidate.source_conflicts
            or candidate.sessions or not candidate.start_date
            or not _usable(url) or not _usable(candidate.source_url)
            or urlsplit(url).netloc != urlsplit(candidate.source_url).netloc
            or not urlsplit(url).path.rstrip("/").endswith("/how-to-apply")
            or any(sources.get(k) != url or not quotes.get(k)
                   for k in ("track_heading", "application_instructions"))):
        return ""
    heading = _TRACK.fullmatch(quotes["track_heading"])
    if not heading:
        return ""
    year = candidate.start_date.year
    programme, _, name = candidate.title.rpartition(f" {year} – ")
    if not programme or name != heading[1] or not quotes["application_instructions"].startswith(name + " Application Link "):
        return ""
    key = track_key(candidate.source_url, programme, name)
    return name if (candidate.identity_key == f"discovery-track:{key}:{year}"
                    and candidate.programme_key == f"track:{key}") else ""


def validated_track_scope(candidate: Candidate) -> str:
    """Return the audited application URL only for the exact named edition."""
    quotes, sources = candidate.evidence_excerpts, candidate.evidence_sources
    url = candidate.application_link
    name = _verified_track(candidate)
    if (not name or not candidate.eligibility or _RESTRICTION.search(candidate.eligibility)
            or any(sources.get(k) != url or not quotes.get(k) for k in ("track_scope", "eligibility"))):
        return ""
    referral = _REDIRECT.fullmatch(quotes["track_scope"])
    fields = sorted((k for k in quotes if k.startswith("eligibility")), key=lambda k: (len(k), k))
    if (not referral or referral[1] != name or any(sources.get(k) != url for k in fields)
            or " ".join(quotes[k] for k in fields) != candidate.eligibility):
        return ""
    return url


def account_application_track(candidate: Candidate, text: str, url: str) -> str:
    """Keep the account instruction and the destination link on the same track."""
    name = _verified_track(candidate)
    if (not name or url != candidate.application_link or candidate.evidence_sources.get("application_link") != url
            or text != candidate.evidence_excerpts["application_instructions"]):
        return ""
    link = f"Link to the {name} application click here >>> {name} Link"
    instructions = (
        f"{name} Application Link First you need to create a u:account to access the portal and submit "
        "your application. You will be able to access and edit your application until the submission deadline, "
        "using your u:account credentials. Please follow the instructions on how to create a u:account here: "
        "How to Apply for a position After your u:account has been created you can start your application "
        f"at the link below. {link}"
    )
    return name if text == instructions and candidate.evidence_excerpts.get("application_link") == link else ""
