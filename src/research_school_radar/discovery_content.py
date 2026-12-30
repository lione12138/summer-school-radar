"""Keep discovery inputs anchored to the fetched announcement, not the search result."""
from __future__ import annotations

from dataclasses import replace
from datetime import date
import re

from bs4 import BeautifulSoup

from .discovery_body import outside_announcement, timeline_announcement
from .discovery_catalogue import catalogue_links
from .eligibility import programme_audience
from .evidence_snippets import sentence_ends
from .field_schedule import field_component
from .models import Page
from .programme_scope import PROGRAMME_RE, lab_attendance
from .registration_tickets import discovery_tickets
from .school_roles import doctoral_school_details
from .utils import clean_space


_BOILERPLATE = """
    script, style, noscript, template, svg, nav, [role=navigation], [role=banner],
    .breadcrumbs, .breadcrumb, .related-events, .related-posts, .related-news, .other-news,
    .site-header, .site-footer, .footer-banner, .privacy-layer-container, .cookie-banner,
    .dpir-region__secondary, .dpir-news-share, .person-carousel, #marginal-section,
    [hidden], del, s
"""
_ORGANIZER = re.compile(
    r"(?i:\b(?:organi[sz]ed by|hosted by|organi[sz]ers?\s*:|is an? (?:annual )?initiative of)\s+(?:the )?)"
    r"(?P<name>[A-ZÀ-ÖØ-Þ][\w&'’-]*(?: (?:[A-ZÀ-ÖØ-Þ][\w&'’-]*|of|for|the|and|&|in)){0,13}"
    r"(?: at [A-ZÀ-ÖØ-Þ][\w'’-]*(?= \([A-Z]{2,}\)))?)"
    r"(?=\s*[.,;:(]|\s+(?:will|with|within|on|from|at|in|to)\b|$)"
)
_ACTIVE_ORGANIZER = re.compile(
    r"(?:^|[.!?] |\b20\d\d |, the )"
    r"(?P<name>[A-ZÀ-Þ][\w'’-]*(?: (?:[A-ZÀ-Þ][\w'’-]*|of|for|the|in)){1,9}"
    r"(?: \([A-Z][^().]{2,60}\))?(?: and [A-Z]{2,15})?)"
    r" (?:is|are) organi[sz]ing (?:the|its(?: first)?) "
    r"(?P<school>(?:Summer|Spring|Winter|Autumn|Doctoral|Training) School(?: on [^,.;]{4,100})?)(?=[,.;])"
)
_ATTENDANCE_OPTIONS = re.compile(
    r"(?i:\b(?:in[- ]person|on[- ]?site))"
    r"(?:\s+(?:in|at)\s+(?P<place>[A-ZÀ-ÖØ-Þ][\w'’\-]*(?: [A-ZÀ-ÖØ-Þ][\w'’\-]*){0,4}))?"
    r"\s+(?:and|or)\s+online(?=$|[\s]*[.,;:)]|\s+(?:via|using|through|on Zoom)\b)"
    r"|(?i:\bonline\s+(?:and|or)\s+(?:in[- ]person|on[- ]?site)\b)"
)
_VENUE_BEFORE_LINK = re.compile(
    r"\b(?:Venue|Location):\s*([^.;]{3,92}?)\s+(?:Call for Applications|Application Form|Apply Now)\b", re.I
)


def _organizer(text: str, title: str) -> str:
    """A publisher, venue, or search headline is not an organizer claim."""
    # The headline and the explicit school organizer must identify the same
    # network. Keep collaborators in their stated role, separate from the venue.
    school = re.match(r"^((?:Summer|Winter|Spring|Autumn|Training) School) 20\d\d\b", title)
    if school and len(re.findall(r"\borgani[sz]ed by\b", text, re.I)) == 1:
        network = re.search(
            rf"\b(?i:{school[1]} is organi[sz]ed by the )"
            r"([A-Z][\w'-]+(?: [A-Z][\w'-]+){1,8}) \( *([A-Z]{2,10}) *\) network(?=[.,;])", text,
        )
        if (network and "".join(word[0] for word in network[1].split()) == network[2]
                and f"{network[2]} {school[0]}" in text):
            return network[1]
    named = re.match(r"^([A-Z]{2,12}) ((?:Summer|Winter|Spring|Autumn|Training) School)\b", title)
    if named and len(re.findall(r"\borgani[sz]ed by\b", text, re.I)) == 1:
        credit = re.search(
            rf"\b{re.escape(named[2])} organi[sz]ed by ({named[1]} in collaboration with (?:the )?"
            r"[A-ZÀ-Þ][\wÀ-Þ'’&()-]*(?: (?:[A-ZÀ-Þ][\w'’&()-]*|\([A-Z]{2,12}\)|and|of|for)){1,14})\.", text,
        )
        if credit:
            return credit[1]
    for match in _ORGANIZER.finditer(text):
        name = match.group("name").rstrip(".")
        if re.match(r"(?:venue|location|financial support|registration fees?)\b", name, re.I):
            continue
        if re.search(r"\b(?:University|Institute|School|Department|Centre|Center|Academy|Association|College)\b", name):
            return name
    # A campus, project supervisor or funder cannot stand in for the
    # programme office. Its administration statement must name this call.
    acronym = re.search(r"\(([A-Z]{3,10})\)$", title)
    if acronym:
        offices = re.findall(
            rf"\b{acronym[1]} is administered (?:through|by) the "
            r"(Office of [A-Z][\w -]{1,50} in the [A-Z][\w -]{1,60})\.", text,
        )
        if len(offices) == 1 and re.search(r"\b(?:University|Institute|School|College)\b", offices[0]):
            return offices[0]
    # Require an institutional subject and a match to this specific call.
    # An organising network's unnamed members and the venue are not enough.
    names = {
        m["name"] for m in _ACTIVE_ORGANIZER.finditer(text)
        if re.search(r"\b(?:University|Institute|Department|Centre|Center|Academy|Association|COST Action)\b", m["name"])
        and re.search(rf"\b{re.escape(m['school'])}\b", title)
        and (" on " in m["school"] or (m["name"].split()[0].isupper() and title.startswith(m["name"].split()[0] + " ")))
    }
    if len(names) == 1:
        return names.pop()
    return ""


def _isolated_call(root):
    """Keep a single named training call separate from sibling research programmes."""
    panels = []
    for panel in root.select('details, [role=tabpanel], .accordion-item, [class$="accordion"]'):
        heading = panel.find(["summary", "h1", "h2", "h3", "h4"])
        title = clean_space(heading.get_text(" ")) if heading else ""
        if re.search(r"\b(?:program(?:me)?|school|course)\b", title, re.I):
            panels.append((panel, title))
    if len(panels) < 2:
        return None
    matches = [(panel, title) for panel, title in panels if PROGRAMME_RE.search(title)]
    if not matches:
        return None
    if len(matches) > 1:
        # A search result cannot decide which of several calls owns the URL.
        return "", "", ""
    panel, title = matches[0]
    title = re.sub(r"\s*\[applications?\s+open\]\s*$", "", title, flags=re.I)
    return title, clean_space(panel.get_text(" ")), str(panel)


def prepare_discovery_page(page: Page) -> Page:
    """Use only the fetched call and its markup. Never use search snippets."""
    if page.source.layer != "discovery":
        return page
    soup = BeautifulSoup(page.html, "html.parser")
    title = clean_space(soup.title.get_text(" ")) if soup.title else ""
    for node in soup.select(_BOILERPLATE):
        node.decompose()
    landmark = soup.select_one("main, [role=main]")
    timeline = timeline_announcement(landmark, title)
    for node in soup.select('[aria-hidden="true"]'):
        node.decompose()
    main = soup.select_one("main, [role=main]")
    alternate = timeline if main is landmark else None
    if main and not alternate:
        alternate = outside_announcement(soup, main)
    # Empty-shell portals keep their application link in the original navigation.
    scoped = alternate is not None and bool(timeline or main.get_text(strip=True))
    main = alternate or main or soup.body or soup
    if main is soup.body or main is soup:
        for node in main.select("body > header, body > footer, head"):
            node.decompose()
    heading = main.find("h1")
    heading_text = clean_space(heading.get_text(" ")) if heading else ""
    # A news article can share a page with several other announcements. Avoid
    # treating an arbitrary first card on a multi-article listing as the call.
    article = heading.find_parent("article") if heading else None
    root = alternate or article or main.select_one("#content-section, [itemprop=articleBody]") or main
    # Some catalogues embed a second navigation tree inside the main article.
    # Only remove dense, menu-labelled link lists, never ordinary syllabus lists.
    for menu in root.select("ul"):
        if menu.parent is None or not menu.find("ul") or menu.find(["form", "h1", "time", "p", "table"]):
            continue
        links = menu.select("li[class*=menu] a[href]")
        if len(links) >= 8 and sum(len(a.get_text(strip=True)) for a in links) >= .75 * len(menu.get_text(strip=True)):
            menu.decompose()
            continue
        # Some departments label the side navigation on the wrapper only.
        # Do not discard a single word of adjacent tuition or admissions prose.
        if any(re.search(r"(?:^|[-_])(?:side|sub)[-_]?nav(?:igation)?(?:[-_]|$)", name, re.I)
               for name in menu.parent.get("class", [])):
            links = menu.select("li > a[href]")
            if len(links) >= 8 and "".join(a.get_text(strip=True) for a in links) == menu.get_text(strip=True):
                menu.decompose()
    links = catalogue_links(page, root, heading_text or title)
    if links is not None:
        # Mixed cards cannot provide facts to extraction, audit or translation.
        return replace(page, source=replace(page.source, name="", region=""),
                       title="", text="", html="", catalogue_links=links)
    isolated = _isolated_call(root)
    # A date split across a text node and <time> can show "25 March"
    # while the machine-readable value points to April. Never use a
    # dangling last digit as the day of a verified application deadline.
    if not isolated and any(
        re.search(r"\b(?:application|registration) deadline\s*:\s*\d$", str(node.previous_sibling), re.I)
        and re.match(r"^\d\b", node.get_text(strip=True))
        for node in root.select("time[datetime]")
    ):
        return replace(page, source=replace(page.source, name="", region=""), title="", text="", html="")
    if isolated:
        # Limit structured dates, application URLs and later audit evidence too.
        title, content, html = isolated
    else:
        html = str(root) if scoped else page.html
        content = clean_space(root.get_text(" "))
        if heading_text and heading_text not in content:
            content = clean_space(f"{heading_text} {content}")
        subtitle = heading.find_next_sibling() if heading else None
        if (subtitle and any("subtitle" in cls for cls in subtitle.get("class", []))
                and re.fullmatch(r"(?:Summer|Winter|Spring|Autumn|Training) School 20\d\d", heading_text)
                and len(root.select("h1")) == 1):
            from .date_extraction import _date_ranges
            caption = clean_space(subtitle.get_text(" "))
            ranges = _date_ranges(content)
            if (len(ranges) == 1 and str(ranges[0][0].year) == heading_text[-4:]
                    and re.fullmatch(r"[A-Z][\w ’'(),-]{12,118}", caption)
                    # Visible utility controls sometimes precede the date.
                    # Don't remove them from the evidence or skip intervening prose.
                    and any(content.startswith(f"{heading_text} {caption} {tools}{ranges[0][2]}")
                            for tools in ("", "Print ", "Share ", "Print Share ", "Share Print "))):
                heading_text += " " + caption
        title = _call_title(heading_text, title, content)
    source = replace(page.source, name=_organizer(content, title), region="")
    return replace(page, source=source, title=title, text=content, html=html)


def _call_title(heading: str, document_title: str, text: str) -> str:
    """Resolve a generic h1 from a named document title corroborated by the current schedule."""
    if not re.fullmatch(r"(?:about(?: us)?|overview|applications?|key dates|our aims|home)", heading, re.I):
        return heading or document_title
    from .date_extraction import _date_ranges
    from .discovery_filter import _named_title
    ranges = _date_ranges(text)
    name = re.sub(r"^(?:applications?|about|overview)\s+[–—|-]\s+", "", document_title, flags=re.I)
    stem = re.sub(r"\s+20\d{2}$", "", name)
    if (len(ranges) == 1 and PROGRAMME_RE.search(stem) and (_named_title(stem) or re.search(r" of [A-Z]{2,}$", stem))
            and re.findall(r"\b20\d{2}\b", name) == [str(ranges[0][0].year)]
            and re.search(rf"\b{re.escape(stem)}(?:\s+20\d{{2}})?\s*:\s*{re.escape(ranges[0][2])}", text, re.I)):
        return name
    return heading


def _school_housing(page: Page, start: date, end: date, dates: str, organizer: str) -> dict:
    """Only the reconciled housing line. Meals may have other dates and exclusions."""
    from .financial_evidence import SCHOOL_HOUSING
    from .fee_extraction import _COUNTRY_PRICE
    text = page.text
    stay = SCHOOL_HOUSING.search(text)
    if not stay or stay["school"].lower() not in page.title.lower():
        return {}
    free = re.search(rf"\bThere is (no registration fee) for this {stay['school']}\. $", text[:stay.start()], re.I)
    if not free:
        return {}
    outside = text[:stay.start()] + text[stay.end():]
    tail = text[stay.end():].partition(" - ")[0].partition(".")[0]
    if ((end - start).days != int(stay["nights"])
            or any(stay[key] != f"{day:%A %B} {day.day}" for key, day in (("arrival", start), ("departure", end)))
            or re.search(r"\b(?:accommodation|housing|lodging|subject to availability|limited funding)\b|"
                         + _COUNTRY_PRICE, outside, re.I)
            or (tail and not re.fullmatch(r" at [^.!?]{2,100}", tail))
            or re.search(r"\b(?:only|if|except|fee|charge|cost|unless|optional|subject to|limited)\b", tail, re.I)):
        return {"source_conflicts": ["Cannot reconcile the school's housing offer and dates."]}
    offer = dict(fee=free[1], fee_evidence=free[0].strip(), funding_available=True, organizer_evidence=organizer,
                 funding_type=["accommodation support"], funding_evidence=stay[0], funding_scope=stay["stay"])
    # Use the dated place only when the venue gives the same city and country.
    place = re.search(rf"{re.escape(dates)} [–-] ([A-ZÀ-Þ][\w'-]+) \(([A-ZÀ-Þ][\w'-]+)\)", text)
    if place and re.search(rf"\bVenue [^.;]{{1,140}}\b{place[1]}\b[^.;]{{0,45}}\b{place[2]}\b", text):
        offer.update(mode="in-person", mode_evidence=place[0])
    return offer


def _dated_announcement(page: Page, audience: str, organizer: str) -> dict:
    """Keep a single schedule, its location and its own application instructions together."""
    from .date_extraction import _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
    from .fee_extraction import membership_fee, registration_tier_fee
    from .location_extraction import campus_venue, residential_school
    ranges = _date_ranges(page.text)
    if len(ranges) != 1 or not PROGRAMME_RE.search(page.title):
        return {}
    start, end, dates = ranges[0]
    text = page.text
    result = membership_fee(text, start)
    submission = re.findall(
        r"\b(?:fill in|complete) (?:our |the )?(?:online )?application form(?: \([^)]{1,70}\))? "
        r"and (?:add|upload|submit) the following (?:files|documents) by \d{1,2} [A-Z][a-z]+ 20\d{2}\b", text, re.I,
    )
    if len(submission) == 1 and not _all_deadlines(text, start):
        cutoff = _safe_parse_date(" ".join(submission[0].split()[-3:]))
        if cutoff and cutoff <= start:
            result.update(deadline=cutoff, deadline_evidence=submission[0])
    if re.search(r"\b(?:fully online|online.only|online exclusively|virtual (?:event|school)|hybrid)\b", text, re.I):
        return result
    # Headings often encode title, calendar, venue and capacity in that order.
    caption = re.fullmatch(
        rf"(.{{8,150}}?)\s+{re.escape(dates)}\s*·\s*([A-ZÀ-Þ][\w'’ -]+, [A-Z][a-z -]+)\s*·\s*\d+ places",
        page.title,
    )
    if (caption and PROGRAMME_RE.search(caption[1]) and page.title in text
            and re.search(r"\b(?:hotel accommodation|travel reimbursement|travel costs)\b", text, re.I)):
        result.update(title=caption[1], location=caption[2], mode="in-person", mode_evidence=caption[0])
    # A second statement may omit the months' year. Match both days to
    # the complete schedule before using its venue.
    when = re.search(
        rf"\b[Ss]chool {start.year} will be held from {start:%B} {start.day}(?: \(\w+day\))? to "
        rf"{end:%B} {end.day}(?: \(\w+day\))? in ([A-ZÀ-Þ][\w’' -]+ \([^()]*?, [A-Z][a-z ]+\))\.", text,
    )
    if when:
        result.update(location=when[1], mode="in-person", mode_evidence=when[0])
    if "location" not in result and (campus := campus_venue(text, dates)):
        result.update(campus)
        events = _jsonld_events(page.html)
        if len(events) > 1 or any(
            (event["start_date"], event["end_date"]) != (start, end)
            or (event["location"] and event["location"] != campus.get("location")) for event in events
        ):
            result.setdefault("source_conflicts", []).append("Campus and structured event do not agree.")
    if "location" not in result:
        result.update(residential_school(text, start, end))
    if "location" not in result and "reimbursed" in text.lower():
        from .school_agenda import residential_agenda
        result.update(residential_agenda(page))
    if "location" not in result and not re.search(r"\b(?:venue|location)\b", text, re.I):
        result.update(lab_attendance(page.title, text))
    result.update(registration_tier_fee(text, start))
    if organizer and not (result.get("source_conflicts") or "fee" in result or "funding_evidence" in result):
        result.update(_school_housing(page, start, end, dates, organizer))
    if audience and not (result.get("source_conflicts") or "fee" in result or "funding_evidence" in result):
        result.update(doctoral_school_details(page, audience, organizer))
    return result


def _call_benefits(text: str) -> dict:
    """Quote the scope of a participant benefit, including who pays or qualifies."""
    # An institutional subsidy is not an individual award. Require a separate,
    # explicit conditional offer and keep any priority criteria in the quote.
    conditional = re.findall(
        r"\bSubject to available resources, (?:additional )?(?:financial )?support may be offered to "
        r"selected (?:applicants|participants) with limited (?:institutional )?funding[^.!?]{0,250}\.", text,
    )
    if len(conditional) == 1 and not re.search(
        r"\b(?:no longer available|exhausted|fully allocated|no financial support)\b", text, re.I,
    ):
        return dict(funding_available=True, funding_type=["financial support"],
                    funding_evidence=conditional[0], funding_scope=conditional[0])
    offers = (
        (r"\bA stipend of at least \$[\d,]+ will (?:typically )?be paid in \d+ installments\. "
         r"Travel expenses will be reimbursed(?: \([^)]{1,80}\))?\. "
         r"Students will be responsible for their own meals and other expenses\s*\.",
         ["stipend", "travel grant"]),
        (r"\bWhen selected by [^.]{2,80}, the tuition fee is paid by your doctoral school\."
         r" Additional costs[^.]{1,210} at your own expense\.", ["financial support"]),
        (r"\bHotel accommodation \([^)]{1,40}\) with breakfast for the whole week "
         r"[^.]{1,90}Reimbursement of your travel costs \(according to [^)]{1,60}\)", ["accommodation support", "travel grant"]),
        (r"\baccommodation, meals, and transportation from [A-Z][a-z]+ are provided at no additional cost\.",
         ["accommodation support", "meals"]),
    )
    matches = [(match, labels) for pattern, labels in offers for match in re.finditer(pattern, text)]
    if len(matches) != 1:
        return {}
    match, labels = matches[0]
    if re.search(r"\b(?:selected students only|may receive|not covered|subject to|only for|limited to|if approved)\b",
                 text[max(0, match.start() - 110):match.end() + 60], re.I):
        return {}
    return dict(funding_available=True, funding_type=labels, funding_evidence=match[0], funding_scope=match[0])


def _teaching_section(text: str, title: str) -> str:
    """Use the teaching overview before menus, faculty biographies and eligibility lists."""
    aims = re.findall(
        r"\bAim (By the end of the ((?:summer|winter|spring|autumn|training) school), "
        r"(?:participants|students) will [^.!?]{50,500}\.) Workload\b", text, re.I,
    )
    if len(aims) == 1 and aims[0][1].casefold() in title.casefold() and len(re.findall(r"\bAim\b", text)) == 1:
        return aims[0][0]
    sections = re.findall(
        r"\b(?:Course|About the (?:Summer|Winter|Spring) School|Our aims|What awaits you) "
        r"(.{90,1800}?) (?=Learning Objectives|What to Expect|Program\b|Who we are looking for\b)", text,
    )
    if sections:
        return sections[0] if len(sections) == 1 else ""
    # Without headings, look for a single direct description of the school.
    # Later lists of applicant disciplines and optional seminars are separate.
    ends = [0, *sentence_ends(text), len(text)]
    for start, end in zip(ends, ends[1:]):
        sentence = text[start:end].strip()
        if not (90 <= len(sentence) <= 600 and sentence.endswith(".")):
            continue
        if re.search(r"\b(?:previous|last year|formerly|prior edition|20\d\d)\b", sentence, re.I):
            continue
        direct = re.match(
            r"(?:This (?:Doctoral )?(?:Summer|Spring|Winter|Autumn|Training) School "
            r"(?:explores|examines|focuses on|covers)|The (?:PhD|Doctoral) (?:Summer|Spring|Winter|Autumn) "
            r"School in [\w /-]{2,60} will bring together [^.]{10,200}program(?:me)? devoted to)\b", sentence, re.I,
        )
        named = re.search(
            r"\b([A-ZÀ-Þ][\w'’-]+ (?:Summer|Spring|Winter|Autumn|Training) School) "
            r"offers [^.]{1,70}training in\b", sentence,
        )
        if direct or (named and named[1] in title):
            sections.append(sentence)
    return sections[0] if len(sections) == 1 else ""


def _opening_stream(text: str, title: str) -> str:
    """A streamed opening talk alone does not offer remote course attendance."""
    day = r"(?:[a-z]+, )?[a-z]+ \d{1,2}(?:, 20\d\d)?"
    statements = list(re.finditer(
        rf"\bThe ((?:summer|winter|spring|autumn|training) school) will open (?:on {day},? )?"
        r"with a keynote (?:lecture|talk) \(also streamed online\)\. "
        rf"(?:From {day}, )?all classes will take place in person\.", text, re.I,
    ))
    if len(statements) != 1 or statements[0][1].casefold() not in title.casefold():
        return ""
    # The timetable may list the same stream again. Ignore only an opening
    # label or an explicitly timed keynote, never another class or session.
    quote = statements[0][0]
    other = text.replace(quote, "")
    other = re.sub(r"\bOpening \(can be attended online\)", "", other, flags=re.I)
    other = re.sub(
        r"\bKeynote (?:lecture|talk): (?:(?!\b(?:online|virtual|hybrid|remote|classes?|school|course|sessions?)\b)"
        r"[^;]){1,180}\d{1,2}:\d{2} [A-Z]{2,5}, hybrid mode\b", "", other, flags=re.I,
    )
    return "" if re.search(r"\b(?:online|virtual|remote|hybrid|zoom)\b", other, re.I) else quote


def _extended_audience(text: str, audience: str) -> str:
    """Keep consecutive qualifications up to an explicit section boundary."""
    if len(re.findall(r"\bWho can apply\b", text, re.I)) != 1:
        return audience
    answer = re.search(
        r"\bWho can apply\?? (The program(?:me)? targets [^.!?]{10,160}\."
        r"(?: [^.!?]{1,165}\b(?:welcome|eligible)\b[^.!?]{0,80}\.){1,3})"
        r" (?=The (?:Summer|Winter|Spring|Autumn|Training) School will be activated|Admission Requirements)",
        text, re.I,
    )
    if (answer and answer[1].startswith(audience)
            and not re.search(r"\b(?:scholarships?|funding|grants?|waivers?|bursar\w*)\b", answer[1], re.I)):
        return answer[1]
    return audience


def discovery_overrides(page: Page) -> dict[str, object]:
    """Derive structured fields separately so evidence remains verbatim."""
    if page.source.layer != "discovery":
        return {}
    from .fee_extraction import country_tier_fee
    organizer = _organizer(page.text, page.title)
    result: dict[str, object] = {"organizer": organizer, "topic_text": page.text}
    result.update(country_tier_fee(page.text))
    venue = _VENUE_BEFORE_LINK.search(page.text)
    if venue:
        result["location"] = venue.group(1)
    audience = programme_audience(page.text)
    if audience:
        result["eligibility"] = _extended_audience(page.text, audience)
    result.update(_dated_announcement(page, audience, organizer))
    if "funding_evidence" not in result and (
            result.get("mode") == "in-person" or re.search(r"\bdoctoral summer school\b", page.title, re.I)):
        result.update(_call_benefits(page.text))
    criteria = re.search(r"\bWho we are looking for (.{20,480}?) What we offer\b", page.text, re.I)
    if criteria and re.search(r"\bstudents\b", criteria[1], re.I):
        result["eligibility"] = criteria[1]
    if teaching := _teaching_section(page.text, page.title):
        result["topic_text"] = teaching
        end = teaching.rfind(". ", 0, 620)
        if len(teaching) < 620:
            result["summary"] = teaching
        elif end > 90:
            result["summary"] = teaching[:end + 1]
    aims = re.search(r"\bAim (Upon completion of the [^.]{20,330}\.(?: Students [^.]{10,230}\.)?)", page.text)
    if aims:
        result.update(summary=aims[1], topic_text=aims[1])
    # Hybrid guest lectures do not override an explicit requirement for classes.
    onsite = re.search(r"\b(?:All )?classes will be exclusively in person\.", page.text, re.I)
    if onsite and not re.search(r"\b(?:online (?:attendance|participation)|attend online|fully online)\b", page.text, re.I):
        result.update(mode="in-person", mode_evidence=onsite[0])
    elif "mode" not in result and (opening := _opening_stream(page.text, page.title)):
        result.update(mode="in-person", mode_evidence=opening)
    venue_label = re.search(r"\bVenue ([A-ZÀ-Þ][^.;]{5,140}?) Capacity \d+ participants\b", page.text)
    if venue_label and re.search(r"\b(?:campus|building|street)\b", venue_label[1], re.I):
        result["location"] = venue_label[1]
    venue_date = re.search(
        r"\b(?:[Ss]chool|[Cc]ourse|[Pp]rogramme)(?: 20\d\d)? will take place on \d{1,2}[-–]\d{1,2} [A-Z][a-z]+ 20\d\d "
        r"in ([A-ZÀ-ÖØ-Þ][\w'’-]*(?: [A-ZÀ-ÖØ-Þ][\w'’-]*){0,3}, [A-ZÀ-ÖØ-Þ][\w'’-]*(?: [A-ZÀ-ÖØ-Þ][\w'’-]*){0,3})[.]",
        page.text,
    )
    if (venue_date and re.search(r"\b(?:own travel and accommodation|travel to the venue)\b", page.text, re.I)
            and not re.search(r"\b(?:fully online|online[- ]only|online exclusively|hybrid|virtual event)\b", page.text, re.I)):
        result.update(mode="in-person", mode_evidence=venue_date[0], location=venue_date[1])
    match = _ATTENDANCE_OPTIONS.search(page.text)
    if match and not re.search(r"\b(?:fully online|online[- ]only|online exclusively)\b", page.text, re.I):
        result["mode"] = "hybrid"
        result["mode_evidence"] = match.group()
        if match.group("place"):
            result.setdefault("location", match.group("place"))
    result.update(discovery_tickets(page))
    if component := field_component(page):
        result.setdefault("source_conflicts", []).extend(component.pop("source_conflicts"))
        result.update(component)
    return result
