from __future__ import annotations

from datetime import date
import re

from .evidence import registered_attendance_quote
from .models import Candidate


TOPIC_ZH = {
    "natural sciences": "自然科学",
    "life sciences": "生命科学",
    "medicine": "医学",
    "psychology": "心理学",
    "geophysical fluid dynamics": "地球物理流体力学",
    "applied mathematics": "应用数学",
    "philosophy": "哲学",
    "bioinformatics": "生物信息学",
    "green chemistry": "绿色化学",
    "digital agriculture": "数字农业",
    "crop modeling": "作物建模",
    "chemical engineering": "化学工程",
    "multimodal learning": "多模态学习",
    "scientific computing": "科学计算",
    "virology": "病毒学",
    "biophysics": "生物物理学",
    "structural biology": "结构生物学",
    "imaging": "成像技术",
    "AI": "人工智能",
    "AI governance": "人工智能治理",
    "mathematical physics": "数学物理",
    "GIS": "地理信息系统",
    "agriculture": "农业",
    "archaeology": "考古学",
    "architecture": "建筑学",
    "artificial intelligence": "人工智能",
    "atmospheric science": "大气科学",
    "battery research": "电池研究",
    "high pressure research": "高压研究",
    "biomedical research": "生物医学研究",
    "oncology": "肿瘤学",
    "multiple criteria decision analysis": "多准则决策分析",
    "chemistry": "化学",
    "climate": "气候",
    "climate change": "气候变化",
    "climate extremes": "极端气候",
    "climate modelling": "气候建模",
    "computational linguistics": "计算语言学",
    "computational neuroscience": "计算神经科学",
    "computer science": "计算机科学",
    "critical theory": "批判理论",
    "criminal justice": "刑事司法",
    "musculoskeletal science": "肌肉骨骼科学",
    "computer vision": "计算机视觉",
    "condensed matter": "凝聚态物理",
    "corpus linguistics": "语料库语言学",
    "cosmology": "宇宙学",
    "cryptography": "密码学",
    "cryosphere": "冰冻圈",
    "cybersecurity": "网络安全",
    "data analysis": "数据分析",
    "data analytics": "数据分析",
    "data science": "数据科学",
    "databases": "数据库",
    "deep learning": "深度学习",
    "design": "设计",
    "digital humanities": "数字人文",
    "disaster risk": "灾害风险",
    "drought": "干旱",
    "earth observation": "地球观测",
    "ecology": "生态学",
    "economics": "经济学",
    "operations management": "运营管理",
    "supply chain management": "供应链管理",
    "action research": "行动研究",
    "circular economy": "循环经济",
    "education research": "教育研究",
    "engineering": "工程学",
    "entrepreneurship": "创业",
    "environmental modelling": "环境建模",
    "environmental science": "环境科学",
    "flood": "洪水",
    "formal methods": "形式化方法",
    "geodesy": "大地测量学",
    "geology": "地质学",
    "geophysics": "地球物理学",
    "geoscience": "地球科学",
    "geospatial": "地理空间",
    "glaciology": "冰川学",
    "groundwater": "地下水",
    "history": "历史学",
    "hydrogeology": "水文地质学",
    "hydrology": "水文学",
    "hydrometeorology": "水文气象学",
    "image processing": "图像处理",
    "international law": "国际法",
    "international relations": "国际关系",
    "language documentation": "语言记录",
    "language technology": "语言技术",
    "law": "法学",
    "linguistics": "语言学",
    "literature": "文学",
    "machine learning": "机器学习",
    "mathematics": "数学",
    "mechanics": "力学",
    "meteorology": "气象学",
    "morphology": "形态学",
    "natural hazards": "自然灾害",
    "natural language processing": "自然语言处理",
    "network security": "网络安全",
    "neural computation": "神经计算",
    "neuroAI": "神经人工智能",
    "neuroscience": "神经科学",
    "oceanography": "海洋学",
    "optimization": "优化",
    "particle physics": "粒子物理",
    "phonetics": "语音学",
    "phonology": "音系学",
    "physics": "物理学",
    "neutron science": "中子科学",
    "muon science": "μ子科学",
    "political science": "政治学",
    "probability": "概率论",
    "programming languages": "程序设计语言",
    "psycholinguistics": "心理语言学",
    "remote sensing": "遥感",
    "robotics": "机器人学",
    "satellite": "卫星遥感",
    "scientific machine learning": "科学机器学习",
    "seismology": "地震学",
    "semantics": "语义学",
    "social science": "社会科学",
    "social science methods": "社会科学方法",
    "software engineering": "软件工程",
    "soil science": "土壤科学",
    "speech processing": "语音处理",
    "statistical physics": "统计物理",
    "statistics": "统计学",
    "startups": "初创企业",
    "sustainability": "可持续发展",
    "syntax": "句法学",
    "technology strategy": "技术战略",
    "uncertainty quantification": "不确定性量化",
    "water management": "水资源管理",
    "water quality": "水质",
    "water resources": "水资源",
}

MODE_ZH = {
    "in-person": "线下",
    "hybrid": "混合形式",
    "online": "线上",
    "uncertain": "形式待确认",
}

FUNDING_TYPE_ZH = {
    "salary": "薪资",
    "registration grant": "注册费补助",
    "accommodation support": "住宿资助",
    "travel support": "差旅资助",
    "registration fee waiver": "注册费减免",
    "meals": "餐食支持",
    "meal support": "餐食支持",
    "access fund": "可及性基金",
    "accommodation": "住宿支持",
    "bursary": "助学金",
    "fellowship": "研究资助",
    "fee waiver": "费用减免",
    "financial support": "经济资助",
    "funding": "资助",
    "scholarship": "奖学金",
    "stipend": "津贴",
    "travel grant": "差旅资助",
    "childcare grant": "儿童看护补助",
    "tuition waiver": "学费减免",
}

STATUS_ZH = {
    "Funding offered": "提供资助",
    "Competitive funding": "竞争性资助",
    "Low fee": "低费用",
    "Fully qualified": "完全符合",
    "High quality": "高质量",
    "Funded / low fee": "资助或低费用",
    "Free registration": "免费注册",
    "Self-funded · fee provisional": "自费 · 价格待确认",
    "Verified self-funded": "官网核实自费",
    "Official listing": "官网项目",
    "Internal review": "内部审核",
    "Upcoming · applications closed": "即将举办 · 申请已结束",
    "Ongoing · applications closed": "正在举办 · 申请已结束",
    "Past edition · applications closed": "往届项目 · 申请已结束",
    "Found": "已收录",
    "Listed": "已收录",
    "Curated": "人工精选",
}

REGION_ZH = {
    "Africa": "非洲",
    "East Asia": "东亚",
    "Latin America": "拉丁美洲",
    "North America": "北美",
    "South Asia": "南亚",
    "Southeast Asia": "东南亚",
    "UK": "英国",
    "continental Europe": "欧洲大陆",
    "global": "全球",
}

SOURCE_TYPE_ZH = {
    "agency": "机构",
    "aggregator": "聚合平台",
    "community_index": "社区索引",
    "funding_body": "资助机构",
    "intergovernmental_research": "政府间研究机构",
    "research_centre": "研究中心",
    "research_consortium": "研究联盟",
    "research_infrastructure": "科研基础设施",
    "research_institute": "研究所",
    "research_network": "研究网络",
    "scientific_society": "科学学会",
    "summer_school": "暑期学校",
    "university": "大学",
    "university_institute": "大学研究机构",
    "university_network": "大学联盟",
}


def topics_label_zh(keywords: list[str], limit: int = 4) -> str:
    return "、".join(TOPIC_ZH.get(topic, topic) for topic in keywords[:limit])


def topic_zh(topic: str) -> str:
    return TOPIC_ZH.get(topic, topic)


def attendance_label(candidate: Candidate) -> tuple[str, str]:
    """The audit and the detail header must describe the same attendance options."""
    text = candidate.evidence_excerpts.get("mode", "")
    if (candidate.mode == "hybrid" and registered_attendance_quote(candidate)
            and "will be held on campus" in text and "also in distance learning mode" in text):
        return "On campus or online", "可到校或在线参加"
    if (candidate.mode == "in-person" and candidate.source_layer == "discovery"
            and candidate.evidence_sources.get("mode") == candidate.source_url
            and candidate.evidence_excerpts.get("application_institution") and text == candidate.mode_evidence
            and re.fullmatch(r"The (?:summer|winter|spring|autumn) school will open [^.]{1,60}with a keynote lecture "
                             r"\(also streamed online\)\. From [^.]{1,60}all classes will take place in person\.", text, re.I)):
        return "In person · Opening keynote also streamed online", "线下授课 · 开幕主旨讲座同步直播"
    return candidate.mode, mode_zh(candidate.mode)


def mode_zh(mode: str) -> str:
    return MODE_ZH.get(mode, mode or "形式待确认")


def status_zh(status: str) -> str:
    return STATUS_ZH.get(status, status)


def region_zh(region: str) -> str:
    return REGION_ZH.get(region, region)


def source_type_zh(source_type: str) -> str:
    return SOURCE_TYPE_ZH.get(source_type, source_type.replace("_", " "))


def date_zh(value: date | None, *, uncertain: str = "日期待确认") -> str:
    if value is None:
        return uncertain
    return f"{value.year}年{value.month}月{value.day}日"


def duration_zh(candidate: Candidate) -> str:
    start, end, days = candidate.start_date, candidate.end_date, candidate.duration_days
    if start and end:
        date_range = f"{start.year}年{start.month}月{start.day}日–{end.year}年{end.month}月{end.day}日"
        return f"{date_range} · {days}天" if days else date_range
    if start:
        return f"{date_zh(start)}开始" + (f" · {days}天" if days else "")
    if days:
        return f"{days}天"
    return "时长待确认"


def financial_summary_zh(candidate: Candidate) -> str:
    if candidate.financial_note_zh:
        return candidate.financial_note_zh
    from .stipend_terms import stipend_terms
    if award := stipend_terms(candidate):
        return award.zh
    from .financial_normalization import (
        board_and_travel_bursary, cohort_support, includes_lunch_and_excursions, limited_fee_discounts, paid_room_and_board,
        participant_travel_costs, registration_only_free, residential_summary, stipend_and_travel_cap, student_exemption,
        free_course, student_prices,
    )
    if support := residential_summary(candidate):
        return support[1]
    if exemption := student_exemption(candidate):
        kind, group = exemption
        item = "注册费" if kind == "registration" else "参加费用"
        return f"{group} 学生免{item}，其他参加者的收费标准未说明"
    if support := cohort_support(candidate):
        kind, value = support
        if kind == "partner":
            return f"{value} 合作院校及受邀院校的学生免学费和注册费"
        travel = " · 另有往返差旅资助" if kind == "residential_travel" else ""
        return f"津贴 {value} · 免费校内住宿 · 每周发放餐补{travel}"
    if rates := student_prices(candidate):
        return rates[1]
    if limited_fee_discounts(candidate):
        return f"费用 {candidate.fee} · 少数参加者可获费用减免"
    if bursary := board_and_travel_bursary(candidate):
        group, sponsor = bursary
        countries = "低 GDP 国家" if group == "low-GDP" else "低收入国家"
        award = f" {sponsor} " if sponsor else ""
        return f"免参加费 · 提供食宿 · 差旅自理 · 来自{countries}的学生有机会获得{award}差旅补助"
    if participant_travel_costs(candidate):
        included = " · 含午餐和参访" if includes_lunch_and_excursions(candidate) else ""
        return f"免参加费{included} · 差旅及住宿自理"
    if free_course(candidate):
        return "免课程费 · 差旅和住宿费用需另行确认"
    if registration_only_free(candidate):
        return '注册费：免费 · 住宿、餐饮和差旅支持：官网未说明'
    package = paid_room_and_board(candidate)
    if package == "lodging_charge":
        return f"食宿费 {int(candidate.fee_eur)} 欧元"
    if package == "included_except_weekends":
        return f"{_tiered_fee_zh(candidate.fee)} · 含食宿，周末除外"
    if package == "included":
        return f"{_tiered_fee_zh(candidate.fee)} · 含食宿，往返差旅自理"
    stipend, travel_cap = stipend_and_travel_cap(candidate)
    if travel_cap:
        return f"津贴 {stipend} · 差旅报销上限 {travel_cap} · 提供校内住宿"
    if stipend:
        if "may not qualify for on-campus housing" not in candidate.funding_scope:
            if "are not provided with reimbursement for travel" in candidate.funding_scope:
                return f"津贴 {stipend} · 住宿有地区限制 · 差旅不报销"
            return f"津贴 {stipend}"
        radius = re.search(r"within a (\d+)-mile radius", candidate.funding_scope, re.I)
        limits = f"住址在校区 {radius[1]} 英里内者可能不符合校内住宿条件" if radius else "校内住宿有资格限制"
        return f"津贴 {stipend}，另有差旅及食宿补助 · {limits}"
    if (candidate.fee and candidate.funding_available is True and candidate.fee_eur != 0
            and candidate.funding_scope != "registration fee covered"
            and not candidate.funding_scope.startswith("Fee GBP 0 for STFC")):
        from .financial_normalization import financial_terms
        scope = _support_scope_zh(candidate.funding_scope)
        if not scope:
            scope = "、".join(FUNDING_TYPE_ZH.get(item, item) for item in candidate.funding_type) or "资助范围待核实"
            if financial_terms(candidate).support_status == "conditional":
                scope += "（有条件申请，不保证获得）"
        return f"费用：{_tiered_fee_zh(candidate.fee)} · {scope}"
    if candidate.funding_available is True and candidate.funding_scope.startswith("Accommodation and meals covered"):
        return _support_scope_zh(candidate.funding_scope)
    if candidate.funding_available is not True and candidate.fee and any(word in candidate.fee.lower() for word in ('confirmed', 'includes', 'included', 'no additional')):
        return f"费用：{_tiered_fee_zh(candidate.fee)}"
    if candidate.funding_available is True:
        if candidate.funding_scope == "registration fee covered":
            if candidate.fee:
                return f"入选者可获注册费奖学金 · 未获奖者：{_tiered_fee_zh(candidate.fee)}"
            return "入选者可获注册费奖学金 · 其他参与者费用未说明"
        if candidate.funding_scope == (
            "20 funded places for ELLIS/ELIAS-affiliated PhD/postdoc participants "
            "(travel + accommodation covered)"
        ):
            fee = "费用 EUR 0" if candidate.fee_eur == 0 else "费用未说明"
            return f"{fee} · 面向 ELLIS/ELIAS 关联博士生及博士后的 20 个资助名额（差旅及住宿全额覆盖）"
        if candidate.funding_scope == "limited Access Fund for eligible UK-based participants":
            fee = "费用 EUR 0" if candidate.fee_eur == 0 else "费用未说明"
            return f"{fee} · 面向符合条件的英国境内参与者提供少量可及性基金"
        if candidate.funding_scope == (
            "Fee GBP 0 for STFC studentship holders and self-funded postgraduates; "
            "travel + subsistence reimbursable"
        ):
            return (
                "STFC 奖学金持有者及自费研究生免注册费，并可报销差旅与生活费 · "
                f"其他符合条件者：{_tiered_fee_zh(candidate.fee)}"
            )
        funding = "、".join(FUNDING_TYPE_ZH.get(item, item) for item in candidate.funding_type) or "提供资助"
        from .application_pay import payment_note
        if pay := payment_note(candidate):
            return pay[1]
        if candidate.funding_type and set(candidate.funding_type) <= {
            "accommodation support", "accommodation", "fee waiver", "tuition waiver", "meals",
        }:
            return f"{funding} · 覆盖条件以官网为准"
        if re.search(r"[$€£]|\b[A-Z]{3} ?\d", candidate.funding_evidence):
            return f"{funding} · 金额及条件请核对官网"
        return f"{funding} · 金额未说明"
    if candidate.fee_eur is not None:
        if candidate.fee_eur == 0:
            return "费用 EUR 0"
        if candidate.has_tiered_fee:
            from .financial_normalization import financial_terms
            travel = " · 差旅自理" if financial_terms(candidate).travel_support == "not_covered" else ""
            return f"费用：{_tiered_fee_zh(candidate.fee)}{travel}"
        if "excl. vat" in candidate.fee.lower() or "excluding vat" in candidate.fee.lower():
            return f"费用 EUR {candidate.fee_eur:.0f}（未含增值税）"
        return f"费用约 EUR {candidate.fee_eur:.0f}"
    from .call_notes import reviewed_cost
    return reviewed_cost(candidate, chinese=True) or "资助或费用未说明"


def _support_scope_zh(scope: str) -> str:
    if scope.startswith("SYSTA:"):
        return "录取后符合条件者可申请 SYSTA 差旅资助，不保证获得"
    if scope.startswith("Possible domestic travel assistance"):
        return "学生、博士后及学术界青年研究者可能获得日本国内差旅补助，不保证获得"
    if scope.startswith("Accommodation and meals covered"):
        if "travel support may be requested" in scope:
            return "住宿及餐食全额覆盖；可申请差旅资助，金额以录取通知为准"
        return "住宿及餐食全额覆盖；差旅资助未说明"
    if scope.startswith("Limited scholarships:"):
        match = re.search(r'(\d+) full and (\d+) partial; recipients still pay EUR ([\d.]+)', scope)
        if match:
            amount = match[3].rstrip('.')
            return f"最多 {match[1]} 个全额及 {match[2]} 个部分奖学金名额；获奖者仍需支付 EUR {amount}；全额奖学金含住宿、早餐及少量差旅补贴，部分奖学金含住宿及早餐"
    if scope == "registration fee covered":
        return "入选者可获注册费奖学金"
    return ""


def recommendation_reason_zh(reasons: list[str], limit: int = 4) -> str:
    return "；".join(_score_reason_zh(reason) for reason in reasons[:limit])


def _score_reason_zh(reason: str) -> str:
    if reason.startswith("funding evidence: "):
        types = reason.removeprefix("funding evidence: ").split(", ")
        translated = "、".join(FUNDING_TYPE_ZH.get(item, item) for item in types)
        return f"资助证据：{translated}"
    if match := re.fullmatch(r"low fee: approximately EUR (\d+)", reason):
        return f"低费用：约 EUR {match.group(1)}"
    if reason == "deadline appears open":
        return "截止日期显示仍开放"
    if match := re.fullmatch(r"(\d+) days", reason):
        return f"{match.group(1)}天"
    if reason == "priority region":
        return "优先区域"
    if match := re.fullmatch(r"trusted source layer (.+)", reason):
        return f"可信来源第 {match.group(1)} 层"
    if reason == "in-person":
        return "线下举办"
    if reason == "hybrid":
        return "混合形式举办"
    if reason.startswith("target level: "):
        return f"申请层级：{reason.removeprefix('target level: ')}"
    if reason.startswith("topics: "):
        topics = reason.removeprefix("topics: ").split(", ")
        return "主题：" + "、".join(topic_zh(topic) for topic in topics)
    if reason.startswith("near-match only: "):
        return "仅为近似匹配：" + reason.removeprefix("near-match only: ")
    return reason


def _tiered_fee_zh(value: str) -> str:
    currency = r"(?:EUR|USD|GBP|CHF|CNY|RMB|JPY|INR|KRW|SGD|AUD|CAD|[€$£])\s?\d[\d,.]*"
    careers = re.fullmatch(rf"({currency}) for Emerging Participants ({currency}) for Established Participants", value)
    if careers:
        return f"学生及职业早期参与者 {careers[1]}，资深参与者 {careers[2]}"
    reduced = re.fullmatch(
        rf"({currency}) for (?:(master['’]?s|doctoral|undergraduate|phd) )?students / "
        rf"({currency}) for all other participants", value, re.I,
    )
    if reduced:
        group = re.sub(r"['’]", "", (reduced[2] or "").casefold())
        label = {"masters": "硕士生", "doctoral": "博士生", "phd": "博士生", "undergraduate": "本科生"}.get(group, "学生")
        return f"{label} {reduced[1]}，其他参与者 {reduced[3]}"
    sessions = re.fullmatch(
        rf"({currency}) per participant for one session ({currency}) per participant for both sessions", value, re.I,
    )
    if sessions:
        return f"每人单期 {sessions[1]}，两期合计 {sessions[2]}"
    if price := re.fullmatch(rf"({currency}) per participant", value, re.I):
        return f"每人 {price[1]}"
    if re.match(r"^(?:participation|registration|course|tuition) fee\b", value, re.I):
        from .financial_normalization import fee_options
        groups = {"high gdp": "高 GDP ", "low gdp": "低 GDP ",
                  "low-income": "低收入", "high-income": "高收入"}
        tiers = []
        for option in fee_options(value):
            match = re.fullmatch(
                r"for (?:(?:participants|students|applicants) (?:(?:who are )?(?:currently )?"
                r"(?:living|residing) in|(from))|residents of) (.+) countries\*?", option.conditions, re.I)
            if not match or not (group := groups.get(match[2].casefold())):
                break
            origin = "来自" if match[1] else "现居"
            tiers.append(f"{origin}{group}国家的参与者 {option.currency} {option.amount:g}")
        else:
            if len(tiers) == 2:
                lodging = " · 不含住宿" if re.search(r"\((?:without|excluding) (?:accommodation|lodging|housing)\)", value, re.I) else ""
                return "按官网分组，" + "，".join(tiers) + lodging
    localized = re.sub(
        rf"(?P<amount>{currency})\s+non-students?\b",
        r"非学生 \g<amount>",
        value,
        flags=re.IGNORECASE,
    )
    localized = re.sub(
        rf"(?P<amount>{currency})\s+students?\b",
        r"学生 \g<amount>",
        localized,
        flags=re.IGNORECASE,
    )
    replacements = (
        (r"\(general fee\)", "（常规费用）"),
        (r"for participants from Financially Disadvantaged Countries", "（适用于官方指定的经济困难国家参与者）"),
        (r"\(meals and accommodation require no additional payment\)", "（住宿和餐食无需另付）"),
        (r"\(to be confirmed; includes accommodation and full board\)", "（价格待确认；含住宿及全食宿）"),
        (r"academic non-students", "非学生学术界参与者"),
        (r"industry and independents", "产业界及独立参与者"),
        (r"participation fee, excluding accommodation", "参与费用，不含住宿"),
        (r"\bnon-students?\b", "非学生"),
        (r"\bstudents?\b", "学生"),
        (r"\bnon-members?\b", "非会员"),
        (r"\bmembers?\b", "会员"),
        (r"\bmandatory dinner contribution\b", "强制晚宴费用"),
        (r"\bregistration fee for other participants\b", "其他参与者注册费"),
        (r"\bVAT included\b", "含增值税"),
    )
    for pattern, replacement in replacements:
        localized = re.sub(pattern, replacement, localized, flags=re.IGNORECASE)
    return localized
