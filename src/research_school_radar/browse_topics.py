"""Edition-level subject labels for display, independent of publication rules."""
from __future__ import annotations

import re
from dataclasses import replace

from .models import Candidate
from .topic_taxonomy import primary_topic_keywords, topic_match


def canonical_topics(values: list[str]) -> list[str]:
    names = {}
    for raw in values:
        name = raw.strip()
        if name.casefold() in {"ai", "artificial intelligence"}:
            name = "artificial intelligence"
        if name:
            names.setdefault(name.casefold(), name)
    return list(names.values())


# These phrases name a discipline in their own right. Avoid bare words like
# "analysis", "models" or "school" that are common in unrelated fields.
_SUBJECTS = {
    "mathematics": (
        r"mathematics|mathématiques?|(?:arithmetic|differential|algebraic) geometry|"
        r"min[- ]max methods in geometry|geometric topology|ricci flow|representation theory|"
        r"fusion categories|resolutions of singularities|géométrie|algèbre|théorie des nombres|"
        r"calculus of variations|partial differential equations|stochastic analysis"
    ),
    "computer science": r"computer science|informatique",
    "international relations": r"EU external action|international relations",
    "critical theory": r"critical theory",
    "criminal justice": r"criminal justice|transnational crime and justice",
    "linguistics": r"lexical innovation",
    "hydrology": r"water prediction",
}
_FALLBACK = {
    "artificial intelligence": r"artificial intelligence|intelligence artificielle",
    "physics": r"physics|physique",
    "engineering": r"engineering",
}
# Common non-disciplinary senses seen in actual keyword evidence. Do not
# drop a tag that the title explicitly confirms or that has no excerpt.
_INCIDENTAL = {
    "law": r"Weyl law|power law|law of large numbers",
    "history": r"personal history statement|employment (?:and education )?history|medical history",
    "literature": r"literature reviews?|literature will be available|physics literature",
    "economics": r"school of economics",
    "artificial intelligence": (
        r"use of artificial intelligence and accuracy of information|"
        r"AI tools may be used for language editing"
    ),
    "design": r"help design and supervise",
}


def _title_labels(candidate: Candidate, tags: list[str]) -> list[str]:
    subjects = dict(_SUBJECTS)
    subjects.update({name: pattern for name, pattern in _FALLBACK.items() if not tags or name in tags})
    labels = [name for name, phrase in subjects.items() if re.search(rf"\b(?:{phrase})\b", candidate.title, re.I)]
    if not tags and not labels:
        # An expanded school name can appear at the start of the overview.
        if re.match(r"The [\w ]{1,50}School of Computing\b", candidate.summary):
            labels.append("computer science")
        if re.match(r"\w+ \(Musculo-?Skeletal system, Locomotion, Exercise\)", candidate.summary, re.I):
            labels.append("musculoskeletal science")
    return labels


def _supported(topic: str, candidate: Candidate) -> bool:
    pattern = _INCIDENTAL.get(topic.casefold())
    if not pattern or topic_match(topic, candidate.title):
        return True
    excerpt = candidate.topic_evidence.get(topic, "")
    if topic == "artificial intelligence":
        if topic_match("AI", candidate.title):
            return True
        excerpt = excerpt or candidate.topic_evidence.get("AI", "")
    return not re.search(pattern, excerpt, re.I)


def _classify(candidate: Candidate) -> tuple[list[str], list[str]]:
    # Filter aliases together so another display pass cannot remove a label
    # and invalidate the edition's reviewed notes.
    tags = [t for t in canonical_topics(candidate.topic_keywords) if _supported(t, candidate)]
    primary_names = {t.casefold() for t in canonical_topics(primary_topic_keywords(candidate))}
    primary = [t for t in tags if t.casefold() in primary_names]
    # Long flat lists often describe every possible elective project. Use
    # the introduction to narrow primary labels and preserve the rest in search.
    if len(primary) > 5 and not candidate.secondary_topics:
        intro = f"{candidate.title} {candidate.summary[:300]}"
        focused = [
            topic for topic in primary if topic_match(topic, intro)
            or (topic.casefold() == "mathematics" and re.search(r"\bmathematical research\b", intro, re.I))
        ]
        primary = focused or primary
    subjects = _title_labels(candidate, tags)
    if subjects and (not primary or any(t not in primary for t in subjects)):
        # The title outranks incidental discussion in a syllabus. Never
        # promote a manually assigned secondary tag to primary.
        secondary_names = {t.casefold() for t in canonical_topics(candidate.secondary_topics)}
        subjects = [t for t in subjects if t not in secondary_names]
        if subjects:
            primary = canonical_topics(subjects + [t for t in primary if topic_match(t, candidate.title)])
    keys = {topic.casefold() for topic in primary}
    return primary, [topic for topic in tags if topic.casefold() not in keys]


def candidate_topics(candidate: Candidate) -> list[str]:
    primary, secondary = _classify(candidate)
    return primary + secondary


def browse_candidate(candidate: Candidate) -> Candidate:
    """Keep browsing labels and presentation cleanup off the audited copy."""
    primary, secondary = _classify(candidate)
    return replace(candidate, topic_keywords=primary + secondary, primary_topics=primary, secondary_topics=secondary)
