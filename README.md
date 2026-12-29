# Summa

[![Tests](https://github.com/lione12138/summer-school-radar/actions/workflows/tests.yml/badge.svg)](https://github.com/lione12138/summer-school-radar/actions/workflows/tests.yml)
[![License: AGPL v3](https://img.shields.io/badge/Code-AGPL--3.0-blue.svg)](LICENSE)
[![Data: CC BY 4.0](https://img.shields.io/badge/Data-CC%20BY%204.0-green.svg)](#license--reuse)

An open-source, discipline-agnostic scanner for high-quality research training opportunities — summer schools, winter schools, training schools, field schools, short courses, and structured summer research cohorts. Subject area is never an eligibility gate.

It is a fixed trusted-source scanner with rule-based extraction and transparent per-field evidence — not a fully automatic all-web radar. It scans a curated registry of trusted academic sources and extracts deadline / funding / fee / duration evidence together with the supporting text. Unresolved records remain available for maintainer audit; the public site is fail-closed on deadline, duration, mode, title, and link safety. Financial accessibility controls recommendation status, while a narrowly defined ordinary directory can list a current official programme without making a funding claim.

Announced calls with verified future opening dates appear separately under **Opening soon**. Research-school and summer-research filters keep the two formats distinct; ordinary internships and semester programmes are excluded.

[**Summa**](https://summamap.com/) · [English](https://summamap.com/en/) · [简体中文](https://summamap.com/zh/)

**Public APIs** · [editions/opportunities](https://summamap.com/api/opportunities.json) · [programme catalogue](https://summamap.com/api/programmes.json)

`opportunities.json` contains both current public opportunities and archived
public editions. Filter on `application_status` and `directory_tier`; do not
assume every record is currently open.

[Technical README](docs/TECHNICAL.md) | [中文技术说明](docs/TECHNICAL.zh-CN.md) | [License & reuse](#license--reuse)

## Abstract

Summa combines a conservative fixed-source crawler, rule-based field extraction,
and transparent evidence preservation to track research training opportunities.
The public qualification logic remains deterministic: deadlines, duration,
funding, fee, and mode are extracted and filtered by explicit rules. Topic
keywords are descriptive browsing facets, not qualification conditions.
To improve recall, the project now also includes an optional semantic analysis
layer using `BAAI/bge-m3` embeddings. This embedding layer ranks scanned page
chunks for human review and helps surface relevant application, fee, funding,
eligibility, and deadline context that string matching may miss.

The semantic and DeepSeek layers are advisory and evidence-gated; they are not
the source of truth for qualification, ranking, RSS inclusion, or public
recommendation status. Future work may add field-specific research-training
ontologies for specialized domains, but public output should remain auditable
through official-source evidence and deterministic validation.

After field completion, a separate whole-record DeepSeek audit checks organizer
roles, locations, dates/status, fees/funding, eligibility, summaries, topics,
and multi-session consistency. Model-generated rejections require official
evidence IDs, while deterministic contradictions can fail closed independently.
Rejected editions stay out of public recommendations, including RSS and Markdown.
Scanner fields remain isolated from advisory edits. The public API exposes the
specific `funding_tier` alongside its broader `directory_tier`.

## Latest Scan Results

Date-sensitive results belong on the [live Summa site](https://summamap.com/), which is rebuilt daily. The repository README deliberately does not duplicate a snapshot that can become stale between scans.

## Upcoming Research Training Opportunities

The website combines scanner results with records verified by maintainers. The homepage highlights funded calls first, followed by opportunities with competitive awards. [Explore all opportunities](https://summamap.com/en/explore.html) to compare all five categories or sort by deadline. Check the conditions on each official page before applying.

- **[Funded recommendations](https://summamap.com/feed-funded.xml)** cover programmes with specific support for admitted participants. A salary or accommodation benefit may leave other costs to the applicant.
- **[Competitive funding](https://summamap.com/feed-competitive.xml)** covers support subject to selection or further eligibility. The published price is the cost before the award.
- **Low-fee and free programmes** have a confirmed fee up to about EUR 400. Free registration alone says nothing about travel or accommodation.
- **Officially verified self-funded schools**: open programmes whose official dates, location and fee are clear, shown separately and never described as funded recommendations. The directory excludes very high total or daily fees.
- **More official programmes**: open official programmes that pass every hard safety and format rule but have no confirmed fee or funding evidence. They are ordinary directory entries, not affordability recommendations, and known expensive courses cannot enter through this tier.
- **Recurring programme library**: verified closed calls grouped into durable programmes, while every edition keeps its own dates, status, fee/funding evidence, official link, and permanent Summa detail page; excluded from open-opportunity counts and RSS.
- **Internal review records**: records with an uncertain deadline or mode, unsafe title/link, excessive known fee, or another failed public condition. They remain in build/repository audit artifacts but are not deployed to GitHub Pages.
- **Sources & Coverage**: the configured trusted source registry, including disabled sources and notes.

Use the filters to narrow results by country, study stage, deadline month, support type and subject. Only explicitly tagged options are matched. Bookmark the filtered URL or subscribe to the [main RSS channel](https://summamap.com/feed.xml) or one of the two funding channels above. Known deadlines include Google Calendar, Outlook and downloadable calendar links. History search covers retained closed editions and displays 15 results at a time.

[Saved](https://summamap.com/en/saved.html) keeps your shortlist and searches in this browser. Compare two to four programmes, check new matches on your next visit, or export application dates and optional alarms to your calendar. To move your list, export a backup or create a transfer link. Keep it private because it includes your selected items and searches. No account or email is needed.

**Moving your saved list to summamap.com**

Each domain has separate browser storage. Before the old site starts redirecting, open **Saved → Transfer → Download backup** there. On the new site, [import the JSON backup](https://summamap.com/en/saved.html#transfer), review your items and select **Merge into this browser**. Keep the backup private.

Browse [past editions](https://summamap.com/en/library.html) separately. Directory, archive and source pages support normal page links without JavaScript. Interactive search and saving require JavaScript.

English and Simplified Chinese have crawlable, single-language URL trees under `/en/` and `/zh/`, with reciprocal `hreflang` links. The root `/` opens the English highlights page. Use the upper-right 中文 or EN link to switch languages on the current page. Topic landing pages are generated only when at least two distinct programmes match a maintained theme, avoiding empty or one-record SEO pages.

```text
site/CNAME
site/index.html
site/en/index.html
site/zh/index.html
site/en/explore.html
site/en/library.html
site/en/saved.html
site/api/directory.json
site/api/search.json
site/api/opportunities.json
site/api/programmes.json
site/programmes/*.html
site/topics/*.html
site/sources.html
site/sources.json
site/feed.xml
site/sitemap.xml
site/semantic_chunks.json
site/ai_extractions.json
reports/YYYY-MM-DD.md
reports/YYYY-MM-DD.semantic.json
reports/YYYY-MM-DD.ai.json
```

## Funded and Low-Fee Eligibility

An opportunity must satisfy all hard conditions:

| Condition | Requirement |
|---|---|
| Deadline | Application is still open or deadline has not passed |
| Duration | At least 4 days |
| Financial access | Explicit support for admitted participants or a confirmed fee up to approximately EUR 400. Competitive awards have a separate category. |
| Mode | In-person or substantially on-site, not online-only |
| Research scope | Any academic discipline, provided the programme is genuine short-form research training rather than an excluded degree, admissions, conference-workshop, tourism, or generic study-abroad offer |

Failed public-safety records are never rendered as current opportunities. A programme that passes the date, duration, in-person, title, and link gates may appear either in the explicitly labelled self-funded directory when its fee is known and within the directory caps, or in “More official programmes” when its fee/funding is unstated. Neither tier is promoted to a funded recommendation.

Foreign-currency fees are converted with configurable fixed reference rates so the default workflow remains free and API-key-free. The rates are deliberately conservative, not real-time. Unknown currencies or ambiguous fees remain near-matches.

The radar targets seasonal schools and short courses — summer schools, winter schools, spring/autumn schools, training schools, doctoral schools, field schools, research schools, and short/advanced courses. `Training school` is included because many research networks use it for the same kind of short, intensive programme as a summer school. Generic conference workshops are not included.

## Why Not Another Summer School List?

Most summer school lists are plain link collections. This project is different:

- trusted source registry instead of random web crawling
- one `config/sources.yaml` registry for both page sources and structured direct collectors
- structured extraction for deadline, funding, duration, mode, eligibility, and location
- automatic, explicitly labelled multi-session schedules, so an outer programme window is never presented as one continuous course
- hard filters with visible failed conditions
- static public website plus Markdown and JSON outputs
- residential-network collection on Monday/Wednesday/Friday, daily deadline-status refreshes, and one GitHub Actions writer for GitHub Pages
- separate source-scan and deadline-refresh dates, with a public warning when the full scan is more than four days old
- source coverage transparency through a generated Sources & Coverage page, including last success and consecutive failures

Full scans must attempt at least one configured source and reach 70% success
across page sources and direct collectors before replacing the last-known-good
snapshot. Schema-v2 candidate snapshots must keep non-empty display/scanner
records and at least 35% of a sufficiently large previous scanner set unless a
maintainer explicitly approves a large drop. Requests use `ETag` / `Last-Modified`; a transient
request failure, rate limit, or server error can reuse a cached response no more
than 14 days old. Stable `identity_key` values keep structured editions distinct,
validated HTTP(S) links protect generated output, and generated text files use
atomic replacement so a temporary Windows file lock does not corrupt a build.

## Doctoral Schools Scope

The radar may include short-term doctoral schools or PhD schools when they are seasonal research training opportunities, such as a one-week or two-week thematic training school for doctoral researchers.

It does **not** target PhD admissions, PhD positions, full-time doctoral degree programmes, or ordinary graduate school enrollment.

## Quick Start

```powershell
git clone https://github.com/lione12138/summer-school-radar.git
cd summer-school-radar
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m research_school_radar.cli scan --offline-sample
```

The sample keeps its output separate from production scans. Open either file to check the result.

- `logs/offline-sample/site/index.html`
- `logs/offline-sample/reports/YYYY-MM-DD.md`

Run a real fixed-source scan:

```powershell
python -m research_school_radar.cli scan
```

HTTP source pages are conditionally cached under ignored `data/http_cache/`.
When a source returns `ETag` or `Last-Modified`, later scans send
`If-None-Match` / `If-Modified-Since` and reuse the cached body on `304 Not
Modified`. Use `--refresh-http-cache` to force a fresh download.

## Optional semantic ranking

The default pipeline remains rule-based, lightweight, and API-key-free:

```powershell
pip install -e ".[dev]"
python -m research_school_radar.cli scan --offline-sample
python -m research_school_radar.cli scan
```

Optional semantic chunk ranking can write a sidecar with the most relevant text
snippets from scanned pages. It does not change extraction, hard filters,
ranking, report tables, RSS, or public qualification status. It uses
`BAAI/bge-m3` via `sentence-transformers`. Semantic ranking is
cached under `data/ai_cache/` by page URL, page text hash, embedding model,
query, and chunking config. Ranking is applied before the output page limit, and
a per-source cap keeps one large site from dominating the review sidecar.

```powershell
pip install -e ".[dev,semantic]"
python -m research_school_radar.cli scan --enable-semantic
```

Semantic sidecar output goes to `site/semantic_chunks.json` and
`reports/YYYY-MM-DD.semantic.json`.

LLM extraction is optional. It reads semantic chunks and asks DeepSeek for
structured, cited evidence. The DeepSeek API uses the OpenAI-compatible
`/chat/completions` endpoint, default model `deepseek-v4-flash`, `thinking`
disabled, and JSON object mode.

It always writes auditable sidecar JSON. During an AI-enabled site build,
evidence-validated values may fill unresolved fields in a copy of an existing
candidate before the same rule-based hard filters are run again. Explicitly
classified new opportunity/application pages may also become homepage leads.
The scanner's stored candidates, Markdown reports, and RSS remain unchanged.
Remote API keys must be supplied by the user. The project does not create API
keys automatically or store real keys in configuration files.

The LLM prompt is evidence-first: the scanner converts semantic chunks into
short numbered snippets such as `E1`, `E2`, and `E3`. The model is asked to cite
only `evidence_ids`; it should not invent or return free-form `evidence_text`.
The sidecar resolves those IDs back to short snippet text for review. This keeps
AI output auditable while avoiding full raw page dumps in public files.

```powershell
pip install -e ".[dev,semantic,llm]"
$env:DEEPSEEK_API_KEY = "sk-..."
python -m research_school_radar.cli scan --enable-semantic --enable-llm-extraction
```

### Build-time Chinese translation

The public site has two translation layers:

- Interface text, status labels, dates, modes, funding types, and topic names
  use committed deterministic translations.
- Opportunity titles, summaries, eligibility, recommendation reasons, risk
  notes, and source-registry notes are translated during the static-site build.

Build-time translation is enabled under `translation` in `config/ai.yaml`. It
never calls an API from the visitor's browser. New or changed English content
is hashed and translated once; unchanged content is loaded from the ignored
`data/translation_cache/` directory. The build writes counts and non-sensitive
warnings to `site/translation-status.json`.

Set the key in the environment or in a local ignored `.env` file. A normal scan
then fills missing cached translations even when semantic ranking and LLM
extraction are disabled:

```powershell
$env:DEEPSEEK_API_KEY = "sk-..."
python -m research_school_radar.cli scan
```

For the scheduled local scan task, the local file is simpler and remains available
to new processes:

```powershell
Copy-Item .env.example .env
# Edit .env and set DEEPSEEK_API_KEY without quotes.
python -m research_school_radar.cli scan
```

Without the key, builds remain deterministic and reuse existing translations,
but newly discovered prose falls back to the English source text until a later
build can translate it. The API response must preserve URLs, ISO dates, and
currency amounts or it is rejected. A localization audit also fails the build
when newly added headings, buttons, filters, table headers, or other interface
text lack a Chinese translation contract.

### Using DeepSeek as LLM provider

DeepSeek is the recommended first remote API trial because `deepseek-v4-flash`
is low-cost, supports OpenAI-compatible chat completions, supports JSON output,
and supports disabling thinking mode. Create a DeepSeek API key manually, then
set it locally:

```powershell
$env:LLM_PROVIDER = "deepseek"
$env:DEEPSEEK_API_KEY = "sk-..."
```

Optional explicit settings:

```powershell
$env:LLM_BASE_URL = "https://api.deepseek.com"
$env:LLM_MODEL = "deepseek-v4-flash"
```

Then run:

```powershell
python -m research_school_radar.ai_healthcheck --provider deepseek
python -m research_school_radar.cli scan --enable-semantic --enable-llm-extraction --refresh-ai-cache
```

DeepSeek writes `site/ai_extractions.json` and
`reports/YYYY-MM-DD.ai.json`. Validated output is rendered directly in the
existing homepage tables; there is no separate public AI Review page.
Field-specific validation warnings block the affected value from changing
homepage qualification.

When LLM extraction is enabled, the advisory pipeline can perform a bounded
follow-up pass for otherwise promising pages with missing deadline, fee,
funding, application URL, date, or location fields. It first follows relevant
links on the same official domain, including application, registration, fees,
tuition, rates, funding, scholarship, deadline, and practical-information
pages. Related pages are ranked again with `BAAI/bge-m3` and extracted together
with the original page. Evidence snippets retain the exact page URL used.

If `BRAVE_SEARCH_API_KEY` is set, unresolved fields can also trigger controlled
`site:official-domain` searches. Search is optional: without the key, the scan
keeps the initial evidence-grounded DeepSeek output and records a warning. The
default limits are two link-following rounds, two queries per opportunity,
three results per query, four added pages per opportunity, and sixty added
pages per scan. Configure these under `follow_up` in `config/ai.yaml`.

Broad cross-site discovery is a separate opt-in stage. When
`SERPER_API_KEY` is configured and `--include-discovery` is passed, the
controlled queries in `config/queries.yaml` run through Serper. Those results
first pass deterministic social-domain, aggregator, programme-type, date, and
official-signal filters before any result page is fetched. Accepted results
remain labelled as discovery sources. Scheduled full scans enable bounded Serper
discovery; GitHub manual `ai` and `audit` runs can enable it too. New records
require evidence-backed official-source, research-training and application-link
verification in the existing final audit, plus deterministic publication gates.
No domain is automatically added to the fixed source registry. Brave remains
responsible for precise same-domain follow-up.

The follow-up prompt distinguishes application/registration deadlines from
payment, accommodation, scholarship, travel-grant, and abstract deadlines. It
also requests explicit open/closed status and complete fee tiers rather than
only the cheapest amount. Deterministic validation checks cited evidence,
date/fee support, past dates, closed wording, and non-application deadline
risk. This is still evidence validation, not a guarantee of factual truth;
human confirmation remains required before public promotion.

The current advisory settings allow up to 150 semantic pages, then reject
listing/generic pages, explicit past years, past candidates, and weak programme
or detail signals before DeepSeek. At most 80 surviving pages enter DeepSeek.
These are caps, not guaranteed call counts; collection, semantic similarity,
page-quality gates, and per-source limits normally narrow the pool first.

LLM sidecar output goes to `site/ai_extractions.json` and
`reports/YYYY-MM-DD.ai.json`. LLM extraction is cached under
`data/ai_cache/` by page URL, selected chunk text hash, model name, and
extraction schema version. To ignore existing AI cache entries:

```powershell
python -m research_school_radar.cli scan --enable-semantic --enable-llm-extraction --refresh-ai-cache
```

These files preserve the AI evidence and warnings. Homepage qualification still
uses the existing rule-based hard filters after trusted missing fields have been
filled; AI output never bypasses those filters.

## Real-world AI validation

Passing tests only proves the optional AI branch is wired safely; it does not
prove extraction quality on real organiser pages. Validate it manually before
trusting any advisory output:

```powershell
python -m research_school_radar.ai_healthcheck
$env:HF_HOME = Join-Path $env:TEMP "summer-school-radar-hf-cache"
python -m research_school_radar.cli scan --enable-semantic --refresh-ai-cache
python -m research_school_radar.cli scan --enable-semantic --enable-llm-extraction --refresh-ai-cache
python -m research_school_radar.ai_evaluate
```

`ai_evaluate.py` reads `site/ai_extractions.json` and writes:

```text
reports/YYYY-MM-DD.ai-evaluation-template.csv
```

To compare two real extraction runs, save each sidecar first and then run:

```powershell
python -m research_school_radar.ai_compare_runs --left reports/before.ai.json --right reports/after.ai.json --left-name before --right-name after
```

This writes:

```text
reports/YYYY-MM-DD.ai-run-comparison.md
```

The comparison matches items by `page_url`, summarizes confidence and validation
warnings, evidence-ID health, and lists field disagreements for deadline, fee,
funding, location, dates, eligibility, title, and event type.

The CSV has empty `human_*` columns for manual annotation. Maintainers should
open the official pages, mark whether deadline, fee, funding, location, and
summary are correct, and only then manually promote reliable records through
`data/opportunities.yml` or `data/overrides.yml`.

Recommended operation:

- Manual deterministic scan: `python -m research_school_radar.cli scan`
- Manual semantic review: `python -m research_school_radar.cli scan --enable-semantic`
- Production-style AI scan: `python -m research_school_radar.cli scan --enable-semantic --enable-llm-extraction --no-readme-update`
- Validate semantic extraction, whole-record audit, and translation before snapshotting: `python -m research_school_radar.ai_output_validation --site-dir site`

The scheduled local task uses LLM extraction only on full-scan days. A failed
DeepSeek health check, insufficient source coverage, or unusable AI output stops
the snapshot update, so the last known-good public data remains available.

## AI-assisted homepage workflow

Semantic ranking can surface pages that rule-based link and opportunity gates
missed. LLM extraction turns selected semantic chunks into structured drafts,
and evidence validation checks whether extracted fields are grounded in those
chunks.

The public integration is deliberately narrow:

- `data/review_queue.json` and `site/review_queue.json` can include an
  `ai_advisory` block for matching scanner candidates.
- `site/ai_extractions.json` keeps the advisory extraction sidecar, including
  short `evidence_snippets`, field-level `evidence_ids`, and resolved snippet
  previews for manual review.
- Exact-URL matches can fill unresolved homepage fields when the cited evidence
  passes field-specific validation.
- Unmatched pages are added only when the current schema explicitly classifies
  them as an opportunity or application page.

The merged homepage copy is passed through the same hard filters and ranking as
rule-extracted candidates. AI output does not alter stored scanner candidates,
Markdown reports, RSS, or curated data. Maintainers should still verify the
official page before applying or curating a record.

```text
AI extraction -> maintainer checks official page -> maintainer edits data/opportunities.yml or data/overrides.yml
```

Final curated records must still be checked against the official source.

The AI workflow is not meant to replace ChatGPT Agent or other one-off research
assistants. The project is a reproducible publishing and verification system:
AI helps find and draft evidence, while deterministic collection, validation,
history, and human review keep the public output inspectable. See
[`docs/DEVELOPMENT_LOG.md`](docs/DEVELOPMENT_LOG.md) for the current product
reasoning and experiment notes.

## Daily Free Publishing

The scan runs **locally**, from a residential machine, because Cloudflare blocks
the datacenter IP ranges that GitHub Actions (and other cloud hosts) run on — so
a cloud-hosted daily scan would be served bot-challenge pages for many sources.
Running from a home/mobile connection avoids that entirely.

`scripts/scan_and_publish.ps1`, scheduled once a day by Windows Task Scheduler:

1. runs a DeepSeek-assisted full source scan on Monday, Wednesday, and Friday;
2. requires `ai_output_validation.py` to accept semantic ranking, DeepSeek extraction, whole-record audit, and build-time Chinese translation;
3. runs `refresh-status` from `data/latest_candidates.json` on the other days, without fetching source pages;
4. lets only a validated full scan replace the three source snapshots on `main` (`data/latest_candidates.json`, `data/latest_sources.json`, and `data/latest_scan_manifest.json`); status refreshes leave them intact;
5. leaves all `gh-pages` writes to GitHub Actions.

It includes a connectivity precheck so it skips cleanly when the machine is
offline or on a captive network, and writes a log under `logs/` each run. Set it
up with:

```powershell
# one-time: register the 10:00 daily task
powershell -ExecutionPolicy Bypass -File scripts/register_task.ps1
```

GitHub Actions still runs the test suite on every push (see `.github/workflows/tests.yml`).
`.github/workflows/ai_scan.yml` is the only writer to `gh-pages`. Its scheduled
daily run rebuilds the site from the committed snapshots with `refresh-status`,
so deadline/open/closed presentation stays current without cloud-side source
fetching. A cloud `bge-m3` + DeepSeek scan exists only as an explicit manual
workflow mode; it requires the repository secret `DEEPSEEK_API_KEY`, validates
the output before replacing snapshots, and then publishes through the same
single-writer job. `BRAVE_SEARCH_API_KEY` and `HF_TOKEN` remain optional.
`SERPER_API_KEY` is separately optional and is used only by explicitly enabled
broad discovery; it is not part of the normal trusted-source scan.
`SERPER_SEARCH_API_KEY` is accepted as a compatibility alias.
The `discovery` input is honored in manual `mode=audit` and `mode=ai`. Use
`mode=audit` first when evaluating search or prompt changes. It runs the
same source, Serper, Brave, semantic, DeepSeek, translation, and validation
stages, but never commits snapshots or publishes Pages. The workflow uploads a
14-day `summa-search-audit-*` artifact containing aggregate JSON/Markdown
metrics and the generated evidence sidecars.

## Development

```powershell
pip install -e ".[dev]"
pytest
```

Tests run automatically in CI on every push and pull request. See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

## Contributing Opportunities

Use the GitHub issue template:

```text
.github/ISSUE_TEMPLATE/submit-opportunity.yml
```

Maintainers can review submitted or scanned opportunities and add high-confidence records to:

```text
data/opportunities.yml
```

## Project Shape

```text
config/sources.yaml
        |
        v
collect -> parse -> extract -> filter -> rank
        |
        +--> reports/YYYY-MM-DD.md
        +--> site/index.html
        +--> site/candidates.json
        +--> data/seen.json
```

See [docs/TECHNICAL.md](docs/TECHNICAL.md) for implementation details, current limitations, and the improvement roadmap.

## License & Reuse

This project uses two licenses:

- **Code** — [GNU AGPL-3.0-or-later](LICENSE). You may use, modify, and redistribute the code, but any modified version you run as a network service must also offer its complete source under the AGPL. This keeps derivatives open.
- **Data & compiled listings** (the generated `candidates.json`, the site tables, and the RSS feed) — [Creative Commons Attribution 4.0 (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/). You may reuse the data, including commercially, **as long as you give credit and link back** to <https://summamap.com/>.

The underlying opportunity details are public facts gathered from the organisers' own pages; always confirm dates, deadlines, and funding on the official page before applying. If you republish the listings, attribution and a link back are required under CC BY 4.0, and a visible canonical-source marker is embedded in the generated output.



Scheduled scans now run through `scripts/run_scheduled_scan.ps1` in a persistent
isolated clone under `%USERPROFILE%/.summa`. Uncommitted developer changes do not
block production scans. Runtime failures return nonzero for scheduler retries.
The 40-case offline benchmark is documented in [benchmarks/README.md](benchmarks/README.md);
run `python -m research_school_radar.benchmark` for precision and recall baselines.

Discovery prefers Serper; if its key is absent, the configured Brave client runs
the same bounded queries and records that fallback explicitly. Missing both keys
skips discovery with a visible warning; it never relaxes publication validation.
Search result captures in `reports/*.discovery.json` remain private and ignored.
