# Summa 技术说明

Summa 是一个不限制学科的科研训练机会开源扫描器。它覆盖 summer school、winter school、spring/autumn/fall school、training school、field school、doctoral school、research school、summer/winter institute、short/advanced course 等短期科研训练项目，不收普通会议 workshop、博士招生、博士职位或完整学位项目。

项目目标不是全网乱爬，也不是让模型自主浏览网页。Summa 维护一组可信来源，定期扫描官方页面，抽取 deadline、funding、fee、duration、mode、eligibility 等高风险字段，经过硬筛选后发布可审计的静态网页、Markdown 报告、JSON 数据和 RSS feed。

## 三分钟启动

```powershell
git clone https://github.com/lione12138/summer-school-radar.git
cd summer-school-radar
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m research_school_radar.cli scan --offline-sample
```

离线样例默认写入 `logs/offline-sample/`。可打开
`logs/offline-sample/site/index.html` 或 `logs/offline-sample/reports/YYYY-MM-DD.md`。
样例状态放在该目录下的 `data/`，与正式扫描隔离。显式指定的 `--data-dir`、
`--reports-dir` 和 `--site-dir` 分别优先于对应的默认路径。

真实扫描默认使用仓库下的 `data/`、`reports/` 和 `site/`。

```powershell
python -m research_school_radar.cli scan
```

普通 HTTP 页面会缓存到已忽略的 `data/http_cache/`。缓存保存页面正文、最终 URL、`ETag` 和 `Last-Modified`。后续扫描会发送 `If-None-Match` / `If-Modified-Since`，源站返回 `304 Not Modified` 时直接复用本地正文。需要强制刷新时使用：

```powershell
python -m research_school_radar.cli scan --refresh-http-cache
```

## 当前能力

- 多学科可信来源扫描
- 来源页二级候选链接跟进
- 直接 JSON/API/结构化页面 collector，例如 IHE Delft、ELLIS、SIB、SICSS；是否启用统一由 `config/sources.yaml` 的 `collector` 字段控制
- 规则抽取 title、location、dates、deadline、funding、mode、fee、eligibility 等字段
- 高风险字段 evidence 保留和抽取置信度
- 硬筛选：fully qualified 与 near-match 分离
- 可解释排序与去重
- Markdown 报告生成
- 静态网页生成，支持浏览器端筛选
- `site/candidates.json`、`site/curated.json`、`site/sources.json`
- `site/sources.html` 来源覆盖页面
- `site/feed.xml` RSS 2.0 feed
- sitemap、robots、JSON-LD、canary、watermark 等 SEO/发布辅助文件
- `data/opportunities.yml` 人工确认机会库
- `data/seen.json` seen-state tracking
- 可选 Cloudflare Web Analytics / GoatCounter
- 可选 semantic ranking：`BAAI/bge-m3`
- 可选 DeepSeek 证据抽取与中文展示文案生成
- 条件 HTTP 缓存、14 天 stale-if-error 回退、综合来源覆盖门槛和快照数量保持校验
- 本机采集、快照提交与 GitHub Actions 单写入者发布相分离
- 模块化测试文件：`test_extract.py`、`test_site.py`、`test_rank.py`、`test_collect.py`、`test_report.py`、`test_review.py`、`test_storage.py` 等

## 核心工作流

Summa 在一个 Python 应用中运行。来源适配器负责读取外部格式，共用模块负责
判断证据属于哪一届、哪些届次可以展示。

```text
固定页面 + 结构化采集器 + 有限额的搜索发现
    -> 抽取 -> 硬筛 -> 排序 -> 扫描原始记录
    -> 展示副本 -> 可选的证据补全与整条记录审核
    -> publication_batch.py -> 获准届次 -> 网站和公开 API
扫描原始记录 + 匹配的获准届次 -> Markdown 和 RSS
```

`config/sources.yaml` 通过 `collector` 字段启用直接采集器。结构化采集器可以
随记录一并返回证据页。搜索发现使用相同的抽取与发布规则，不自动把新域名加入来源表。

### 证据归属与届次边界

`evidence.py` 分开判断文档身份与长期项目身份。文档匹配会去掉已知跟踪参数，
保留有意义的查询串、重复参数和页内锚点。只有同类来源中能唯一归属的文档
才可用于 AI 补值。同一目录列出多门课程时，整页陈述不能分配给每一门课。
搜索发现的候选独立审核，获准后按届次去重，不把其中的事实转填给固定来源。
整条记录审核时，若转载页仅把原文用作报名链接，唯一的原始搜索记录仍可使用
自己的页面作为证据，其他记录不能借用。若多条记录将同一页作为原文或字段
证据，仍排除该共享页面。

采纳其他页面的字段时，值、原文和出处 URL 一起保留。审核和详情页读取同一份字段
出处。对复用网址的修正用明确的 `identity_key` 或 `edition_year` 限定届次。
连续两届学费相同不能证明奖学金仍在。SFI 读取当期资助说明，HZDR 核对申请窗口
是否对应该届。缺少证据或证据冲突时不据此补值。

### 每轮运行共用一次发布判断

完整扫描只生成一次展示副本并重跑硬规则。`publication_batch.py` 分开保存内部
快照与获准展示集合，只翻译后者的项目记录。Markdown 和 RSS 只读取与获准记录
届次、来源层级、来源及申请网址、可分发档位和截止日一致的扫描原文。人工核实记录单独维护。
来源统计优先沿用注册表标识，跟进详情页后仍能追溯到原始入口。默认用采集器键或
原始入口网址标识来源，需要跨网址变更保留归属时可以在注册表设置明确的 `id`。

schema v2 快照的 `opportunities` 保存展示副本，`scanner_opportunities` 保存扫描
原文。经过审核的扫描还在 `publication_audit` 中保存规则签名和已获准事实的指纹，
指纹包含证据。`refresh-status` 以本轮统一日期离线复核。状态、排序和
翻译变化不影响批准。被审事实或规则变化后须重新审核。已有批准和开放日期证据的
预告，在其他条件满足时可于开放日转为开放，截止日当天仍开放。旧快照中的预告
缺少这份批准，须等待一次带审核的扫描。

来源表包含逐项核验的单项目页面。此类入口使用稳定的 `programme_key`，关闭链接扩展，
只抓入口及显式指定的证据页。抽取时优先采用 `main` 内唯一且指向项目的一级标题，
分别核对申请窗口、研究日期和资助证据。能访问但未提取出届次的页面仍计入来源健康统计。

2026 年 12 月扩容后，启用来源共 600 个。新增的 285 个入口附有 8 个指定补证页。
补证页仅为所属项目提供证据，不单独计入来源。单项目入口中的地质野外营需要明确的
学生招募信息、日期和野外实训证据。学术机构的暑期学者计划须有研究课题或指导关系、
单一日程和申请信号。葡萄牙语和西班牙语学校页面按标签区分授课期与报名期，
无法分清的多期安排不进入这条抽取路径。按周发放的津贴和学生奖励不能用作收费依据。

`record_audit.max_records` 限制每轮需要新审核的记录数，生产配置为 300 条，未配置时为 80 条，与抽取
页数预算分开。命中缓存仍会复核证据和规则。到达或越过开放日、截止日、项目及
分期的起止日期时，审核缓存键随之变化。默认情况下，超出上限会在发出任何
新审核请求前停止。

生产上限能覆盖本次 266 条记录全部未命中缓存的情况。上限按记录计数，
单条请求重试仍受 `max_attempts` 限制。全量审核及校验通过后才可替换正式快照。

## 关键文件

- `src/research_school_radar/cli.py`：命令入口
- `src/research_school_radar/collect.py`：抓取来源页和详情页，普通请求使用条件 HTTP 缓存
- `src/research_school_radar/http_cache.py`：保存正文、最终 URL、`ETag`、`Last-Modified`；请求异常、HTTP 429 或 5xx 时可回退到不超过 14 天的缓存，404 和过旧缓存不会回退
- `src/research_school_radar/parse.py`：识别候选链接，跳过 PDF、图片、Office 文件和被屏蔽域名
- `src/research_school_radar/extract.py`：规则抽取结构化字段
- `src/research_school_radar/filter.py`：硬筛，失败项进入 `failed_hard_conditions`
- `src/research_school_radar/rank.py`：解释性打分和去重；优先使用采集器提供的稳定身份，在事实合并后重新硬筛和评分
- `src/research_school_radar/report.py`：生成 Markdown 报告
- `src/research_school_radar/site.py`：协调静态网站生成
- `src/research_school_radar/programme_catalog.py` 维护项目和各届的关系，跨部署合并公开的 `api/programmes.json` 历史。`site_programme.py` 渲染历届页，机会详情页仍对应单届。
- 自动编号与固定编号发生迁移时，只有来源页、主办方、起止日期、申请截止日、地点和场次均一致，才允许将按原规则截至 140 字符的标题与完整标题匹配。合并后保留旧届次编号作为别名。共用申请表单不足以确认身份。
- `src/research_school_radar/site_localization.py`：把兼容版 HTML 生成为可抓取的 `/en/`、`/zh/` 单语言目录，并重写静态资源、结构化数据 URL、canonical、互相对应的 `hreflang` 和显式语言链接
- `src/research_school_radar/site_localized_build.py`：准备各页面的语言专属 metadata 与 JSON-LD 翻译，写出完整语言目录并汇总 sitemap URL，避免把渲染职责重新堆回 `site.py`
- `src/research_school_radar/site_topics.py`：按维护的主题分类聚合 programme，只有至少两个不同 programme 命中时才生成主题落地页，避免薄内容页面
- `src/research_school_radar/site_assets.py`：配置自动转义的 Jinja 环境，并把真实 CSS/JavaScript 复制到生成站点
- `src/research_school_radar/web/templates/`：受版本控制的页面外壳与布局、筛选、项目行、来源行、详情、SEO、首页区块等 Jinja 组件；页面渲染 Python 模块不得内嵌前端标签
- `src/research_school_radar/web/static/css/` 与 `web/static/js/`：页面样式、中英文词典、语言切换、筛选、响应式侧栏和每页 15 条分页逻辑
- `src/research_school_radar/site_seo.py`：sitemap、robots、JSON-LD、canary、watermark
- `src/research_school_radar/site_feed.py`：RSS feed 渲染
- `src/research_school_radar/urls.py`：外链进入 HTML、JSON-LD 或 RSS 前的安全校验
- `src/research_school_radar/atomic_io.py`：原子替换生成文本，并重试 Windows 短暂文件锁
- `src/research_school_radar/storage.py`：维护 `data/seen.json`
- `src/research_school_radar/semantic.py`：可选语义 chunk sidecar
- `src/research_school_radar/evidence_snippets.py`：为 LLM 提供短证据片段
- `src/research_school_radar/ai_cache.py`：可选 AI 分支缓存
- `src/research_school_radar/llm_client.py`、`llm_extract.py`、`llm_validate.py`：DeepSeek 调用、抽取和验证
- `src/research_school_radar/ai_healthcheck.py`：检查 DeepSeek 配置是否可用
- `src/research_school_radar/scan_health.py`：拒绝未尝试任何来源的真实扫描，要求普通页面与直连 collector 合计至少 70% 成功，并生成扫描 manifest
- `src/research_school_radar/snapshot_validation.py`：要求 schema v2 的展示/扫描记录均非空，并在旧快照规模足够大时阻止扫描记录无解释地跌到 35% 以下
- `src/research_school_radar/session_extraction.py`：面向所有来源保守识别带明确标签的多个时段及各自截止日期；至少需要两个不同的带标签日期区间，避免把普通活动日历误判为一个项目
- `src/research_school_radar/date_extraction.py`、`fee_extraction.py` 与 `location_extraction.py`：从 `extract.py` 中分离确定性的日期/截止日期、费用和地点解析，主模块只负责候选记录组装
- `src/research_school_radar/collector_ihe.py`、`collector_ellis.py`、`collector_sib.py` 与 `collector_sicss.py`：分别实现 IHE Delft、ELLIS、SIB 和 SICSS 的来源专用采集；SIB 直接读取官网嵌入的 Bioschemas `Course` / `CourseInstance`，SICSS 则把官网地点卡片保留为独立分站；`api_sources.py` 只按 `config/sources.yaml` 注册项分发并记录健康结果
- 完整扫描会把每个来源的本次状态、最后尝试、最后成功日期和连续失败次数写入 manifest 与来源页数据；状态刷新只引用最近一次完整扫描，避免 manifest 递归嵌套增长
- 多时段抽取支持带标签正文、包含可选截止日期列的表格行，以及 schema.org `subEvent`；“Foundation week”等明确命名周期可以没有编号，但无标签活动日历仍会被拒绝
- `src/research_school_radar/programme_sessions.py`：统一生成网页、报告和 RSS 使用的多时段日期及分时段截止日期文案
- `src/research_school_radar/site_detail.py`、`site_sources_page.py` 与 `site_home_page.py`：只准备页面视图数据；`site_components.py`、`site_calendar.py`、`site_filters.py`、`site_layout.py`、`site_paths.py` 提供可复用的展示辅助，`site.py` 只协调产物生成
- `src/research_school_radar/site_home.py`：负责首页说明区块数据；页面 HTML、CSS 和 JavaScript 不再存放于 Python 字符串中，并由架构回归测试防止倒退
- `src/research_school_radar/ai_pipeline.py`：集中管理 semantic 排序、DeepSeek 配置、补页编排与 AI sidecar 生成，使 `cli.py` 保持为入口协调器
- `src/research_school_radar/ai_output_validation.py`：AI 快照替换上一个可用快照前，检查 semantic、DeepSeek 抽取与构建时中文翻译是否可用
- `src/research_school_radar/record_audit.py`：在字段补全后对所有公开记录进行证据约束的整体审计；无效证据编号会被丢弃，有充分证据的严重问题可否决该届公开推荐，RSS 和 Markdown 仍只读取确定性字段
- `src/research_school_radar/ai_evaluate.py`：生成真人标注 CSV 模板

## 配置文件

- `config/profile.yaml`：主题、硬筛条件、资金可及性阈值、参考汇率、地区优先级和排除项目类型
- `config/sources.yaml`：可信来源列表，可设置 `enabled: false`、`render: true`、`blocked_link_domains` 和结构化直连收集器 `collector`；显式标记为 `research_training_provider` 的官方培训目录可按卡片附近的 `Course` 元数据跟进详情页，但详情抽取仍会确定性排除会议页
- `config/queries.yaml`：可选 controlled discovery 查询
- `config/site.yaml`：可选 analytics 配置
- `config/ai.yaml`：semantic ranking、DeepSeek 抽取、资源上限和 AI cache 配置
- `data/opportunities.yml`：人工确认的高可信机会库

## Fully Qualified 条件

默认配置中，`fully_qualified` 要求同时通过硬筛选和推荐条件。公开目录另有费用规则。

- 正在接受申请且未超过截止日
- 时长至少 4 天
- 有证据确认参加者可获资助，或确认总费用折算后不超过 400 欧元。仅有竞争性资助名额不满足该项
- 线下或包含实质性线下教学
- 项目属于真实的短期科研训练。学科主题标签只用于分类

发布前先检查截止状态、时长、线下参与、网址、标题、证据和审计结果。public_tier 为每个开放届次确定唯一档位，依次为资助精选、竞争性资助、低费用与免费、官网核实自费和费用未知的普通项目。竞争性资助和自费项目按未扣除奖学金的已知价格核对总额 1,500 欧元及每天 150 欧元两项上限。公开 API 保留原有 directory_tier，新增 funding_tier 精确表示档位。

人工核实的项目在 AI 阶段之后经过相同检查，生成详情、公开 API 和历届记录，继续独立于两份扫描快照。每日按有证据的开放窗口和截止日期刷新。历史项目缺少更新、截止日在未来时标记待核实。站点完整性检查对照开放 API 核验首页卡片及三个 RSS 频道。

24 次常规搜索在各组间轮换，包含最多 4 次长期零记录来源补漏。秋季补漏查询下一年，1 至 6 月查当年，7 至 9 月覆盖两年。保持最多 8 次官网解析查询和 40 个新页面的预算。私有搜索报告记录各网址退出原因。运行 benchmarks/participation.py 可回放 12 月的费用、资助、截止日和搜索保留率样例。

时间一致性校验独立于提取到的截止状态：相关开课日期一旦到达，即使页面中误提取到更晚的“截止日期”，项目也必须关闭；晚于开课日期的申请截止日本身属于硬性校验失败。多时段项目以最后一个可选时段的开始日期判断。

IHE Delft 专用 collector 直接读取 educator API 的 ISO 日期部分，不做时区加减；同时清除 introduction / forwhom 字段中的 HTML，并保留官网费用中的 `excl. VAT` 限定。当 IHE 的不同公开层只对某个 edition 给出冲突日期时，使用 identity-key 精确修正该 edition，避免整体移动其他课程日期。项目正文 override 可以在保留官网证据的前提下，修正被导航污染的简介、申请对象、中文、地点、资助范围和主题标签。

## 多学科范围

Summa 面向 MSc、PhD、postdoc 和 early-career research training，不限制学科。`config/profile.yaml` 的 `preferred_topics` 是用于提取、展示、搜索和筛选的主题分类表，不再是公开资格门槛。没有命中现有分类词的项目，只要满足研究训练性质、开放申请、时长、费用或资助以及线下模式等质量条件，仍可公开。需要部署专门学科版本时，可显式设置 `hard_filters.require_topic_match: true`。

## 资金可及性规则

低费用推荐采用 `maximum_unfunded_fee_eur`，默认上限为 400 欧元。参加者资助
需要明确证据，竞争性名额和保证提供的支持分开展示。已核实自费及费用未知
记录分别通过 `publication.py` 中对应的目录条件判断。

`extract.py` 会识别常见货币代码和符号、免费参加以及费用区间。遇到费用区间时使用最高金额，避免只按早鸟价误判。外币通过 `config/profile.yaml` 中的 `financial_access.approximate_currency_to_eur` 固定参考汇率换算。

固定参考汇率不依赖汇率 API。币种或金额无法可靠换算时，不能据此推荐为低费用项目。

## Doctoral School 的口径

项目保留 `doctoral school` 这个词，是因为很多欧洲或研究网络会把短期科研训练叫 doctoral school、PhD school、graduate training school 或 doctoral training school。

但项目不收：

- PhD admissions
- PhD positions
- full-time doctoral degree programmes
- ordinary graduate school enrollment

也就是说，Summa 只收短期科研训练机会，不收博士招生或博士职位。

## DeepSeek / AI 边界

默认扫描不依赖 LLM 或 API 密钥。可选 AI 分支使用 `BAAI/bge-m3` 对已抓取页面
的片段做语义排序。DeepSeek 依据编号证据生成结构化草稿、审核记录，再翻译
获准展示的项目。

当前代码只支持 DeepSeek 作为远程 LLM provider。配置方式：

```powershell
$env:LLM_PROVIDER = "deepseek"
$env:DEEPSEEK_API_KEY = "sk-..."
python -m research_school_radar.ai_healthcheck --provider deepseek
python -m research_school_radar.cli scan --enable-semantic --enable-llm-extraction
```

DeepSeek 收到的是筛选后的短证据片段，不是完整网页，也没有浏览器控制权。模型输出必须引用 evidence IDs；`llm_validate.py` 会检查 ID 是否存在、字段是否有对应上下文、日期/费用/closed 语言是否有明显冲突。带 validation warning 的字段不会用于首页 merge。

显式传入 `--include-discovery` 时，扫描器按 `config/queries.yaml` 做跨站搜索，
地域查询可由 Serper 与 Brave 分担。结果始终标记为 discovery 来源。抓取前先
排除社交或聚合域名、错误项目类型、明确过期年份、缺少项目信号或官网信号的结果。
补充已有可信候选的申请入口、截止日期、费用和资助信息时，Brave 只执行
`site:官网域名` 精搜。`bge-m3` 对页面片段重新排序，DeepSeek 只读取编号证据。

完整两阶段命令如下：

```powershell
$env:SERPER_API_KEY = "..."
$env:BRAVE_SEARCH_API_KEY = "..."
python -m research_school_radar.cli scan --include-discovery --enable-semantic --enable-llm-extraction
```

Serper 与 Brave 也可以分别启用；不传 `--include-discovery` 时，不会进行
跨站广搜。

GitHub Actions 的 `discovery` 开关适用于手动 `audit` 和 `ai` 模式，从仓库
Secret 读取 `SERPER_API_KEY` 或 `BRAVE_SEARCH_API_KEY`。本地定时完整扫描启用
discovery，仅刷新状态时不搜索。
现有仓库也可以使用兼容名称 `SERPER_SEARCH_API_KEY`。

语义阶段先排除明确过期和通用的页面。切片时对齐正文与 HTML 标题、段落、
表格行和 FAQ 的边界，无法对齐时退回每片 1,800 个字符、重叠 250 个字符的
窗口。同页其他位置已有项目类型时，费用、日期和资助段落无需重复项目名。
多语言线索帮助保留简短的金额、日期、否定和限制条件。

一条概览查询和八条字段查询共用批量编码的 BGE-M3 向量。每条查询分别按
余弦相似度和页内 BM25 排序，再用倒数排名融合（RRF）合并名次。选择时优先
覆盖新字段和具体资助条件，减少重复，每页最多保留三个文本块。跨页比较只用
余弦分数。片段质量检查先于每来源 8 页和全局 150 页的上限。新闻、活动栏目下
的单项目申请公告可以进入抽取，真正的列表和已截止项目仍被过滤。

排序优先保留同时写明日程和申请截止日的段落，并区分课程受众和资助限制。
原文长度允许时，片段保留学位缩写、相邻的先修要求、例外情况和编号条款。
只提到某个学位不足以确认报名资格。扫描器只接受归属明确的报名原文，
否则留空，供后续在同届页面补证。奖助名额、地域、成员高校和另行申请
等条件会影响资助分类。页面缓存的信号版本为 5。

项目名称不常见时，检索层还会在 4,800 个字符的同一窗口中查找教学活动、
参加者、日程区间和报名或费用资助信息，入选片段需要再次满足检查。
这条补充路径排除招聘、会议、学位招生等标题，抓取上限和发布规则保持不变。

页面缓存区分 HTML、规范化正文、模型、查询集和切片配置。向量缓存按模型和
原文保存 float32 编码。每轮都在缓存外重新核对截止状态。语义输出和内部审计
报告区分提前排除、无可用片段、应用配额前的质量过滤及最终入选。首次 DeepSeek
抽取上限仍为 80 页，补抓和记录审核使用独立预算。补抓优先补缺失字段并保留
原网址，每次提示最多使用 20 条、每条最多 450 个字符的引文。检索信号不能单独
确认页面归属、资助或发布资格。离线评测及可选重排序实验见
[证据基准说明](../benchmarks/README.md)。

评估搜索或 prompt 改动时应先选择手动 `audit` 模式。它运行同一套受限
扫描与校验门槛，生成 `audit/search-audit.json` 和 Markdown 摘要，并把
审计报告及证据 sidecar 作为保留 14 天的 workflow artifact 上传。无论
校验是否通过，audit 都不会提交 `data/latest_*`，也不会写入 `gh-pages`。

生产自动化还有第二层构建级门槛：
`python -m research_school_radar.ai_output_validation --site-dir site` 必须确认存在可用 semantic chunks、至少一条通过证据校验的 DeepSeek 抽取、完整覆盖全部公开记录的整体审计，以及可用的中文翻译，AI 运行才可以替换 last-known-good 快照。

AI 结果保存在：

- `site/ai_extractions.json`
- `reports/YYYY-MM-DD.ai.json`

它们是 advisory sidecar，不是 curated database。进入 curated 层仍然需要维护者查看官方页面，并编辑 `data/opportunities.yml` 或 `data/overrides.yml`。

## Sources & Coverage 页面

项目会从 `config/sources.yaml` 生成：

- `site/sources.html`
- `site/sources.json`

这个页面列出所有 configured sources，包括 enabled 和 disabled 来源、layer、region、source_type、keywords、notes，以及 blocked linked domains。它的目的不是展示“我们爬了全网”，而是明确项目维护的是 trusted source registry。

公开机会表格不展示 `region priority` 和 `failed hard condition` 这类内部字段。它们仍保留在不部署的 `site/candidates.json` 构建产物中供维护者检查和调试；Pages 只发布字段精简的 `site/api/opportunities.json`。扫描结果标题链接到站内详情页；只有通过 HTTP(S) 安全校验的外链才会显示官网操作按钮。

## Curated Workflow

自动扫描只负责发现 candidate。可信发布层来自人工确认：

```text
scanner output
    -> reports/YYYY-MM-DD.md
    -> site/candidates.json
    -> maintainer review
    -> data/opportunities.yml
    -> public curated layer
```

外部用户可以通过 GitHub issue template 投稿。维护者检查官方链接、deadline、funding、duration、mode、eligibility 后，再把记录加入 `data/opportunities.yml`。

## 发布工作流

维护者电脑每天通过住宅网络运行 `scripts/scan_and_publish.ps1`，周一、周三、周五执行语义检索和 DeepSeek 辅助扫描。手动 Full 要求 DeepSeek 和 Brave 两项预检都通过。Auto 仅在确认计费限制时可以暂停 Brave，具体规则见下文。每次正式采集仍须通过严格的 DeepSeek 预检、来源覆盖率、AI 输出、快照结构和数量保留率检查。

如果 Git 没有显式代理配置，定时任务会复用当前可连接的 Windows 用户代理，并对 Git 同步执行有上限的自动重试；该代理只在本次进程生效，不修改全局 Git 设置。如果 GitHub 仍不可达，干净的本机仓库仍可完成一次生成；生成提交会记录在 `.git/` 下，同时工作分支退回自动化开始前的版本。网络恢复后，后续任务会先确认待发布提交只包含登记过的生成文件，再自动恢复并推送；如果 `main` 已经更新了相同文件，则丢弃过时结果。这样既不浪费已完成的 API 工作，也不会让本机 `main` 长期领先或覆盖用户编辑。

Windows 任务启用 `StartWhenAvailable`，并允许使用电池时启动、从交流电切换到电池后继续运行，避免笔记本未插电时刷新任务长期停在队列中。

其他日期执行：

```powershell
python -m research_school_radar.cli refresh-status --candidates-json data/latest_candidates.json
```

这个过程只重新计算 deadline/open/closed 等日期状态，不访问来源页面，也不覆盖来源扫描快照；GitHub Pages 的每日任务会执行同样的无抓取重建并发布。三份版本化输入快照是：

- `data/latest_candidates.json`
- `data/latest_sources.json`
- `data/latest_scan_manifest.json`

完整本机扫描的同一次提交还可以包含更新后的 `seen.json`、review queue 和带日期的 Markdown 报告，用于保留扫描历史与审计记录；它们不是另一条 Pages 发布通道。

本机任务不写 `gh-pages`。`.github/workflows/ai_scan.yml` 是 `gh-pages` 的唯一写入者，并使用单一 publisher concurrency group 防止并发发布。它每天从已提交快照执行无抓取的 `refresh-status`，再把生成的 `site/` 发布到 Pages。构建前会先从现有 `gh-pages` 恢复已发布的项目详情页，因此截止或暂时未出现在新快照中的项目不会直接变成 404。

云端 AI 扫描只支持手动触发。手动选择 `ai` mode 时，workflow 才读取 GitHub repository secrets 中的 `DEEPSEEK_API_KEY`，运行 `bge-m3`、受限补页和 DeepSeek 证据抽取，通过 `ai_output_validation.py` 与 `snapshot_validation.py` 后保存快照，并由同一个单写入者流程发布。

可选 secret：

- `SERPER_API_KEY`：仅在显式启用 discovery 时做跨站候选发现
- `BRAVE_SEARCH_API_KEY`：启用受控的同官网域名精细补页
- `HF_TOKEN`：提高 Hugging Face 模型下载额度

secret 不会写入生成文件或提交。

## 静态网站输出

网站生成器会写入：

- `site/index.html`
- `site/en/index.html` 与 `site/zh/index.html`
- `site/opportunities/*.html`
- `site/programmes/*.html`
- `site/topics/*.html`（至少有两个 programme 的主题才生成）
- `site/api/opportunities.json`
- `site/api/programmes.json`
- `site/candidates.json`（仅供构建、校验和快照使用，不部署）
- `site/review_queue.json`（内部构建产物，不部署）
- `site/curated.json`
- `site/sources.html`
- `site/sources.json`
- `site/feed.xml`
- `site/sitemap.xml`
- `site/robots.txt`
- `site/.nojekyll`
- `site/CNAME`

周期性项目库中的已关闭 edition 会生成带状态的永久详情页并进入 sitemap，同时关联到可跨年份保留历史的 programme 页面。根首页 `x-default` 直接静态渲染英文精选页，链接指向英文子页。右上角的中文和 EN 链接可直接切换当前页面的语言。`/en/` 与 `/zh/` 保留各自语言的完整目录，并为首页、来源、机会、programme 和主题页输出语言专属 canonical 与互相对应的 `hreflang`。英文首页的规范网址是 `/`，英文内页使用 `/en/…`，中文页面使用 `/zh/…`。`en` 与 `x-default` 指向相同的英文规范网址。保留旧入口和公开 API 的标识、链接。站点地图仅列可收录的规范网址，排除收藏工具、撤回通知、状态待核实的历史详情和仅含待核实届次的项目档案。发布检查独立遍历生成页面，核对站点地图完整性、语言链接、分享网址、活动标记和站内链接，排除收录的页面也会检查。

`site_snippets.py` 根据已核实的开课年份、主办方和资助条件生成中英文搜索标题和摘要。首页 JSON-LD 只使用 `WebSite` 与指向 Summa 详情页的 `ItemList`；每个具备可靠日期和地点的详情页单独输出 `EducationEvent`，其 `name` 只保存活动名，SEO 后缀只进入 `<title>`。活动标记使用可确认的项目官网作为 `sameAs`。现有申请数据无法核实公开购票入口，因此不输出 `Offer`。sitemap 暂不写 `lastmod`，避免每日构建伪造全部页面的实质更新时间。`robots.txt` 允许用于 ChatGPT Search 的 `OAI-SearchBot`，同时继续禁止用于模型训练的 `GPTBot`。

首页分别公开“来源最近扫描日期”和“截止状态刷新日期”。最近一次成功 full scan 超过 4 天时会显示延迟警告，避免把每日日期重算误解成每日重新抓取。来源页通过固定的 `health_id` 关联历史，来源更名或更换网址时应保留此标识。旧快照可用唯一名称或完全一致的网址关联，无法区分时重新累计。更换网址后重新尝试抓取。采集器标识、项目主键及审核缓存键保持独立。来源页展示最近成功日期和连续失败次数。

**生成式搜索引用与资助指南**

`robots.txt` 允许 OpenAI、Perplexity 和 Claude 的搜索及用户请求访问，继续限制 `GPTBot`、`ClaudeBot`、`Google-Extended` 等抓取。可选的 `llms.txt` 只提供公开入口和字段说明，避免复制会过期的项目清单。中英文 `funding.html` 按 `funding_tier` 统计开放项目，每档至多展示三个例子，提供主办方原文和当届详情的 `#official-source` 链接。发布前检查分组、例子、原文链接与证据锚点。

中英文 `guides/` 申请专题随截止状态刷新重建。`guide_selection.py` 仅从开放的公开记录中按举办地和证据筛选。欧洲暑校区分项目提供的支持与竞争性资助。亚洲专题要求唯一明确的费用为零，且官网原文无条件免注册费。本科生专题要求暑期科研项目的资格说明明确接受在读本科生。全球申请专题要求资格说明明确邀请全球申请者，仅提到国际奖学金或往届学员来自不同国家的记录不符合条件。德国专题要求在德国举办且有申请人群说明。数学资助专题要求数学为主学科，有申请人群说明、竞争性资助和可引用的资助原文。

同一届项目可以进入多个专题。`site_guides.py` 按资助档位和截止日期排列，开放项目的详情页提供对应专题的比较入口。少于两个不同项目的专题保留原网址并标记 `noindex`，从导航、站点地图和 `llms.txt` 移除。发布前对照公开 API 和对应语言的当届详情，核对记录、截止日期、证据出处、结构化列表和双向链接。

目录、订阅搜索和收藏对比通过 `application_conditions.py` 共用届次、来源和证据核验。申请范围筛选 `access` 匹配 API 的 `access_flags`。空列表对应“申请范围待核实” `access=unconfirmed`，不会命中 `access=worldwide`。全球开放与地区优先可以同时存在。举办地不能用来推断申请人的国籍或就读地。

`access=international` 合并面向全球的邀请和有明确依据的国际生申请渠道。部分渠道有签证、学籍或名额限制。单独的工作许可要求、未说明适用对象的例外或地区偏好都不足以证明国际生可申请。目录和订阅从生成的 HTML 读取同一份 `INTERNATIONAL_ROUTES`，同一届项目只计一次。API 保留各项具体条件。

资助入口保留其他筛选条件并回到第一页。各资助档位和申请范围的数字表示只改变该项时能明确匹配的项目数。订阅链接中的月份等条件失效时，保留可移除的原条件并显示零匹配。

独立筛选 `condition` 匹配 `application_checks`。`condition=study` 对应有明确年龄或学籍条件的项目，`condition=aid` 对应有特定资助资格要求的项目。两者都可叠加学段、目的地和资助档位。例如 `?access=worldwide&condition=aid` 可找出面向全球申请、资助另有条件的项目。筛选只展示可核实的条件，不判断个人是否符合资格。构建时核对目录索引、API 与双语申请清单是否一致。

登记来源可通过 `evidence_urls.eligibility` 指定可选的资格说明页。和材料清单一样，该页不能单独确认新一届项目、修改日期或提供资助依据。`registered_audience.py` 从已确认届次的单个招募页中提取完整资格段落。包含多个研究课题的目录须区分项目总述和各课题要求。`applicant_evidence.py` 核对同站双向链接、登记身份、抓取日期和届次。地区总页必须将目标院校与相应的项目日期、截止日配对。未注明年份的项目 FAQ 需要当届主页佐证和明确无歧义的回答。

单独的国籍、签证或就业要求使用 `applicant_scope` 保存原文和网址，保留原有资格说明。审核前核对登记来源的完整引文与本次抓取的页面。缺少对应页面、文档归属不清或审核预算导致引文截断时，仅拦截该条记录，不调用模型。申请清单逐项链接到对应依据，分别展示申请资格、录取偏好和资助条件。

已登记的申请材料（`application_materials`）和推荐要求（`application_references`）也接受完整性检查。复用审核缓存前，每段引文须在证据预算内完整保留，并能回溯到对应原页。提示词只加入当届有证据的字段，分别核对推荐人联系方式、推荐信及其独立截止时间。

外校生限制与年级、GPA 和每周投入时间分开说明。就读地、身份和合作渠道若属于可替代路径，须连同例外作为一个选项展示。有明确签证路径的项目可进入国际生筛选，面向全球仍须有明确的全球邀请。并列资助渠道须保留双方完整条件，资助身份要求不缩小报名范围。津贴、供餐次数和差旅补助上限分开展示，不推断费用全包。

DeepSeek 因长度限制停止输出时，即使结果可解析也不能通过记录审核。格式重试沿用原记录和全部证据，省略可由本地记录还原的 `current_value`，保留重试上限及证据要求。

项目目录、公开 API 和订阅搜索共用 `application_checklist`。申请信息筛选（`condition`）覆盖学籍、资助资格、英语说明、材料和推荐要求。匹配表示官网提到这一项，具体要求以原文为准。例如，提供推荐人联系方式和提交推荐信分开展示。`application_material_notes.py` 核对带日期的申请清单，单列推荐信补交期限，保留原申请截止日。

`application_support.py` 根据同一届可追溯的资助条款补充支持类型（`benefit`）。有条件补助可匹配，费用已含食宿、自理开销和当地公交卡不单独算作资助。选中支持类型后，项目卡片展开已有的对应说明。各选项数字保留其他筛选条件，预告单独切换这一项的结果数。订阅搜索按目录顺序列出仍开放的项目，分时段截止的项目另作提示。构建时核对目录索引和公开 API 的申请范围、申请信息与支持类型。筛选不改变资助分档。

在既有搜索抓取预算内，优先选择更明确的项目网页。带有转载标记的交换公告、邮件列表讨论、转发通知和校内代理副本仍可在有剩余名额时补入，受保护的复查名额不变。

双渠道共用申请页时，`track_scope.py` 可将国家或地区限制的例外说明归给文中明确点名的另一渠道。需有完整可见的独立段落，名称精确匹配，且无冲突条件。只将该句补入目标渠道的证据，审核时从两个页面重新验证归属。申请页原文通过审核后，才能进入筛选和全球申请指南。

申请范围保留影响判断的限定条件。申请时的居住地和就读院校所在国分开筛选。优先录取某类人群不代表排除其他申请者。奖学金的评选限制归入资助资格，不据此推断项目的录取条件。

对于固定来源，`applicant_evidence.py` 核对本届日期后，将相互限定的常见问题与回答一起送审。对于搜索发现的项目，`discovery_eligibility.py` 可以在审核前将本届唯一归属页面的完整申请说明保留在候选副本上。两条路径都要保留原文证据，搜索发现的项目还须通过官方页面验证。每日状态刷新只能使用已有证据，不能补写缺失的引文或批准新的搜索结果。

登记的 `evidence_urls.applicant_faq` 仅用于审核。来源页与常见问题页须相互链接，且截止日期和申请入口均一致。须保留完整问题和回答。证据缺失或有歧义时不添加全球申请标签。

人工核对过的 `detail_sections` 可把中英文首段同时用于申请清单。`check` 仅限指定的申请限制、材料与推荐要求，或对已有餐补的限制。带引号的 ISO 日期 `starts`、`closes` 及申请地址 `portal` 必须与本届一致。跨域申请说明还须匹配 `identity` 和已登记的申请链接。日期或入口变动时，详情与清单同时撤下该说明。有冲突的说明不生成筛选项。这一机制无法授予资助或全球申请标签，也不用于搜索发现的候选项目。

已登记的院校页面指向 SlideRoom 时，申请入口必须完整匹配核实过的 `#/permalink/program/数字编号`，申请说明仍以院校官网为据。

已登记项目如有多个课期，共用说明须逐项匹配课期名称、起止日期及各自的截止日。各期须共用项目截止日，或均未另列截止日。时长按最长单期计算。课期变动、证据缺失或日期冲突都会撤下说明。搜索发现的多通道项目只有通过审核，且同一段引文中的通道名称与表格链接一致，才展示账号操作提示。该提示不参与资格判断。

缺少稳定届次标识的项目，可以将说明绑定到整条审核记录。`data/overrides.yml` 中此类条目只含 `url`、`edition_year`、`reviewed_facts` 和 `application_notes`。应用普通修订后，`call_notes.py` 逐一比对网址、年份和现有记录审核指纹。搜索发现的项目仍须单独通过审核。引用限于官网同一主机，或已有独立证据指向的确切申请页。登录跳转和报名系统参数不能用作引用。

登记新指纹前须对照官网复核双语说明。遇到不匹配时不要批量改写指纹。先匹配原始审核记录，再用目录统一的学科名称检查展示内容。这项确认只在本次构建中生效，不能从扫描快照导入，也不改变发布结果或费用。表格提示可说明院系提名或登录入口，不推测登录后才可见的附件。SLMath 2027 届的提名步骤须同时匹配当届提名通知和官网菜单。

SLMath 共用的提名公告说明办理步骤。每门课的先修要求和教学安排分别引用各自的课程页，按届次标识、日期和申请入口绑定。开放项目的清单旁提供由 `personal-budget.js` 在浏览器本地计算的个人预算。留空表示未知，明确填写 0 才按零计。五项费用填齐后，扣除用户填写的已获批补助，预计自付最低为零。金额以同一币种的百分之一为单位计算，不保存输入、不换汇，也不自动计入竞争性资助。

申请清单支持四类可选短提示。`places` 写清本届名额的适用范围，区分课程人数、资助名额和每所提名院校的限额。`history` 注明往届年份或统计区间，不从名单推算录取率，也不把评审分数当作录取概率。`selection` 介绍先修背景和选拔规则。`cost` 说明个人开支、报销条件或付款安排。

`application_notes` 中每条短提示仅含 `check`、`text`、`text_zh` 和 `source_url`。英文不超过 175 字符，中文不超过 90 字符，同一届同一类只写一条。人工维护的记录可在 `decision_review.items` 填写提示并附上 `reviewed_facts` 指纹，完成筛选后绑定。审核记录过期或有歧义时不展示。这些提示不改变筛选项、费用分档、发布审核、RSS 或扫描快照。费用摘要缺失时，可展示已核对的开支提示。比较表链接指向详情页的 `#check-<key>`，已截止项目不展示当前申请提示。

人工维护的届次更换失效官网时，保留已发布的标题和项目键。将旧详情页路径末尾八位十六进制字符填入 `published_identity.detail_digest`，将目录中的原届次编号填入 `published_identity.edition_id`。这两个值用于保留原链接和历史记录，引用改用新来源。它们不进入扫描快照，结构化记录仍优先使用 `identity_key`。

`project_costs` 用于详情和费用摘要。它还要求结课日期、课程费承担方与个人自付条款匹配同一已登记页面的核实记录。摘录即使被截断，也须包含完整的个人费用条款，且截断前的内容必须与核实原文一致。该说明不改变记录的价格和资助分档。

公开 API、详情页与收藏对比共用开放项目的 `application_brief` 清单。每项含稳定键、中英文标签与说明，以及对应的官网地址。`site_evidence.py` 分开处理原文和摘要，构建时对照 API 核验两种语言的文字与出处。缺项表示暂未核实。所有对比项目都缺少同一项时，隐藏该行。

`decision_notes.py` 补充本届名额、选拔要求、往届情况与自付费用。人工核对的说明优先。离线构建可以复用已审核记录中有出处的信息，遇到解释冲突时跳过，分期名额和整校名额分别处理。这些说明不改变收费、资助、推荐分档、原始扫描结果或 RSS。

全量扫描启用审核后，`decision_evidence.py` 从已获取的单项目官网中查找补充段落。页面须独属于该项目、来自注册来源且未使用过期缓存，举办时间与截止日期必须有对应原文，审核包也须有足够空间。展示副本保存逐字摘录及网址，原有整条记录审核同时核对中英文解释，指出问题须引用对应字段的证据。含新增 `decision_*` 证据的届次，刷新时须有完整记录的明确审核凭据，仅凭历史可见状态无法放行。

运行 `python scripts/benchmark_decision_notes.py` 可离线检查四类规则对关键信息和易混反例的处理。评估全站召回率还需要独立的完整页面样本。

`application_access.py` 区分就读地、国籍、录取偏好与资助资格。`application_requirements.py` 分开归纳授课语言、英语能力、材料和推荐要求。`application_study.py` 保留年龄与学籍要求对应的日期、学期或参加时段。`application_fees.py` 对照官网费用证据核实不同价格及适用条件，住宿、餐食和差旅单独展示。

可选的 `pay` 行保留官网币种、计价周期、分期或结业后发放条件，以及按就读院校划分的待遇。`stipend_terms.py` 随已核实的资助方案保留报酬明细，`application_pay.py` 还会核对完整资助说明中的日期、计价周期与已公布的总额。遇到无法可靠解读的段落，中英文摘要不再截取第一个金额。津贴可能已包含差旅或餐补，网站不加总推算到手金额。

`application_board.py` 和 `application_travel.py` 区分供餐与餐补、免费住宿与事后报销、差旅上限与特殊审核门槛，以及当地交通和抵达项目地点的路费。每行保留来源。对比页保留资助档位，仅在本地化摘要与带出处的费用或报酬行完全一致时省略重复摘要。这些展示规则不改变排名或项目资格。

`application_materials.py` 从已注册的单届项目页面保留材料清单原文，合并时保留每段原文的出处。项目提取完成后，`application_documents.py` 可从一个已登记的同主机页面补充说明，要求项目主页直接链接到该页，申请截止日期一致。可选的 `evidence_urls.materials` 页面还须链接回项目主页，不参与认定届次、日期或资助。审核使用当次成功获取且由该记录独享的页面原文。清单区分推荐人联系方式、推荐信、在线推荐表和可选提交项。状态刷新只读取已有快照，不抓取新页面，也不批准新增证据。

`nomination_evidence.py` 核对 SLMath 项目列表、菜单、PDF、届次身份与提名时间后，才允许用独立托管的通知说明申请资格。旧快照只允许引用已核实的那份 2027 年附件。
只有已核实的通知完整列出两类可提名的研究生时，申请清单才同时说明这两种资格和负责提名的院系负责人。提名本身不代表需要推荐信或已经获得资助。

`funding_edition.py` 拦截明确属于其他届次的资助。新扫描仅在同一注册页面核对当届日程和资助段落后才能替换旧引文，仍须通过原有审核与发布检查。
如果误抓了导航菜单中的奖学金标签，仅限当次成功获取、届次明确的单项目页面，可用唯一且完整的津贴、校内住宿与差旅段落替换。期刊文献标题中的 Hybrid 不能单独证明项目采用混合授课。已审核字段变更后仍须通过新一轮审核才能发布。

资格摘要可链接到同一主机的 HTTPS 说明页。自动发现记录须有通过核验的引文。归档后保留安全的资格来源链接，移除专题入口。资助证据仅指向外部机构独立管理的差旅奖项时，按有条件资助处理。地点筛选识别明确国家标签、无歧义的美国城市和州组合，以及与已知地区相符的单一现场出席说明。

`api/opportunities.json` 中的 `_citation` 说明如何引用 `language_urls.en`、`language_urls.zh-Hans`、项目来源 `source_url` 与申请入口 `application_url`。全站扫描日期 `source_scan_date` 可为空，`deadline_refresh_date` 是状态重算日。RSS 保留原始链接和 GUID，增加对应届次已生成的中英文详情链接。详情页提供 `#application-status` 和按实际证据生成的 `#evidence-fee` 等链接，旧编号仍然有效。浏览器回归测试包含关闭 JavaScript 后的引用跳转。

CI 在 Python 3.10、3.12、3.13 上运行测试，同时执行 Ruff。发布前还会校验 sitemap URL、canonical、三方 reciprocal hreflang、站内链接、公开 API schema、programme 引用，以及内部审计文件没有进入 Pages。

### 浏览与发布校验

首页精选最多六个有资助项目、四个竞争性资助项目，每一档同一主办方最多两项。数量和搜索覆盖全部合格的开放项目。`explore.html` 展示全部项目，`library.html` 展示历届项目，每页静态输出 15 项。来源目录每页 50 项。关闭 JavaScript 后仍可通过链接逐页浏览。公开审核与 RSS 的准入规则保持不变，内部扫描记录与审核队列在发布前移除。

静态项目行、轻量索引 `api/directory.json` 和双语搜索文本 `api/search.json` 由同一批公开记录生成。用户操作时，浏览器按需读取带内容指纹的索引与当前页所需的单语言项目片段，仅在输入关键词时请求搜索文本。加载失败时保留原有静态列表和分页链接。展示层根据公开证据整理国家、城市、场地、申请阶段、主题与报名链接。国家、阶段或主题信息不足的项目可单独查看。筛选条件和页码保存在网址中，从详情页返回时使用本标签页的阅读位置与焦点记录。

`saved.html` 在浏览器本地保存届次标识和筛选条件，支持对比两到四个项目、导出带可选提醒的日历。保存的搜索在下次访问时检查新增匹配。用户可主动通过 JSON 备份或私密链接片段转移所选项目和查询条件，预览确认后合并。网站没有账号和后台推送服务。

Pages 发布按上海时间计算日期，构建前恢复上一版的详情、项目、学科网址及历史目录。`site_release` 给 CSS 与 JavaScript 添加内容指纹，仅保留一代旧版通用资源。`api/programme-index.json` 用 `latest_edition_id` 引用最近一届，原有 `api/programmes.json` 保留内嵌对象。`api/release.json` 记录上次 Pages 提交、目录摘要、扫描和生成日期、资源与索引摘要，可按提交重放历史输入。`site_integrity` 对照公开 API 校验项目标识、资助类别、搜索键、索引摘要、双语片段、分页顺序和前后页链接。各语言首页 HTML 压缩后上限为 75,000 字节，元素上限为 2,000。已安装 Playwright Chromium 时可用 `python scripts/check_site_ui.py --site-dir site` 检查桌面、手机和离线交互。

发布前，程序读取来源清单同目录下的 `latest_candidates.json`。清单必须来自健康的正式扫描，候选日期须与扫描日期一致，且不得晚于站点生成日。发布清单里的 `snapshot_commit` 指向最近改动三份正式快照中任意一份的 Git 提交。另一个字段 `previous_commit` 指向上一版 Pages，供历史重放使用。

推送后，只读任务 `verify-pages` 对照构建端提供的 SHA-256 核验线上发布清单，再核对根目录、英文和中文首页，以及项目、目录和搜索三个 JSON 文件。缓存更新延迟时最多重试七次，所有文件须在同一轮匹配。检查失败可单独重试该任务，无需重新扫描或发布。手动复核时运行 `python -m research_school_radar.site_verify --release-sha256 DIGEST`，将 `DIGEST` 换成构建时保存的 `site/api/release.json` 摘要。

截止日期栏支持 Google Calendar、Outlook 和 ICS。对仍开放的项目，`site_cutoff.py` 从带出处的截止原文提取时刻，要求年月日与记录相符，时间和时区明确。公开 API 的可选字段 `application_cutoff` 含 `official`、`utc` 和 `beijing`。卡片、详情和申请日历保留主办方时间，英文页同时显示 UTC，中文页同时显示北京时间。发布前对照 API 校验双语详情及截止证据。单项和批量导出均从实际截止时刻开始，事件占一分钟。时刻有歧义或缺少时区数据时，保留全天提醒。多时段项目也默认全天提醒，仅当所有时段共用同一申请窗口，且起止日期、时刻和官网出处均通过核验，才导出精确时刻。`deadline_clock.py` 可在提取时为已选定的截止日期保留更完整的官网原文。开放状态和排序继续按官网日期计算。

项目详情的概览或申请资格缺失时，可直接在该栏显示 `detail_sections` 中当届的双语说明和官网链接。这些说明和补充背景须匹配官网主机、项目标识、开课日、截止日和申请链接，不作为清单提取的证据，不覆盖已审核字段，也不改变资助分层。材料与推荐人要求另行核对，区分填写姓名、提交推荐信和上传校方证明。

当官网指向独立的申请说明页时，可在当届规则的 `reviewed_form` 中登记经核实的完整 HTTPS 地址。仅申请材料和推荐人要求可以引用它。每次构建都从当前规则重新核准，候选快照不能自行授权。带查询参数的表单标识必须与登记地址完全一致。没有固定开课日的科研项目需核对年份、截止日、项目标识、时间安排类型、时长天数和时长原文，才可展示这批补充说明。此项例外不能修改费用等已审核字段。

分阶段收取的线下注册费须与同一报名页面列明的金额、截止日期相符，且仅在有效期内展示。经核实的未来开放公告 `registration_notice` 可暂缓展示误标为开放的项目，修正的开放日期仍须通过正常发布审核。此规则不能重新开放已关闭的报名。

在 `python -m research_school_radar.discovery_replay --fail-on-loss` 后传入私有 `*.discovery.json` 路径，按原有名额离线比较搜索结果入选情况。比较前请查看报告标出的排序信息缺口。分别统计去重项目与跨轮观察次数，每轮排除当时尚未建档的样本。回放不写入快照，不能据此推断最终发布数。

### 自定义域名与收藏迁移

站点根网址为 `https://summamap.com/`，默认显示英文首页，保留[英文](https://summamap.com/en/)和[简体中文](https://summamap.com/zh/)入口。每次构建都会把 `summamap.com` 写入 `site/CNAME`，确保整站替换 `gh-pages` 文件后仍保留域名配置。独立部署的分支应使用自己的域名。

1. 在旧站开启跳转前，提醒用户在旧站选择「我的收藏 → 转移 → 下载备份」。[浏览器按来源隔离本地存储](https://developer.mozilla.org/en-US/docs/Web/API/Window/localStorage)，用户可在新站[导入 JSON 备份](https://summamap.com/zh/saved.html#transfer)，确认内容后选择「合并到本机」。
2. 在 GitHub [验证域名所有权](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/verifying-your-custom-domain-for-github-pages)，并在 Cloudflare 保留验证用的 TXT 记录。先在仓库的 Pages 设置中添加自定义域名 `summamap.com`，再配置网站解析。
3. 在 Cloudflare 将根域名的 A 和 AAAA 记录指向 [GitHub Pages 官方地址](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/managing-a-custom-domain-for-your-github-pages-site)，将 `www` 的 CNAME 指向 `lione12138.github.io`。全部选用 [DNS only](https://developers.cloudflare.com/dns/proxy-status/)，由 GitHub Pages 把 `www` 跳转到根域名。
4. 证书签发后开启 **Enforce HTTPS**，检查中英文首页、旧站项目链接及 `www` 跳转。在 Cloudflare Web Analytics 和 Google Search Console 核对新域名，再提交[站点地图](https://summamap.com/sitemap.xml)。

## 可选 Headless Rendering

大多数来源直接返回可解析 HTML，用 `requests` 即可。少数站点需要客户端渲染，可在 `config/sources.yaml` 中设置：

```yaml
render: true
```

安装方式：

```powershell
pip install -e ".[render]"
python -m playwright install chromium
```

如果没有安装 Playwright，`render: true` 来源会自动回退到普通请求，默认工作流保持轻量。AI 辅助 GitHub workflow 可以安装并缓存浏览器，让需要渲染的来源在 CI 中工作。

## 当前限制

- 抽取仍以规则为主，复杂页面可能抽错字段
- 日期和 deadline 覆盖常见英文格式，但 month-only、跨版次、混合日期仍可能不确定
- funding detection 可能被少见措辞误导，尤其是 acknowledgement、membership fellowship 或外部资助说明
- 固定参考汇率需要偶尔人工维护，不是实时汇率
- listing、calendar、navigation、landing page 会被严格过滤，少数真实机会可能等详情页发布后才被发现
- `data/opportunities.yml` 仍然需要手动编辑，目前没有 curator UI
- promising candidate 还不会自动开 PR/issue
- JavaScript 筛选没有持久化用户偏好
- DeepSeek 分支仍需人工抽检官方页面，不能直接视为事实认证

## 下一步建议

优先级最高的改进：

1. 给 deadline、funding、duration、mode 加更细的 field-level confidence 和 evidence 展示
2. 新增专用解析器前先用已有采集器回放漏检届次，比较新增正确届次和请求开销
3. 增加 `review promote` 命令，把 `site/candidates.json` 候选提升到 `data/opportunities.yml`
4. 对高分新候选自动开 GitHub issue 或 PR，标签为 `needs-review`
5. 增加 weekly digest、Telegram 或 email 订阅
6. 增加历史 report archive 页面
7. 给 README 增加截图或示例报告段落

## 设计原则

- precision 比 recall 更重要
- near-match 不能伪装成 fully qualified
- deadline 和 funding 必须尽量保留证据
- 简单可靠的 scanner 优于不可解释的 autonomous browser
- DeepSeek 辅助抽取、审核和翻译，网络访问由扫描器控制
- curated quality 比链接数量更重要


## 发布修正与撤回状态

完整日期不再参与无年份截止日期匹配，避免将 2026 等年份的一部分误读为另一个日期。整条记录审计中，有有效证据支持的 high/critical 问题会阻止首页发布，即使模型的总判断是 `needs_correction`；较低严重程度的建议仍仅供参考。扫描器记录与 RSS 保持独立。

Schema-v2 快照新增可选字段 `withdrawn_editions`，保存届次 ID 和详情路径，每日刷新会保留该状态。已知不再符合公开条件的届次退出持久项目目录；已发布的详情、项目和主题 URL 改为中英双语的撤回提示，并设置不索引，不继续展示旧日期、资助信息或 Event JSON-LD。单次扫描中缺失的届次仍保留，除非已明确撤回。核实修正后可恢复届次；主办方修正导致默认项目标识变化时会迁移届次，避免重复。

`scan_quality.py` 在全量扫描清单中记录扫描、公开、待复核数量、字段缺失数量，以及各来源的候选记录和开放条目数量。优先使用网页的来源归属；只有一个配置来源对应某主机时才按主机归属，否则归入未归属记录。连续至少五次失败的来源会触发日志和首页双语覆盖警告，该提示独立于总体访问成功率门槛。每源产出数量反映最近一次全量扫描，不冒充每日刷新统计。

发布工作流调用可复用测试工作流，等待 Ruff、Python 测试矩阵、wheel 资源和隔离渲染检查、快照站点完整性检查通过后，才运行扫描或发布。`python scripts/check_wheel.py` 比较源码网页资源与实际 wheel 内容，并脱离 editable 源码目录，使用解压后的安装包渲染项目页。

## 响应式浏览与 UI 检查

首页将当前开放申请与历届项目分为可独立搜索的浏览区。搜索条件、浏览区和开放列表页码保存在 URL 参数中，刷新、语言切换和浏览器前进后退会保留选择；禁用 JavaScript 时，两部分仍可通过链接浏览。主题入口位于结果之前，方法说明折叠保留，访问对应锚点时会展开外层说明。

手机卡片采用单列布局，状态标签使用真正的本地化文本，不再依赖 CSS 读取双语属性。共用原生导航菜单保留语言和主题入口；所有宽度均展示来源覆盖告警。详情页按字段折叠展示经过转义的官网原文证据，日历菜单样式跨页面共用。来源页展示主要健康字段，其他覆盖信息可展开，并提供搜索及健康筛选。这些展示修改不改变公开资格判断或扫描记录。

可选浏览器校验：安装已有的 `render` 扩展和 Playwright Chromium 后，运行 `python scripts/check_site_ui.py --site-dir site`。可用 `--browser-executable` 指定现有 Chromium，使用 `--screenshots` 保存视觉复查截图。脚本仅在本机回环地址提供页面，同时检查实际快照和长标题、多页列表测试数据，覆盖中英文及 360、390、768、1440 像素宽度；检查导航、筛选、URL 恢复、分页、日历和证据展开、来源筛选及明暗主题按钮对比度。此检查独立于离线 pytest 套件，不需要 API 密钥。

## 项目跨页证据与来源覆盖（2026-09-21）

来源可配置 `evidence_urls`（programme/application/fees），在现有有界采集流程中明确抓取，不进行递归爬取。配置 `programme_key` 后，`programme_evidence.py` 将有日期的项目主页记录与已注册的同届证据页合并。日期、申请条件、费用分别由相应角色页面提供；旧届与无关页面不参与。`Candidate.evidence_sources` 在快照和最终记录审查中保留逐字段来源 URL。这是确定性证据补全，不改变 AI 副本隔离政策。

ECMWF 改用完整 Indico 培训目录，并支持 `training course`。IAHS Academy 仅对 IAHS 官方域名上的带年份链接增加发现规则，适配器区分一般费用和限定人群优惠。Eurac 采用官网明确写出的完整两周日期，避免将两个城市的安排当作可选 session。Essex 合并为一个来源并明确配置申请页。LASER 因官网声明学校暂停举办而保留为停用来源。

`fetch_health` 与 `extraction_health` 分开；后者区分已抽出候选、零候选、抓取失败无法判断。`extracted_records` 是去重前候选数，`scanner_records` 仍是去重后数量。连续零结果次数仅用于调查，不自动等同于漏抓。旧快照显示抽取覆盖未测量。HTTP 或浏览器返回访问验证页时记录为失败，不能算作正常零记录。

Windows 任务增加每 15 分钟重试、最多 3 次，并隐藏 PowerShell 窗口。Playwright 升级后需执行 `python -m playwright install chromium --only-shell` 安装匹配浏览器。9 月 21 日中断的任务未留下扫描日志；退出码只能证明中断，不能确定外部触发原因。


来源可显式设置 `tls_trust: system`，使用系统信任库校验证书，并传递给关联页面；不关闭 TLS 验证或修改全局 SSL。SZN 使用官方课程目录，课程抽取限定 Joomla 正文，避免导航日期污染。ESSLLI 使用 Tartu 2027 官方主办页及限定适配器，区分讲师招募/支持和学生报名；年度主办入口需随届次复核。


SLMath 试点通过 `collector_north_america.py` 和 `structured.py` 直接读取官方
JSON 中的课程字段，逐条保留指向目录原始行的证据链接。仅有地点不能证明线下授课。

`pdf_evidence.py` 读取官网目录直接链接的小型年度招生简章 PDF。只访问指定的
HTTPS 主机，不跟随重定向，失败时不用旧缓存。收到 HTTP 304 确认后可复用逐页文本。
简章年份必须匹配，且完整课程标题与起止日期必须在日程中唯一对应。核对通过后，
才补充住宿制线下形式、资格和院系提名窗口。学生须由所在院系的研究生培养负责人
提名。当地费用和部分差旅支持受机构名额限制，超出名额的学生可能需要自费。
不沿用旧届收费金额。简章缺失、无法读取或匹配失败时，只保留目录记录供复核。

CRM 最多跟进 20 条课程活动链接，要求动态详情正文成功加载。SMS、CRM-PIMS
概率学校在两份目录日期一致时使用共同身份去重。TRISEP 和 Perimeter 限定正文范围抽取。


`collector_us_modules.py` 新增由注册表控制的 `sismid`、`sisg` 采集器，从带日期表格逐门抽取可选模块，不把整个培训系列的外部时间窗当作连续课程。`us_school_adapters.py` 修复 DL4SCI 行内文本拆分，隔离 ORNL NNS 正文证据。费用上限不转成精确价格，条件性注册费减免保留限制。Incapsula 错误正文被判为访问失败。


澳洲接入包括注册表控制的 `collector_acspri.py` 采集器，以及 `australia_adapters.py` 中限定范围的 AMSI Winter School/ACAN/ANSTO/UNSW Economics 适配器。ACSPRI 保留班次身份，按明确授课日期计时长，区分线上和线下班次，从各班次价格页读取标准费用；早鸟优惠截止时间不当作报名截止。适配器提供的精确费用可按配置换算，明确未知的金额仍保持未知，并保留授课方式与状态证据。验证结果及 AMSI Summer School 日期冲突停用说明见 `AUSTRALIA_SOURCES.md`。

ANSTO 使用 EOI 申请截止日期，不使用录取后的注册截止日期。UNSW Economics 的完整课程日期和普通费用均对应两门课，不推断单门半程课程的时长。两者均使用明确的项目身份。
亚洲来源包括注册表控制的 `collector_asia.py` 中的 `icts_schools` 采集器：限定官方学校卡片、仅解析项目正文，并逐项报告详情页错误。`asia_adapters.py` 保留 AstroAI 届次身份、举办地点和附条件资助。受访问限制的 NUS IMS 暂时停用。验证记录见 `ASIA_SOURCES.md`。
`collector_neutron_japan.py` 合并 2026 年日本中子／缪子学校的官方介绍与申请页，强制验证届次、授课语言、费用、延期截止和辐射工作人员资格证据。`asia_adapters.school_body` 在通用排除与提取前限定 VIASM 项目正文；适配器读取真实标题、带标签地点和明确免费注册信息。这些届次入口需要每年复核 URL。
`collector_ncts.py` 是限定届次的 NCTS 量子场论课程采集器，保留明确授课日数、报名窗口、临时线上授课及附条件住宿支持。`asia_adapters.py` 中的 CAMP 适配器识别官方密集研究课程，并区分延期申请截止与授课日期。

`csha_adapter.py` 仅识别已核验的冷泉港亚洲课程 ID，读取项目横幅中的身份与日期，以及带届次标签的美元价格；保留助学金申请条件，避免将赞助标识当作学员资助，或混配美元与人民币金额。


### 基于证据的费用、资助与主题归一化（2026-09-25）

抽取流程新增独立的费用/资助投影层（`financial_normalization.py`）及基于正文证据的主题分类层（`topic_taxonomy.py`）。原始网页保留在 HTTP 缓存中，`fee_evidence`、`funding_evidence`、`evidence_sources`、`topic_evidence` 保留核查依据。这是逐步增加中间层，并未替换爬虫或引入新的事实数据库。

`FinancialTerms` 分别表示已公布/待确认价格、原币种分档金额及适用条件、提供/有条件申请的资助、住宿餐食包含/覆盖状态，以及差旅补助。它根据最终候选记录重新计算，避免页面合并或 AI 补全后沿用旧的资格判断。公共 API 输出干净的结构化投影，扫描证据仍留在内部。仅有条件奖学金不能使项目成为资助推荐，也不获得资助排序加分；低费或自费判断仍依据常规费用。官网公布但尚待确认的价格，在明确标注后可按既有自费目录限额展示，同时进入复核，不能写成已确认价格。中英文展示都保留原币种、费用档次及其适用条件。

主题新增主次角色及证据摘录。分类限定于项目正文，使用词边界并剔除相关活动等容器；区分 satellite event（卫星会议）与卫星研究；治理类项目中的 AI 内容归为次主题“人工智能治理”。主题落地页依据主主题归类。快照 v2 通过可选字段保持向后兼容，旧记录仍可使用原有标签。DeepSeek 新增主题必须引用已解析的官方证据，并通过同一语境规则；模型生成的摘要不能充当证据。抽取提示词/缓存版本更新为 `v10-access-evidence`。

复核队列记录待确认费用、缺乏证据的资助声明和需要明确范围的条件资助，并单列字段完整度。旧有抽取置信度仅为启发式分数，不是经过校准的正确概率。整条记录审计增加“条件资助却被标成 funded”的交叉检查。原有发布安全门禁、扫描记录与展示副本隔离继续生效。

ALPS 仅合并来源配置中明确登记的同届主页、申请页和费用页。状态刷新读取
`data/overrides.yml` 中的修正，不修改完整扫描快照。修正若改变已审事实，
原有批准随之失效，须再次通过审核。


后续校验：`financial_evidence.py` 提取住宿、餐食和差旅各自的证据事实，先识别否定与转折，再判断覆盖范围。覆盖声明互相矛盾时触发公开展示硬门禁，并进入整条记录审计。待确认价格不能作为低费用推荐或排序加分依据；自费卡片和详情明确显示“价格待确认”。无网络状态刷新为站点内部复核文件增加 `normalization_review` 当前视图，同时保留完整扫描的历史队列及 AI 审计信息，不改写源数据队列。当前视图每次重新计算，已经解决的问题会消失。AI 补充主题时保留旧快照标签的主分类身份，但不会为旧标签伪造证据。

主题词表新增 hydrologists/hydrological 及日文中性子、ミュオン别名。维护的关联学科将水文学关联到水资源、地球科学，将中子/μ子科学关联到物理学；关联标签属于基于原文证据的 taxonomy 归类，不表示原文逐字列出了全部标签。


GGI 来源接入（2026-09-26）：新增四个明确登记的学校年度详情页，由 `ggi_adapter.py` 读取学校标记、标题、课程日期和申请截止日。适配器不处理会议或目录页；限额住宿资助与学费分开，未明确的费用和授课形式继续遵守发布门槛。Imbizo 暂以禁用状态登记，待 2027 年 1 月开放申请及完成解析验证后启用。新增来源须经后续完整扫描及质量门槛，才可能产生公开记录。


## Discovery 发布与运行隔离（2026-09-28）

定时任务通过 `run_scheduled_scan.ps1` 使用独立的持久 clone 和文件锁，运行已提交 main，
生成状态与开发目录分离，本地密钥仅复制到忽略文件。开发修改不会复制、重置或阻断任务。
原有健康、AI 输出、快照保留率门槛、推送重试及唯一 Pages 发布者保持不变；运行目录脏时返回非零。

Discovery 只增加普通 Page 输入，保留 discovery 来源标记。每次最多 24 条基础查询、
8 条官方页解析查询、40 个新结果页。抓取前和每次重定向检查公网 DNS，限制时间、HTML 大小和跳转次数。
搜索异常可见并安全降级，固定源继续工作；不自动改写来源表。现有 record audit 必须明确确认
官方来源、科研训练身份、已抓取的申请入口，并引用有效 evidence ID 和原文。缺失、失败或预算外
未审核的发现记录不得发布。展示副本保存 `discovery_verified`，无网络刷新还会
检查快照中的 `publication_audit`（如有），并重新执行确定性发布规则。扫描原文
不会被 AI 文本替换。审核文件保存拒绝原因，后续扫描通过
现有证据缓存重试，不新增 quarantine 状态机。

离线 benchmark 固定日期，回放 30 个官方页案例和 10 个合成边界，区分抽取召回与发布 precision/recall，
并在 pytest 中检查总指标和逐案例回退。这不是全网搜索召回率，限制见 benchmarks/README.md。
案例也可指定 `expected_fields`；不匹配的字段计入 `field_errors` 并使回归测试失败。
VIASM 案例单独检查联合主办方、注册费语义、日期、证据、概览及资格说明，不只检查是否发布。

详情页支持可选的 `Candidate.detail_sections`，与首页短摘要独立。每节必须包含中英文标题、
正文和安全的官方来源 URL。当前项目通过有届次限制的 overrides 补充经核对的课程内容、申请方式
与费用说明。快照读取和 override 应用时规范化字段，模板转义正文并保留分段。这些说明不影响
排名或资格判断，也不由 advisory LLM 自动生成；没有官方信息的内容不凭空扩写。

常规搜索由 Serper 负责，未配置时由已有 Brave 客户端在同一预算内接手，明确记录回退。
两者均缺失时警告并跳过发现，不放宽发布门槛。reports/*.discovery.json 搜索结果摘要私有且忽略提交。

标题异常的项目线索可以补跟一次明确的官方链接，每条线索最多 2 页、每次扫描最多 8 次请求。
恢复页面使用安全 discovery 抓取器，抽取和 record audit 全程保留 discovery 信任等级；聚合网站
不能通过继承注册来源的 layer 获得发布资格。ICTP 按日历卡片中的日期优先跟进尚未截止、尚未
开始的培训，仍遵守原链接数量上限。注册项目的 evidence_urls 另支持明确的 venue 角色。

`python -m research_school_radar.coverage_benchmark` 固定日期回放十月官方页面，分别检查字段语义、
发布类别与有限链接发现，限制见 `docs/COVERAGE_AUDIT_2026-10-21.md`。Programme 身份修复要求
主办方、名称、完整日期、地点及 sessions 匹配，显式 ID 优先于 fallback，并保留旧 edition 查询别名。

`Candidate.source_conflicts` 跨快照刷新保留官方信息矛盾，相关记录进入待核实队列，不能出现在任何
公开类别。审核证据选取避免重复窗口，并识别主办团队及资格信号。提供方或 JSON 抽取失败不再
作为成功缓存重复使用；record audit 重试沿用原证据并明确要求有效的具名 JSON 字段。
DeepSeek 连接意外中断（含 TLS EOF）时，审核会在短暂等待后用同一提示词重试，
与 JSON 重试共用 `record_audit.max_attempts` 上限。HTTP 错误、证书错误和读取超时
不会触发连接重试。审核仍未完成时禁止替换快照。
字段抽取在断连、空响应和格式错误之间共用一次重试。格式错误时仍用原证据片段，
要求返回紧凑 JSON 并保留各档费用和资格限制。解析与证据校验规则不变。

## 暑期科研批次与申请预告（2026 年 11 月 23 日）

programme_scope.py 统一暑期学生及暑期科研项目词汇。普通实习不进入发现范围；
提取要求有季节批次、研究组或研究项目、机构、时长及申请信号。学期项目在提取、
硬规则及公开目录中排除。Aalto 与 HZDR 使用明确来源配置；八周或十二周的灵活
研究安排保留官网时长，不虚构精确举办日期。

申请预告保存 application_opens 和原文 opening_evidence，并在独立的“即将开放”
区展示。要求未来开放日与截止日、官方来源、符合要求的形式和时长，且没有其他
硬规则失败。预告不计入开放数量或 RSS。缺少明确开放日期的公告留在审核数据中。
已获审核批准的预告，在事实、证据和规则仍与批准一致时，可由每日刷新在申请
窗口内转为开放。

限定搜索在既有 24 条查询预算中最多预留四条，对连续至少三次零产出的来源做
同主机搜索。每日轮换避免长期遗漏；结果必须匹配来源主机，并继续作为 discovery
输入进入提取、审核及确定性发布，不提升来源信任等级。缺少搜索密钥时安全降级。

灵活科研日程保存 flexible_research_dates 标志；AI 不得为此类记录补成统一的精确
起止日期。时长证据保持为官网研究周数，不使用申请期代替项目时长。公开 API
同时提供日期灵活标志及既有时长字段。

## 排查来源覆盖和衡量搜索召回

完整扫描分别记录访问结果和进入提取的页面数量。`coverage_stage` 区分访问失败、
无合适页面、详情页访问失败、提取未命中、结构化目录无记录和已产出候选。
`quality.coverage_stages` 按来源汇总。来源页用 `?health=repeated-empty` 查看
连续至少三次访问成功但无候选的来源。以上统计无法判断官网实际有多少个项目。

每个实际尝试的来源再记录一个 `yield_signal`，按来源汇总到
`quality.source_yield`，延迟重试的来源不占本次分母。首先看是否已有公开开放记录，
未公开的扫描记录再区分线下证据不足、时长不足、已截止、截止未核实等原因。
如果访问成功但没有候选，`future_dates_and_call` 表示同一培训页面出现未来日期段
和未来申请截止日，两者仍可能属于不同届次。`future_dates`、`application_signal`、
`past_dates_only`、`no_dated_signal` 依次反映只看到日期段、申请信号、仅有过往日期
或缺少日期信号。这些观测仅用于排查，不能为项目补字段或放行。

对于访问健康且处于 `no_extraction` 阶段的来源，`source_health[].extraction_blockers`
列出提取时跳过页面的原因。`quality.extraction_blockers` 按来源对每种原因去重计数。
同一来源的不同页面可能卡在不同步骤，因此各项有重叠。`unattributed` 表示已记录的
提取步骤均未返回具体原因。

提取计数取自人工排除之前。某来源的全部候选都被明确排除时，产出标记为
`excluded_by_override`。这些记录仍不进入扫描快照或公开网站。仅仅被去重的
来源不会获得该标记。

对于有明确日程的培训，扫描器区分学生申请、推荐信提交、录取确认和讲师征集。
学术网络的全称和学分认可说明可在学位招生检查时单独辨认，正文里的其他招生
信号仍然生效。可选会议不计入授课天数，奖学金截止日也不能代替一般报名截止日。

对于已登记的项目，扫描器区分上课日期、申请窗口和缴费截止日。它可以核对同一班次
的两轮申请与逐日课表，也可以用同届已登记的项目页和申请页交叉核对截止日。
线下参与方式及资助均保留原文。发放津贴和住宿自费可以并存，差旅补助名额有限
也不改变主办方承诺的住宿支持。普通价格、限定人群价格和早鸟价分别保留。
所有补回的记录仍须通过原有发布检查。

来源补查仍在 24 条发现查询中占最多 4 条，轮换查询同一主机，区分科研项目、
野外学校和其他明确的项目类型。出现日期或申请信号时优先查找报名说明。
明确为空的列表、结构化空目录、访问失败和过期缓存不占这四个名额。
有明确当届信息的列表卡片和同一学校下的资助入口可在现有跟链预算内进入提取。
链接标题不能单独作为届次证据。

缺少上课形式时，可依据起止日期一致的活动教室与地址、和日期绑定的授课地点，
或明确的科研团队到场要求补充线下证据，随记录保留原句。菜单中的场地、
住宿补贴或主办方地址本身不足以确认线下。报名日程和教学日期分开识别，
开放时间有冲突时不进入开放目录。

申请截止日排除缴费节点，包括省略年份的日期。只有单一开放申请明确说明
为部分入选者提供参会资助时，才据此识别竞争性资助。另设资助申请窗口时，
不能用一般申请截止日推断资助仍开放。资格问答与申请材料清单分开的页面
可以保留完整资格原文。模型返回的资格字段最多保留 1,100 个字符，
超限时舍弃整项，避免截断限制条件。

来源请求成功或收到 304 重新确认，才计入 70% 覆盖率门槛的成功数。来源页或
直接采集器使用 `stale_if_error` 回退时，缓存内容可继续用于提取，本次访问记为
失败，保留原 `last_success` 并递增 `consecutive_failures`。HTTP 统计中的
`stale_fallbacks` 按请求计数，包含详情页，不能直接从成功来源数中扣减。

经核查的网页来源可设置 `monthly_on_403`。连续失败至少 5 次、最近一次实测为
HTTP 403 且未使用缓存回退时，同一入口从最后实测日起等待 30 天，到期后的首次
完整扫描复查。成功后恢复常规扫描。此开关不作用于直接采集器。
清单保留上次失败、`retry_url` 和 `deferred_until`。来源页将等待复查项单列。
等待期间不占用补查名额，不增加访问次数和观测天数。
`source_coverage.success_ratio` 反映实际尝试，70% 发布门槛按
`configured_success_ratio` 计算，分母包含等待复查的启用来源。

发现流程使用 10 组共 80 条英文模板，四轮成功的发现扫描覆盖一遍。
每轮按地域检索 10 条、按学科检索 6 条、按固定批次科研项目检索 2 条，
另有 2 条查找公开申请通知。40 个地域域名范围只用于搜索，
不能证明项目举办国、官网身份或资助情况。每轮 24 条基础查询中，
最多 4 条用于零产出来源补搜，空余名额可补充常规检索，不改变核心轮换步长。
仅刷新截止状态不推进轮换，目标年份在 10 月切换到下一年。

在连续至少三次零产出且符合补搜条件的站点中，四次查询通常有一次优先轮查
以下来源。至少两个不同扫描日没有产出，同一页同时有未来日程和申请信号，
而且仅缺标题、项目类型或科研训练证据中的一项。其余站点单独轮换，
两组互补空余名额。多段日期存在歧义时不予优先。缺少这些观测字段的旧快照
沿用原有轮换方式。

同时配置两家服务时，十个分组各分配一条核心查询给 Brave 和 Serper。
每四轮互换一次，八轮内两家各检索一遍全部 80 条模板。
同一轮内每条查询只发给一家，失败也不重复付费查询。
只有一家可用时由它负责全部查询。Serper 非限定域名的常规查询每条最多取
10 条结果。限定域名、零产出补搜、官网追踪和 Brave 查询仍各取最多 5 条。

仍然最多追踪 8 条官网线索、抓取 40 个搜索页面。限定域名查询返回 Google
跳转链接时，先为标题可识别的项目预留最多 4 个追踪名额。其余名额先分配给
目录线索，再补入其他具名项目。优先覆盖不同查询，跳过泛标题和重复项目名。
系统不解码跳转目标，也不访问跳转链接。
新结果重新初筛，不触发下一轮搜索。不同查询轮流分配抓取名额，
优先考虑标明届次的通知和具体申请页，新闻、旧届次和常见问题页靠后。
优先覆盖不同主机后，最多再从两个不同主机各选一条高相关页面排在弱结果之前。
排除搜索引擎的跳转链接。追踪具体届次的官网时可抓取高校的通用申请页，
查询词不作为任何发布依据。跟踪参数不重复占用名额，
项目专属查询参数和目录锚点仍保留。非 HTML 附件在分配名额前剔除，
配置过的专用采集器仍可按各自规则读取附件。

学术域名下标题写作 Summer Research Internship 且有申请信号的页面可进入
抓取队列。识别这类简称时，须从原页面确认科研项目、教师指导、当届申请和
统一周期。官网只说明周数时仅换算时长，不推算起止日。活动栏目下的此类页面
还需有同一网址对应的扫描记录，仍须通过发现项目审核和全部发布条件。

同页列出线下和线上票时，需要可见日程、相邻票档和唯一对应的结构化活动相互印证。
线下常规票价和截止日须取自同一档，并保留早鸟价原文。票档归属有歧义时拦截，
不能用较便宜的线上票或较晚的线上截止日代替线下条件。

40 个名额中常规预留 6 个复查上次已核实、仍可展示的搜索项目，优先近期截止的项目，
跳过固定来源已抓取的页面。只复用网址，重新抓取、提取、审核并执行发布规则。
搜索已命中的网址只占一个名额。单独复查的页面记录在 `rechecks`，不计入搜索召回率，
也不写入长期来源注册表。
搜索和固定来源共用 8 次单跳追踪机会。合作方转载须同时给出项目专属路径与报名语境。
新页面仍须通过发现项目的证据审核。私有报告记录拒绝阶段、链接来源和届次日期。

私有报告记录结果排名，分别按查询组和搜索服务统计各阶段产出。同一网址
归给通过初筛且优先级最高的结果，同分或全部被拒绝时取首次命中。
各服务共享抓取名额，统计值受共同排序影响。抓取及后续阶段按最终网址去重，
单跳追踪页面归入原查询组。提取数统计 AI 补充前的规则提取结果。
未观测与实测为零分开显示。公开清单不包含查询词、搜索结果标题或分组明细。
样本分母和范围见[评测说明](../benchmarks/README.md)。

### 发现项目的跨页取证

当搜索命中的一页缺少课程日期或申请截止日时，扫描器可在带届次的项目主页和
报名说明子页之间追踪一次。可见项目名及年份须与项目目录名一致，报名说明须
通过带项目名称的链接指回主页，主页也须明确指向唯一的报名页。仅接受同源
HTTPS 路径，不含查询参数或锚点，补抓时仅允许末尾斜杠变化的重定向。
两页须分别提取出唯一的教学日期区间和仍开放的申请截止日。发现日期冲突、
其他届次、过期缓存、多轨或多期内容时停止合并。侧栏明确标注的教学日期可用于否决冲突。

同一项目下有多个独立申请方向时，另行检查能否拆分。没有年份的科研学校主页
须列出项目名、开放申请状态和截止月日，并指向唯一的同站申请说明页。说明页
须链接回主页、写明同一项目名与届次，且截止日吻合。仅处理相邻的 2 至 4 个
具名资格小节，每个方向都须有独立的强制到场日期、资格原文和对应的表单入口。
日期汇总与小节不一致或证据缺失时整组停止拆分。仍使用现有单跳预算，不访问表单系统。

每个方向拥有独立的项目和届次标识。只在标题未限定方向且条款明确覆盖所有录取者时
共用资助信息。整页 AI 结果不能填入这些记录。审核时从本轮两份页面重新确认方向，
在原有片段预算内核对原文。申请入口引文须包含该方向的表单名称。通过审核后，
双语详情和归档展示对应的申请说明并链接回官网。私有报告按网址计一次抓取，
各方向的独立结论存入 `tracks`。基准只采纳起止日和截止日均唯一匹配的方向。

本轮搜索直接命中的主页还可从下一级日期、费用、资助、申请资格和 FAQ 页面补全
缺失字段。子页路径、链接文字和子页标题须指向同一用途，且子页须用当届项目名
链接回主页。同一用途有多个目标时停止补全该项，FAQ 也不能代填。FAQ 只读取结构
清晰的问题及各自的回答。项目主页若尚无日期，可临时进入此步骤。只有查到唯一的
教学日期区间、仍开放的一般申请截止日，且主页本身提供申请说明，才保留这条记录。
交通、奖学金和早鸟报名等专用截止日不能作为一般申请截止日。

优先复用本轮已抓到的新鲜发现页。报名说明和其他补充页共享原有 8 次单跳追踪中的
最多 4 次，失败和重试都计入。匹配报名页与项目主页时优先处理复查项目。
复查时若关联页发生临时连接故障、超时或返回 HTTP 408、502、503、504，
且还有预算，可重试一次。响应含 `Retry-After` 时跳过重试。每次请求都重新检查
公网地址与页面路径，不能用上轮证据补缺。多个项目轮流请求补充页。补抓页只用于取证和审核，
不递归抓取，也不增加搜索命中数。

每个补充字段分别保存原文和出处，保留搜索落地网址和真实报名入口。审核在原有
预算内优先保留必需引文，跨页补日期时须同时保留教学日期和截止日两项原文。
申请链接的引文必须来自实际申请说明页。引文缺失、截断或网址错配均不能通过验证。
语义向量只参与文本排序。发布仍须通过硬条件和证据审核，双语详情和归档页按字段
链接回官方证据。

主页没有日期时，可以直接链接独立的日程页和申请页。扫描器先暂存日程，待申请页
链接回同一届项目并确认一般申请截止日和申请入口后再采纳。每次补抓占用一次请求
额度，剩余额度可用于费用和资助页。

单项目独立域名的根路径没有届次时，两页页头必须重复具名项目、主办方和完全一致的
授课日期，指向同一申请表单，且页面之间须有互链。扫描器不访问表单。只有报名说明
明确要求获录取者在指定日期前注册，并能核对该日期时，才将其与一般申请截止日区分。
特定学校学生的豁免与可选住宿套餐分别保留适用条件，分类采用外部参与者不含住宿的普通价格。

对路径中有明确届次的项目，专用网页未能补齐的字段可从唯一且标注明确的同站 PDF
简章中读取。不跟随跳转，最多四页可提取文字的内容，下载上限 4 MiB，解码上限 8 MiB。
首页须明确项目届次，字段原文按实际页码引用到 `#page=N`。已确认文档中的费用或日程
相互矛盾时拦截记录。申请入口仍使用官方网页。

搜索命中的多项目目录最多提供两个同站直达链接，目录正文不参与候选提取。每个详情页
须独立核实名称、届次、授课日期和截止日，再进入常规提取流程。所有线索共用原有的
八次请求预算，其中跨页补证最多使用四次。

私有报告的 `edition_links` 记录网址、页面用途、补入字段和处理结果。请求失败时，
`attempt_errors` 保留异常类型或 HTTP 状态码，重试成功后仍可查看，不记录原始异常消息。扫描清单
分别以 `edition_link_attempts`、`editions_completed` 和 `supplement_fields_added`
统计请求次数、去重后的补全记录数和关联文档补入的字段数。
私有报告的 `provider_contribution` 在审核和发布检查后按渠道统计合格项目届次，
与上一次合格快照对比，区分多渠道共同新增和单渠道独有新增，排除独立复查。
缺少对照快照时新增数为未知。四轮记录连续且前后快照可核对时，审核报告另列
`provider_rotation`。
已通过审核的跨页项目若缺少学科标签，页面可按配置词表从已审核的主页概览中
提取浏览标签，不改写审核字段、扫描记录和 RSS 源数据。

开启搜索发现的完整扫描（含 Windows 定时任务）与手动审计共用
`discovery_benchmark.score_capture`，直接复用本轮记录，不增加请求。
扫描日期、查询轮次、结果数量须一致。从样本的 `as_of` 起，每个项目分别计入
分母至其截止日当天。12 月样本在 2027 年 1 月 3 日有 12 项，1 月 4 日有 10 项，
2 月 1 日有 3 项，2 月 2 日全部到期。`valid_until` 表示当前分母保持不变的
最后一天。跨次比较应使用相同的有效子集。

清单用 `quality.discovery_sample` 统计原有 12 项，用 `quality.discovery_holdout`
单独统计新增的 8 个独立样本。两组均按届次统计搜索、预筛、预算入选、抓取、
提取、审核、发布的命中数与召回率。没有 `selected_urls` 的历史记录不计算预算入选。
实时评测从提取阶段起要求起止日期和
截止日全部匹配。日期匹配且审核拒绝的记录仍计入审核阶段。跟进链接可以补回
搜索未直接命中的项目。历史回放沿用原来的阶段定义及完整样本。私有报告
`reports/YYYY-MM-DD.discovery.json` 保留逐届命中、漏检及届次不符的明细。
样本过期或缺失、记录中断、无搜索结果时只记状态，不填召回率。有实际结果且
未命中才记零。这个正例样本无法衡量准确率或全网召回率。

### 项目边界与扫描日期

登记为 `research_training_provider` 的培训机构在列表与详情提取时共用课程识别条件。
课程卡片需要单一日程和可识别的截止日才能优先抓取。明确标为虚拟课程的标题
优先于页脚的通用线下支持说明。费用提取保留 `4.500 €` 和 `85.50 EUR` 中的分隔符。

搜索发现页包含多个并列项目区块时，只有一个区块明确对应目标项目才取其正文、
申请链接及结构化日期。多个区块都符合时保留为未确定。教学日期排除明确标注的
报名时段。纯数字日/月区间至少有一个日数大于 12 才采用。明确的开放通知结合
截止日及评估日判断。日期冲突或另有暂缓开放说明时不自动转为开放。

Windows 定时任务与手动云端扫描通过 `--scan-date` 向扫描及 AI 校验命令传入
相同的启动日。工作线程沿用该日期。指定日期校验需要同日的健康全扫清单、
候选快照及四份 AI 输出。实际抓取时间和缓存时效仍使用真实时钟。
日后刷新状态时按新的刷新日重新判断。

Perimeter 报名公告同时列出另一项实习。仅当暑校主页返回 403 时，允许用该页
14 天内的缓存核对其直接链接的实时申请公告。机构、开放申请入口、项目、起止和截止日期
均须匹配。保留访问失败状态和原抓取日期。实习工资与时长不能并入暑校。通用 HTTP
缓存策略、审核与发布规则保持不变。

ICTP-SAIFR 目前使用[2027 年活动清单](https://www.ictp-saifr.org/2027-activities/)，
换届时需检查下一年度入口。SISG 按各表对应的标题提取日期。CSHL 按课程编号和年份核对申请表。

### 来源复查与单项目入口

固定来源首轮抓取结束后，连接中断且回退到有效期内缓存的页面可额外复查一次。
等待一秒后，每个主机最多复查一个网址，总数最多 24 个，并发不超过 3。
证书失败、HTTP 拒绝、浏览器渲染、搜索发现和直连收集器均不参与。
仅有效的实时响应或通过条件请求确认缓存仍有效的 304 能恢复新鲜状态。
缓存分别记录复查次数 `source_rechecks` 和恢复次数 `sources_recovered`。

单项目公告可设置 `follow_links: false` 停止自动选链。显式配置的
`evidence_urls` 继续生效，同一网址只抓一次。IBRO、Baltic Earth 等目录保留自动选链。
换届时复查 SAGI、马克斯·普朗克法律史暑期学院、ECSR–CCA–NASP 春校和 ENEOLI 的年度网址。

`registered_call.py` 从登记了项目标识的公告中读取可见的日期、场地、资格与费用条款。
双语表格须能唯一确定开放批次。住宿支持与另行申请的奖学金分开记录。
培训机构的多项目列表只提供入口，单校详情按各自的标签核对。所有记录仍须经过硬规则和发布审核。

已登记的单项目页在常规提取失败后，`research_intake.py` 会核对有导师或课题组指导的研究任务、唯一的项目时间段和学生申请截止日。
已登记申请页的项目可由 `paired_intake.py` 核对同一主机上的两份官方材料，逐字段保留来源网址，分开记录各选项的日期。两条路径均不追加抓取链接。
`registered_schedule.py` 用日历起止标记核对当地简写日期，区分项目申请和录取后注册。
ICTP 项目在资助窗口内优先显示较早的资助截止日。此后重新扫描时可以保留仍开放的普通注册，去掉已经截止的资助。

单页暑研补提取共用来源检查，要求研究任务、项目时段和学生申请截止日都能在原文中定位。
`disclosures.py` 只保留有对应可用展开控件的折叠区域，默认页面读取逻辑保持不变。
项目明确要求参加的闭幕研讨会可用来核对整体结束日期。跨届矛盾、到校要求不明或申请窗口归属不清的记录仍无法发布。
`reu_intake.py` 分开识别主办机构、实际接收高校和学生申请入口。
资格原文超出单段审核长度时，可在原有总预算内拆为两段，保留末尾的语言或到校要求。

当暑研申请页信息不足且已登记补充页面时，`programme_evidence.py` 先核对整组材料，再读取日程、资格和资助条款。
各页必须归属同一个已启用的来源，网址逐个匹配登记的同主机地址，页面相互链接且均未使用过期回退。
每段引文都须能在标注的网址中找到。学生申请与推荐信截止日分开核对，实验室经费不计入个人津贴，有上限或凭证要求的差旅另列条件。

灵活安排的实验室项目须在两处确认最短与最长周数，且允许的访学窗口能容纳最长项目。统一起止日留空。
只有经核实的时长区间才在公开接口和历届记录里增加 `duration_min_days` 与 `duration_max_days`。
原有 `duration_days` 按最短时长参与筛选。

核验已登记的实操课时，页面上可见的课程标签、唯一主标题和相邻日程须与网页标题、
来源名称及提取的课期一致，才能据此填写主办方和地点。差旅补助和注册费减免若取决于
提交的摘要质量，必须保留完整的遴选说明。两项均标为竞争性资助，仍列出常规注册费。
资助条款存在冲突时停止补录。

本科暑研页面须提供可见的申请入口，且网页和正文中的唯一课期与截止日一致。
导师指导的研究任务须与该课期对应。项目注明周数时，核对日历跨度和津贴覆盖的周数。
明确的实验室研究安排和校内住宿可共同证明到场要求。预计提供薪酬或尚未落实的
住宿不能用来认定资助或到场形式。

实操课程逐日核对教学日编号、日期、星期与总课期。住宿日期和订房期限须与上课日期、
申请截止日分开。混合项目保留线上阶段的原文，按必须到场的天数计算现场时长。
若优惠或豁免取决于学生身份、院系或导师条件，资格判断仍以常规费用为准。
ICTS 按可见学校标题和项目正文判定。学校与研讨会合办时须单独确认教学日期。

定时扫描日志输出本轮各渠道的汇总计数。取得连续四轮记录后，增加跨轮去重统计。
缺少历史基线时，新增量保留为未知。十组搜索基准共含 87 个届次。
每组均按仍在申请期内的样本计算，已经试抓的区域回归集与全新的留出集分开报告。

手动运行 `paired_search` 时，两家搜索渠道使用同一轮查询，合计最多 24 次请求。
定时扫描不会触发这项实验。[离线回放](../benchmarks/README.md#paired-search-comparison)
只输出汇总计数。搜索命中不能作为项目通过发布审核的依据。

80 个查询位置中有 21 个配置了两种措辞。只有一个渠道可用时每四轮成功扫描切换
一次，两个渠道可用时每八轮切换一次。每轮请求预算保持不变。内部报告记录查询
组合和当轮用词。离线回放只对比同一渠道、同一组合的成功请求，包含返回零条的
请求。可传入回放最后一天的公开目录，区分目录已有的项目和两边都没找到的项目。
单独离线对照可运行
`python -m research_school_radar.paired_search --wordings logs/recall-phase/wordings.json --day 2026-12-27 --depth 5`。
私有 JSON 数组中每项含渠道 `provider`、查询语句 `old` 和 `new`、带排名的结果
`old_hits` 和 `new_hits`、布尔值 `old_failed` 和 `new_failed`。一侧请求失败时
整对排除，真实空结果仍计入。汇总时对跨渠道命中的同一届项目去重。

独立核验过的链接可在 `config/queries.yaml` 中设置有期限的 `recheck_windows`。
上一轮已核实的项目优先。搜索已返回的链接按正常顺序参与排名。
其余链接共用 40 页预算里的常规复查位和可用的机动名额，重新校验网址、抓取正文并审核证据。
窗口日期只控制何时复查，不能用作申请截止日。窗口结束后未核实的链接自动退出。

`school_directory` 从带结构化日期和明确申请条款的学校目录中，按截止日由近到远跟进最多 15 个同站详情页。
标题、国家、课程起止日和申请截止日须一致，详情页还须链接回共同条款及同一申请入口。
正文日期必须与机器时间戳相符。城市取自目录卡片，课程内容来自学校详情，收费及资助限制引用共同申请页。
CIMPA 免注册费，差旅资助有资格限制，可能只覆盖部分费用。
外部与本地组织者须有明确的角色和对应单位才会成组提取。标题和项目概览已提供
明确主题证据时，单节讲义的标题不会覆盖该分类。审核仍可读取完整官方页面。

固定批次暑研项目保留完整的在读、年龄和国籍要求。住宿与研究地点须有同校
证据才能据此确认线下形式。餐卡不代表包餐。高校 REU 公告有唯一、可见且明确
用于申请的 NSF ETAP 项目链接时，优先链接至对应项目。即便单个奖学金可全额
覆盖费用，限额资助仍属竞争资助。以摘要申请的暑校须明确说明摘要与录取的关系。
授课、住宿和录取后论文提交的时间分别处理。

### 搜索与申请证据

标题明确标注申请结束、面向教师征集项目或申请日期已过时，搜索结果后排候补。
搜索摘要不能作为截止日期证据。抓取最多使用 3 个并发线程，同一初始主机及其 www 别名串行访问。
不同线程沿用同一评估日期，结果按原有排名返回。

`complete_editions` 最后使用跨页共用的 4 次请求中的剩余额度，
核对注明届次的公告与项目主页或校方公开表单。项目名、日程、申请入口和条款必须一致。
表单未写年份时，另须核对公开元数据和必交材料清单。系统不提交表单。
核验失败或条款冲突会阻止公告发布。最终审核仍须引用实际申请页的原文。

导师指导的科研项目可在原有 3 个网页片段内保留分配项目、指派导师和承办办公室的证据。
所有引文都须出现在实际抓取的正文。仅有校址无法判定线下授课。
住宿制学校须核对教学时间、费用所含住宿和当地参与活动。
早晚两档注册价格保留各自截止日期，按较高金额判断是否符合费用标准。
竞争性资助不会冲抵标价。

固定来源的项目页、申请页和场地说明共用可见正文过滤逻辑，去掉隐藏或已划去的内容。
合并证据前核对届次和申请链接的双向关联。独立场地页中的授课地址
在原有审核预算内保留自己的引文和网址。科研实操培训须有明确的线下教学日期、
实践课程、有效申请表和一致的场地信息。通用搜索不扩大到所有教程。
CESM 每年需核对当届后勤页网址。

付款说明同时出现货币代码与美元符号时，保留原币种。注册费包含食宿属于参会者支出。
认定资助需要独立的支持条款。所有人减免学费也不意味着人人可得限定名额的差旅补助。

### 全量扫描诊断

HTML 采集器在写入新缓存、为 304 响应续期或返回旧内容前检查访问验证页。
使用旧缓存仍算实时访问失败。私有审核报告按来源统计连续观测到的全量扫描日，
分别记录实时失败、有旧缓存回退、无回退，以及访问成功但零提取。
同日只取最后一次结果，状态刷新不增加天数。带日期的旧快照只能确认一天。
原有按运行次数触发的告警及发布门槛保持不变。

私有报告按最近的失败原因分组，分列上次成功日期、连续失败次数和可确认的失败天数。
零产出补搜只面向本轮实时访问成功的来源。固定目录中的网页加载失败后，
本轮的搜索、复查、详情和申请补证不会再次直接请求该网址。
同站其他路径或不同届次的查询参数仍可正常使用。

搜索流程保留每次请求和跳转记录，同一最终网址只提取一次。
无扩展名路径与 HTML 别名须在本轮有实时抓取的固定来源、唯一归属记录，
且项目名与 HTML 完全相同才能合并。存在查询参数或片段时不按扩展名合并。
私有报告分别记录抓取后确认的已知页面 `known_after_fetch` 和固定源不可用的页面
`registry_unavailable`，两者都不贡献搜索新增发布数。

### 当届项目网站上的报名说明

学会公告明确列出当届网站时，先核对可见网址、链接目标、学会名、校名和年份。
当届网站的授课日期与城市必须一致，且只有一个同站报名路径。
报名说明须链接回该站首页，并核实开放时间、申请截止、会员与非会员价格和缴费期限。
按非会员价判断费用档位。两次访问共用原有预算，最终审核必须引用三个页面的原文。
该路径只链接至报名说明，不访问提交表单。缺页、收费冲突或预算耗尽均不放行。

住宿制课程的报销条件与费用引文一起保留。旧记录只在资助范围中列明差旅自付时，
这条说明也可限制资助范围，不能据此新增资助。

官网写明参与者自费的条款存入证据。免参加费的课程仅建议另找资助时，资助范围留空，
AI 给出的外部资助线索不能覆盖明确的自付条款。付费课程依据对应价格的原文把食宿标为
`included`（已含）或 `included_except_weekends`（周末除外），两者均不计为资助。
学校结束后有可选会议时，主题分类使用教学目标或课程内容。

来源健康记录中的 `linked_failure_reasons` 保留详情请求失败的分类计数，即使同一个
列表仍然有其他项目产出。只记录原因与次数，下次没有失败时清除。

### 对照搜索命中与目录收录

离线运行 `python -m research_school_radar.discovery_coverage`。用 `--capture`
指定私有发现报告，`--manifest` 指定对应全量扫描清单，`--directory` 指定同次生成的
`api/opportunities.json`。可用 `--previous` 提供上一版公开数据。工具校验日期、查询轮次和
结果数。同日多次生成的公开数据仅靠日期无法区分，保存时要与扫描文件配对。

参考项目须在基准有效期内，并与开放记录的官方链接或别名、开始日、结束日和申请截止日一致。
同一参考项目匹配多个届次 ID 时单列为歧义。申请页没有获得抓取预算，项目仍可能从别的路径
收录。目录新增不直接归功于搜索。私有发现报告在请求失败时记录可用的原因分类，不追加抓取。

### 搜索预算与新增届次

每轮最多抓取 40 页，常规预留 6 页用于已核验项目或限时复查。6 个常规名额都被不同的
已核验网址占用时，可从空位、弱相关或已延后页面中调出至多 2 个机动名额，优先给其他
已核验网址。清单的 `flex_rechecks` 记录实际使用量。窗口期内的复查链接和已核验网址
不会因近期未通过提取而降序。搜索同时命中复查页时只占
一个名额，并保留跨页证据补全优先级。扫描清单用 `search_recheck_overlap` 和
`search_outside_reserve` 区分重叠命中与复查名额之外的搜索页。

先按原规则分配查询和站点名额，保留未受影响的入选页。明确的转载公告，以及近期成功访问、
标题未变且没有提取结果、未通过硬条件或有证据支持审核拒绝的页面，可将名额让给新的具名项目。
替补条件相当时优先考虑高校科研训练项目。只有弱摘要或辅助页候补时，保留原页面。

私有报告最多保留四轮且不超过七天的文档和标题哈希。预算跳过不延长有效期。截止日进入
未来七天内时取消延后。请求失败不会触发历史降序。私有报告缺失或与扫描清单不符时停用本轮历史。

`search_eligible_editions` 统计搜索触达且通过审核的不同项目届次。
`search_new_editions` 和 `search_known_editions` 以紧邻的上轮获准展示记录为基准。
缺失值表示无法判定。同日比较需有经过审核的快照和轮次连续的健康全量扫描。
这些数据只能反映与上一轮相比的变化，不能证明项目首次出现，也不能单独说明排序调整的因果效果。

若需计入手工收录项目，请用上面的 `discovery_coverage` 工具对比两次完整公开目录。
`search_inventory` 覆盖全部开放记录，不限于基准样本。工具按届次 ID 核对搜索发布结果，
旧报告须能按官方文档和日期唯一匹配。届次 ID 改变时，项目或官方文档与日期组合能唯一对应
也算已有记录。歧义项和无法匹配的结果单列。仅由复查触达的页面不算搜索贡献。
能引向后续文档的入口页，即使自身未提取出记录，也不因这次历史结果降序。

### Brave 额度耗尽时的定时扫描

仅当 Brave 返回 HTTP 402 且明确给出 `USAGE_LIMIT_EXCEEDED` 或 `CREDIT_EXHAUSTED` 时，预检返回退出码 42。Auto 先确认三份正式快照齐全、最近一次正式扫描健康且日期有效、候选快照结构合格。其他错误、缺少凭据或手动 Full 仍要求 Brave 预检通过。

Auto 向常规扫描和验证命令传入 `--brave-quota`，仅在本次扫描中停用 Brave。已配置的 Serper 沿用原有发现预算。缺少 Serper 密钥时不发起新搜索，保留当前查询轮次。两种情况下均采集固定来源、跟踪官网直链，并按原有预算复查已经验证或处于限时复查窗口的网址。复查只沿用网址，每条记录都要重新取证、提取和审核。

正式清单保留固定来源扫描标识 `mode: full`，记录 `ai.brave_preflight` 为 `quota_exhausted`，同域搜索标记为停用。验证器确认预检后 Brave 请求数为零，脚本另行检查站点清单与正式清单一致，并在允许构建产物的模式下检查站点完整性。日期、覆盖率、证据、AI、翻译和保留率检查全部保留。失败时恢复生成文件，包括 Windows 复制后大小和修改时间恰好未变的文件。

Auto 先同步待推送的 Git 提交，再根据最近的健康正式清单判断是否需要补跑。若已覆盖计划日，只刷新状态。额度受限时，严格的 DeepSeek 预检通过后、启动付费采集前，脚本创建 `logs/brave-quota-YYYY-MM-DD.started`。同日自动重试不会重复付费。次日仍可补跑，并重新预检 Brave。

独立的 `quota_audit` 命令将隔离搜索轮次、报告和预览保存在 `logs/quota-audit/`。其当日尝试标记也能防止重复执行，`published: false` 的隔离结果不能代替正式扫描。可用 `discovery_coverage` 对同日的隔离清单与预览做离线对照。

同域补查优先使用官网链接。失败的网页请求也计入 60 次总预算。缺少有效原始页、
已无可用页面名额的项目不再分配搜索。每个合格项目先分配一次查询，再分配第二次。
`follow_up.max_total_search_queries` 默认值为 8，仅限制同域补查。多个项目共享同一查询
或搜索目标且无法确认归属时跳过，不跨项目引用证据。

采集期间，搜索渠道返回 HTTP 401、402、403 或 429 时，停止本轮对该渠道的剩余请求，
包括后续官网定位和同域补查。保留此前成功的结果及另一渠道原有的查询安排。临时错误
计为失败。新一轮独立尝试。清单的 `ai.search_usage` 只保存实际请求、失败、跳过等汇总数。
私有报告将成功但无结果、请求失败和未发出分开统计。健康检查不计入搜索请求。

发现报告按重定向后的网址保存未提取原因 `extraction_skip`。带时区的活动起止标签须成对、
时区相同且与课程届次一致。实地教学与校内准备课分列时保留完整课表证据。完整时长或
总费用未确认的此类项目不公开。

### 官网公告与申请页的关联

如果搜索发现的公告明确写出主办方，并将申请人引向外站，`recovered_calls` 可以关联
已抓取的申请页。它沿用现有抓取预算。两份页面均须有效，标题和网址指向唯一的同一届次，
并列出相同的公告机构域名邮箱。授课日期、截止日期、资格和收费须一致。公告中须有
唯一明确的申请页链接，目标页面须有唯一申请操作。关联仅更新申请网址。审核需要同时
引用两页原文。成功关联后计入 `recovered_applications_linked`，同一届只统计一次。
外站不会因此加入可信来源。

官网将学生优惠价和其他参与者的通用价分列时，两档金额和适用对象分别展示，费用门槛
按通用价判断。两档有缺失或冲突时保留待核。课程名称中的机构缩写须与明确的主办声明
一致，不能从场地或申请平台推断主办方。

带期号的通讯、招聘平台转载和田野学校链接目录可延后抓取。同一缩写、季节和年份的学校
若在对应机构域名找到唯一有效公告，可优先于同名转载。这些规则只影响抓取顺序。
若仅开幕报告直播，且明确所有课堂均需到场、没有其他远程选项，则按线下授课处理。
重复收费说明中的金额须一致，完整费用依据与学分说明分开保留。

带届次的学校专题页可以明确指向所属大学的课程目录。`university_call` 使用共享链接预算，
核验大学域名、可见申请入口、指回本届的链接、课程标题、城市、授课日期、截止日期、
学费和提交说明。仅明确限定取消报名的日期区间可从授课日期中排除。入口核验失败时
拦截记录。只保存稳定的报名说明网址，不访问或保存带会话标识的学生门户链接。
受理申请的机构、经两页印证的课程协调人和主办方分别记录。

博士生学校的当地组织者须保留原文中的角色，不能仅凭赞助、授课或提供场地认定主办方。
审核与详情页使用相同的授课形式说明。角色引文必须在预算内保留，并指向原始网页。
提供食宿、参加者自付差旅和限定人群的差旅补助可以同时成立。限额费用减免保留普通价格，
仍归为竞争性资助。两类项目均须通过原有的自动发现审核。

### 固定来源的报名证据

对于以正文、开始日期和周数、数字日期描述的导师制科研项目，交叉核实重复字段、
星期和申请入口。仅公布开课日和时长时，结束日期留空。只有日数超过 12 且起止
星期均吻合，才在这条记录内用美国月日顺序解读数字日期。分开核对学生申请和
导师征集。没有线下参与证据时，网页其他位置出现的校址不能作为发布依据。

内嵌报名表须检查提交控件和提交地址。特定学生群体的免费条款与一般费用分开，
合作院校减免与无条件资助分开。学科取自报名表之前的课程内容，审核摘录保留
完整的主办方署名。单独的津贴证据不能推断另有餐食、住宿或差旅支持。

健康且没有产出、页面有未来日程的来源在内部清单保留原有的
`yield_signal=future_dates`，新增 `future_call_signal`，区分日期待核、
有申请入口、等待公告、明确已过截止日和缺少截止证据。这些标记不参与准入或
来源健康判断。多个页面均有未来日期或证据冲突时转入核查，不能跨项目拼接截止日。

学生申请窗口的多次表述须一致。优先评审日期保留其性质和后续补投条件。
核验三页联合申请时，固定来源的项目页、招生页、项目说明页须相互链接。
申请和推荐信的截止时间、常见问题、项目届次和到校要求须互相印证。
审核固定单项目时，可引用报名按钮的可见文字和页面中对应的安全 HTTPS 网址。

研究津贴按周金额与公布总额交叉核对。中英文均区分完成后发放的津贴、
可能含住宿或差旅的总报酬、需另行申请的经费和仅限参会的差旅补助。

### 固定来源的跨页证据与日期核验

现有 1,017 个启用来源。对 BMCC 这类已登记的本科科研项目，只有校区地点唯一、
研究日期一致、明确安排住宿且有往返交通证据，才可据此推断线下参与。安排住宿
不能推断为住宿免费。NSF 申请链接须能唯一对应当前届次。

对有导师指导的暑期科研项目，核对已登记申请页与常见问题页的可见链接、页面用途、
机构和届次。申请截止时间省略年份时，需在两段各自标明届次的说明里核对星期、
日期、时间和时区。工作资格、薪酬等字段各自保留证据网址。要求同时提交两份申请时，
保留说明两个步骤的官方入口。推荐信可以晚交，不延长学生申请期。

课程通知中的线上预备活动与正式教学分开计算。仅特定人群免学费时保留普通费率，
注册免费时仍计入强制餐费。对于搜索发现的住宿承诺，住宿起止日期与教学日程一致、
晚数可核实时，才记录相应时段的住宿资助。

预告将公布录取结果的语句不能单独证明报名结束。已过截止日和明确关闭的公告
仍优先处理。日程表的列标题不能用作举办地点。对已登记且分线下和远程两个
通道的申请表，须核对日期、标题、实体场地、选项和资格，保留住宿与差旅的
原始限制。未核实的表单不能作为确认线下参与的依据。

同一页有多期科研项目时，先按标题找到对应的展开区域，再提取该期的截止日、
津贴和起止时间。已登记的来源还可核对大学总页、当期项目页与申请说明，确保
年份和开放期次一致。推荐信截止日、优先审理日、取消登记截止日分别处理。

有明细的项目总价须与同届、同币种的各项费用相加结果一致。仅凭申请费不能
确定学费。总价矛盾或缺少可用汇率的含税标价不能进入费用未说明的普通目录。
合作院校减免、差旅上限和分期津贴须保留适用条件。

经济学暑校总页只登记一个当届详情页，须核对唯一
开放链接、日期、回链、地点、报名表和多处截止日。字段均取自当届详情页。
部分奖学金须核对原价、减免金额和获选者应付余额。目录费用上限按常规价格判断。

弹性研究项目的介绍页、申请说明和常见问题页须相互链接。申请公告与常见
问题中的截止日期须一致，并核实到场要求、导师指导的研究课题及申请入口。
时长说明和津贴说明中列出的周数须一致。公开数据保留最短和最长时长，
不推算精确起止日。两页注明的提交时间和时区须一致，并检查正文外的关闭公告。
缺页、过期缓存和证据冲突均会阻止跨页合并。

展示摘要可以综合多个段落。审核引用摘要时，只保留该字段对应的新鲜页面中
可连续匹配的原文，去除为展示添加的省略号，并跳过无法验证的摘要。

单页项目分别核实授课日程、申请窗口和早鸟优惠。单课总价包含必缴申请费。
线上开放日不决定授课形式，涉及线上教学且线下比例不明的课程继续保留待核。
驻校科研项目须确认所属届次及导师指导，纯数字日期须能明确区分月和日。
福利总估值不能当作现金津贴，住宿信息也不足以单独证明教学地点。

暑期科研项目按同一届次和所属章节核实科研任务、导师、到场和资助条件。
有星期或周数时须与日程一致。只写月日的截止日期，须有明确年份且正在
受理的同届申请说明才能补全年份。不得借用其他申请的截止日或覆盖冲突日期。
课程区分线下教学与线上预习，必缴食宿费与学费、资助分开记录。
较长的资格条款经同一份新鲜注册页原文验证后，可拆为两段限长审核引文。

内部来源诊断中，访问成功、未使用过期缓存、未提取到记录且有
`application_signal` 的来源会得到 `application_hint`。分别标记学生申请截止日
（`student_deadline`）、申请入口（`application_route`）、尚未开放（`pending_call`）、
已关闭（`closed_call`）、只有关键词（`keywords_only`）和待核（`check_call`）。
多页命中或日期冲突留待核对。这些提示仅用于安排排查顺序，不能作为发布时的
截止日期、申请资格或资助证据。

表单按钮在截止后仍可能存在。内部提示按公开注册窗口判断是否过期，预计开放
时间只用于安排复查。实际截止日须由学生提交说明或有明确名称的申请窗口佐证。
推荐信提交、录取轮次、尾款支付和结果通知各自处理。

固定来源的科研项目由 `placement_calendar.py` 核对项目日历和申请窗口。
`linked_placement.py` 和 `placement_faq.py` 只使用预先配置的申请指南、项目及
资助说明页。折叠回答必须有唯一且可见的对应按钮。审核材料可保留最多四段
逐一验证的资格原文。地点与到场方式共用同一句证据时只占一个引文位置。

课程日程表可佐证线下授课日期和费用说明。按普通收费判断目录准入，学生优惠
另列，冲抵总额的预付款只计一次。各期价格不同或不同站点需要分开申请时，
`session_options.py` 保留每档真实日程供复查。条件未厘清的项目不进入公开
目录和订阅源。

对于已登记的校园课程，`course_sheet.py` 核对课程日期、申请截止、授课场地、
入学要求和两处收费说明。强制材料费计入总额。另有远程选项时，必须在校址
旁找到明确的独立说明。审核材料和双语详情页保留两段原文。独立的往届主办
历史可以包含早年年份。若另有名额分配说明，自动录取与评选名额之和必须与
总额一致，并保留原文。年份冲突、额满截止或额外收费不清的课程留待核查。
不同院系的独立项目即便同名同期，也应
配置不同的 `programme_key`。已过的申请截止日优先于过时的开放预告。

### 衡量来源变更带来的实际产出

```powershell
python -m research_school_radar.source_impact --previous logs/baseline.json --output logs/impact.json
```

基线可用保存的全量扫描清单，也可用 `--previous-commit` 指定其完整 Git 提交 ID。
两者均省略时只报告单次扫描。默认读取最新清单及启用的来源。状态刷新会回溯
至对应全量扫描。延期来源不重复计入上次产出，`registry.not_in_scan` 表示仍
待扫描的来源数。

对比时优先按稳定来源 ID 匹配，分别统计新增、保留、移除来源、搜索发现及
未归属的变化。`public_open_records` 包含扫描当日开放的复查记录。
`fresh_public_open_records` 还要求该来源本次抓取健康。两项都不能证明
网站已部署，也不能替代用独立清单测量的召回率。

Windows 定时任务发现分支错误或本地版本与已知 `origin/main` 不一致时会
返回失败。推送新全量快照后，任务以扫描前的提交为基线，写入
`logs/source-impact-YYYY-MM-DD-SHA.json`。12 位提交 ID 用于区分同日多次扫描，
包括恢复联网后补推的快照。报告出错只记录警告，避免重复扫描。
