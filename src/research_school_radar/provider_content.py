"""Keep site navigation out of single-course evidence on training portals."""
from dataclasses import replace
import re

from bs4 import BeautifulSoup

from .date_extraction import _date_ranges
from .models import Page
from .utils import clean_space


def course_body(page: Page) -> Page:
    if page.source.source_type != "research_training_provider" or not page.html:
        return page
    soup = BeautifulSoup(page.html, "html.parser")
    menus = soup.select("header nav, header [role=navigation]")
    roots = soup.select("main, [role=main]")
    if not menus or len(roots) != 1 or len(roots[0].select("h1")) != 1:
        return page
    body = clean_space(roots[0].get_text(" "))
    if not (re.search(r"\bcourse (?:introduction|overview)\b", body, re.I)
            and re.search(r"\b(?:apply|registration|applications?)\b", body, re.I)
            and len(_date_ranges(body)) == 1):
        return page

    # Retain sidebars, JSON-LD and notices outside main. A provider can put
    # prices and delivery conditions there. Only drop external header menus.
    for menu in reversed(menus):
        if roots[0] not in menu.parents and menu not in roots[0].parents:
            menu.decompose()
    return replace(page, html=str(soup), text=clean_space(soup.get_text(" ")))
