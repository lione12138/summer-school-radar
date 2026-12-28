"""Evidence-scoped topic classification; incidental words are not disciplines."""
from __future__ import annotations

from dataclasses import dataclass, replace
import re

from .evidence import linked_date_sources
from .models import Candidate


# Canonical labels, multilingual aliases and maintained broader/related facets.
# Broader facets inherit the triggering excerpt; they are taxonomy inferences,
# not claims that the source literally used every label.
_ALIASES = {
    'operations management': r'\boperations (?:and supply chain )?management\b',
    'education research': r'\beducation(?:al)? research\b',
    # A department credit, testimonial or link to another summer programme
    # can mention oncology. Require a research, training or field context.
    'oncology': (r'\b(?:(?:molecular|clinical|personalized|precision|experimental|translational) oncology|'
                 r'oncology (?:research|scientists?|training|and cancer research)|'
                 r'(?:interest|opportunities|projects?|research) in oncology)\b|^oncology$'),
    'social science methods': r'\bsocial (?:science|research) methods\b',
    'hydrology': r'\bhydrolog(?:y|ical|ists?)\b|水文学',
    'neutron science': r'\bneutrons?\b|中性子',
    'muon science': r'\bmuons?\b|ミュオン',
}
_RELATED_FACETS = {
    'hydrology': ('water resources', 'geoscience'),
    'neutron science': ('physics',),
    'muon science': ('physics',),
}

# Require the subject in both the programme title and the scoped source
# evidence. An institutional affiliation or a link in a menu is insufficient.
_TITLE_ALIASES = {
    'public health': re.compile(
        r'\bglobal[ -]health\b(?! (?:cent(?:er|re)|department|institute|hub|office|network)\b)', re.I,
    ),
}


@dataclass(frozen=True)
class TopicClassification:
    primary: list[str]
    secondary: list[str]
    evidence: dict[str, str]


def overview_browse_topics(candidate: Candidate, vocabulary: list[str]) -> Candidate:
    """Project missing browse metadata from the audited overview only."""
    if candidate.topic_keywords or not candidate.discovery_verified:
        return candidate
    dates = linked_date_sources(candidate)
    if not dates or candidate.evidence_sources.get("summary") != dates["duration"]:
        return candidate
    result = classify_topics(candidate.title, candidate.summary, vocabulary)
    return replace(candidate, primary_topics=result.primary, secondary_topics=result.secondary,
                   topic_keywords=result.primary + result.secondary, topic_evidence=result.evidence)


def primary_topic_keywords(candidate) -> list[str]:
    """Ignore stale classification after a caller replaces legacy topic tags."""
    primary = [topic for topic in candidate.primary_topics if topic in candidate.topic_keywords]
    if primary:
        return primary
    return [topic for topic in candidate.topic_keywords if topic not in candidate.secondary_topics]


def topic_match(topic: str, text: str):
    alias = _ALIASES.get(topic.casefold())
    if alias:
        return re.search(alias, text, re.I)
    for match in re.finditer(rf'(?<!\w){re.escape(topic)}(?!\w)', text, re.I):
        if topic.casefold() == 'satellite' and re.match(
            r'[ -]+(?:events?|meetings?|workshops?|conferences?|schools?)\b', text[match.end():], re.I
        ):
            continue
        return match
    return None


def classify_topics(title: str, content: str, vocabulary: list[str]) -> TopicClassification:
    evidence = {}
    alias_topics = set()
    heading = re.split(r' (?:\||::|•) ', title, maxsplit=1)[0]
    for topic in vocabulary:
        match = topic_match(topic, content)
        alias = _TITLE_ALIASES.get(topic.casefold())
        if alias and alias.search(heading) and (trigger := alias.search(content)):
            match = trigger
            alias_topics.add(topic)
        if match:
            # Preserve source text rather than the transformed matching string.
            evidence[topic] = content[max(0, match.start()-65):match.end()+100].strip()
    for topic, excerpt in list(evidence.items()):
        for related in _RELATED_FACETS.get(topic, ()):
            if related in vocabulary:
                evidence.setdefault(related, excerpt)
    secondary = []
    governance = bool(re.search(r'\b(?:federalism|governance|law|political science)\b', title, re.I))
    if governance:
        ai_topics = [topic for topic in evidence if topic.casefold() in {'ai', 'artificial intelligence'}]
        if ai_topics:
            # A law school may mention AI in passing. Require a joint
            # teaching signal and cite that passage, even if it occurs later.
            ai = r'\b(?:AI|artificial intelligence)\b'
            policy = r'\b(?:governance|regulat(?:ion|ing)|legislation|policy|regulatory frameworks?)\b'
            joint = re.search(rf'{ai}[^.!?;]{{0,84}}?{policy}|{policy}[^.!?;]{{0,84}}?{ai}', content, re.I)
            for topic in ai_topics:
                if joint or not topic_match(topic, title):
                    evidence.pop(topic)
            if joint:
                evidence['AI governance'] = content[max(0, joint.start()-35):joint.end()+35].strip()
                secondary.append('AI governance')
    title_topics = [topic for topic in evidence if topic not in secondary
                    and (topic in alias_topics or topic_match(topic, title))]
    # A title is the strongest primary-topic signal. If it names no vocabulary
    # topic, the scoped programme description remains the primary evidence.
    primary = title_topics or [topic for topic in evidence if topic not in secondary]
    secondary += [topic for topic in evidence if topic not in primary and topic not in secondary]
    return TopicClassification(primary, secondary, evidence)
