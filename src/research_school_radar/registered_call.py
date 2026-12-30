"""Independent evidence from a registered single programme, never a search listing."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .date_extraction import _NAMED_DATE, _all_deadlines, _date_ranges, _jsonld_events, _safe_parse_date
from .edition_links import _usable, visible_programme_html
from .financial_evidence import CAMPUS_AWARD
from .localized_school import localized_school
from .models import Page
from .programme_scope import ACADEMIC_HOST_RE, is_summer_research, research_cohort_evidence, supervised_placement
from .urls import safe_external_url
from .utils import clean_space


def _text(node) -> str:
    return clean_space(node.get_text(" "))


def _cohort_table(soup: BeautifulSoup, page: Page, text: str) -> dict:
    """A single open call can share a page with office closures and prior cohorts."""
    if not (research_cohort_evidence(text) and len(soup.select("h1")) == 1) or _jsonld_events(page.html):
        return {}
    candidates = []
    for table in soup.select("table"):
        if "program period" not in _text(table).lower():
            continue
        rows = {}
        for tr in table.select("tr"):
            cells = tr.find_all(["th", "td"], recursive=False)
            if len(cells) != 2 or cells[0].name != "th":
                continue
            # A translated label can follow the English one in a separate span.
            label = clean_space(next(cells[0].stripped_strings, "")).lower().rstrip(":")
            if label in rows:
                return {}
            rows[label] = (_text(tr), _text(cells[1]))
        if {"program period", "application deadline"} <= rows.keys():
            status = table.find_previous_sibling()
            candidates.append((rows, _text(status) if status else ""))
    if len(candidates) != 1:
        return {}
    rows, status = candidates[0]
    if (not {"call", "eligibility"} <= rows.keys()
            or not re.search(r"\bopen call\b", status + " " + rows["call"][0], re.I)
            or re.search(r"\b(?:not|closed|cancelled|previous|postponed)\b", status + " " + rows["call"][1], re.I)
            or not all(quote in page.text for quote, _ in rows.values())):
        return {}
    period = _date_ranges(rows["program period"][1])
    deadlines = _all_deadlines(rows["application deadline"][0])
    if len(period) != 1 or len(deadlines) != 1 or re.search(r"\b(?:fully online|hybrid|virtual attendance)\b", text, re.I):
        return {}
    start, end, schedule = period[0]
    cutoff, quote = deadlines[0]
    if (start.year != end.year or cutoff > start or str(start.year) not in rows["call"][1]
            or re.search(r"\b(?:online|hybrid|cancelled|virtual|session [ab12])\b", rows["program period"][0], re.I)):
        return {}
    result = dict(title=_text(soup.h1), start_date=start, end_date=end, duration_evidence=schedule,
                  deadline=cutoff, deadline_evidence=quote, labelled_period=True,
                  eligibility=rows["eligibility"][1])
    if fee := rows.get("program fee"):
        if re.fullmatch(r"free(?: of charge)?(?:\s+無料)?", fee[1], re.I):
            result.update(fee="Free of charge", fee_eur=0.0, fee_evidence=fee[0])
    if housing := rows.get("accommodation"):
        match = re.match(r"(?:Designated )?accommodation will be provided free of charge (?:to students )?"
                         r"during the program(?:me)?\. All participants will be staying at this accommodation\.",
                         housing[1], re.I)
        if match and not re.search(r"\b(?:subject to|only if|limited to|except)\b", housing[1], re.I):
            # A separate merit award cannot turn mandatory housing into a cash grant.
            result.update(mode="in-person", mode_evidence=match[0], funding_available=True,
                          funding_type=["accommodation support"], funding_evidence=match[0])
            campus = re.search(r"\bresearch projects at [^.]{0,52}laboratories at the (University of [A-Z]\w+)\.", text)
            if campus and campus[1] in result["title"]:
                result["location"] = campus[1]
            # Only attach the expenses clause. A cash scholarship listed in
            # another section can have its own conditions and exclusions.
            expenses = re.search(r"\b(?:All )?[Oo]ther expenses must be covered by the participant[^.]{0,220}\.",
                                 rows.get("self-funded", ("", ""))[1])
            if expenses:
                result["funding_scope"] = expenses[0]
    return result


def _attendance(body: str, soup: BeautifulSoup, when: str) -> dict:
    """A named venue needs an event statement or a location next to the course dates."""
    if re.search(r"\b(?:online.only|fully online|hybrid|remote option|virtual attendance)\b", body, re.I):
        return {}
    patterns = (
        r"\bThe (?:research )?experience will be held in person at (?:the )?"
        r"(?P<venue>[A-Z][\w -]{5,85} Campus): \d{2,6} [A-Z][\w -]{3,45}",
        r"\b(?:[Ss]chool|[Cc]ourse) (?:will be held|will take place) at (?:the )?"
        r"(?P<venue>[A-ZÀ-ÖØ-Þ][^.;]{6,115}?)(?= from \w+ \d| \([a-z]+\)\.)",
        r"\bParticipants will receive (?:[^.]{1,120} and )?(?:apartment-style )?housing on the "
        r"(?P<venue>[A-Z][\w-]+(?: [A-Z][\w-]+){1,4} campus)\.",
        r"\bundergraduates [^.]{0,60}come to (?P<venue>[A-Z][a-z-]+(?: [A-Z][a-z-]+)?) "
        r"for an? (?:intense )?\w+-week session of guided [^.]{0,40}research projects",
    )
    for pattern in patterns:
        matches = list(re.finditer(pattern, body))
        if len(matches) == 1:
            match = matches[0]
            return dict(location=match["venue"], mode="in-person", mode_evidence=match[0])
    places = {}
    for node in soup.select("h1,h2,h3,strong,.subhead"):
        text = _text(node)
        if not text.startswith(when) or text not in body:
            continue
        place = text[len(when):].strip(" ,–—-")
        if (re.fullmatch(r"[A-ZÀ-ÖØ-Þ][\w’' -]{1,55}(?:, [A-Z][a-z -]+| \([A-Z][a-z -]+\))", place)
                or (node.br and re.fullmatch(r"[^.;:]{4,65}\d+, [^,.;:]{2,28}, [A-Z][a-z -]+", place))):
            places[place] = text
    if len(places) == 1:
        place, quote = next(iter(places.items()))
        return dict(location=place, mode="in-person", mode_evidence=quote)
    return {}


_DUE = re.compile(
    rf"\bThe (?:online )?application is due by ({_NAMED_DATE})"
    r"(?: at (?:1[0-2]|0?[1-9]):[0-5]\d [ap]m [A-Z]{2,5})?(?=\s*(?:\.|$))",
)


def _campus_terms(soup: BeautifulSoup, text: str, period) -> dict:
    """Tie a paid journey to the on-campus teaching period, never to a standalone travel award."""
    start, _, when = period
    paragraphs = [_text(node) for node in soup.select("p")]
    calls = [p for p in paragraphs if when in p]
    if len(calls) != 1 or re.search(
        r"\b(?:online.only|fully online|hybrid|remote option|virtual attendance|optional|"
        r"subject to|only selected|if approved|limited to|depending on|not covered|"
        r"awardees only|venue:|location:)(?=\s|[.,;]|$)", text, re.I,
    ):
        return {}
    schedule = re.search(
        rf"\bThe in-person portion of the (?:\w+ )?(?:school|course|program(?:me)?) will run from {re.escape(when)}\s*\.",
        calls[0],
    )
    # Keep the three adjacent claims together. Intervening text can change the
    # scope of the award or identify a separate bursary application.
    benefits = schedule and CAMPUS_AWARD.match(calls[0][schedule.end():].lstrip())
    due = benefits and _DUE.match(calls[0].partition(benefits[0])[2].lstrip())
    if not due or len(CAMPUS_AWARD.findall(text)) != 1:
        return {}
    # A later application section can repeat the cutoff, including its local
    # time. A different time or a conflicting deadline blocks this reading.
    cutoff = _safe_parse_date(due[1])
    cutoffs = [m[0] for m in _DUE.finditer(text)]
    if (not cutoff or not 0 <= (start - cutoff).days < 365
            or len(cutoffs) != len(re.findall(r"\bapplication is due by\b", text, re.I))
            or set(cutoffs) != {due[0]}
            or any(day != cutoff for day, _ in _all_deadlines(text, start))):
        return {}
    intros = [p for p in paragraphs if "announce the " in p]
    if len(intros) != 1:
        return {}
    intro = re.match(
        rf"(?:The )?([^.!?]{{5,110}}\bUniversity) is (?:proud |pleased )?to announce the "
        rf"({start.year} [^.!?]{{0,55}}\bSchool(?: on [^.!?]{{2,90}})?)\.", intros[0],
    )
    sections = [h for h in soup.select("h2,h3,h4") if _text(h).lower() == "eligibility"]
    if not intro or len(sections) != 1:
        return {}
    parts = []
    for sibling in sections[0].find_next_siblings():
        if sibling.name in {"h2", "h3", "h4"}:
            break
        if sibling.name != "p":
            return {}
        parts.append(_text(sibling))
    entry = " ".join(parts)
    if not (entry in text and re.search(r"\b(?:students?|applicants?)\b", entry, re.I)):
        return {}
    awards = ["travel grant", "accommodation support"]
    if benefits["stipend"]:
        awards.append("stipend")
    return dict(title=intro[2], organizer=intro[1], topic_text=intros[0], summary=intros[0],
                mode="in-person", mode_evidence=schedule[0], location=benefits["city"], eligibility=entry,
                funding_available=True, funding_evidence=benefits[0], funding_type=awards,
                deadline=cutoff, deadline_evidence=due[0])


def _portal(page: Page, soup: BeautifulSoup, text: str, year: int) -> str:
    """Require the application instruction, literal address and link target to agree."""
    parent = urlsplit(page.url)
    links = set()
    if (parent.scheme == "https" and parent.hostname and parent.hostname.endswith(".edu")
            and research_cohort_evidence(text) and re.search(r"\b(?:NSF|REU)\b", text)):
        # Ignore generic ETAP login pages. A second distinct award means the
        # individual destination cannot be assigned to this cohort safely.
        targets = [a for a in soup.select("a[href]") if re.fullmatch(
            r"https://etap\.nsf\.gov/award/\d+/opportunity/\d+/?", a["href"],
        )]
        if (len({a["href"] for a in targets}) == 1
                and any(re.fullmatch(rf"Apply (?:now|here|for the Summer {year} Program)", _text(a), re.I)
                        and not a.has_attr("disabled") and a.get("aria-disabled") != "true" for a in targets)):
            links.add(targets[0]["href"])
    for anchor in soup.select("a[href]"):
        url = safe_external_url(anchor["href"])
        if not url.startswith("https://") or _text(anchor).rstrip(" ↗") != url or url not in page.text:
            continue
        target = urlsplit(url)
        if target.username or target.port or target.query or target.fragment:
            continue
        prefix = text.partition(url)[0][-110:]
        if (re.fullmatch(r"https://www\.mathprograms\.org/db/programs/\d+/?", url)
                and prefix.endswith(f"apply to the {year} program at ")):
            links.add(url)
        if (parent.netloc.count(".") >= 2 and target.netloc == "application." + parent.netloc.split(".", 1)[1]
                and target.path == parent.path and target.path.strip("/")
                and re.search(r"\bOnline Application System(?: [^\x00-\x7f]+)? $", prefix)):
            links.add(url)
    return next(iter(links)) if len(links) == 1 else ""


def _institute_project(page: Page, soup: BeautifulSoup, text: str, title: str) -> dict:
    """Bind an acronym-only call to its named research host and mentored project."""
    institute = re.fullmatch(re.escape(title) + r", ([A-Z][\w'’ -]{2,70} Research Institute)", page.title)
    if not institute:
        return {}
    acronym = title.split()[0]
    host = institute[1].replace("’", "'")
    intro = re.search(
        rf"\b{re.escape(acronym)} provides undergraduate students with a (?:paid )?summer research opportunity "
        r"[^.;]{5,170}\bunder the mentorship of [^.;]{5,180}\.", text,
    )
    if (not intro or intro[0] not in page.text
            or f"{acronym} is sponsored by {host}" not in text.replace("’", "'")
            or host not in intro[0].replace("’", "'")):
        return {}
    terms = dict(eligibility=intro[0], summary=intro[0], organizer=host)
    # Keep the official instructions as a link. No unseen eligibility
    # requirements or form URLs are derived from its label.
    anchors = [a for a in soup.select("p a[href]") if _text(a).lower().startswith("application guidelines")]
    try:
        urls = {safe_external_url(urljoin(page.url, a["href"])) for a in anchors if _text(a.parent) in page.text}
    except ValueError:
        return terms
    if urls == {page.url.rstrip("/") + "/application-guidelines/"}:
        terms["application_link"] = urls.pop()
    return terms


def _summer_placement(page: Page, soup: BeautifulSoup, text: str, period: tuple) -> dict:
    """Confirm a single registered intake before using non-standard cohort names."""
    from .cohort_terms import placement_terms

    if page.url != page.source.url:
        return {}
    headings = soup.select("h1")
    title = _text(headings[0]) if len(headings) == 1 else ""
    if not title or not supervised_placement(title, text):
        return {}
    institute = {}
    if re.fullmatch(r"[A-Z]{3,12} Program(?:me)?", title):
        institute = _institute_project(page, soup, text, title)
        if not institute:
            return {}
    elif (title != re.split(r" [|-] ", page.title)[0]
          or not ACADEMIC_HOST_RE.search(urlsplit(page.url).hostname or "")
          or not re.search(r"\bapplication deadline\b", text, re.I)):
        return {}
    start, end, span = period
    deadlines = _all_deadlines(text, start)
    if (title not in page.text
            or not re.search(r"\bundergraduate\b", text, re.I)
            or len(deadlines) != 1 or deadlines[0][0] > start or _jsonld_events(page.html)
            or start.year != end.year or not 5 <= start.month <= end.month <= 9
            or not 7 <= (end - start).days + 1 <= 112
            or _date_ranges(page.text) != [period] or _all_deadlines(page.text, start) != deadlines
            or not re.search(r"\bprogram(?:me)? (?:dates:?|runs from|will run from) " + re.escape(span), text, re.I)):
        return {}
    return dict(programme_confirmed=True, registered_cohort=True, title=title,
                **(institute or placement_terms(soup, text)))


def _fellowship_faq(page: Page, soup: BeautifulSoup, text: str, year: int) -> dict:
    """A research fellowship can publish dates and requirements in its student FAQ."""
    name = page.title.partition(" | ")[0]
    heads = soup.select("h1")
    if (page.url != page.source.url or len(heads) != 1 or _text(heads[0]) != name
            or not re.fullmatch(r"[\w -]{3,60} Student Summer Fellowship Program(?:me)? FAQs", name)
            or not research_cohort_evidence(page.text)
            or len(_all_deadlines(text)) != 1 or re.search(r"\b(?:virtual|remote|hybrid|online only)\b", text, re.I)):
        return {}
    field = name.partition(" Summer Fellowship")[0]
    titles = set(re.findall(rf"\b(?:[A-Z]{{2,10}} ){year} {re.escape(field)} Summer Research Fellowship\b", page.text))
    attendance = re.search(
        r"\bThe summer program(?:me)? includes mandatory [^.;]{2,100} at our main campus in "
        r"[^.;]{2,45} \(\d+ [\w -]{2,65}, ([\w' -]{2,45}, [A-Z]{2}) \d{5}\)\.", text,
    )
    if len(titles) != 1 or not attendance:
        return {}
    result = dict(title=titles.pop(), location=attendance[1], mode_evidence=attendance[0])
    paragraphs = [_text(p) for p in soup.select("p") if _text(p).startswith(attendance[0])]
    if len(paragraphs) == 1 and paragraphs[0] in text and len(paragraphs[0]) <= 650:
        result["summary"] = paragraphs[0]
    return result


def _announced_school(page: Page, soup: BeautifulSoup, period: tuple) -> dict:
    """Use an announced school's own site when both the name and application instructions link there."""
    articles = soup.select("article")
    if len(articles) != 1 or page.url != page.source.url:
        return {}
    body = _text(articles[0])
    start, _, span = period
    deadlines = _all_deadlines(body, start)
    if (len(deadlines) != 1 or deadlines[0][0] > start or _date_ranges(page.text) != [period]
            or re.search(r"\b(?:closed|postponed|cancelled|withdrawn)\b", body, re.I)):
        return {}
    calls = re.findall(
        rf"\bThe ((?:Institute|Center|Centre|Department|School) [^.!?;]{{3,150}}?\bat [^.!?;]{{3,135}}) "
        rf"is pleased to announce the {start.year} (([A-Z][a-zA-Z0-9]{{2,28}}) "
        rf"(?:Summer|Winter|Spring|Autumn) School) to be held [^.?!]{{2,100}}{re.escape(span)}", body,
    )
    if len(calls) != 1:
        return {}
    organizer, name, short = calls[0]
    label = f"{short} website"
    instruction = f"The application is open and can be found on the {label}"
    anchors = [a for a in articles[0].select("a[href]") if _text(a) in {name, label}]
    if ([_text(a) for a in anchors] != [name, label] or instruction not in _text(anchors[1].parent)
            or f"{organizer} is pleased to announce the {start.year} {name}" not in _text(anchors[0].parent)
            or any(value not in page.text for value in (instruction, organizer, name, deadlines[0][1]))):
        return {}
    url = anchors[0]["href"]
    if (url != anchors[1]["href"] or not _usable(url)
            or not re.fullmatch(r"https://[a-z0-9.-]+\.(?:org|edu|ac\.[a-z]{2})/" + re.escape(short) + "/?", url, re.I)):
        return {}
    result = dict(organizer=organizer, application_link=url)
    audience = re.findall(
        rf"\bThe {re.escape(name)} is designed for [^.?!]{{5,350}}\."
        r" Individuals studying [^.?!]{5,180} are invited to apply\. Applicants should have [^.?!]{5,130}\.", body,
    )
    if len(audience) == 1 and audience[0] in page.text:
        result["eligibility"] = audience[0]
    return result


def labelled_call(page: Page) -> dict:
    """Read only literal, visible claims. Never derive a year or location from a registry label."""
    if not page.html or page.stale_if_error or not page.source.programme_key or page.source.layer not in {"1", "1.5"}:
        return {}
    if local := localized_school(page):
        return local
    if re.search(r"\bis scheduled to begin\b", page.text, re.I):
        from .cohort_prose import prose_cohort
        if cohort := prose_cohort(page):
            return cohort
    soup = visible_programme_html(page)
    text = _text(soup)
    if ("will be held on campus" in text and "Program Intensity:" in text
            and "Who can apply" in text and "Tuition" in text
            and ("will be activated with at least" in text or "Fees Tuition" in text)):
        from .course_sheet import campus_course
        # A city fragment or an isolated "hybrid" label must not re-admit a
        # sheet where the detailed curriculum or participant costs disagree.
        return campus_course(page, soup, text) or {"attendance_unconfirmed": True}
    if "Field Season:" in text and "Participants may attend for" in text:
        from .session_options import field_session_options
        if options := field_session_options(page, soup, text):
            return options
    if "Day 0 (Onboarding)" in text and "Deadline(s): Application:" in text:
        from .residential_call import teaching_days
        if call := teaching_days(page, soup, text):
            return call
    if ("Research Institute" in page.title or "field research experience" in text or "Field Course:" in text):
        from .residential_training import residential_training
        if call := residential_training(page, soup, text):
            return call
    if re.search(r"\b(?:supplemental application|applications will be accepted until)\b", text, re.I):
        from .cohort_applications import student_call
        if call := student_call(page, soup, text):
            return call
    if "student research fellowship" in page.title.lower():
        from .fellowship_window import registered_fellowship
        if fellowship := registered_fellowship(page, soup):
            return fellowship
    if re.search(r"\b(?:summer lab(?:oratory)?|REU Site)\b", page.title, re.I):
        from .cohort_calendar import checked_calendar
        if calendar := checked_calendar(page, soup, text):
            return calendar
    if "registration is open until" in text.lower() and soup.main:
        from .campus_call import campus_call
        from .financial_evidence import STUDENT_EXEMPTION
        if call := campus_call(page, soup):
            return call
        if exemption := STUDENT_EXEMPTION.search(text):
            # A disabled form or conflicting rates must not fall through to
            # the generic prefix "Participation is free" and become EUR 0.
            return dict(fee=exemption[0], fee_evidence=exemption[0], fee_eur=None,
                        source_conflicts=["unverified registration or restricted rate"])
    if re.search(r"\b(?:excavation program(?:me)?|summer undergraduate [\w -]{2,40} research at)\b", text, re.I):
        from .training_formats import training_format
        if call := training_format(page, soup):
            return call
    if "Program Dates:" in text or "Summer Research Course:" in text:
        from .residential_call import residential_call
        if residential := residential_call(page, soup, text):
            return residential
    if " Tutorial " in page.title and "venue" in page.source.evidence_urls:
        from .practical_tutorial import tutorial_call
        return tutorial_call(page, soup, text)
    if "program period" in text.lower() and soup.select_one("table"):
        result = _cohort_table(soup, page, text)
        if result and (link := _portal(page, soup, text, result["start_date"].year)):
            result["application_link"] = link
        return result
    periods = _date_ranges(text)
    if len(periods) == 1 and not _jsonld_events(page.html):
        from .registered_schedule import school_notice
        if notice := school_notice(page, soup, text, periods[0]):
            return notice
    if len(periods) > 1:
        return {}
    if periods and ("lab activities at the" in text or "following participating universities:" in text):
        from .campus_call import campus_terms
        if terms := campus_terms(page, soup, periods[0]):
            return terms
    if periods and re.search(r"\bEvent (?:From|Start) Date\b", text, re.I):
        from .registered_schedule import course_event
        if event := course_event(page, soup, text, periods[0]):
            return event
    if not periods and not _jsonld_events(page.html):
        from .registered_schedule import school_calendar
        if event := school_calendar(page, soup, text):
            return event
    result = _attendance(text, soup, periods[0][2]) if periods else {}
    if periods and "is pleased to announce" in text and "The application is open and can be found" in text:
        result.update(_announced_school(page, soup, periods[0]))
    if periods and not is_summer_research(page.title):
        result.update(_summer_placement(page, soup, text, periods[0]))
    if periods and "FAQs" in page.title:
        result.update(_fellowship_faq(page, soup, text, periods[0][0].year))
    # A faculty may brand a supervised research cohort as a Scholars
    # Program. Require its own title, application and single teaching period.
    if (periods and page.url == page.source.url and not is_summer_research(page.title)
            and re.split(r" [|–] ", page.title)[0] in text
            and ACADEMIC_HOST_RE.search(urlsplit(page.url).hostname or "")
            and re.search(r"\b(?:undergraduates?|college students?)\b", text, re.I)
            and not re.search(r"\b(?:high school|secondary school|industry|corporate|"
                              r"flexible dates|job openings|semester|study abroad)\b", text, re.I)
            and research_cohort_evidence(text, registered_title=page.title)):
        result.update(registered_cohort=True, programme_confirmed=True, title=re.split(r" [|–] ", page.title)[0])
    if periods and page.url == page.source.url:
        # A retrospective or all-caps banner can rank above the active call.
        # Prefer the document title only when its edition matches the schedule.
        name = page.title.partition(" | ")[0].strip()
        year = str(periods[0][0].year)
        if (re.findall(r"\b20\d{2}\b", name) == [year] and name in page.text
                and (is_summer_research(name) or re.search(r"\bSummer School\b", name))
                and not re.search(r"\b(?:past|previous|archive|recap|cancelled)\b", name, re.I)):
            result.setdefault("title", name)
        elif name.casefold().rstrip(".") == "how to apply":
            calls = re.findall(rf"\bThe (Summer School [^.,;]{{4,90}}), Edition {year}, will take place\b", text)
            if len(calls) == 1 and f" | {calls[0].removeprefix('Summer School ')} | " in page.title:
                result["title"] = calls[0]
    if (periods and page.url == page.source.url and re.search(r"\bfield camp\b", page.title, re.I)
            and re.search(r"\b(?:geolog(?:y|ical)|geosciences?)\b", text, re.I)
            and re.search(r"\b(?:mapping (?:projects?|exercises?|techniques?)|geologic(?:al)? mapping|"
                          r"(?:geological|geoscience) field methods)\b", text, re.I)
            and re.search(r"\b(?:students|undergraduates)\b", text, re.I)
            and re.search(r"\b(?:apply|application|enroll(?:ment)?)\b", text, re.I)
            and not re.search(r"\b(?:high school|secondary school|youth|recreational|jobs?)\b", text, re.I)):
        result.update(title=page.title, programme_confirmed=True)
    if (len(periods) == 1 and re.fullmatch(r"[^|]{5,100} Advanced School 20\d{2}", page.title)
            and page.title.endswith(str(periods[0][0].year)) and page.title in page.text
            and re.search(r"\bscientific program(?:me)?\b", text, re.I)
            and re.search(r"\bapplication deadline\b", text, re.I)):
        result.update(title=page.title, programme_confirmed=True)
        venue = re.search(rf"\bWhen {re.escape(periods[0][2])} Where ([^.;:]{{5,95}}) How to apply\b", text)
        if venue and "," in venue[1] and not re.search(r"\b(?:online|virtual|hybrid|remote)\b", text, re.I):
            result.update(location=venue[1], mode="in-person", mode_evidence=venue[0])
        offer = re.search(
            r"\bNo costs for selected students: [A-Z]{2,12} covers travel, accommodation and meals "
            r"for all selected participants\.", text,
        )
        if offer:
            result.update(funding_evidence=offer[0], funding_available=True,
                          funding_type=["travel grant", "accommodation support", "meal support"])
    if len(periods) == 1 and not result.get("title"):
        # A slogan can be the only heading. Require the programme to
        # identify itself explicitly in its own visible description.
        descriptions = re.findall(
            r"\b([A-Z][A-Za-z0-9]+-[A-Z][A-Za-z0-9]+) is an? (?:intensive, )?"
            r"(?:fully funded )?(?:residential )?(summer|winter|spring|autumn) school\b", text,
        )
        if len(descriptions) == 1 and text.count(descriptions[0][0]) >= 2:
            name, season = descriptions[0]
            result["title"] = f"{name} {season.title()} School"
    if periods and "submit an abstract" in text.lower() and not _jsonld_events(page.html):
        from .residential_call import school_submission
        result.update(school_submission(soup, text, periods[0]))
    if periods and not result and _DUE.search(text) and not _jsonld_events(page.html):
        result.update(_campus_terms(soup, text, periods[0]))
    place = re.search(r"\barrival in ([A-Z][a-z]{3,})\b", text)
    if place and f"own accommodation in {place[1]}." in text:
        result.setdefault("location", place[1])
    # The official call may set a general cutoff by email without a
    # 'deadline' heading. Only read an explicit, complete application date.
    instructions = list(re.finditer(
        r"\bApplications (?:have to|must|should) be (?:sent|submitted) by e-?mail"
        r"(?: \([^()]{1,160}\))? by ([A-Za-z]+ \d{1,2}, 20\d{2})\b", text, re.I,
    ))
    if len(instructions) == 1 and not _all_deadlines(text):
        if cutoff := _safe_parse_date(instructions[0][1]):
            result.update(deadline=cutoff, deadline_evidence=instructions[0][0])
    # Keep restrictions alongside support. A stand-alone reimbursement
    # sentence may sit inside a conditional bursary section.
    terms = re.search(r"\b(?:Bursaries|Travel grants|Financial support) (?:Applicants|Students|Participants) "
                      r"may be eligible for reimbursement\b.{1,800}?(?= How to apply\b)", text, re.I)
    if terms:
        result.update(funding_evidence=terms[0], funding_scope=terms[0])
    board = re.search(r"\bAdmitted students will be provided (?:hotel )?accommodation[^.]{0,110}\."
                      r"(?: Other [^.]{0,100}will not be covered\.)?", text, re.I)
    if board and not re.search(r"\b(?:if|may|subject to|except|only|limited)\b", board[0], re.I):
        result.update(funding_evidence=board[0], funding_available=True, funding_type=["accommodation support"])
    if (re.search(r"\bsummer academy\b", page.title, re.I)
            and re.search(r"\b(?:doctoral|research) students\b", text, re.I)
            and re.search(r"\b(?:applications?|how to apply)\b", text, re.I)):
        result["programme_confirmed"] = True
    if is_summer_research(text):
        fellowships = re.findall(
            r"\bThe ((?:[A-Z][\w'-]+ ){1,4}Summer Undergraduate Research Fellowship \(SURF\)) "
            r"program at (?:The )?[A-Z][\w'-]+ University\b", text,
        )
        if len(fellowships) == 1 and len(periods) == 1 and research_cohort_evidence(text):
            result.setdefault("title", fellowships[0])
        if len(periods) == 1 and research_cohort_evidence(text):
            from .cohort_terms import cohort_terms
            result.update(cohort_terms(soup, text, periods[0][2]))
        if len(periods) == 1 and (link := _portal(page, soup, text, periods[0][0].year)):
            result["application_link"] = link
            if (page.source.layer == "1" and page.url == page.source.url and not page.source.follow_links
                    and link.startswith("https://etap.nsf.gov/award/") and not result.get("mode")
                    and not result.get("attendance_unconfirmed") and not _jsonld_events(page.html)):
                from .cohort_terms import residential_project
                result.update(residential_project(soup, text, periods[0][2]))
        if re.search(r"\bapplications must be submitted using [^.]{1,80}\bportal\s*,? "
                     r"which will (?:become available|open)\b", text, re.I):
            result["deadline_status"] = "not_open"
        host = re.search(r"\b(?:[Hh]osted by (?:the )?|[Tt]he )"
                         r"((?:University of |[A-Z]{2,} School of )[A-Z]\w+(?: (?:[A-Z]\w+|and)){0,6})"
                         r"(?= \([A-Z]+\)| invites undergraduates|,)", text)
        if host:
            result["organizer"] = host[1]
        entry = re.search(r"\bParticipants must be [^.]{0,40}U\.S\. citizens or permanent residents "
                          r"of the U\.S\. and currently enrolled in an undergraduate degree program "
                          r"at a U\.S\. college or university(?: \([^)]{1,150}\))?\."
                          r"(?: Note that students attending [^.]{1,95}outside of the U\.S\. are eligible if "
                          r"they are U\.S\. citizens or permanent residents of the U\.S\.)?", text)
        if entry:
            result["eligibility"] = entry[0]
        if len(periods) == 1 and set(result) <= {"organizer"} and "https://etap.nsf.gov/award/" in page.html:
            from .etap_terms import etap_terms
            result.update(etap_terms(page, soup, text, periods[0]))
    return result
