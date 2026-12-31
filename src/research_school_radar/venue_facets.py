"""Geographic labels for browsing. Never use the institution's address or web domain."""
from __future__ import annotations

from dataclasses import dataclass
import re

from .models import Candidate
from .site_components import public_location


# The public value remains the long English name so old filter URLs still work.
COUNTRIES = {
    "Algeria": "阿尔及利亚", "Argentina": "阿根廷", "Australia": "澳大利亚", "Austria": "奥地利",
    "Bangladesh": "孟加拉国", "Belgium": "比利时", "Brazil": "巴西", "Bulgaria": "保加利亚",
    "Burundi": "布隆迪", "Cambodia": "柬埔寨", "Cameroon": "喀麦隆", "Canada": "加拿大",
    "Chile": "智利", "China": "中国", "Colombia": "哥伦比亚", "Costa Rica": "哥斯达黎加",
    "Croatia": "克罗地亚", "Cyprus": "塞浦路斯", "Czechia": "捷克", "Denmark": "丹麦",
    "Ecuador": "厄瓜多尔", "Egypt": "埃及", "El Salvador": "萨尔瓦多", "Estonia": "爱沙尼亚",
    "Ethiopia": "埃塞俄比亚", "Faroe Islands": "法罗群岛", "Finland": "芬兰", "France": "法国",
    "Germany": "德国", "Ghana": "加纳", "Greece": "希腊", "Hong Kong": "香港", "Hungary": "匈牙利",
    "Iceland": "冰岛", "India": "印度", "Indonesia": "印度尼西亚", "Ireland": "爱尔兰",
    "Israel": "以色列", "Italy": "意大利", "Japan": "日本", "Jordan": "约旦", "Kenya": "肯尼亚",
    "Latvia": "拉脱维亚", "Lithuania": "立陶宛", "Luxembourg": "卢森堡", "Madagascar": "马达加斯加",
    "Malaysia": "马来西亚", "Malta": "马耳他", "Mexico": "墨西哥", "Morocco": "摩洛哥",
    "Nepal": "尼泊尔", "Netherlands": "荷兰", "New Zealand": "新西兰", "Nigeria": "尼日利亚",
    "Norway": "挪威", "Pakistan": "巴基斯坦", "Peru": "秘鲁", "Philippines": "菲律宾", "Poland": "波兰",
    "Portugal": "葡萄牙", "Qatar": "卡塔尔", "Romania": "罗马尼亚", "Rwanda": "卢旺达",
    "Saudi Arabia": "沙特阿拉伯", "Senegal": "塞内加尔", "Serbia": "塞尔维亚", "Singapore": "新加坡",
    "Slovakia": "斯洛伐克", "Slovenia": "斯洛文尼亚", "South Africa": "南非", "South Korea": "韩国",
    "Spain": "西班牙", "Sri Lanka": "斯里兰卡", "Sweden": "瑞典", "Switzerland": "瑞士",
    "Taiwan": "台湾", "Tanzania": "坦桑尼亚", "Thailand": "泰国", "Tunisia": "突尼斯",
    "Türkiye": "土耳其", "Uganda": "乌干达", "United Arab Emirates": "阿拉伯联合酋长国",
    "United Kingdom": "英国", "United States": "美国", "Uruguay": "乌拉圭", "Uzbekistan": "乌兹别克斯坦",
    "Vietnam": "越南", "Zambia": "赞比亚",
}
_ALIASES = {
    **{name.casefold(): name for name in COUNTRIES},
    "usa": "United States", "u.s.a": "United States", "us": "United States", "u.s": "United States",
    "united states of america": "United States", "uk": "United Kingdom", "u.k": "United Kingdom",
    "england": "United Kingdom", "scotland": "United Kingdom", "wales": "United Kingdom",
    "northern ireland": "United Kingdom", "czech republic": "Czechia", "the netherlands": "Netherlands",
    "republic of korea": "South Korea", "turkey": "Türkiye", "viet nam": "Vietnam",
    "brasil": "Brazil", "deutschland": "Germany", "italia": "Italy", "españa": "Spain",
}

# Exact, disambiguated venue strings. An ambiguous name such as Cambridge
# or Bloomington, a programme title or an overseas sponsor supplies no country.
_SITES = {
    "Garching": ("Germany", ("Garching",)),
    "DESY sites in Hamburg and Zeuthen": ("Germany", ("Hamburg", "Zeuthen")),
    "Frankfurt (Oder)": ("Germany", ("Frankfurt (Oder)",)),
    "Kraków": ("Poland", ("Kraków",)),
    "Krakow": ("Poland", ("Kraków",)),
    "UC Berkeley": ("United States", ("Berkeley",)),
    "UC San Diego campus": ("United States", ("San Diego",)),
    "Stanford's campus": ("United States", ()),
    "UIC's West Campus": ("United States", ("Chicago",)),
    "Purdue University West Lafayette campus": ("United States", ("West Lafayette",)),
    "Medical College of Wisconsin Milwaukee Campus": ("United States", ("Milwaukee",)),
    "Northwestern University in Evanston": ("United States", ("Evanston",)),
    "Carnegie Mellon University in Pittsburgh": ("United States", ("Pittsburgh",)),
    "Garrison Institute, New York": ("United States", ("Garrison",)),
    "Colorado State University": ("United States", ()),
    "University of Rhode Island": ("United States", ()),
    "Rice University": ("United States", ()),
    "University of Dayton": ("United States", ("Dayton",)),
    "SLMath": ("United States", ("Berkeley",)),  # venue, not the organizer of all SLMath schools
    "Columbia University": ("United States", ()),
    "Georgia Tech campus": ("United States", ()),
    "University of California, Irvine": ("United States", ("Irvine",)),
    "University of Texas at Austin": ("United States", ("Austin",)),
    "Washington University in St. Louis": ("United States", ("St. Louis",)),
    "Humboldt-Universität zu Berlin": ("Germany", ("Berlin",)),
    "West Los Angeles": ("United States", ("Los Angeles",)),
    "University of Tokyo": ("Japan", ()),
    "Uppsala University campus": ("Sweden", ()),
    "University of Fribourg": ("Switzerland", ("Fribourg",)),
    "University of Lucerne": ("Switzerland", ("Lucerne",)),
    "EMBL Heidelberg": ("Germany", ("Heidelberg",)),
    "NIOZ on Texel": ("Netherlands", ()),
    "Coimbra (POR)": ("Portugal", ("Coimbra",)),
    "RIKEN Wako Campus, Saitama, Japan": ("Japan", ("Wako",)),
    "Torre del Greco, Naples, Italy": ("Italy", ("Torre del Greco",)),
    "Centre de Recerca Matemàtica": ("Spain", ()),  # https://www.crm.cat/contact/
    "Institut des Hautes Études Scientifiques (IHES)": ("France", ()),  # https://www.ihes.fr/plan-acces/
    "Tay Nguyen University": ("Vietnam", ()),
    "ICISE Quy Nhon, Vietnam": ("Vietnam", ("Quy Nhon",)),
    "Patejdlova bouda (Krkonoše, Czechia)": ("Czechia", ()),
    # https://torch.farm.unipi.it/venue/
    "Centro Congressi Le Benedettine (next to the Le Benedettine Residence)": ("Italy", ("Pisa",)),
    "Pisa, Parco di San Rossore, Casale la Sterpaia": ("Italy", ("Pisa",)),
}
# A city alone is insufficient. Match the city and teaching address in
# the attendance statement. Never read a postal address from the footer.
_CAMPUS_STREETS = {
    "Pisa": ("Italy", {
        "via alessandro volta, 4", "piazza san paolo a ripa d'arno, 16", "via filippo buonarroti, 3",
        "via santa maria, 53", "via moruzzi, 13", "via curtatone e montanara, 15",
    }),
}
_STREET_VENUE = re.compile(
    r"\b(?:[Tt]he (?:Summer |Winter |Spring |Autumn )?School|[Ll]essons|[Tt]he course) will be held "
    r"(?:on campus,? )?in (?P<city>[\w' -]{2,34}), (?:in (?P=city), )?at [^.,;]{3,95}, "
    r"(?P<street>[\w'’ -]{3,55}, \d{1,4})(?= *\.|$)"
)
_CITY_COUNTRIES = {
    "Hildesheim, Lower Saxony, DE": ("Germany", "Hildesheim"),
    "in Frankfurt am Main": ("Germany", "Frankfurt am Main"),
    "at Stony Brook University": ("United States", "Stony Brook"),
    "DK-2100 Copenhagen": ("Denmark", "Copenhagen"),
}
# A postal abbreviation alone can also identify a country (DE, IL, IN, etc.).
# Keep abbreviated city/state pairs explicit. Full state names are handled below.
_US_POSTAL_CITIES = {
    "AZ": {"Tempe"}, "CO": {"Boulder"}, "IL": {"Chicago", "Urbana"}, "ME": {"Portland"},
    "NY": {"Schenectady", "New York"}, "OH": {"Athens"}, "OR": {"Corvallis"},
    "VA": {"Richmond"}, "WV": {"Morgantown"},
}
_REGIONS = {"Europe", "North America", "Asia", "Africa", "Latin America", "Global", "Oceania"}
_VENUE = re.compile(
    r"\b(?:campus|university|universität|college|institute|institut|building|centre|center|centro|auditorium|venue|"
    r"SLMath|ICISE|VIASM|OIST|DESY|EMBL|NIOZ|bouda)\b", re.I,
)
_CITY = re.compile(r"[^\W\d_]+(?:[ ’'-][^\W\d_]+){0,4}")
_SPLIT = re.compile(r"\s*(?:[;/|]|\s+&\s+)\s*")
_REGION_LABELS = {
    "United States": {
        "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut", "Delaware",
        "Florida", "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky",
        "Louisiana", "Maine", "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi", "Missouri",
        "Montana", "Nebraska", "Nevada", "New Hampshire", "New Jersey", "New Mexico", "New York",
        "North Carolina", "North Dakota", "Ohio", "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island",
        "South Carolina", "South Dakota", "Tennessee", "Texas", "Utah", "Vermont", "Virginia",
        "Washington", "West Virginia", "Wisconsin", "Wyoming",
    },
    "Canada": {"Ontario", "British Columbia", "Québec", "Quebec", "Alberta", "Manitoba", "New Brunswick",
               "Newfoundland and Labrador", "Nova Scotia", "Prince Edward Island", "Saskatchewan"},
    "Greece": {"Attica"},
    "Japan": {"Chiba", "Okinawa", "Saitama"},
    "India": {"Meghalaya"},
    "Czechia": {"Krkonoše"},
}
_ON_SITE = re.compile(
    r"\b(?i:on[ -]?site in|on campus in|(?:school|program(?:me)?) (?:is|will be) held in|"
    r"(?:program(?:me)?|school) takes place in|at the University of [\w ]{1,60} in|"
    r"facility is located in (?:the [\w ]{1,40} community of )?|venue:|location:)"
    r"\s*(?P<place>[A-Z][\w' -]{1,38}(?:, [A-Z][\w -]{1,28}?)?)(?: \((?P<country>[A-Z][\w -]{1,28})\)|"
    r"(?=[.,;]| for (?:the |this )?(?:school|program)|$))"
    r"|\b20\d\d (?P<venue>[\w -]{3,60}) Call for applications\b"
)
_REGION_COUNTRIES = {
    "North America": {"United States", "Canada", "Mexico"},
    "Europe": {"United Kingdom", "France", "Germany", "Netherlands", "Italy", "Switzerland", "Spain", "Sweden", "Poland"},
    "Asia": {"Japan", "Vietnam", "China", "Singapore", "Thailand", "India"},
}


@dataclass(frozen=True)
class VenueFacets:
    countries: tuple[str, ...] = ()
    cities: tuple[str, ...] = ()
    venues: tuple[str, ...] = ()
    basis: str = "unknown"


def _cities(parts: list[str], country: str) -> list[str]:
    """Only read a city next to a country, skipping a region or an address."""
    if not parts:
        return []
    name = parts[-1]
    if (name in _REGION_LABELS.get(country, ()) or re.fullmatch(r"[A-Z]{2}", name)
            or re.fullmatch(r"(?:North|South|East|West) Coast of [\w -]+", name)):
        if len(parts) < 2:
            return []
        name = parts[-2]
    name = name.rsplit(" campus in ", 1)[-1]
    # "Dalhousie University in Halifax, Nova Scotia, Canada".
    venue, _, city = name.rpartition(" in ")
    if _VENUE.search(venue):
        name = city
    if country == "Italy":
        name = re.sub(r"^\d{1,4} I *- *\d{5} ", "", name)
    if country == "United States" and name == "College Station":
        return [name]
    if _VENUE.search(name) or name.casefold() in _ALIASES or re.search(r"\b[A-Z]{3,}\b", name):
        return []
    if re.search(r"\b(?:online|remote|virtual|in person|off-site|on-site|tbd)\b", name, re.I) or name in _REGIONS:
        return []
    return [v.removesuffix(" city") for v in name.split(" and ") if _CITY.fullmatch(v) and v[0].isupper()]


def _us_locality(parts: list[str]) -> list[str]:
    """Require a locality next to the state. Leave Georgia ambiguous without an explicit country."""
    if len(parts) < 2:
        return []
    state = re.sub(r" \d{5}(?:-\d{4})?$", "", parts[-1])
    if state in _REGION_LABELS["United States"] and state != "Georgia":
        localities = _cities([parts[-2], state], "United States")
        if all(word[0].isupper() for city in localities for word in city.split()):
            return localities
    if parts[-2] in _US_POSTAL_CITIES.get(state, ()):
        return [parts[-2]]
    return []


def _country_label(part: str) -> str | None:
    if direct := _ALIASES.get(part.casefold()):
        return direct
    # Keep the rules anchored to a complete location field. Do not scan free prose.
    label = re.sub(r"^(?:northern|southern|western|eastern|central) ", "", part, flags=re.I)
    label = re.sub(r" [–—-] [\w’' -]{1,55} [Cc]ampus$", "", label)
    return _ALIASES.get(label.casefold())


def _from_location(place: str) -> VenueFacets:
    if (not place or place in _REGIONS
            or re.search(r"\b(?:funding from|funded by|sponsored by|participants from|applicants from)\b", place, re.I)):
        return VenueFacets()
    venues = (place,) if _VENUE.search(place) else ()
    countries, cities = [], []
    explicit_country = False
    # A compact city/country pair differs from a slash-separated itinerary.
    town, separator, label = place.partition("/")
    if (separator and _CITY.fullmatch(town) and _country_label(label) and not _country_label(town)
            and not _VENUE.search(town) and not re.search(r"\b(?:and|or)\b", town, re.I)):
        place = f"{town}, {label}"
    # Split "Berlin, Germany and Lyon, France" after the first country,
    # but preserve "Boston and Cambridge, Massachusetts, USA".
    place = re.sub(
        r"(?<=,)([^,/;]+?) and (?=[^,]+,)",
        lambda m: m[1] + "; " if m[1].strip().casefold() in _ALIASES else m[0],
        place,
    )
    for segment in _SPLIT.split(place):
        key = segment.replace("’", "'")
        if site_data := _SITES.get(key) or _SITES.get(key.removesuffix(" campus")):
            countries.append(site_data[0])
            cities.extend(site_data[1])
            continue
        # A French street address can end in a postcode and locality with no comma.
        if address := re.search(r"\b\d{1,4} (?:avenue|rue|boulevard) [\w’' -]{2,70} \d{5} "
                                r"([A-ZÀ-Þ][\w’' -]{1,48}) France$", segment):
            segment = f"{address[1]}, France"
        parts = [part.strip().rstrip(".") for part in re.split(r"[(),]", segment) if part.strip()]
        if parts and parts[-1].endswith(" USA") and parts[-1][:-4] in _REGION_LABELS["United States"]:
            parts[-1:] = [parts[-1][:-4], "USA"]
        before = len(countries)
        for index, part in enumerate(parts):
            if country := _country_label(part):
                countries.append(country)
                cities.extend(_cities(parts[:index], country))
            elif " and " in part:
                labels = [_ALIASES.get(x.casefold()) for x in part.split(" and ")]
                if all(labels):
                    countries.extend(labels)
        if len(countries) > before:
            explicit_country = True
        elif localities := _us_locality(parts):
            countries.append("United States")
            cities.extend(localities)
    if countries:
        basis = "country_label" if explicit_country else "named_location"
        return VenueFacets(tuple(dict.fromkeys(countries)), tuple(dict.fromkeys(cities)), venues, basis)
    for suffix, (country, city) in _CITY_COUNTRIES.items():
        if re.search(rf"(?:^|[ ,]){re.escape(suffix)}(?: \d{{5}})?$", place):
            return VenueFacets((country,), (city,), venues, "named_location")
    return VenueFacets(venues=venues)


def _campus_country(place: str, text: str) -> str:
    if place not in _CAMPUS_STREETS:
        return ""
    country, addresses = _CAMPUS_STREETS[place]
    match = _STREET_VENUE.search(text)
    if (not match or match["city"] != place or match["street"].casefold().replace("’", "'") not in addresses
            or re.search(r"\b(?:not|never|previous(?:ly)?|last year|formerly|tentative|optional|"
                         r"moved|cancell?ed|instead|remote|virtual|online only)\b", text, re.I)
            or len(re.findall(r"\b(?:held|takes place|located|hosted)\b", text, re.I)) != 1):
        return ""
    return country


def venue_facets(candidate: Candidate) -> VenueFacets:
    """Do not use applicant nationality, grant geography or host affiliation."""
    place = public_location(candidate.location)
    result = _from_location(place)
    if result.countries:
        return result
    text = candidate.mode_evidence
    if not text or candidate.is_online_only:
        return result
    if country := _campus_country(place, text):
        return VenueFacets((country,), (place,), basis="attendance_text")
    if place and place not in _REGIONS and not _CITY.fullmatch(place):
        return result
    named = text.strip().rstrip(".")
    if named in _SITES and re.search(r"\b(?:sites?|campus)\b", named, re.I):
        evidence = _from_location(named)
    else:
        matches = list(_ON_SITE.finditer(text))
        if len(matches) != 1:
            return result
        match = matches[0]
        context = text[max(0, match.start() - 80):match.end()+45]
        if re.search(r"\b(?:no|not|never|remote|optional|previous(?:ly)?|last year|formerly|virtual|tentative)\b",
                     context, re.I):
            return result
        location = match["place"] or match["venue"]
        if country := match["country"]:
            if country.casefold() not in _ALIASES or re.match(r"\s*(?:[/&]|(?:and|or)\b)", text[match.end():], re.I):
                return result
            location = f"{location}, {country}"
        evidence = _from_location(location)
    if len(evidence.countries) != 1:
        return result
    if place not in {"", "Global"}:
        if place in _REGIONS:
            if evidence.countries[0] not in _REGION_COUNTRIES.get(place, ()):
                return result
        elif evidence.cities != (place,):
            return result
    return VenueFacets(evidence.countries, evidence.cities, evidence.venues, basis="attendance_text")
