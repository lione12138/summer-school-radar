# 2026 年 12 月来源故障复查

2026 年 12 月 23 日在 Windows 上重放 12 月 21 日完整扫描失败的全部 22 个来源。普通入口使用 `fetch_source`，ACSPRI 和 SISG 使用各自的结构化采集器。修复前后均关闭 HTTP 缓存，保留证书及主机名校验。入口、采集器或证据页在本次检查中可用，只能说明本次实测结果。是否持续恢复请看后续完整扫描。

原先 22 处故障均可复现。改动后有 5 个来源完成抓取或结构化采集，其中 4 个属于连续失败至少 5 次的 20 个来源。另 17 个仍失败，其中 14 个返回 HTTP 403，1 个返回 HTTP 405，1 个返回访问验证页，1 个发生 TLS 连接中断。没有停用来源，没有改写扫描快照。

## 完整扫描与公开目录

上述重放之后，另用隔离目录运行了两轮完整扫描。下表比较 12 月 21 日的生产快照与 12 月 23 日第二轮的结果。复用同轮抓取和抽取证据，校正后重新审核了 6 条变化记录，其他记录保持原审核结果。最终用保留历史目录的日常刷新流程核对公开数据。

| 指标 | 12 月 21 日 | 12 月 23 日 |
|---|---:|---:|
| 成功访问 / 尝试 | 170 / 192 | 175 / 193 |
| 失败，其中连续至少 5 次 | 22（20） | 18（16） |
| 访问成功且有候选 | 80 | 91 |
| 访问成功但零候选，其中连续至少 3 次 | 90（88） | 84（80） |
| 去重前候选 / 扫描快照 | 211 / 195 | 258 / 239 |
| 公开 API 中开放的不同项目，含人工核实项目 | 10 | 15 |

本轮增加了 IAIFI 固定入口，该项目此前已有核实记录，合并为同一届。原先失败的 22 个入口中有 5 个恢复。Perimeter 的项目页新增 403，仍计失败。仅在缓存未超过 14 天且[当前申请公告](https://academicjobsonline.org/ajo/jobs/33186)独立确认了项目、日期、截止日及申请状态时才沿用缓存。18 个失败来源中有 15 个返回 403，另有 HTTP 405、验证页和 TLS 中断各 1 个。

84 个成功访问但零候选的来源中，[IAH](https://iah.org/) 和 [UKCEH](https://www.ceh.ac.uk/filtered-training-listing) 的目录明确显示暂无结果。另有 57 个没有筛出详情页，24 个检查过页面却未提取到候选，1 个结构化目录返回空结果。[COST](https://www.cost.eu/events/?cat=cost-action-event) 有会议和研讨会，[GFZ](https://www.gfz.de/en/events) 显示展会，抽查未见有独立申请的培训学校。结论仅适用于当时获取的页面。

10 个此前零产出的来源本轮共有 23 条候选。重点修复的 4 个 GGI 入口、[CSHL](https://meetings.cshl.edu/) 和 [ICTP-SAIFR 年度目录](https://www.ictp-saifr.org/2027-activities/) 贡献其中 19 条。期限、时长、费用和奖学金条件仍逐条判断。新增开放机会为 ICTP-SAIFR 的[免疫建模](https://www.ictp-saifr.org/smcmis2027/)、[中微子](https://www.ictp-saifr.org/claf-saifr-lasnpa2027/)及[引力波形](https://www.ictp-saifr.org/sarlw2027/)三项竞争资助课程，以及 [ICTP 超弦春校](https://indico.ictp.it/event/11419)和下文的 SustainERA。超弦春校申请资助和签证支持的期限已过，仅按免注册费展示。

## 自动发现的独立核对

对照[12 个英文项目样本](../benchmarks/discovery-2026-12.json)，[离线复算结果](../benchmarks/discovery-2026-12-baseline.json)按届次计数。选择了已知有开放申请的正例，无法用它估计全网覆盖率或精确率。本轮用过这些案例调试，后续还需换一批未参与调试的样本。

| 扫描 | 直接搜到官网 | 抓到官网，含合作方跳转 | 确定性提取 | 进入审核 | 通过发布且日期一致 |
|---|---:|---:|---:|---:|---:|
| 12 月 21 日 | 0 | 未记录 | 未记录 | 未记录 | 未记录 |
| 12 月 23 日第一轮 | 1 | 1 | 0 | 0 | 0 |
| 12 月 23 日第二轮 | 1 | 2 | 1 | 1 | 1 |

第二轮使用 Brave，24 个主查询中包含 4 个连续零产出域名的定向查询，另有 8 条官网解析查询。150 条结果中有 143 个不同 URL，55 条通过初筛，2 条已知、13 条超出预算。40 个选中页面中抓到 32 个，另有 2 个合作方链接带来新页面。按审核记录身份与最终 URL 去重，搜索链路共有 3 个目的页进入审核。Oxford 和 HISSEMA 未通过，[Tallinn University 的 SustainERA](https://sustainera.tlu.ee/applications-open-sustainera-summer-school-2027/) 通过。直接搜到的 [Vienna BioCenter](https://training.vbc.ac.at/how-to-apply/) 有两条资格与开课日期不同的路径。本轮没有提取到可单独发布的届次。后续新增的同站申请说明页跟踪仅通过离线回归，未追溯计入本轮召回。

## 已恢复

| 来源及此前连续失败次数 | 原入口及复现结果 | 修复和复核 |
|---|---|---|
| ACAN Neuroscience · 11 | [旧入口](https://ans.org.au/acan) 404 | 改用 [申请说明](https://www.ans.org.au/acan-applications/)。2026 年申请已结束，后续日期待定。排除本页跳转和邮件订阅，未提取候选。 |
| Georgia Tech SISG · 8 | [课程表](https://sisg.biosciences.gatech.edu/courses-2/) 返回 4 张表，日期含星期缩写，原解析器报错 | 保留原文日期，按各自标题解析。2027 年 6 月 1–2、2–4、7–9、9–11 日分别归属 2、4、4、4 个模块。共 14 个不同链接及身份键，未套用全校收费或奖学金。 |
| ICIMOD · 5 | [旧入口](https://www.icimod.org/events/) 404 | 改用 [活动列表](https://www.icimod.org/latest/events/)。本次读取到 2026 年 12 月活动，链接筛选未命中培训项目，仍需后续抽查。 |
| CODATA-RDA Data Schools · 2 | [旧介绍页](https://codata.org/initiatives/data-skills/research-data-science-summer-schools/) 403 | 改用 [学校官方目录](https://www.datascienceschools.org/schools/)。能跟踪到 [2027 年 ICTP 详情](https://indico.ictp.it/event/11450/)，提取 1 条候选。未核实截止日期，联合活动起止日期不足以认定选修工作坊的参加时长。 |
| Essex Summer School · 19 | [旧入口](https://www.essex.ac.uk/summer-schools/social-science-data-analysis) 缺少可验证的证书链 | 仅对该来源使用系统证书信任。直接访问 [新课程页](https://www.essex.ac.uk/short-courses/social-science-data-analysis)，保留 [申请说明](https://essexsummerschool.com/new-application/)。提取 1 条 2027 年候选，网页预计 1 月开放申请。 |

候选按上述入口、SISG 结构化输出及表中明确列出的详情和申请页面统计。使用 `build_scan_quality` 核对来源归属。候选尚须通过正式扫描中的审核、去重和发布条件。本次复查不计算全站新增项目或自动搜索召回率。

## 仍未恢复

| 来源及此前连续失败次数 | 入口和复查结果 |
|---|---|
| ACSPRI · 10 | [课程入口](https://www.acspri.org.au/) 实为 CrowdSec 验证页，现明确报告访问失败。 |
| DAAD Short Courses · 70 | [奖学金入口](https://www.daad.de/en/study-and-research-in-germany/scholarships/daad-scholarships/) 及 [暑期课程检索](https://www2.daad.de/deutschland/studienangebote/sommerkurse/en/) 均 403。 |
| Asian Institute of Technology · 39 | [活动列表](https://ait.ac.th/events/) 403，部分院系及培训站点发生 TLS 中断。 |
| GESIS Summer School · 39 | [暑校](https://www.gesis.org/en/gesis-training/what-we-offer/summer-school-in-survey-methodology) 及 [培训入口](https://training.gesis.org/) 均 403。 |
| GESIS Fall Seminar · 45 | [秋季课程](https://www.gesis.org/en/gesis-training/what-we-offer/fall-seminar-in-computational-social-science) 403。 |
| GESIS Spring Seminar · 18 | [春季课程](https://www.gesis.org/en/gesis-training/what-we-offer/spring-seminar-cutting-edge-methods) 403。 |
| EITM Institute · 58 | [主页](https://eitminstitute.org/) 及 [项目页](https://eitminstitute.org/programs/eitm-summer-institute/) 均 403。可访问的 [Emory 页面](https://eitm.emory.edu/) 仅涉及 2024 年。 |
| AMMI · 17 | [原域名](https://aimsammi.org/) TLS 中断。[AIMS Rwanda](https://aims.ac.rw/african-masters-in-machine-learning/) 说明该项目是一年制硕士，超出短期培训范围，不能作为短期课程替代入口。 |
| Lamont-Doherty · 24 | [活动列表](https://lamont.columbia.edu/events) 及 [本科生暑期项目](https://lamont.columbia.edu/education-outreach/student-summer-opportunities-intern-programs) 均 403。 |
| AGU · 46 | [主站](https://www.agu.org/) 403。[水文分会主页](https://connect.agu.org/hydrology/home) 未提供等价的项目目录。 |
| Argonne ATPESC · 56 | [项目主页](https://extremecomputingtraining.anl.gov/) 及 [ALCF 项目页](https://www.alcf.anl.gov/events/argonne-training-program-extreme-scale-computing) 均 403。 |
| CINECA HPC · 2 | [活动入口](https://eventi.cineca.it/) 及 [HPC 目录](https://courses.cineca.it/en/hpc) 均 405，要求人工验证。 |
| MBL Courses · 6 | [课程入口](https://www.mbl.edu/education/courses) 及 [高级研究培训目录](https://www.mbl.edu/education/advanced-research-training-courses/course-offerings) 均 403。 |
| CIFAR DLRL Summer School · 28 | [旧域名](https://dlrlsummerschool.ca/) TLS 中断，改为 [当前官网](https://dlrl.ca/) 后仍返回 403。[Amii 公告](https://www.amii.ca/events/dlrl-summer-school) 只对应 2025 年。 |
| Summer School in Social Sciences Methods · 31 | [混合方法课程](https://www.ssm.usi.ch/en/course-list/hybrid-methods) 及 [目录](https://www.ssm.usi.ch/en/course-list) 均 403。 |
| IHR History · 56 | [主页](https://www.history.ac.uk/) 及 [短期课程](https://www.history.ac.uk/study-training/research-training-short-courses) 均 403。 |
| Alan Turing Institute · 44 | [活动列表](https://www.turing.ac.uk/events) 及 [技能培训](https://www.turing.ac.uk/skills/learn-and-apply) 均 403。 |

对这些来源，继续以实际访问结果为准。下一轮可优先核查当届主办机构公开的独立项目页。搜索摘录、旧届公告、验证页和学位招生页均不能证明当届开放申请。
