"""Retrieval vocabulary only. A language match never qualifies a public record."""
from __future__ import annotations

import re

from .programme_scope import PROGRAMME_RE


# Keep the scanner's English programme vocabulary intact. These additional
# labels let native-language blocks compete for a place in the extraction input.
_SCHOOL_RE = re.compile(
    r"\b(?:école (?:d['’](?:été|hiver|automne)|de printemps|thématique)"
    r"|(?:sommer|winter|frühjahrs|herbst)schule"
    r"|escuela de (?:verano|invierno|primavera|otoño)"
    r"|escola de (?:verão|inverno|primavera|outono)"
    r"|scuola (?:estiva|invernale|primaverile|autunnale)"
    r"|(?:zomer|winter)school|(?:летняя|зимняя|осенняя|весенняя) школа)\b"
    r"|(?:暑期|寒假|夏季|冬季|夏令|冬令|春季|秋季)(?:研究|研修)?(?:学校|學校|研习班|研習班|講習会|講座)"
    r"|(?:サマー|ウィンター|ウインター)スクール|(?:여름|겨울|하계|동계)\s*학교",
    re.I,
)


def has_programme_signal(text: str) -> bool:
    if PROGRAMME_RE.search(text) or _SCHOOL_RE.search(text):
        return True
    # An academy on its own may be a school or an organisation. Require
    # course-specific participation evidence and a dated call in the same text.
    return bool(re.search(r"\b(?:academy\s+20\d\d|course in advanced \w+)\b", text, re.I)
                and re.search(r"\bcourse (?:fee|lectures|dates|runs)\b", text, re.I)
                and re.search(r"\bapplic(?:ations?|ants?)\b", text, re.I)
                and re.search(r"\b20\d\d\b", text))
