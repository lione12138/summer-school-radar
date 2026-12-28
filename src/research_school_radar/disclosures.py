"""Read collapsed text only when its own visible control identifies it."""
from __future__ import annotations

from collections import Counter
import re

from bs4 import BeautifulSoup, Tag

from .edition_links import _visible_content, registered_single_page
from .models import Page
from .utils import clean_space


_INACTIVE = "[hidden], [inert], [disabled], [aria-disabled=true], [aria-hidden=true], del, s, template"
_HIDDEN_STYLE = re.compile(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", re.I)


def _active(control: Tag) -> bool:
    # A disabled button, a deleted label or an invisible Expand child is not a control.
    return not (control.has_attr("hidden") or control.has_attr("inert") or control.has_attr("disabled")
                or control.get("aria-disabled") == "true" or control.get("aria-hidden") == "true"
                or _HIDDEN_STYLE.search(control.get("style", ""))
                or any(clean_space(node.get_text(" ")) for node in control.select(_INACTIVE))
                or any(clean_space(node.get_text(" ")) for node in control.find_all(style=_HIDDEN_STYLE)))


def disclosed_programme_html(page: Page) -> BeautifulSoup:
    """Return a clean local DOM. Never click, load scripts or modify the source HTML."""
    soup = BeautifulSoup(page.html, "html.parser")
    if not registered_single_page(page):
        return _visible_content(soup)

    ids = Counter(node["id"] for node in soup.select("[id]"))
    targets = Counter(node["aria-controls"] for node in soup.select("[aria-controls]"))
    for panel in soup.select("[role=region][hidden][aria-labelledby], .acdPanel[style]"):
        control = panel.find_previous_sibling()
        if (not control or not _active(control) or panel.has_attr("inert")
                or panel.get("aria-hidden") == "true" or panel.find_parent(inert=True)):
            continue
        if control.name == "button":
            label, target = control.get("id"), panel.get("id")
            if (label and target and ids[label] == ids[target] == targets[target] == 1
                    and panel.get("aria-labelledby") == label and panel.get("role") == "region"
                    and control.get("aria-controls") == target and control.get("aria-expanded") == "false"
                    and clean_space(control.get_text(" "))):
                del panel["hidden"]
        elif "acdHead" in control.get("class", []) and "acdPanel" in panel.get("class", []):
            buttons = control.select(":scope > .acdOpen")
            if (len(buttons) == 1 and clean_space(buttons[0].get_text(" ")) == "Expand"
                    and len(control.select(":scope > h2")) == 1
                    and re.fullmatch(r"\s*display\s*:\s*none\s*;?\s*", panel.get("style", ""), re.I)):
                del panel["style"]
    # The panel exemption does not extend to a hidden ancestor or nested hidden text.
    return _visible_content(soup)
