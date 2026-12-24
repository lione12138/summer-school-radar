"""Read repeatable page structures without seeding last year's facts."""
import re
from urllib.parse import parse_qs, urlsplit

from .date_extraction import _date_ranges


def aalto_asci(page):
    if "international-summer-research-programme" not in urlsplit(page.url).path:
        return {}
    t = page.text
    opening = re.search(
        r"(?:Application period:|Applications)\s+January \d{1,2}[–−-]\d{1,2},? (20\d{2})"
        r"(?:\s*\(strict deadline, UTC[+-]\d+\s*\))?", t, re.I)
    duration = re.search(r"Duration:\s*(\d+) weeks June - August(?: \(flexible depending on the research group\))?", t, re.I)
    salary = re.search(r"\bSalary:?\s*\d+\+? EUR/month(?: depending on # of years of study)?\.?", t, re.I)
    if not opening or not duration or not salary:
        return {}
    periods = _date_ranges(opening[0].replace("−", "-"), application_window=True)
    year = opening[1]
    if len(periods) != 1 or not re.search(rf"(?:Spend Summer|International Summer Research Programme) {year}\b", t, re.I):
        return {}
    opens, deadline, _ = periods[0]
    travel = re.search(r"(?:modest )?travel bonus \(?\d+/\d+\s*EUR(?: for those coming from inside/outside Europe\))?", t, re.I)
    summary = re.search(r"The Aalto University Science Institute.*?international community\.", t)
    eligibility = re.search(r"Open to bachelor.{0,150}?worldwide\.", t)
    return {"title": f"Aalto International Summer Research Programme {year}",
            "summary": summary[0] if summary else "",
            "eligibility": eligibility[0] if eligibility else "",
            "organizer": "Aalto University Science Institute (AScI)",
            "start_date": None, "end_date": None, "flexible_research_dates": True,
            "duration_days": int(duration[1]) * 7, "duration_evidence": duration[0],
            "deadline": deadline, "deadline_evidence": opening[0],
            "application_opens": opens, "opening_evidence": opening[0],
            "mode": "in-person", "location": "Otaniemi, Espoo / Helsinki, Finland",
            "fee": "", "fee_eur": None,
            "funding_available": True, "funding_type": ["salary", "travel support"] if travel else ["salary"],
            "funding_evidence": salary[0] + (" … " + travel[0] if travel else ""),
            "funding_scope": "Paid research assistantship."}


def seasonal_body(page):
    from dataclasses import replace
    from bs4 import BeautifulSoup
    host = urlsplit(page.url).hostname or ""
    if host in {"www.hzdr.de", "hzdr.de"}:
        soup = BeautifulSoup(page.html, "html.parser")
        body = soup.select_one("#textobj")
        if body is not None:
            return replace(page, html=str(body), text=body.get_text(" ", strip=True))
        return page
    if host not in {"www.aalto.fi", "aalto.fi", "ncas.ac.uk", "www.santafe.edu", "santafe.edu"}:
        return page
    soup = BeautifulSoup(page.html, "html.parser")
    main = soup.find("main")
    if not main:
        return page
    for tag in main.select("nav, script, style, footer"):
        tag.decompose()
    return replace(page, html=str(main), text=main.get_text(" ", strip=True))


def sfi_csss(page):
    if not urlsplit(page.url).path.endswith("/sfi-complex-systems-summer-school"):
        return {}
    t = page.text
    prices = re.search(
        r"(?:Registration fee|Tuition:)\s+[^$.]{0,80}\$[\d,]+(?:\.\d{2})?\.?\s+"
        r"[^$.]{1,95}\$[\d,]+(?:\.\d{2})?(?: for others)?\.?"
        r"(?: The registration fee covers [^.]{1,120}\.)?"
        r"(?: Students are responsible for [^.]{1,100}\.)?", t, re.I)
    offer = re.search(r"Once accepted,? participants may apply for a partial scholarship(?: in the form of [^.]{1,140})?\.", t, re.I)
    denied = re.search(r"\b(?:no scholarships? (?:are |is )?available|scholarships? (?:are|is) not available)\.?", t, re.I)
    result = {"fee": prices[0], "fee_evidence": prices[0]} if prices else {}
    if offer and not denied:
        result.update(funding_available=True, funding_type=["partial scholarship"],
                      funding_scope=offer[0], funding_evidence=offer[0])
    else:
        result.update(funding_available=False if denied else None, funding_type=[],
                      funding_scope="", funding_evidence=denied[0] if denied else "")
    return result


def ncas_storm(page):
    if not urlsplit(page.url).path.endswith("/summer-training-in-observation-research-and-modelling/"):
        return {}
    prices = re.search(
        r"Full (?:academic )?(?:price|rate):\s*£[\d,]+\.?\s+"
        r"Educational (?:price|discount)(?: \([^)]+\))?:?\s*£[\d,]+", page.text, re.I)
    if not prices or "STORM" not in page.text:
        return {}
    dates = _date_ranges(page.text)
    year = f" {dates[0][0].year}" if len(dates) == 1 else ""
    return {"title": f"STORM — Summer Training in Observation, Research and Modelling{year}",
            "fee": prices[0], "funding_available": None, "funding_type": [],
            "funding_scope": "", "funding_evidence": "",
            "fee_evidence": prices[0]}


def hzdr_summer(page):
    if parse_qs(urlsplit(page.url).query).get("pNid") != ["2519"]:
        return {}
    editions = set(re.findall(r"\bHZDR Summer Student Program (20\d{2})\b", page.text, re.I))
    duration = re.search(r"Every summer, for eight weeks between July and September, [^.]{1,130}?research teams", page.text, re.I)
    if len(editions) != 1 or not duration:
        return {}
    summary = re.search(r"Every summer,.*?their projects\.", page.text)
    eligibility = re.search(r"The program is open to [^.]+\.", page.text)
    return {"title": f"HZDR Summer Student Program {editions.pop()}", "programme_confirmed": True,
            "summary": summary[0] if summary else "",
            "eligibility": eligibility[0] if eligibility else "",
            "organizer": "Helmholtz-Zentrum Dresden-Rossendorf (HZDR)",
            "flexible_research_dates": True, "duration_days": 56,
            "duration_evidence": duration[0],
            "location": "Dresden, Germany", "mode": "in-person",
            "fee": "", "fee_eur": None, "funding_available": None,
            "funding_type": [], "funding_scope": "", "funding_evidence": ""}
