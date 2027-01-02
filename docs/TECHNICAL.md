# Summa Technical Notes

Technical notes for Summa, a discipline-agnostic open-source scanner for funded or low-fee research training opportunities. It covers seasonal schools and short courses such as summer schools, winter schools, spring/autumn/fall schools, training schools, field schools, doctoral schools, research schools, summer/winter institutes, and short/advanced courses. Generic conference workshops are not included.

The project is inspired by curated vertical opportunity platforms such as Josh's Water Jobs, but it is aimed at research training rather than jobs. The goal is not to crawl the whole web. The goal is to maintain a trusted source registry, scan it regularly, extract structured evidence, apply strict filters, and publish a transparent public report.

## Three-Minute Start

```powershell
git clone https://github.com/lione12138/summer-school-radar.git
cd summer-school-radar
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m research_school_radar.cli scan --offline-sample
```

The offline sample writes to `logs/offline-sample/` by default. Open
`logs/offline-sample/site/index.html` or `logs/offline-sample/reports/YYYY-MM-DD.md`.
Its `data/` directory keeps fixture state separate from real scans. Explicit
`--data-dir`, `--reports-dir` and `--site-dir` values take precedence individually.

Real scans use the repository's `data/`, `reports/` and `site/` directories by default.

```powershell
python -m research_school_radar.cli scan
```

Plain HTTP source pages are cached under ignored `data/http_cache/` with their
`ETag` and `Last-Modified` validators. Later scans send conditional request
headers and reuse the cached body on `304 Not Modified`, which reduces repeated
downloads for pages that change only every few weeks. Pass
`--refresh-http-cache` to bypass validators and overwrite the cache.

## Why Not Another Research-Training List?

Most opportunity lists are plain link collections. Summa is different:

- it targets research training opportunities, not generic study-abroad marketing
- it stores source evidence for high-risk fields such as deadline and funding
- it separates fully qualified opportunities from near-matches
- it makes failed hard conditions visible instead of hiding uncertainty
- it has a curated layer for maintainer-reviewed records
- it publishes a static website, Markdown reports, and JSON data
- it can publish daily to GitHub Pages, while limiting full source fetches to scheduled local scan days

## Current Status

This repository now contains the current Summa pipeline:

- fixed-source scanner for trusted academic and research organizations
- second-level candidate link following from source pages
- rule-based extraction for title, type, organizer, location, dates, duration, deadline, funding, topics, eligibility, fee, normalized EUR fee, and mode, with per-field source evidence and a transparent extraction-confidence score (the fraction of the four high-risk fields that were resolved)
- schema.org JSON-LD parsing and extraction adapters: domain adapters (ICIMOD) and structural adapters keyed by markup rather than site, e.g. WordPress "The Events Calendar" (used by ESA EO4Society, IEEE GRSS, and many academic event sites), which yields reliable dates, venue, and the official external application URL
- hard filtering that separates fully qualified opportunities from near-matches
- interpretable ranking
- Markdown report generation
- static website generation with browser-side filters
- JSON state file tracking seen opportunities
- conditional requests plus a bounded stale-if-error fallback for source-friendly collection
- a non-empty-source and 70% combined page/direct-collector coverage gate before a full scan may replace the public snapshot
- a schema-v2/non-empty/35%-retention candidate snapshot gate before last-known-good replacement
- local Monday/Wednesday/Friday DeepSeek-assisted collection and daily snapshot-based status refreshes
- single-writer GitHub Pages deployment through GitHub Actions
- GitHub issue template for external submissions
- optional analytics injection for Cloudflare Web Analytics or GoatCounter
- curated opportunity records generated from `data/opportunities.yml`
- test coverage split by module (`test_extract.py`, `test_site.py`, `test_rank.py`, `test_collect.py`, `test_report.py`, `test_review.py`, `test_storage.py`, etc.)

## What It Looks For

The default profile targets MSc, PhD, postdoc, and early-career research training without restricting academic discipline. `preferred_topics` in `config/profile.yaml` is a maintained taxonomy for extraction, display, search, and filtering; a candidate does not need to match it to qualify. Deployments that intentionally serve a specialised field can opt back into a subject gate with `hard_filters.require_topic_match: true`.

Under the default profile, `fully_qualified` requires both the hard filters and
the recommendation criteria. Public directories have separate cost rules.

- applications are open and the deadline has not passed
- duration is at least 4 days
- evidence confirms participant support or a total fee of at most EUR 400. A competitive award alone is insufficient
- attendance is in person or substantially on site
- the programme offers genuine short-form research training. Topic tags are optional classification metadata

A publication decision combines deadline, duration, on-site participation, URL, title, evidence and review checks. The public_tier function assigns at most one category per open edition. Guaranteed benefits, competitive support, low fees, verified self-funding and unstated costs appear separately. For competitive funding and self-funded entries with known costs, apply both EUR 1,500 total and EUR 150 per day limits before any award. The public API retains directory_tier for compatibility and adds funding_tier for the precise category.

Confirmed editorial entries pass the same checks after the AI stage. Their details and history appear in the public APIs while they remain separate from both scanner and display snapshots. A status refresh evaluates documented opening windows and expires old deadlines. Historical pages with no new confirmation use a pending-verification label while a future deadline remains. Publication validation checks cards and all three XML channels against open API editions.

Discovery shares 24 queries across rotating groups and up to four empty-source recovery requests. Autumn recovery targets the following summer, January through June targets the current year and July through September overlaps both. A maximum of eight official-resolution queries and 40 new pages still applies. Private discovery reports record per-URL outcomes. The December replay in benchmarks/participation.py measures fee, funding, deadline and search retention on frozen examples.

Temporal validation is independent of extracted deadline status. A programme whose relevant start date has arrived is closed even if a page supplies a later date labelled as a deadline; a deadline later than the programme start is itself a hard validation failure. For multi-session programmes, the relevant start is the latest selectable session start.

The IHE Delft collector reads the educator API's ISO date portion without timezone arithmetic, strips HTML from introduction/audience fields, and preserves the official `excl. VAT` fee qualifier. Project content overrides may replace polluted summary, eligibility, translation, location, funding-scope, or topic fields while retaining the official evidence trail; IHE date-only fields are never shifted for UTC.

The scanner includes `training school` because research organizations commonly use that label for short, intensive summer-school-style programmes. Generic conference workshops are excluded entirely, since they are rarely funded multi-day schools; the remaining hard filters then apply to the school and course types that are kept.

## Architecture

Summa runs as one Python application. A source adapter reads the external
format. Shared modules decide which evidence belongs to an edition and which
editions may be shown.

```text
configured pages + structured collectors + bounded discovery
    -> extract -> filter -> rank -> scanner records
    -> display copies -> optional evidence-based completion and record audit
    -> publication_batch.py -> approved editions -> site and public API
scanner records + matching approved editions -> Markdown and RSS
```

`config/sources.yaml` enables a direct collector through its `collector` field.
Structured collectors can return evidence pages alongside the extracted records.
Source attribution follows the registry ID through linked pages. By default
this is the collector key or the original listing URL. A registry entry may
provide an explicit `id` to retain attribution across a change of URL.
Discovery uses the same extraction and publication rules without adding domains to the registry.

### Evidence ownership and edition boundaries

`evidence.py` distinguishes source documents from durable programme identities.
Matching removes known tracking parameters and preserves meaningful query
strings, repeated parameters and fragments. An AI field needs a unique document
owner within the same source class. A shared catalogue cannot supply a
page-wide claim to each course. Discovery records are audited separately.
Approved duplicates are resolved without copying facts into a fixed-source record.
During record audit a repost linking to the original application page does
not disqualify that page as evidence for its sole original discovery record.
Other records cannot borrow it. Multiple original or field claims still
exclude the shared page.

When accepting a field from another page, keep the value, excerpt and source URL
together. Audit and detail pages read the same field origins. Use a specific
`identity_key` or an `edition_year` guard for corrections to a reused URL.
Repeated tuition prices do not prove that a scholarship continues. SFI reads
current support terms, and HZDR checks the application period against the cohort
before using it. Missing or conflicting evidence cannot establish a new fact.

### One publication decision per run

The full scan prepares display copies once and reruns the hard filters.
`publication_batch.py` keeps the internal snapshot separate from the approved
set. Only approved opportunities go to translation. A scanner record can
supply Markdown or RSS only when its edition, source layer, source and
application URLs, eligible tier and deadline match an approved display entry.
Editorial records remain separate.

The schema-v2 snapshot keeps display copies in `opportunities` and original
scanner records in `scanner_opportunities`. An audited scan adds `publication_audit` with the policy
signature and fingerprints of approved facts, including their evidence.
`refresh-status` rechecks the rules offline using one evaluation date for the
run. Status, ranking and translation may change without invalidating approval.
A changed reviewed fact or policy requires fresh approval. An approved
announcement can open on the evidenced date and remains open through its
deadline if all other checks pass. Legacy announcements without this proof
stay pending until an audited scan.

The registry includes individually verified cohort pages. A single-programme
entry uses a stable `programme_key`, disables link expansion and fetches only
the root and any explicit evidence URLs. The extractor prefers a unique
programme heading in `main` over navigation headings. It treats application
windows, research dates and financial support as separate evidence. A fetched
page without an extractable edition remains observable in source health.

The December 2026 expansion brought the enabled registry to 600 entries.
The 285 additional calls have 8 explicit supporting pages. Supporting pages
are evidence for their parent programme and do not count as new sources.
For registered single programmes, a dated field camp needs student intake
and geological fieldwork evidence. An academic summer scholars programme
needs a research project or supervision, a single period and an application
signal. Portuguese and Spanish school pages use labelled teaching periods
separate from enrolment dates. Unresolved sessions stay out of this path.
Weekly stipends and student awards do not establish participant fees.

`record_audit.max_records` limits uncached records per run (300 in the
production profile, 80 when omitted),
separately from the extraction page budget. Cached results are revalidated
against the current evidence and rules. Reaching or passing an opening,
deadline, programme or session date changes the audit cache key. By default
an over-budget batch stops before any new record-audit request.

The production limit covers a cold start of the observed 266-record batch.
It counts records. Retries on a record still obey `max_attempts`. Only a
complete, validated audit can replace the previous snapshot.

For product-level reasoning, successful experiments, failed experiments, and
workflow tradeoffs, see `docs/DEVELOPMENT_LOG.md`.

## Optional semantic ranking

The default scan remains the rule-based pipeline above. It is lightweight,
API-key-free, and does not require semantic dependencies:

```powershell
pip install -e ".[dev]"
python -m research_school_radar.cli scan --offline-sample
python -m research_school_radar.cli scan
```

The optional semantic layer is advisory only. It ranks chunks from scanned pages
with `BAAI/bge-m3` via `sentence-transformers`, and writes sidecar
JSON for maintainers. It does not change `Candidate` records, hard filters,
`fully_qualified` status, ranking, Markdown report tables, RSS, or public site
tables. The source of truth for public qualification remains the rule-based
extractor and hard filters.

The semantic stage removes clearly expired and generic input pages before
encoding. HTML headings, paragraphs, table rows and FAQ boundaries guide
splitting only where they align with the normalized page text. Windows of
1,800 characters with 250 characters of overlap remain the fallback. A
programme label can appear elsewhere on the same page. Multilingual field
cues keep short charges, date ranges and support terms eligible.

One overview query and eight field queries share a batched BGE-M3 encoder.
Each query contributes cosine and page-local BM25 rankings. Reciprocal rank
fusion combines ranks within the page. The selector rewards new fields,
specific award conditions and low duplication, keeping up to three blocks.
Only cosine scores compete across pages. A second quality check runs on
the selected text before the per-source and overall caps. A dated call
under a news or event path can qualify for extraction. Real listings and
expired calls remain excluded.

The selector rewards a compact schedule with an application deadline and
distinguishes a programme audience from an award restriction. Snippets retain
academic abbreviations, adjacent prerequisites, exclusions and numbered
conditions when the original passage fits the same budget. A bare mention of
a degree never establishes who may enrol. The scanner takes an unambiguous
literal admission clause or leaves the field available for scoped follow-up.
Award caps, geographic limits, institution membership and separate applications
can make support conditional. The page cache uses signal revision 5.

For unfamiliar titles, the retrieval stage can recognize a dated course
by teaching activity, participants, a schedule span and an application or
financial signal within a 4,800-character window. It repeats the check on
selected text. The fallback excludes job, conference, admissions and other
out-of-scope titles. It changes neither the publication rules nor the caps.

The page cache includes the HTML, normalized text, model, query set and
chunk configuration. A separate content cache stores float32 embeddings
by model and literal text. Each run checks current eligibility outside
both caches. The semantic sidecar and private audit report distinguish
early rejections, pages without qualifying blocks, pre-cap filtering and
final selection. Follow-up retrieval gives missing fields priority and
retains the original document URL. Each prompt uses up to 20 excerpts of
450 characters each. Field cues cannot establish document identity,
confirm funding or authorize publication.

```powershell
pip install -e ".[dev,semantic]"
python -m research_school_radar.cli scan --enable-semantic
```

It writes:

- `site/semantic_chunks.json`
- `reports/YYYY-MM-DD.semantic.json`

### Semantic model notes

The first semantic implementation used `BAAI/bge-small-en-v1.5` because it is
fast and easy to run locally. In a June 2026 comparison on the optimized
semantic pipeline, `BAAI/bge-m3` produced stronger recall for already-known
opportunity pages and surfaced useful pages such as Leiden Science
Communication, Essex application pages, ICVSS application pages, and Tinbergen
summer-school pages. The same run used 212 considered pages and the same query,
chunking, per-page, and per-source limits:

| Model | Ranking time | Selected chunks | Matched existing candidates | Unmatched chunks | Notes |
|---|---:|---:|---:|---:|---|
| `BAAI/bge-small-en-v1.5` | 53.19s | 51 | 17 | 34 | Faster, lighter, but lower recall on known opportunities. |
| `BAAI/bge-m3` | 212.33s | 55 | 24 | 31 | Better recall, acceptable runtime for manual or scheduled semantic review. |

The project therefore defaults to `BAAI/bge-m3` for semantic review. Semantic
ranking alone does not change any opportunity data; it only selects evidence for
the optional LLM stage.

LLM extraction is also optional. It turns semantic chunks into
short numbered evidence snippets, sends those snippets to DeepSeek, and writes
structured sidecar JSON. Evidence-validated fields may enrich homepage
candidate copies, but cannot bypass hard filters. It does not change stored
`Candidate` records, Markdown report tables, RSS, or curated data.

The only supported LLM provider in the current codebase is DeepSeek:
OpenAI-compatible `/chat/completions`, default model `deepseek-v4-flash`,
`response_format: {"type": "json_object"}`, and
`thinking: {"type": "disabled"}`.

```powershell
pip install -e ".[dev,semantic,llm]"
$env:DEEPSEEK_API_KEY = "sk-..."
python -m research_school_radar.cli scan --enable-semantic --enable-llm-extraction
```

DeepSeek requires a user-supplied API key. This project does not create API keys
or store real API keys in configuration files. If the configured provider is
unavailable, LLM extraction records a warning and the scan continues with the
existing rule-based outputs. The code strips thinking traces from model
responses as a fallback, and records `llm_json_parse_failed` instead of
crashing when output is not clean JSON.

That tolerant behavior is useful for ad hoc scans. Production snapshotting is
stricter: the local scheduler runs `ai_healthcheck --strict` before scanning and
`ai_output_validation.py` afterwards, so an unusable AI run cannot replace the
previous snapshot.

LLM extraction sends only selected semantic chunks, never full webpages. The
default resource limits are:

- `max_pages_for_ai: 150`
- `max_pages_per_source: 8`
- `max_pages_for_llm: 80`
- `max_chunks_per_page: 3`
- `max_chars_per_chunk: 2200`
- `max_total_chars_per_request: 7000`

The initial extraction limit is 80 pages. Follow-up and record audit have
separate budgets. See [the evidence benchmark](../benchmarks/README.md)
for an offline comparison with optional cross-encoder reranking.

The extraction schema is evidence-first. Each extractable field uses:

```json
{"value": "...", "evidence_ids": ["E1"], "resolved_evidence_texts": ["..."]}
```

The model receives numbered snippets and should return only `evidence_ids`.
`llm_extract.py` resolves IDs back to short snippet previews after the model
responds. `llm_validate.py` warns when a non-unknown value has no evidence ID,
an ID does not exist, or the cited snippet lacks field-specific context such as
deadline, fee, funding, location, or eligibility wording. Public sidecars keep
short snippet previews and do not dump full raw page text.

#### Using DeepSeek API

DeepSeek is the first recommended remote API provider to test. Its API uses an
OpenAI-compatible base URL, supports `deepseek-v4-flash`, supports JSON output,
and supports switching thinking mode off. The scanner sends only selected
`BAAI/bge-m3` semantic snippets to DeepSeek, not full webpages.

Configuration:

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

The DeepSeek request body is intentionally non-thinking:

```json
{
  "response_format": {"type": "json_object"},
  "thinking": {"type": "disabled"}
}
```

DeepSeek results remain fully auditable in sidecar data. Trusted fields can fill
homepage gaps and the normal hard filters are then recomputed; warned fields are
ignored for this merge. RSS and Markdown reports remain rule-based.

#### Bounded follow-up retrieval

After the first extraction, `ai_followup.py` selects only non-index,
non-expired items that still lack critical fields. The follow-up stage:

1. scores same-domain links for application, registration, deadline, fee,
   tuition, rates, funding, scholarship, grant, date, and practical-information
   signals;
2. follows links for at most the configured number of rounds and pages;
3. optionally submits title-aware `site:domain` queries through the existing
   Brave Search client when `BRAVE_SEARCH_API_KEY` is configured;
4. rejects search results outside the original official domain;
5. ranks fetched pages with the configured semantic model;
6. combines original and related evidence into a second LLM extraction;
7. retains the first extraction if the revised result resolves fewer critical
   fields or fails.

Default resource limits in `config/ai.yaml`:

```yaml
follow_up:
  enabled: true
  max_rounds: 2
  max_opportunities: 20
  max_queries_per_opportunity: 2
  max_total_search_queries: 8
  max_results_per_query: 3
  max_pages_per_opportunity: 4
  max_total_followup_pages: 60
  max_followup_chunks_per_opportunity: 8
  max_total_chars_per_followup_request: 12000
  official_domains_only: true
  external_search_enabled: true
```

DeepSeek does not receive unrestricted browser control. The scanner performs
the HTTP requests and search calls, enforces budgets and domains, and passes
only selected evidence snippets to the model. Search failure, missing Brave
credentials, semantic failure, or follow-up extraction failure cannot abort the
rule-based scan or remove the initial AI extraction. Broad discovery is enabled
separately and can split regional searches between Serper and Brave.

Follow official links first. A failed page request consumes one of the 60
attempts. Before searching, remove parents with no fresh source page and
respect the remaining page capacity of each project and the entire run.
Assign one search per eligible project before assigning second searches.
The default limit of eight applies only to same-domain follow-up. A query
or a search destination shared by multiple records cannot establish ownership.

During collection, HTTP 401, 402, 403 or 429 stops further requests to the
affected engine for the current scan, including later resolution and
follow-up batches. Preserve successful responses and the other engine's own
assignments. Transient errors count as failed requests. The next scan starts
with fresh state. The manifest records aggregate attempts, failures and
skips in `ai.search_usage`. Private captures separate failed and unsent
queries from successful empty results. Health checks are counted separately.

The extraction prompt now labels page type and registration status, separates
the primary application/registration deadline from other deadlines, rejects
cross-edition evidence, and requests complete fee tiers. Validation remains
deterministic and checks evidence IDs, context, date and fee support, explicit
closed language, past dates, index-page risk, and payment-deadline confusion.
It does not constitute independent factual certification. Homepage inclusion
still requires the evidence-gated merge and the normal rule pipeline; curated
publication still requires human review.

LLM extraction is cached under `data/ai_cache/` using page URL, selected chunk
text hash, model name, and `AI_EXTRACTION_SCHEMA_VERSION`. Use
`--refresh-ai-cache` to ignore cached semantic and LLM entries:

```powershell
python -m research_school_radar.cli scan --enable-semantic --enable-llm-extraction --refresh-ai-cache
```

LLM sidecar output goes to:

- `site/ai_extractions.json`
- `reports/YYYY-MM-DD.ai.json`

The DeepSeek endpoint can be checked separately without running a scan:

```powershell
python -m research_school_radar.ai_healthcheck
```

Tests do not download `BAAI/bge-m3`, require API keys, or require
model files. Semantic and LLM tests use stubs and empty offline page pools to
keep CI deterministic.

### AI-assisted homepage workflow

Semantic ranking is meant to surface pages that the rule-based
`looks_like_opportunity` gate may miss. LLM extraction creates advisory
structured drafts from numbered snippets, and `llm_validate.py` checks whether
non-unknown fields cite existing evidence IDs with suitable context.

AI output is integrated through `ai_home.py`:

- `data/review_queue.json` and `site/review_queue.json` include an
  `ai_advisory` block for candidates whose source or application URL exactly
  matches an AI extraction page URL.
- `site/ai_extractions.json` remains the advisory sidecar. Items include
  `evidence_snippets`, field-level `evidence_ids`, resolved short evidence
  previews, validation warnings, and confidence.
- The display merge requires unique document ownership. It fills missing or
  uncertain fields and skips fields with validation warnings.
- Unmatched pages can become candidates only when `page_type` is explicitly
  `opportunity` or `application`; legacy unclassified outputs, fee pages,
  funding pages, and indexes cannot create standalone opportunities.
- The merged copies are run through `apply_hard_filters` and `rank_candidates`
  before rendering the homepage tiers.

AI output leaves original scanner fields, scan state and editorial data intact.
RSS and Markdown keep deterministic content and require an approved edition, tier and deadline match. The public
homepage can reflect AI-filled evidence, but qualification remains a result of
the same deterministic hard filters. The manual curation path is:

```text
AI extraction -> maintainer checks official page -> maintainer edits data/opportunities.yml or data/overrides.yml
```

There is deliberately no automatic promotion into curated data.

Before production automation replaces a last-known-good snapshot,
`ai_output_validation.py` requires usable semantic chunks, at least one usable
evidence-validated DeepSeek extraction, a complete whole-record audit of every
public display target, and usable build-time translation. This build-level
check is in addition to field-level validation in `llm_validate.py`.

### Real-world AI validation

Unit tests keep the optional AI branch safe and deterministic, but they do not
prove extraction quality on real organiser pages. Use this manual validation
sequence when checking the advisory branch:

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

If an annotated file exists at
`reports/YYYY-MM-DD.ai-evaluation-annotated.csv`, the command prints simple
yes/no rates for deadline, fee, funding, location, and summary usefulness. The
accepted human annotation values are `yes`, `no`, `unknown`, or empty. The tool
uses the standard library `csv` module and does not require pandas.

#### Comparing real AI extraction runs

Quality should be judged on real page sidecars. A typical workflow is:

```powershell
# Run DeepSeek extraction and keep a copy of the sidecar.
$env:LLM_PROVIDER = "deepseek"
$env:LLM_BASE_URL = "https://api.deepseek.com"
$env:LLM_MODEL = "deepseek-v4-flash"
$env:DEEPSEEK_API_KEY = "sk-..."
python -m research_school_radar.cli scan --enable-semantic --enable-llm-extraction --refresh-ai-cache
Copy-Item reports/YYYY-MM-DD.ai.json reports/before.ai.json

# Change prompts, validation, or source configuration, then run again.
python -m research_school_radar.cli scan --enable-semantic --enable-llm-extraction --refresh-ai-cache
Copy-Item reports/YYYY-MM-DD.ai.json reports/after.ai.json

# Compare real outputs.
python -m research_school_radar.ai_compare_runs --left reports/before.ai.json --right reports/after.ai.json --left-name before --right-name after
```

The command writes:

```text
reports/YYYY-MM-DD.ai-run-comparison.md
```

It matches items by `page_url`, compares item counts, valid extraction counts,
confidence distributions, validation warning types, average warning count per
item, evidence-ID health, missing pages on each side, and disagreements for
title, event type, location, start/end dates, application deadline, fee,
funding, and eligibility.
It uses only the Python standard library and does not call any LLM provider.

Recommended operation:

- Manual deterministic scan: `python -m research_school_radar.cli scan`
- Manual semantic review: `python -m research_school_radar.cli scan --enable-semantic`
- Production-style AI scan: `python -m research_school_radar.cli scan --enable-semantic --enable-llm-extraction --no-readme-update`
- Production AI-output gate: `python -m research_school_radar.ai_output_validation --site-dir site`

The local scheduler enables LLM extraction only on full-scan days. Health,
coverage, or AI-output validation failures preserve the previous snapshot;
maintainer review against official pages is still required for curation.

### Key Files

- `src/research_school_radar/cli.py` is the command entry point.
- `src/research_school_radar/collect.py` fetches source and linked pages with `requests` and `BeautifulSoup`, using conditional HTTP caching for normal requests.
- `src/research_school_radar/http_cache.py` stores page bodies plus `ETag` / `Last-Modified` validators under ignored `data/http_cache/`. A request exception, HTTP 429, or HTTP 5xx may reuse a cached body no older than 14 days; HTTP 404 and older entries do not use this fallback.
- `src/research_school_radar/parse.py` identifies likely opportunity links and skips unsuitable files or blocked domains.
- `src/research_school_radar/extract.py` performs rule-based structured extraction.
- `src/research_school_radar/filter.py` applies hard filters.
- `src/research_school_radar/rank.py` scores and deduplicates candidates. Stable collector identities take precedence; URL/title/date similarity is used only when no structured identity is available. Facts are merged before hard filters and scores are recomputed.
- `Candidate.identity_key` carries that structured identity through JSON, seen-state, RSS GUIDs, and stable detail-page names.
- `Candidate.programme_key` optionally names the recurring programme that owns an edition. When a collector has no explicit key, `programme_catalog.py` derives a conservative organizer + year/edition-neutral title identity. The durable public programme catalogue merges previously published editions instead of inferring history from only the latest scan.
- When moving between fallback and explicit identities, a historical title can match the scanner's exact 140-character truncation only with the same source page, host, dates, deadline, venue and sessions. The old edition ID remains a lookup alias. A shared registration form alone is insufficient.
- `src/research_school_radar/report.py` writes Markdown reports.
- `src/research_school_radar/site.py` coordinates static website generation.
- `src/research_school_radar/programme_catalog.py` maintains programme-to-edition relationships and the durable `api/programmes.json` catalogue. `site_programme.py` renders programme history pages; opportunity detail pages remain edition pages.
- `src/research_school_radar/site_localization.py` turns the compatibility HTML into crawlable single-language `/en/` and `/zh/` trees, rewrites local assets, structured-data URLs, canonicals and reciprocal `hreflang`, and replaces the runtime language switcher with ordinary links.
- `src/research_school_radar/site_localized_build.py` prepares per-page localized metadata and JSON-LD translations, writes the complete language trees, and enumerates their sitemap entries without expanding `site.py` into another renderer.
- `src/research_school_radar/site_topics.py` maps programme topic metadata to maintained landing-page facets and emits a page only when at least two distinct programmes match.
- `src/research_school_radar/site_assets.py` configures an autoescaped Jinja environment for package-owned page/component templates and copies tracked CSS/JavaScript from `web/static/` into each generated site. `site_seo.py` and `site_feed.py` retain sitemap/robots helpers and RSS rendering; SEO HTML fragments are templates.
- `src/research_school_radar/urls.py` validates external links before they enter HTML, JSON-LD, or RSS.
- `src/research_school_radar/atomic_io.py` atomically replaces generated text artifacts and retries transient Windows file locks.
- `src/research_school_radar/storage.py` updates the JSON seen-state file (data/seen.json).
- `src/research_school_radar/semantic.py` writes optional semantic chunk sidecars.
- `src/research_school_radar/evidence_snippets.py` selects short numbered snippets for evidence-first LLM prompting.
- `src/research_school_radar/ai_cache.py` implements the lightweight file cache for optional AI work.
- `src/research_school_radar/llm_client.py`, `llm_extract.py`, and `llm_validate.py` implement optional advisory LLM sidecars.
- `src/research_school_radar/ai_healthcheck.py` checks the configured LLM provider.
- `src/research_school_radar/scan_health.py` rejects zero-source real scans, enforces 70% success across page and direct-collector attempts, and writes scan manifests.
- `src/research_school_radar/snapshot_validation.py` requires schema-v2 display/scanner lists and rejects an unexplained scanner-record drop below 35% of a sufficiently large previous snapshot.
- `src/research_school_radar/session_extraction.py` conservatively detects explicitly labelled sessions and their deadlines on any source page; it requires at least two distinct labelled ranges so ordinary event calendars are not promoted.
- `src/research_school_radar/date_extraction.py`, `fee_extraction.py`, and `location_extraction.py` isolate deterministic date/deadline, fee, and location parsing from the candidate assembly performed by `extract.py`.
- `src/research_school_radar/collector_ihe.py`, `collector_ellis.py`, `collector_sib.py`, and `collector_sicss.py` contain source-specific direct-collector implementations. The SIB collector reads the official catalogue's embedded Bioschemas `Course` / `CourseInstance` records, while SICSS reads its official server-rendered location cards as separate institutes. `api_sources.py` only dispatches collector names configured in `config/sources.yaml` and records health outcomes.
- Full scans attach per-source health (`status`, `last_attempt`, `last_success`, and `consecutive_failures`) to the manifest and source-registry output. Status-refresh manifests collapse to one reference to the latest full scan, avoiding recursive growth.
- Multi-session extraction handles labelled prose, labelled table rows with optional deadline columns, and schema.org `subEvent` data. Clearly named periods such as “Foundation week” are accepted without numbering, while unlabelled calendars are still rejected.
- `src/research_school_radar/programme_sessions.py` formats structured session dates and per-session deadlines consistently across HTML, reports, and RSS.
- `src/research_school_radar/web/templates/` contains tracked Jinja page shells plus reusable layout, filter, opportunity-row, source-row, detail, SEO, and homepage-section components; `web/static/css/` and `web/static/js/` contain the browser assets. `site_detail.py`, `site_sources_page.py`, and `site_home_page.py` prepare view data, while `site_components.py`, `site_calendar.py`, `site_filters.py`, `site_layout.py`, and `site_paths.py` provide reusable presentation helpers. `site.py` coordinates artifact generation.
- `src/research_school_radar/site_home.py` owns homepage explanatory-section data. Page-renderer Python modules no longer store frontend markup; a regression test enforces this boundary.
- `src/research_school_radar/ai_pipeline.py` owns semantic ranking, DeepSeek configuration, follow-up orchestration, and AI sidecar generation so `cli.py` remains an entry-point coordinator.
- `src/research_school_radar/ai_output_validation.py` protects production snapshots from empty semantic/DeepSeek output or failed build-time Chinese translation.
- `src/research_school_radar/record_audit.py` audits every public/display-library record after AI completion, using selected official evidence snippets and a strict cited-issue schema. Unsupported evidence IDs are discarded; DeepSeek rejections require evidence, while deterministic high/critical contradictions can gate independently.
- `src/research_school_radar/ai_evaluate.py` writes the human annotation CSV for real-world AI quality checks.

## Configuration

- `config/profile.yaml` controls preferred topics, hard filters, financial-access thresholds and reference exchange rates, priority regions, supplementary regions, and excluded programme types.
- `config/sources.yaml` lists trusted sources. Each source can be enabled or disabled, can block problematic linked domains, and can select a structured direct collector with `collector`.
- Sources explicitly registered as `research_training_provider` may expose subject-only course-card titles. The link parser follows cards whose nearby official metadata says `Course`; the detail extractor still requires a course overview and rejects conference pages deterministically.
- `config/queries.yaml` stores optional controlled discovery queries.
- `config/site.yaml` controls optional analytics.
- `config/ai.yaml` controls optional semantic ranking, DeepSeek advisory extraction, resource limits, and `data/ai_cache/` behavior.
- `data/opportunities.yml` is the manually curated high-confidence opportunity database.

Example source options:

```yaml
- name: ICIMOD
  url: https://www.icimod.org/events/
  layer: 1.5
  region: South Asia
  source_type: intergovernmental_research
  keywords: [Himalayan, climate, water, capacity building]
  blocked_link_domains: [servir.icimod.org]
  notes: Strong regional water and climate relevance.
```

Direct collectors use the same registry rather than a separate code-side
allowlist:

```yaml
- name: IHE Delft Institute for Water Education
  url: https://www.un-ihe.org/education/short-courses
  collector: ihe_delft
  enabled: true
```

Disabled sources stay documented without creating scan noise:

```yaml
- name: IIASA
  url: https://iiasa.ac.at/events
  enabled: false
  notes: Site currently returns Cloudflare 403 for scripted requests.
```

## Publishing Workflows

Collection and publication are deliberately separated. The maintainer's Windows
machine runs `scripts/scan_and_publish.ps1` daily because its residential
connection reaches more official sites than a GitHub-hosted runner. On Monday,
Wednesday, and Friday the script performs a semantic + DeepSeek-assisted full
scan. Manual Full requires both the DeepSeek and Brave preflights to pass.
Auto can suspend Brave on a confirmed billing limit as described below.
Every production collection must pass strict DeepSeek checks, the combined
coverage gate in `scan_health.py`, `ai_output_validation.py` and the schema
and retention checks in `snapshot_validation.py` before replacing snapshots.

Scheduled Git synchronization reuses a reachable Windows user proxy when Git
has no explicit proxy configuration, then applies bounded retries. The proxy is
process-scoped and does not change global Git settings. If GitHub remains
unreachable, a clean machine may still finish one local generation run. Any
generated commit is recorded under `.git/` and the working branch is returned to
its pre-automation revision. A later run verifies the queued commit contains
only the recorded generated paths and publishes it after the remote recovers;
stale queued output is discarded if newer `main` already changed those paths.
This keeps API work recoverable without leaving `main` ahead or touching user
edits.

The registered Windows task uses `StartWhenAvailable`, permits execution on
battery power, and does not stop when the laptop switches from AC to battery.
This avoids an indefinitely queued refresh on unplugged maintainer machines.

On other days the local script runs:

```powershell
python -m research_school_radar.cli refresh-status --candidates-json data/latest_candidates.json
```

That command recalculates deadline/open/closed status without fetching source
pages. It does not overwrite the source-scan snapshots; the daily GitHub Pages
job performs the same no-fetch rebuild for publication. The versioned inputs are:

- `data/latest_candidates.json`
- `data/latest_sources.json`
- `data/latest_scan_manifest.json`

After a full local scan, the same commit can also include its generated
`seen.json`, review queue, and dated Markdown report. Those files preserve scan
history and auditability; they are not alternate Pages publishers.

The local task never writes `gh-pages`. `.github/workflows/ai_scan.yml` is the
only Pages writer, protected by a single publisher concurrency group. Its daily
scheduled mode copies the committed source snapshot, runs `refresh-status` from
the candidate snapshot, and publishes the resulting `site/` directory to
`gh-pages`. This keeps date-sensitive presentation current while avoiding daily
source load and competing branch writers. Before rebuilding, it seeds previously
published opportunity, programme, and programme-catalogue artifacts from
`gh-pages`; closed or temporarily absent programmes and editions therefore keep
their established URLs and history instead of turning into 404s.

Cloud AI scanning is manual only. Selecting the workflow's `ai` mode installs
the semantic/LLM extras, reads `DEEPSEEK_API_KEY` from repository secrets, runs
the bounded scan, validates it with `ai_output_validation.py` and
`snapshot_validation.py`, persists the
accepted snapshots, and publishes through the same single-writer job. An
optional `BRAVE_SEARCH_API_KEY` enables controlled same-domain refinement,
`SERPER_API_KEY` enables explicitly requested broad discovery only in manual
non-publishing audits, and an optional `HF_TOKEN` raises Hugging Face download
limits. Secret values are never written to generated output or commits.

## Public Website

The scanner generates:

- `site/index.html`
- `site/en/index.html` and `site/zh/index.html`
- `site/opportunities/*.html`
- `site/programmes/*.html`
- `site/topics/*.html` (only themes with at least two programmes)
- `site/api/opportunities.json`
- `site/api/programmes.json`
- `site/candidates.json` (internal build/snapshot artifact; not deployed)
- `site/review_queue.json` (internal build artifact; not deployed)
- `site/curated.json`
- `site/.nojekyll`
- `site/CNAME`

### Browsing and release checks

The English homepage highlights up to six funded and four competitive calls, with at most two per organizer in each section. The counts and search span the entire approved directory. The exploratory and archive lists live at `explore.html` and `library.html`. Static pages hold 15 rows each, with 50 rows per source page. A reader can follow ordinary links through all pages without JavaScript. Every edition has its own detail link and a durable programme history. Publication and RSS eligibility are unchanged.

The directory uses the same approved rows for HTML, the lightweight `api/directory.json` index and the separate bilingual `api/search.json` keyword map. On interaction the browser requests hashed indexes and the localized row files needed for the current page. Keyword text is requested only for a keyword search. Failed requests leave static results and page links visible. Country, city, venue, study stage, topic and application links are derived in display copies from public evidence. A missing country, stage or topic can be reviewed separately. Free text and individual criteria are encoded in the page URL. Returning from details uses tab-local scroll and focus state.

`saved.html` stores edition IDs and search criteria in local storage, supports comparison of two to four calls and exports calendar events with optional alarms. Search subscriptions compare published matches on a later visit. The user can explicitly transfer a JSON backup or a private fragment link and preview a merge. A transfer contains the selected IDs and queries. There is no background delivery or account.

The Pages build seeds old detail, programme and subject paths and the previous catalogue. `site_release` versions CSS and JavaScript by content and retains one previous generation of those assets only. The deployment writes `api/programme-index.json` using `latest_edition_id`, while `api/programmes.json` keeps its embedded object. `api/release.json` records the previous Pages commit, the catalogue hashes, scan and build dates, assets and index digests. The previous commit identifies the exact history input for replay. The workflow uses Asia/Shanghai for the daily boundary. `site_integrity` checks IDs and funding tiers against the public API, search keys, file digests, language fragments, page order and next/previous links. The home budget is 75,000 compressed HTML bytes and 2,000 elements per language. Run `python scripts/check_site_ui.py --site-dir site` with a locally installed Playwright Chromium browser for the optional desktop, mobile and offline interaction checks.

The release check reads `latest_candidates.json` beside the source manifest.
Both must identify the same healthy production scan, dated no later than the
build. The release records the last Git revision that changed any of the
three snapshots in `snapshot_commit`. The separate `previous_commit` identifies
the previous Pages tree. These revisions can differ even on a single day.

After the push, the read-only `verify-pages` job compares the live release
against the SHA-256 supplied by the publisher. It then compares the final
root, English and Chinese homepage bytes and the opportunities, directory
and search JSON files with the digests in that release. It retries a delayed
rollout up to seven times. Only a complete match in one attempt succeeds.
A failed check can be rerun alone without scanning or pushing another build.
For an independent check, run `python -m research_school_radar.site_verify
--release-sha256 DIGEST` with the digest of the expected build's
`site/api/release.json`. Use the original build as the reference.

The `x-default` homepage renders English highlights directly. The upper-right language link is available throughout the site.
The switch is a normal link and preserves queries and fragments when JavaScript
is available. Both `/en/` and `/zh/` contain the complete single-language
directory. The English homepage uses `/` as its canonical URL. Interior pages
use `/en/…` and `/zh/…`. The English and `x-default` annotations share the
English canonical. Legacy paths still work and API links and identifiers stay
stable. Only canonical, indexable pages belong in the sitemap. Saved tools,
withdrawal notices, retained editions awaiting verification and programmes
with only unconfirmed editions stay available outside the sitemap.

SEO output keeps the homepage as a `WebSite` + `ItemList` directory whose item
URLs point to Summa detail pages. Each eligible detail page owns its
`EducationEvent` JSON-LD with dates, location, organizer, canonical Summa URL,
and the official source as `sameAs` when available. The application data has
no verified public ticket purchase link, so the event markup omits `Offer`.
Localized search snippets use verified edition dates, funding conditions and
organizers to distinguish similarly named schools. The sitemap intentionally omits `lastmod` until per-page material
change dates can be tracked accurately. `robots.txt` allows search and user
retrieval by OpenAI, Perplexity and Claude. The existing restrictions on
`GPTBot`, `ClaudeBot`, `Google-Extended` and other training agents still apply.

### Search citations and funding answers

The optional `llms.txt` links to public, canonical resources without copying
time-sensitive listings. Both language trees contain a static `funding.html`.
It counts only open public editions by `funding_tier` and illustrates each
category with up to three examples linking to the original source and the
edition's `#official-source`. Fee waivers, competitive support, paid places
and unknown fees have distinct explanations. The build checks these counts,
links and quotation targets against the published records.

The bilingual `guides/` pages are rebuilt on every deadline refresh.
`guide_selection.py` narrows open public editions by venue and evidence.
The Europe guide separates supported summer schools from competitive awards.
The Asia guide requires an explicit, unconditional registration waiver and
a single zero fee. The undergraduate guide requires a summer research
programme with an explicit undergraduate applicant group in its eligibility
text. The worldwide guide requires a statement in eligibility inviting
applicants worldwide. A grant or a past cohort described as international
does not qualify. The Germany guide requires a German venue and stated
applicant criteria. The mathematics grants guide requires mathematics as a
primary topic, stated applicant criteria, competitive support and a cited
funding passage.

An edition can answer several questions. `site_guides.py` orders entries by
funding tier and deadline and passes the matching guides back to each open
edition for comparison. A guide
with fewer than two distinct programmes stays available at its stable URL
with `noindex` and drops out of navigation, the sitemap and `llms.txt`.
Release checks compare entries, deadlines, citations, structured lists and
links in both directions with the public API and localized editions.

The directory, saved searches and planner use the same applicant conditions.
`application_conditions.py` checks the edition, source and evidence once per
projection. The directory's individual `access` options match the API's
`access_flags`. An empty list maps to `access=unconfirmed`, which never
matches `access=worldwide`. A preference can coexist with a global invitation.
The location of the school alone says nothing about who may apply.

`access=international` combines explicit worldwide invitations with documented
routes for international students. Some require a particular visa, enrolment
or a limited place. Work authorization alone, unspecified exceptions and
regional preferences do not establish an international route. The directory
and planner read the same `INTERNATIONAL_ROUTES` list from the generated HTML.
The API retains the precise evidence flags. Each edition counts once.

Funding links keep the other filters and reset pagination. Counts for each
funding tier and applicant option preview the confirmed results of changing
just that filter. Missing months and other unavailable options on saved
URLs remain visible as removable conditions with no matches.

The independent `condition` filter matches `application_checks`. Use
`condition=study` for a documented age or enrolment condition and
`condition=aid` for award-specific eligibility. Both filters combine with
stage, destination and funding tier. For example, `?access=worldwide&condition=aid`
finds worldwide invitations with a separate award condition. These are
documented clues, never an individual eligibility verdict. The build checks
the filter index against the API and the linked bilingual checklist.

A registered provider may list an optional `evidence_urls.eligibility`
document. Like a materials checklist, this document alone cannot establish
a new intake, change dates or supply funding. `registered_audience.py` looks
for the full audience passage on a single current call. A project catalogue
keeps its programme introduction separate from individual project requirements.
`applicant_evidence.py` checks reciprocal links on the same host, registry
identity, fetch date and edition evidence. Regional directories must pair the
specific host with its dates and deadline. A programme-local undated FAQ
needs a current parent call and an unambiguous answer.

A partial nationality, visa or employment rule has its own
`applicant_scope` quotation and URL. It leaves the main eligibility text
intact. The record audit requires the complete registered quotation on the
matching fresh document and within its evidence budget. A missing, shared
or truncated excerpt blocks that record before model calls. The application
checklist links each condition to its own source. Eligibility to apply, a
preference for certain applicants and eligibility for aid remain separate.

The same audit check covers registered `application_materials` and
`application_references`. A quote must survive the evidence budget in full
on its own source before the audit cache can be reused. The prompt exposes
only fields present on that edition. Referee contact details and letters,
including any separate deadlines, remain distinct.

A visiting-student rule is separate from year, GPA and workload conditions.
A combined enrolment, citizenship and partner route retains its exceptions
as one option. The international shortcut includes explicit visa routes
while the worldwide filter still needs an unrestricted geographic invitation.
Parallel funding lists need the full conditions of both awards. Their
citizenship rules do not narrow the application filter. Stipend packages
retain meal counts and travel caps without implying full reimbursement.

A length-limited DeepSeek response cannot complete a record audit, even
when the partial output parses. A format retry uses the same record and
evidence. It saves space by omitting the redundant `current_value`, which
the validator reads from the record. The retry budget and the requirement
for valid evidence on every decision still apply.

`application_checklist` supplies the directory, API and saved searches.
The `condition` filter matches published notes on study, aid, English,
documents and references. A match means the source discusses that subject.
For example, referee details and a letter are distinct instructions.
`application_material_notes.py` checks dated lists and preserves separate
letter cutoffs. The submission deadline remains the application deadline.

`application_support.py` supplements benefit labels with attributed
award terms for a single edition. A conditional grant can match the
`benefit` filter. Participant fees covering board, self-paid items and
local transit cards do not establish separate grants. Selecting support
reveals the relevant note on the card when available. Counts preview a
change to one filter while keeping the others. Saved searches keep the
directory order for open editions and flag session-specific deadlines.
The build compares the directory index with the public API for access,
requirements and support. These filters never determine funding tiers.

Within the discovery page budget, explicit exchange reposts, mailing
list threads, forwarded calls and campus proxy copies fall behind stronger
programme pages. They remain available to fill spare slots. Protected
rechecks retain their place.

On two-track application forms, `track_scope.py` can attribute a country
exception to the other named track. It requires the complete, visible
referral, an exact track match, and no conflicting restriction. Only that
sentence joins the target's evidence packet. The audit reconstructs
the two pages and requires the quotation from the application URL before
the exception can reach the filters and the worldwide guide.

Applicant scope preserves qualifications that affect a decision. For
example, residence at the time of application and the country of enrolment
are separate filters. A priority group may receive preference without
excluding other applicants. Award restrictions appear under funding
eligibility and do not establish admission requirements.

For registered sources, `applicant_evidence.py` keeps related FAQ answers
together when the same call confirms the dates. For search discoveries,
`discovery_eligibility.py` can retain an attributed paragraph from a
single current page on a copy before audit. Both paths require the
original evidence. Discovery still needs official-page verification.
A daily status refresh may use the saved evidence but cannot supply
missing quotations or approve a new discovery. An explicit
`evidence_urls.applicant_faq` is read solely for audit. The registered
page and FAQ must link to each other and show the same deadline and
application link. The whole question and answer travel together. Missing
or ambiguous evidence cannot add a worldwide invitation.

A reviewed `detail_sections` entry may share its first bilingual
paragraph with the checklist. Its `check` names a specific restriction,
document or reference instruction, or a narrower meal-credit condition.
The quoted ISO dates `starts` and `closes` and the `portal` URL must
match the call. Instructions from a separate application host also
require an exact `identity` and a registered link. A change of dates or
portal drops the annotation from both places. Conflicting annotations
do not create a filter. This mechanism cannot create an award, grant
worldwide access or apply to discovery candidates.

When a registered university links to a SlideRoom application, the full
`#/permalink/program/<number>` route must match the reviewed portal.
Only the university page supplies the instructions.

For registered calls with several sessions, a shared note requires a
matching list of session names, dates and individual deadlines. All
sessions must share the call deadline or omit individual deadlines.
The longest session determines duration. A changed schedule, missing
evidence or conflicting dates suppresses the note. On verified discovery
tracks, account instructions require the named route and its matching
link in the same audited quotation. This cannot establish eligibility.

For a listing without a durable edition ID, an instruction can instead
bind to the complete record. Such entries in `data/overrides.yml` have
exactly four keys, `url`, `edition_year`, `reviewed_facts` and
`application_notes`. After ordinary overrides, `call_notes.py` checks
the exact URL, year and the existing record audit fingerprint. A discovery
result still requires its own verified status. Cite the official host or
an exact, independently evidenced application page. Login redirects and
booking tokens cannot serve as evidence.

Check both languages against the official call before recording a new
fingerprint. Never refresh these values in bulk to clear a mismatch.
Display checks use the same canonical topic labels as the directory,
only after the original fingerprint matches. The review is transient and
cannot be supplied by a scan snapshot. It has no effect on publication
or fees. A form note may explain departmental nomination or how to access
an application without listing files behind a login. SLMath's 2027
instructions require the dated nomination notice and matching menu.

The shared SLMath nomination notice describes the procedure. Each school's
preparation notes cite its own course page and bind to its own edition,
dates and portal. On an open edition, `personal-budget.js` shows a local
calculator alongside the checklist. A blank cost stays unknown. An explicit
zero counts as an answer. Only after all five costs are present does the
calculator subtract the confirmed support entered by the visitor, with a
floor of zero. It works in hundredths of a single currency, without saving
inputs, converting currencies or importing competitive awards.

The application checklist also accepts four optional short notes.
`places` states the scope of a current limit, such as a school, a funding
scheme or a nominating institution. `history` identifies the previous
intake or period. Never infer an acceptance rate from a roster or treat a
review score as a probability. `selection` describes preparation or review
criteria. `cost` records an expense, reimbursement rule or payment condition.

Each short item in `application_notes` has only `check`, `text`, `text_zh`
and `source_url`. Keep English within 175 characters and Chinese within
90. Use one item per kind per edition. A manually curated row may supply
these items under `decision_review.items` with its own `reviewed_facts`.
The constructor binds the review after filtering. A stale or ambiguous
review cannot supply checklist entries. These notes do not change search
facets, financial classification, approvals, RSS or the scanner snapshot.
The public summary may use a verified cost note if the ordinary summary
has no information. The comparison table links to `#check-<key>` on the
current edition page. Closed calls do not show live decision notes.

When replacing a retired official URL for a curated edition, keep the
published title and programme key. Copy the previous eight-digit hexadecimal
path suffix into `published_identity.detail_digest` and the catalogue edition
ID into `published_identity.edition_id`. The pair preserves existing links
and history while citations use the new sources. It stays out of scanner
snapshots. Structured `identity_key` values retain priority.

For `project_costs`, the detail text and the short fee summary also require
the reviewed end date and both official cost statements from the same
registered page. A truncated excerpt must still include the full personal
expense terms and match the reviewed text up to the cut. This changes
neither the recorded price nor the funding tier.

Open editions share an optional `application_brief` list across the public API,
detail pages and saved comparisons. Each entry contains a stable key, a label
and text in both languages, and the official URL for that specific fact.
`site_evidence.py` keeps original quotes separate from summaries. The build
checks the localized wording and citations against the API. Missing rows mean
unconfirmed. The comparison table omits rows without evidence in any column.

`decision_notes.py` fills gaps in places, selection, past cohorts and expenses.
Reviewed notes take precedence. The offline build can reuse attributed facts
from the approved record. It skips conflicting interpretations and keeps
session limits separate from whole-school capacity. These notes leave the
fee, award, recommendation, scanner output and RSS unchanged.

On an audited full scan, `decision_evidence.py` checks already fetched
single-programme pages for additional paragraphs. It requires a unique
owner, a fresh registered page, matching schedule and deadline evidence,
and room in the existing audit packet. The display copy retains each
literal quote and its URL. The same record audit checks its bilingual
interpretation and requires field-specific citations for any issue.
New `decision_*` evidence needs explicit approval of the serialized
edition. Legacy visibility alone cannot authorize it on refresh.

Run `python scripts/benchmark_decision_notes.py` for the offline excerpt
regression. It scores the four parsers against required terms and hard
negatives. Site-wide recall requires a separate sample of complete pages.

`application_access.py` separates enrolment, nationality and admission
preferences from award conditions. `application_requirements.py` distinguishes
teaching language, proficiency, supporting documents and referee instructions.
`application_study.py` keeps age and enrolment conditions tied to the relevant
date, term or attendance period. `application_fees.py` checks prices and
their qualifiers against the fee evidence before showing distinct rates.
Lodging, meals and travel remain separate from the listed fee.

The optional `pay` row uses the published unit and currency, including
weekly rates, instalments, payment on completion and institutional limits.
`stipend_terms.py` keeps payment details alongside its verified awards.
`application_pay.py` also recognizes complete offers and checks the dates,
payment period and any stated totals. The two language summaries no longer
take the first currency token from an unrecognized paragraph. A participant
budget can include travel or food. The site never adds those benefits to the
award to estimate take-home pay.

`application_board.py` and `application_travel.py` distinguish meals from
allowances, free accommodation from reimbursement, travel limits from
exceptional review thresholds and local transport from fares to the venue.
Every row links to the supporting page. The comparison keeps the funding tier
and omits a repeated summary only if its exact localized text already appears
in a linked fee or pay row. These presentation rules do not change ranking
or eligibility.

`application_materials.py` captures literal lists on registered single-edition
pages. Programme assembly preserves each quote's source. After extraction,
`application_documents.py` can supplement a record from one registered,
directly linked page on the same host with a matching application deadline.
An optional `evidence_urls.materials` page also needs a link back to the
programme. It stays outside the documents used to establish the edition,
dates or funding. The audit receives the original excerpts from fresh,
unshared pages. The checklist distinguishes contacts, letters, online
recommendation forms and optional submissions. A status refresh uses the
existing snapshot without fetching pages or approving new evidence.

`nomination_evidence.py` checks SLMath's listing, menu, PDF, edition identity
and nomination dates before citing a separately hosted notice for eligibility.
The previous snapshot can cite only its specific verified 2027 attachment.
The checklist names both eligible groups and the nominating director only
when the verified notice states both routes in full. Nomination alone
does not establish a reference letter requirement or an award.

`funding_edition.py` blocks a conflicting award year. A fresh scan may replace
the old quote only when the current schedule and support section match on the
same registered page. The normal review and publication checks still apply.
When a navigation label displaced a real award, a uniquely identified
stipend, housing and travel paragraph may supply the full quote on a fresh,
dated single-programme page. A paper title within a journal citation cannot
by itself establish hybrid attendance. Changes to reviewed fields still
require a new successful audit before publication.

An eligibility summary can link to a separate same-host HTTPS page.
Discovery records require a verified quotation for this link. An archived
edition retains a safe eligibility reference but drops guide links.
Travel awards administered exclusively by outside organizations are grouped
with conditional support when the evidence only refers applicants to those
awards. Venue filters accept explicit country labels, unambiguous US
city/state pairs and single attendance statements consistent with the region.

In `api/opportunities.json`, `_citation` documents the edition URLs under
`language_urls.en` and `language_urls.zh-Hans`, the organizer's `source_url`
and the separate `application_url`. The site-wide `source_scan_date` may be
unknown. The `deadline_refresh_date` records when statuses were calculated.
RSS items retain their original links and GUIDs. Alternate links use the
actual rendered detail paths for the same edition. A detail page exposes
`#application-status` and named evidence targets such as `#evidence-fee`
only where the corresponding field is available. Numbered legacy fragments
still work. The optional browser check follows citations with scripts disabled.

The deadline column offers Google Calendar, Outlook and ICS. For open
editions, `site_cutoff.py` may derive an optional API
`application_cutoff` from a cited deadline. The quote must give a matching
day and year, time and unambiguous zone. Cards, details and the planner
show `official` with `utc` in English or `beijing` in Chinese. Integrity
checks compare both detail pages to the API and require a citation.
Single and bulk exports mark one minute starting at the cutoff. Ambiguous
times and missing zone data keep all-day events. Sessions also default to
all-day events unless every session shares one verified application window
with matching dates, times and cited official page. `deadline_clock.py`
can preserve a more complete quotation for a date already selected during
extraction. Status and sorting still use the official date.

Edition-specific notes in `detail_sections` can supply a bilingual overview
or applicant profile on the detail page if the corresponding text is absent.
These notes and additional context require the official host, identity,
start date, deadline and application URL to match. Their links stay visible.
They do not supply evidence to the checklist, overwrite approved fields or
change the funding tier. Documents and referee instructions use separate
checks, so a name, a letter and a certificate can carry distinct instructions.

When the official listing points to a separate application guide, an editor
can pin its exact HTTPS URL in `reviewed_form` on the matching edition rule.
Only documents and references may use this citation. The approval is rebuilt
from the current rule and never accepted from the saved candidate. Form IDs
in query strings must match the registered URL exactly. For a research stay
without fixed dates, the year, deadline, identity, timing type, duration in
days and original duration text must match before editorial notes are used.
This exception cannot update fees or other reviewed fields.

For a time-limited in-person rate, both the amount and the closing date
must agree with the same cited registration page. A verified future
`registration_notice` can postpone an open listing while the corrected
opening date awaits the normal publication audit. It cannot reopen a call.

Run `python -m research_school_radar.discovery_replay --fail-on-loss`
with private `*.discovery.json` paths to compare queue selection within
the original seat budgets. Check the caveats about missing ranking inputs.
The report separates programmes from repeated observations and excludes
labels added after each run. Replay runs offline without snapshot
writes and cannot establish publication yield.

The generator also writes `site/sources.html` and `site/sources.json` from
`config/sources.yaml`. Full-scan health from `latest_scan_manifest.json` is
joined by the immutable registry `health_id`. Keep this ID on renames and URL
changes. Old snapshots can use an unambiguous name or exact source URL.
Ambiguous history starts fresh and a URL change prompts a retry. The scanner
identity, programme keys and audit cache keys are independent. The page shows health, last successful scan and
consecutive failures alongside source metadata. The homepage separately shows
the last full source-scan date and the daily deadline-status refresh date; a
source scan older than four days produces a warning instead of an implied daily
crawl claim.

CI runs Ruff and pytest on Python 3.10, 3.12 and 3.13. A production-surface
build then validates sitemap coverage, canonical and sharing URLs, event markup, reciprocal
`hreflang`, internal links, public API structure, programme references and the
absence of scanner/debug artifacts before deployment. The page inventory is
independent of the sitemap so excluded pages still receive link checks.

It also writes `site/feed.xml`, an RSS 2.0 feed of curated, funded/low-fee, and verified self-funded open opportunities. Ordinary official listings and closed library entries never enter the feed.

## Financial Access Rule

The low-fee recommendation uses `maximum_unfunded_fee_eur` (EUR 400 by
default). Participant benefits require explicit evidence. Competitive awards
are shown separately from guaranteed support. Verified self-funded and
unstated-cost records use the separate directory checks in `publication.py`.

`extract.py` recognizes common currency codes and symbols, free participation, and fee ranges. For a range it uses the highest amount. Supported currencies are converted through the fixed `financial_access.approximate_currency_to_eur` map in `config/profile.yaml`.

These fixed reference rates require no exchange-rate API. An uncertain
conversion cannot qualify a programme for a low-fee recommendation.

No backend server is required. The filters operate on HTML `data-*` attributes generated for each table row.

The public table intentionally hides internal ranking fields such as region priority and failed hard conditions. Those fields remain in the non-deployed `site/candidates.json` build artifact for maintainers and validation. GitHub Pages exposes only the clean `site/api/opportunities.json` product API; scanner records and review queues are removed before publication. Scanner titles link to an internal detail page; official-page actions are rendered only for validated HTTP(S) URLs.

After pushing to GitHub, configure Pages to serve the `gh-pages` branch. The
daily GitHub Actions refresh publishes the latest committed snapshot. Run the
workflow manually in `ai` mode only when a cloud-side advisory scan is
specifically needed; routine full collection remains local on
Monday/Wednesday/Friday.

### Custom domain and saved lists

Use `https://summamap.com/` as the public base URL. The root opens in English.
Keep [English](https://summamap.com/en/) and [简体中文](https://summamap.com/zh/)
at their existing language paths. Every build writes `summamap.com` to
`site/CNAME` so replacing the contents of `gh-pages` preserves the domain.
Use your own hostname for a fork.

1. Before enabling redirects, ask readers to export a backup from **Saved → Transfer → Download backup** on the old site. [Browser storage is scoped to the origin](https://developer.mozilla.org/en-US/docs/Web/API/Window/localStorage). Readers can [import the JSON backup](https://summamap.com/en/saved.html#transfer) and review the merge on the new domain.
2. [Verify the domain on GitHub](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/verifying-your-custom-domain-for-github-pages) and keep the verification TXT record in Cloudflare. Set `summamap.com` as the repository’s Pages custom domain before directing web traffic there.
3. In Cloudflare, set the apex A and AAAA records to the [GitHub Pages addresses](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/managing-a-custom-domain-for-your-github-pages-site) and point the `www` CNAME to `lione12138.github.io`. Use [DNS only](https://developers.cloudflare.com/dns/proxy-status/) for both. GitHub Pages handles the redirect from `www` to the apex.
4. Enable **Enforce HTTPS** once the certificate is ready. Check both homepages, a legacy project link and the `www` redirect. Confirm the new hostname in Cloudflare Web Analytics and Google Search Console, then submit [the sitemap](https://summamap.com/sitemap.xml).

## Curator Workflow

The project separates automatic discovery from curated publication.

```text
scanner output
    -> reports/YYYY-MM-DD.md
    -> site/candidates.json
    -> maintainer review
    -> data/opportunities.yml
    -> public curated layer
```

The intended workflow is:

1. The scanner finds candidates and near-matches.
2. Maintainers inspect the official source page.
3. Deadline, funding, duration, mode, and eligibility evidence are checked.
4. High-confidence records are added to `data/opportunities.yml`.
5. External contributors can submit opportunities through the GitHub issue template.

This mirrors the useful part of curated platforms: automatic discovery helps, but trust comes from review and clean structured records.

## External Submissions

The repository includes:

```text
.github/ISSUE_TEMPLATE/submit-opportunity.yml
```

Contributors can submit:

- title
- official URL
- organizer
- opportunity type
- location
- duration
- deadline
- mode
- funding evidence
- optional topic tags
- eligibility
- notes or risks

This gives the project a lightweight community submission path without building a custom backend.

## Doctoral Schools Scope

The scanner keeps `doctoral school` as an opportunity term because many European and research-network training events use labels such as doctoral school, PhD school, graduate training school, or doctoral training school for short seasonal research training.

The scanner should not collect PhD degree admissions, PhD positions, full-time doctoral programmes, or ordinary graduate school enrollment. `config/profile.yaml` documents this scope, and `parse.py` excludes common degree-recruitment phrases before treating a page as an opportunity.

## Analytics

GitHub Pages does not provide a long-term public analytics dashboard for the generated website. The project supports optional client-side analytics through `config/site.yaml`.

Default:

```yaml
analytics:
  provider: none
  cloudflare_token: ""
  goatcounter_code: ""
```

Cloudflare Web Analytics:

```yaml
analytics:
  provider: cloudflare
  cloudflare_token: "your-token"
```

GoatCounter:

```yaml
analytics:
  provider: goatcounter
  goatcounter_code: "your-dashboard-code"
```

When analytics is disabled, no tracking script is injected. When enabled, the dashboard lives in the analytics provider, not inside this repository.

## Optional Controlled Discovery Search

The default scan does not scrape Google or other search-result pages. Broad
discovery requires `--include-discovery` and at least one configured search client.
Before fetching, social domains, excluded programme types, explicit past years,
missing programme signals, and missing official signals are rejected. A small
set of commercial collection domains can contribute title leads within the
discovery budget. The scanner skips those pages and issues a second query
to locate a canonical university or institute page. Accepted official results remain labelled as discovery sources
and still pass normal extraction and hard filters. Broad discovery is separate
from Brave's same-domain field refinement in the AI follow-up stage.

```powershell
$env:SERPER_API_KEY = "..."
$env:BRAVE_SEARCH_API_KEY = "..."
python -m research_school_radar.cli scan --include-discovery --enable-semantic --enable-llm-extraction
```

This combined command runs broad discovery first. Candidates and known
official-source pages then enter the normal evidence pipeline. During refinement Brave
may search only within an already known official domain when important fields
remain unresolved. Either stage can also be enabled independently. For example,
to use only precise Brave follow-up with the fixed source registry:

```powershell
$env:BRAVE_SEARCH_API_KEY = "..."
python -m research_school_radar.cli scan --enable-semantic --enable-llm-extraction
```

Without either key, the project still runs normally using fixed sources and
links already present on official pages.

The GitHub Actions `discovery` checkbox applies to manual `audit` and `ai` modes and
requires `SERPER_API_KEY` or `BRAVE_SEARCH_API_KEY` in repository secrets.
Scheduled local full scans enable discovery. Status refreshes never search. The workflow
also accepts the compatibility secret name `SERPER_SEARCH_API_KEY`.

Semantic ranking may retain up to 150 pages for evidence analysis. Before the
DeepSeek request, a second deterministic gate rejects listing/generic pages,
pages with only explicit past years, already-past candidates, weak programme
signals, and weak detail signals. DeepSeek receives at most 80 surviving pages.
The filter counts are written to `ai_extractions.json` and the audit report.

For production evaluation, select manual `audit` mode. It executes the same
bounded AI scan and validation gates, writes `audit/search-audit.json` and
`audit/search-audit.md`, and uploads the audit plus generated evidence sidecars
as a 14-day workflow artifact. Audit mode never commits `data/latest_*` and
never writes `gh-pages`, even when every validation gate passes.

## Optional Headless Rendering

Most sources return their content in the served HTML and are fetched with `requests`. A minority render content client-side, so the served HTML is an empty shell. Such a source can set `render: true` in `config/sources.yaml`, and the scanner loads it in headless Chromium via Playwright instead.

Playwright is an optional dependency. Install it with:

```powershell
pip install -e ".[render]"
python -m playwright install chromium
```

When Playwright is not installed, a `render: true` source falls back to a plain request automatically, so the default workflow stays lightweight. The optional AI workflow can install and cache the browser so rendered sources work in CI when that path is enabled.

## Direct Collectors (JSON APIs and structured listings)

A site that renders its listing client-side (a single-page app) returns an empty HTML shell to `requests`. This is ordinary client-side rendering, not anti-scraping. The page-by-page pipeline cannot read it, but two things often can:

- **its own JSON API** — when the app fetches data from a public endpoint, calling that endpoint directly returns clean structured records (exact dates, deadline, price) with no browser; or
- **its server-rendered listing** — when the listing page itself carries each event's dates and location inline (only the detail pages are empty), the listing is parsed directly.

`src/research_school_radar/api_sources.py` holds these collectors:

- **IHE Delft** — course catalogue from `https://www.un-ihe.org/api/v1/...`; each upcoming edition maps to a candidate at full confidence (exact dates, deadline, fee).
- **ELLIS** — the events listing is server-rendered with each card's date range and location, so the listing is parsed into candidates even though the detail pages are an empty shell.
- **SIB** — embedded Bioschemas `Course` / `CourseInstance` records provide exact course dates, modes, locations, fees, and stable detail URLs.
- **SICSS** — the official locations catalogue is split into independent institutes, preserving each site's dates, location, free-tuition evidence, and application URL.

`api_sources.py` returns `(candidates, errors)` and isolates exceptions per collector.
The optional `CollectorOutcome` carries fetch health, stale fallback counts
and evidence pages when available. Disabling a registry entry disables its collector.

Not every JS-rendered site can be reached this way. Some expose no usable data endpoint and load content only after interaction (e.g. CUAHSI). A few sit behind active bot management such as Cloudflare's challenge (e.g. IIASA), which blocks even a real headless browser; these are left disabled rather than circumvented.

## Local Development

Install and run:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m research_school_radar.cli scan
```

Run tests:

```powershell
pytest
```

Run without network:

```powershell
python -m research_school_radar.cli scan --offline-sample
```

Look under `logs/offline-sample/` for the report, site, candidate snapshot
and seen state. Explicit output directory flags override these defaults.

## Current Limitations

The current implementation is useful but still early.

- Extraction is rule-based, so unusual page layouts can produce uncertain fields.
- Dates and deadlines share one date parser, which understands ISO (`2026-03-08`), day-first (`8 March 2026`, `1st March 2026`), month-first (`March 8, 2026`), abbreviated months (`15 Jan 2026`), numeric (`8/3/2026`, `08.03.2026`), and compact ranges that share a month or year (`June 9-14, 2025`, `9-14 July 2027`). Deadlines tolerate filler words between the keyword and the date (e.g. "deadline was extended until 8 March 2026"). Month-only dates ("March 2026") are intentionally treated as uncertain.
- Funding detection covers grants, scholarships, bursaries, qualified fellowships, tuition and fee waivers, stipends, and covered accommodation/board/lodging/meals/travel, and suppresses negated statements (e.g. "no financial support is foreseen"). Ambiguous wording such as a bare "fellowship" (which can mean a membership grade) requires an availability cue, but unusual phrasing can still slip through.
- Fixed exchange rates require occasional maintenance and intentionally trade precision for a free, deterministic workflow.
- Listing, calendar, navigation, and landing pages are filtered out: a candidate must have either a deadline or exactly one event date range (several ranges without a deadline indicates a calendar) and a non-generic, non-section title; pure language courses (CEFR level transitions) and degree recruitment are also excluded. Genuine opportunities with no machine-readable date can therefore be missed until their details are published.
- No curator UI exists yet; `data/opportunities.yml` is edited manually.
- No email digest is generated yet.
- No automatic PR or issue creation exists for promising new candidates.
- Field-level evidence exists for many extracted fields, but a richer per-field confidence model and public evidence UI are still incomplete.
- JavaScript filtering works on the static page, but there is no persistent user preference state.

## Suggested Improvements

High-impact next steps:

1. Add richer field-level confidence scores and public evidence snippets for deadline, funding, duration, and mode.
2. Replay missed editions against existing collectors before adding a parser. Measure extra correct editions and requests.
3. Add a review command that promotes a candidate from `site/candidates.json` into `data/opportunities.yml`.
4. Add GitHub Action logic to open an issue or PR when a strong new candidate appears.
5. Add weekly email, Telegram, or newsletter digest support.
6. Improve date extraction with richer patterns and page-specific adapters.
7. Add an archive page so historical daily reports are browsable from the website.
8. Add screenshots or an example report section for the README.

Medium-term direction:

```text
trusted source scanner
    + contributor submissions
    + curator review
    + static public database
    + RSS/newsletter distribution
    + transparent evidence and risk labels
```

This would move the project from a daily scanner toward a credible vertical opportunity platform for research training.

## Design Principles

- Precision is more important than recall.
- Near-matches are never presented as fully qualified.
- Deadline and funding evidence should be preserved whenever possible.
- A simple reliable scanner is better than an opaque autonomous browsing system.
- DeepSeek assists with extraction, audit and translation. The scanner controls network access.
- Curated quality matters more than raw volume.





## Publication corrections and withdrawal state

Complete dates are excluded from yearless deadline matching, so a year such as 2026 cannot become a second day-of-month candidate. Evidence-backed high/critical record-audit issues gate homepage publication even when the model verdict is `needs_correction`; lower-severity suggestions remain advisory. Scanner and RSS records remain separate.

Schema-v2 snapshots additionally carry optional `withdrawn_editions` (edition ID and detail path). Daily refreshes preserve this state. Known non-public editions are removed from the durable programme catalogue, and already published detail/programme/topic URLs render bilingual, non-indexable withdrawal notices without old dates, funding claims or event JSON-LD. Editions absent from a scan are still preserved unless explicitly withdrawn. A verified correction can restore the edition; organizer corrections move it between fallback programme identities rather than duplicate it.

`scan_quality.py` records scanner/public/review counts, missing-field counts, and per-source candidate and open-listing counts in full-scan manifests. Exact page provenance takes precedence; hostname attribution is used only when one configured source owns that hostname, otherwise records are reported as unattributed. Sources with at least five consecutive failures trigger a log warning and a bilingual homepage coverage warning independently of the aggregate transport-success gate. Per-source output counts describe the last full scan, not the daily refresh.

The publisher calls the reusable test workflow and waits for lint, the Python test matrix, wheel asset/isolated-render checks, and snapshot site-integrity validation before scanning or publishing. `python scripts/check_wheel.py` checks all package-owned web assets against the built wheel and renders a programme using the extracted distribution outside the editable checkout.

## Responsive browsing and UI checks

The homepage separates open applications and past editions into independently searchable views. Search values, view selection and open-list pagination are encoded in URL parameters; reloads, language links and browser history preserve the selection. Both sections remain linked and available without JavaScript. Topic links appear before the results and supporting methodology is collapsed, with hash navigation reopening its containing disclosure.

Mobile cards use a single content column and real, localized status text rather than CSS-generated bilingual attributes. The shared native navigation menu retains language and theme controls. Coverage warnings remain visible at every width. Detail pages retain escaped original evidence in per-field disclosures; calendar menus share styles across page types. Source rows expose primary health fields and expandable coverage details, with search and health filters. None of these presentation changes modifies public eligibility or scanner records.

Optional browser validation: install the existing `render` extra and a Playwright Chromium runtime, then run `python scripts/check_site_ui.py --site-dir site`. `--browser-executable` selects an existing Chromium installation; `--screenshots` writes visual review artifacts. The check serves files only on loopback and tests the generated snapshot plus synthetic long-title and multi-page fixtures at 360, 390, 768 and 1440 pixels in both languages. It checks navigation, filtering, URL restoration, pagination, calendar/evidence interactions, source filters and light/dark button contrast. It is separate from the offline pytest suite and needs no API keys.

## Programme evidence and source coverage (2026-09-21)

A source can declare `evidence_urls` (programme/application/fees). These URLs are fetched explicitly in the existing bounded collection pass; this is not recursive crawling. With an explicit `programme_key`, `programme_evidence.py` merges a dated root record with registered same-edition pages. Programme dates, application conditions and costs have separate authoritative page roles. Prior editions and unrelated pages are excluded. `Candidate.evidence_sources` preserves field URLs through snapshots and the record audit. This deterministic enrichment does not alter the AI isolation policy.

ECMWF uses the complete Indico training catalogue; `training course` is a supported programme term. IAHS Academy discovery is limited to dated links on the official IAHS domain; its adapter retains the general fee and conditional reduced fee separately. Eurac reads its explicitly stated full two-week period instead of mistaking its two venues for optional sessions. Essex has one registry entry with an explicit application-page link. LASER is retained disabled because the official foundation says the school is paused.

Per-source `fetch_health` is distinct from `extraction_health` (`records_found`, `no_records`, `unavailable`). `extracted_records` counts pre-deduplication candidates; `scanner_records` remains the post-deduplication count. Consecutive empty scans are tracked for investigation, never treated as proof of a discovery miss. Legacy snapshots show extraction coverage as unmeasured. HTTP/browser challenge pages are failures, not healthy zero-result pages.

Windows task registration adds three failure retries at 15-minute intervals and a hidden PowerShell window. Browser-backed sources require `python -m playwright install chromium --only-shell` after Playwright upgrades. The 2026-09-21 interrupted task had no scan log; the exit status establishes interruption but not its external cause.


Sources may opt into `tls_trust: system` to use native truststore certificate validation (including linked evidence requests), without disabling TLS checks or modifying global SSL. SZN uses its official course catalogue and extracts only Joomla article content to exclude navigation dates. ESSLLI uses the official Tartu 2027 host with a scoped adapter separating instructor proposals/support from student registration; its annual host URL needs edition rollover review.


The SLMath pilot uses `collector_north_america.py` and `structured.py` to map
typed JSON fields directly to dated school records. Each row retains an evidence
link to its location in the catalogue. A venue by itself cannot establish attendance mode.

For a shared call, `pdf_evidence.py` reads a small annual PDF linked by the official
catalogue. Requests are restricted to approved HTTPS hosts, with no redirects
or stale fallback. A validated HTTP 304 can reuse the extracted page text.
The notice must match the year and contain exactly one schedule entry with
the full school title and dates. Only then can the collector add residential
attendance, eligibility and the department's nomination window. Students
need a nomination by their Director of Graduate Studies. Institutional quotas
make support for local expenses and partial travel conditional. Extra places
may be self-funded. Older fee amounts are never carried forward. A missing,
unreadable or mismatched notice leaves only the catalogue record for review.

CRM follows up to 20 school activity routes and requires rendered detail markup.
Named SMS and CRM-PIMS probability editions share an identity across the two
catalogues when dates match. TRISEP and Perimeter use scoped page extraction.


`collector_us_modules.py` adds registry-controlled `sismid` and `sisg` collectors. It reads individually selectable modules from dated tables, never concatenating their outer institute window. `us_school_adapters.py` repairs DL4SCI inline text and isolates ORNL NNS programme evidence. Fees expressed as ceilings remain non-exact; conditional registration waivers retain their restrictions. Incapsula error bodies are rejected as transport-content failures.


Australian collection uses registry-controlled `acspri` in `collector_acspri.py` and scoped AMSI Winter School/ACAN/ANSTO/UNSW Economics adapters in `australia_adapters.py`. ACSPRI preserves offering identity, counts explicit teaching dates, separates online/in-person variants and reads standard fees from their own price pages. Early-bird dates remain distinct from application closure. Exact adapter fees may use the configured currency conversion; explicit unknown amounts remain unknown. Adapter mode/status evidence is preserved. See `AUSTRALIA_SOURCES.md` for verification and the disabled AMSI Summer School date conflict.

ANSTO uses the EOI closing date rather than accepted-applicant registration. UNSW Economics full-programme dates and general fees cover both courses; individual half-programme durations are not inferred. Both entries use explicit programme identity.
Asian sources include the registry-controlled `icts_schools` collector in `collector_asia.py`: bounded official school-card discovery, scoped programme-body extraction, and per-detail error reporting. `asia_adapters.py` preserves AstroAI edition identity, venue and conditional funding. Access-blocked NUS IMS remains disabled. See `ASIA_SOURCES.md`.
`collector_neutron_japan.py` joins the 2026 Japanese Neutron and Muon School's official About/Application pages with mandatory edition, language, fee, extended-deadline and radiation-worker eligibility evidence. `asia_adapters.school_body` scopes VIASM details before generic exclusion and extraction; its adapter reads the actual title, labelled venue and explicit free registration. These entries require annual edition URL review.
`collector_ncts.py` is an edition-scoped NCTS QFT collector with explicit teaching-day count, registration window, temporary online delivery and conditional dormitory support. The CAMP adapter in `asia_adapters.py` recognizes the official intensive research course and separates its extended application deadline from the course dates.

`csha_adapter.py` recognizes only verified CSHA course IDs, reads banner identity/date fields and edition-labelled USD pricing, and preserves conditional stipend requests. It avoids treating sponsor logos as student aid or mixing USD/CNY amount pairs.


### Evidence-based financial and topic normalization (2026-09-25)

The extraction pipeline now separates source fields from a pure financial projection (`financial_normalization.py`) and evidence-scoped topic classification (`topic_taxonomy.py`). Raw pages remain in the HTTP cache; `fee_evidence`, `funding_evidence`, `evidence_sources` and `topic_evidence` retain the audit trail. This is an incremental middle layer, not a replacement crawler or a new fact database.

`FinancialTerms` separates stated/provisional prices, original-currency fee options and their conditions, offered/conditional support, included/covered accommodation and meals, and travel assistance. It is recomputed from the final candidate so merges and advisory edits cannot leave a stale qualification decision. Public API records include this clean projection; scanner evidence remains private. A conditional award alone does not qualify a record as funded or earn funding ranking points. The regular fee still determines low-fee or self-funded access. Clearly marked provisional official prices remain visible within the existing self-funded directory limits and enter review; they are not represented as confirmed prices. Original fee currencies and eligibility-dependent tiers appear in both languages.

Topics now have primary/secondary roles and supporting excerpts. Matching uses scoped programme content and word boundaries, excludes related-content containers, and distinguishes a satellite event from satellite research. A governance programme's AI content becomes secondary AI governance. Topic landing pages use primary topics. Snapshot v2 remains backward compatible through optional fields; older records fall back to legacy topics. DeepSeek topic additions must have resolved official evidence and pass the same context gate; generated summaries cannot supply evidence. The extraction prompt/cache version is `v10-access-evidence`.

The review queue records provisional fees, unsupported funding claims and conditional support needing clarification, alongside a separate field-completeness measure. Legacy extraction confidence remains a heuristic, not a calibrated correctness probability. The whole-record audit checks conditional-support/funded-status contradictions. Publication safety gates and scanner/display separation remain in force.

ALPS joins explicitly registered root, application and fee pages for the same
edition. Refresh applies corrections from `data/overrides.yml` without changing
the full-scan snapshot. A correction that changes audited facts invalidates
their approval until they pass another audit.


Follow-up validation: `financial_evidence.py` extracts per-benefit evidence facts for accommodation, meals and travel. Negative and contrasting clauses are handled before positive coverage; contradictory coverage fails the public hard gate and enters the record audit. Provisional prices cannot supply a low-fee recommendation or ranking bonus. Self-funded cards/details explicitly label provisional fees. No-network refresh adds `normalization_review` to the private site's review payload; the historical full-scan queue and its AI advisory data are retained, and the source data queue is unchanged. The live view is recomputed so resolved issues disappear. AI enrichment preserves primary classification for legacy tags without inventing supporting evidence for them.

Topic vocabulary now recognizes hydrologists/hydrological and Japanese neutron/muon names. Maintained related facets map hydrology to water resources and geoscience, and neutron/muon science to physics. These facets are taxonomy inferences from the retained source excerpt, not verbatim source labels.


GGI source onboarding (2026-09-26): four explicitly registered school edition pages use `ggi_adapter.py` to read the school marker, heading, event dates and application deadline. Workshop/listing URLs do not activate this adapter. Limited accommodation support is retained separately from tuition; unknown fees and delivery mode remain subject to normal publication gates. Imbizo is registered disabled pending its January 2027 application opening and extraction validation. Registry additions require a subsequent gated full scan before they can contribute public records.


## Discovery publication and runtime isolation (2026-09-28)

Scheduled full scans use an independent persistent clone via `run_scheduled_scan.ps1`;
its file lock prevents overlapping runners. The checkout uses committed main, separate
generated state and local ignored credentials. Developer edits are neither copied nor reset.
The existing publishing script retains all health, AI-output and retention gates, pending
push recovery and the sole GitHub Pages writer. A dirty runtime exits nonzero.

Discovery adds ordinary Page inputs with layer `discovery`, capped at 24 base queries,
8 resolution queries and 40 new result pages. URLs and every redirect are checked for
public DNS addresses; HTML fetches have time/size/redirect bounds. Search errors remain
visible and fixed-source scanning can continue. The registry is never mutated.
The existing record audit must affirm official source, research-training identity and
the fetched application route using valid evidence IDs and literal fetched-page excerpts.
Discovery records need an evidence-backed audit. The display copy stores
`discovery_verified`. Offline refresh also checks the snapshot's
`publication_audit` when present and reruns deterministic publication rules.
Scanner records never inherit AI text.
Existing audit sidecars serve as the private rejection record; subsequent scans retry
through the existing evidence cache. No separate quarantine state machine is introduced.

The offline benchmark fixes the date, replays 30 captured official-page cases and ten
synthetic boundaries, and reports extraction recall separately from publication precision
and recall. CI checks both aggregate and per-case regressions. It is not a measurement
of whole-web discovery recall; see `benchmarks/README.md` for limitations.
Cases may also specify `expected_fields`; mismatches are reported as `field_errors`
and fail the regression test. VIASM covers organizer, registration-fee scope,
dates, evidence, summary and eligibility independently of publication counts.

Detail pages can carry optional `Candidate.detail_sections`, independent of the
short card summary. Each editorial section requires English and Chinese headings
and text plus a safe official-source URL. Edition-scoped overrides supply verified
course topics, application instructions and cost explanations for current records.
Snapshot loading and override application normalize these sections; templates
escape text and preserve paragraph breaks. These sections do not affect ranking
or eligibility and are not generated by the advisory LLM. Unknown information is
not expanded into invented programme content.

Serper handles general discovery. If its key is absent, the configured Brave client runs
the same bounded queries and records that fallback explicitly. Missing both keys
skips discovery with a visible warning; it never relaxes publication validation.
Search result captures in `reports/*.discovery.json` remain private and ignored.

Malformed programme leads may contribute one additional official-link hop (two
links per lead, eight requests per scan). Recovered pages use the safe discovery
fetcher and retain discovery trust through extraction and record audit. Aggregator
pages cannot publish by inheriting a registered parent's source layer. ICTP's
structured calendar prioritizes open, future training calls within the existing
link budget. Registered programme evidence also supports an explicit `venue` role.

`python -m research_school_radar.coverage_benchmark` replays the October official
captures at a fixed date, checking field semantics, publication tiers and bounded
link discovery separately. See `docs/COVERAGE_AUDIT_2026-10-21.md` for limitations.
Programme identity repair requires matching organizer, title, dates, location and
sessions; explicit IDs win over fallback IDs, and edition aliases preserve lookups.

`Candidate.source_conflicts` preserves contradictory official facts across snapshot
refreshes. Such records enter review and cannot appear in any public tier. Audit
evidence selection retains distinct windows and organizer/eligibility signals.
Provider/JSON extraction failures are not reused as successful cache entries;
record-audit JSON retries keep the same evidence and request a valid named schema.
An interrupted DeepSeek connection, including an unexpected TLS EOF, can use
the remaining `record_audit.max_attempts` with the unchanged prompt after a
short delay. HTTP errors, certificate failures and read timeouts do not trigger
this retry. An incomplete audit still blocks snapshot replacement.
Field extraction shares a single retry between an interrupted connection
and an empty or malformed response. For a formatting failure it requests
compact JSON from the same snippets, preserving price tiers and restrictions.
The parser and evidence checks are unchanged.

## Seasonal research cohorts and announced calls (23 November 2026)

`programme_scope.py` shares narrow summer student/research programme vocabulary.
Generic internships remain outside discovery; extraction requires a seasonal
cohort, research-group/project, institutional, duration and application signals.
Semester programmes are excluded in extraction, filtering and public tiers.
Aalto and HZDR have explicit source entries; flexible eight/twelve-week research
placements retain stated duration without inventing exact event dates.

Announced calls use `application_opens` and literal `opening_evidence`, preserving
both in snapshot serialization. The separate homepage Opening soon section
requires future opening/deadline evidence, official provenance, acceptable mode
and duration, and no other hard failures. It does not change open counts or RSS.
An announcement without a documented opening date stays in review. Refresh
may open a previously audited announcement within its application window
when its facts, evidence and policy still match the approval.

Bounded discovery reserves up to four of its existing 24 queries for sources with
at least three consecutive empty scans. Daily rotation prevents starvation, and
exact-host filtering rejects off-domain responses. These remain discovery records
subject to normal extraction, audit and deterministic publication, with no source
promotion. Missing search keys keep the normal safe degradation behavior.

Flexible research schedules persist `flexible_research_dates`; advisory AI cannot
fill precise start/end dates for such records. Duration evidence remains the
literal research duration rather than an application-period date range. The
public API exposes this date flexibility alongside the existing duration fields.

## Diagnosing coverage and measuring discovery

The full scan keeps fetch status separate from the count of inputs to extraction.
`coverage_stage` distinguishes transport failures, missing eligible pages, linked
page failures, extraction without candidates, empty collectors and actual output.
`quality.coverage_stages` counts source names. The directory supports
`?health=repeated-empty` for three or more consecutive successful scans without
candidates. These counts do not estimate the number of programmes on the web.

Each full scan also records one `yield_signal` per attempted source and totals
them under `quality.source_yield`. Deferred sources stay out of the denominator.
An active public record takes priority over a scanner candidate. Unpublished
scanner records can pinpoint a missing attendance or duration check, closed
editions and unconfirmed deadlines. For healthy inputs without candidates,
`future_dates_and_call` means one training page contains both a future period
and a future application deadline. They can still refer to different editions.
`future_dates`, `application_signal`, `past_dates_only` and `no_dated_signal`
record weaker observations. No signal grants publication or supplies a field.

For healthy sources at `no_extraction`, `source_health[].extraction_blockers`
lists the reasons observed when individual pages were skipped. Each reason
counts once per source in `quality.extraction_blockers`. Several pages can
fail for different reasons, so totals overlap. `unattributed` means no
instrumented extraction gate reported a reason.

Extraction counts are taken before editorial exclusions. A source whose
records are all removed by an explicit override has the yield signal
`excluded_by_override`. These records do not enter the scanner snapshot
or the public site. Deduplication alone never sets this signal.

For explicitly scheduled training, the scanner separates student applications
from recommendations, offer acceptance and workshop proposals. A full
academic network name or a statement about credit recognition can be
isolated for the degree check, while other recruitment text stays in scope.
An optional conference does not extend the course. A scholarship cutoff
cannot stand in for a missing enrolment date.

For a registered call the scanner keeps teaching dates separate from
application windows and payment deadlines. It can check a dated timetable
against two rounds for the same class, or corroborate a cutoff across
registered programme and application pages for one edition. It retains the
original attendance and award text. A stipend can coexist with self-paid
housing, and a limited travel award does not change guaranteed lodging.
The ordinary fee and any restricted or early rates remain distinguishable.
All recovered records still pass through the existing publication checks.

The four source-recovery queries still share the 24-query discovery budget.
They use same-host results, rotate eligible sources and distinguish research
cohorts, field schools and other named formats. Dated or application-bearing
pages prompt a search for application instructions. Explicit empty listings,
empty direct collectors, failures and stale sources are skipped. A website link
in a dated listing or a fellowship link within one school can reach extraction
under the existing link cap. A link caption alone cannot validate the edition.

A missing mode can be resolved from an event room and address with matching
start and end dates, a dated teaching location, or explicit cohort attendance
evidence. The original quote travels with the record. A venue in a navigation
menu, an applicant's housing allowance, or an organizer's address alone is
insufficient. Explicit application dates and school periods are handled
separately. Conflicting opening dates are held back.

The text parser excludes payment milestones from application deadlines,
including dates that omit the year. Limited attendance grants require an
explicit offer to selected participants in a single open call. A separate
financial support window prevents this inference from the general deadline.
An admission FAQ with a separate application checklist can supply a complete
literal answer. The model field for eligibility is capped at 1,100 characters.
Longer values are discarded to avoid dropping conditions mid-sentence.

A fresh source response or a revalidated 304 counts toward the 70% coverage
gate. A source page or direct collector relying on `stale_if_error` can still
supply cached content. It counts as a failed attempt, preserves `last_success`
and increments `consecutive_failures`. The HTTP counter `stale_fallbacks` counts
requests, including detail pages. It cannot be subtracted from a source count.

Reviewed page sources can opt into `monthly_on_403`. After at least five
consecutive failures, a latest HTTP 403 without a stale fallback defers the
entry for 30 days from its last real attempt. The next full scan on or after
that date retries it. Success restores normal scanning. This rule excludes
direct collectors. The manifest keeps the last failure, `retry_url` and
`deferred_until`. Deferred entries consume no follow-up slots and do not count
as new attempts or observations. The source directory lists them separately.
`source_coverage.success_ratio` measures attempts. The 70% gate uses
`configured_success_ratio` with deferred sources included in the denominator.

Discovery rotates 80 English query templates in ten families across four
completed discovery scans. Each scan runs ten regional queries, six subject
queries, two fixed-cohort research queries and two open-call queries. The 40
regional domain scopes steer searches and cannot establish host country,
official status or funding. The standard 24-query budget includes up to four
additional searches for empty sources. Unused recovery slots can supplement
the core rotation without changing its stride. A status refresh does not
advance the rotation. The cohort year rolls over in October.

Among eligible hosts with three or more consecutive empty scans, one of
the four searches rotates through a narrower set. It requires at least two
distinct empty scan days, a future period and application signal on the
same page, and a single gap in title, training type or research placement.
The remaining hosts rotate independently. Unused slots return to the other
group. Multiple conflicting periods never receive priority. Older manifests
without the extra observations keep the previous rotation.

With both keys, each of the ten families assigns one core query to Brave
and one to Serper. The next four-scan rotation swaps the providers. Over
eight rounds each engine sees all 80 templates once. Each query goes to
just one engine per round, even on failure. One configured
engine can serve the entire plan. General Serper queries can return ten
results each. Scoped, recovery, resolution and Brave queries keep a limit of five.

The scanner resolves up to eight lead titles, selects at most 40 search pages
and shares eight follow-up attempts between search and registry links.
Within each priority group, selection rotates across queries. Dated calls
and specific application pages outrank generic news, past cohorts and FAQs.
After covering distinct hosts, up to two strong additional pages from different
hosts can precede weak results. Tracking aliases do not consume another slot. Programme-specific
queries and catalogue anchors stay distinct. Up to four of the eight resolution
slots are reserved for named calls in Google redirect titles from scoped queries.
Remaining slots serve catalogue leads, then additional named titles. The first
pass rotates across queries. Generic titles and duplicate names are skipped. The
scanner never decodes or fetches the wrapper destination. The new search
results pass the ordinary prefilter and do not trigger another search.

An academic result titled “Summer Research Internship” can enter the fetch
queue with application evidence. Its shorter name requires project work,
faculty supervision, a dated call and one explicit shared period on the fetched
page. A stated number of weeks supplies a duration without inventing start
or end dates. An event-path result must still have a matching scanner cohort
to use that exception. Discovery verification and publication gates still apply.

A dated official-resolution query may lead to a university's application
page with a generic title. The query itself supplies no publication evidence.

For a mixed registration page, the scanner can pair a regular physical fee
with its own cutoff when the visible schedule, adjacent ticket rows and
the uniquely identified structured event agree. It retains the early price
as evidence. Ambiguous tickets block publication. A later virtual deadline
or a cheaper online ticket cannot replace the in-person terms.

Six of the 40 slots give priority to the nearest deadlines from verified,
still-public discovery records in the previous snapshot. Fixed pages already
fetched are skipped. Only a URL is reused. Each page needs fresh extraction,
evidence and publication approval. If the provider also returns the URL,
it occupies one search slot. Otherwise it is recorded under `rechecks`
and excluded from the search benchmark. No source is added to the registry.
The discovery client skips non-HTML attachments before allocating slots.
An unsupported document can still be handled by a configured collector.
Named partner announcements need a programme-specific outbound path and local
registration context. Every resulting page still requires the discovery audit.
The private capture stores rejected stages, link provenance and the three edition
dates. See [the benchmark procedure](../benchmarks/README.md) for denominator and scope.

Private reports record the result position and break down the pipeline by
query family and provider. The best passing result owns a distinct URL.
Ties and rejected-only URLs use first appearance. These counts reflect
shared selection and do not measure each provider in isolation.
Fetch and later stages count distinct final URLs. Linked pages
inherit the originating family. Extraction counts rule-based candidates before
AI assistance. A missing observation is distinct from a measured zero. Search
queries, titles and per-family details stay out of the published manifest.

### Cross-page evidence for a single discovery edition

An incomplete search record can follow one reciprocal link between a dated
programme overview and its application instructions. The visible programme
name including its year must match the directory slug. The named link from
the instructions must lead back to that exact overview. The overview must
link to a single labelled application child. Only same-origin HTTPS paths
without a query or fragment qualify. The evidence request accepts only
trailing-slash redirects. The two documents must independently yield a single
teaching interval and a single open application deadline respectively.
Conflicting dates, a competing edition, stale pages, tracks or sessions stop
the join. An explicit teaching date in a sidebar can invalidate a match.

Named application tracks have a separate, narrower rule. A research school's
undated landing page must show an open call and a closing day and month, name
the programme and link to one same-host How to Apply page. The instructions
must link back, repeat the name, date the call and agree on the deadline.
Two to four adjacent, named eligibility sections must each own one mandatory
attendance period, admission evidence and a distinct, labelled form.
Conflicts with repeated dates or missing track evidence invalidate the split.
This uses the same one-hop budget. The scanner does not visit form portals.

Each track has its own programme and edition keys. Common benefits require
whole-cohort wording and an unrestricted heading. Page-level AI cannot fill
these rows. The audit reconstructs the split from both fresh pages and checks
literal excerpts within the original snippet budget. Its application citation
must identify the matching form inside that track's instructions. Approved
details and archives show those instructions and link to the official guide.
The private report counts a shared page once and keeps its separate decisions
under `tracks`. Benchmarks require one unique match on both dates and cutoff.

An overview in the original search inputs can also link to direct Dates,
Fees, Funding, Eligibility and FAQ children. The path segment, anchor and
child title must agree on one role. Each child must link back by edition
name. A second direct target for the same role blocks that role, including
its FAQ fallback. The reader pairs structured FAQ questions only with their
own answers. A named but undated call can enter this step provisionally.
It survives only with one supported teaching window, an open general cutoff
and application instructions on the original page. Transport, scholarship
and early registration dates cannot supply that general cutoff.

The scanner reuses fresh input documents first. Application pairs and
supplements share at most four of the existing eight follow-up attempts,
including failures and retries. Rechecks get priority when pairing an
application with its overview. A transient connection failure, timeout
or HTTP 408/502/503/504 on a recheck's linked page permits one retry
if a slot remains. A `Retry-After` header suppresses that retry. Each
attempt repeats the public-address and exact-path checks. The scanner
cannot fill gaps from a previous scan. Each eligible overview gets a
turn before a second supplement is requested for the same record.
Evidence does not count as an independent search hit. The only further step
from a linked school website is the specific application route described below.

Every supplement stores its literal excerpt and field URL. The original
search URL and application route stay separate. The final audit reserves
space for the required excerpts, including both dates when joined, and
requires an application claim from the actual application document. Missing,
truncated or misattributed evidence cannot satisfy verification. Embeddings
can rank text but cannot establish document identity. Hard filters and
evidence-backed audit still govern publication. Bilingual edition pages
and archives link each supported field to its own evidence.

A provisional overview can link directly to both a teaching calendar and an
application page. Retain the calendar privately until the reciprocal call
confirms an open general deadline and application route. Each document costs
one turn. Fee and funding pages can use the remaining turns.

Single-programme domain roots without an edition slug have a separate identity
check. Both pages must repeat a distinctive title, organizer and exact teaching
interval in the header and point to the same application form. The form itself
is never fetched. Reciprocal navigation is required. A later registration date
is distinct from the general cutoff only when the call limits registration to
accepted applicants and confirms that date. A named student exemption and
optional lodging package retain separate conditions. The ordinary external
price without lodging sets the fee used for classification.

For a dated programme path, a unique, clearly labelled, same-host PDF may
supply missing fields after dedicated HTML pages. The scanner follows no
redirects and accepts at most four text pages, 4 MiB transferred and 8 MiB
decoded. The first page must identify the edition. Each literal field points
to its physical `#page=N`. Contradictory prices or schedules on validated
documents block the record. The application route remains HTML.

Multi-school discovery listings supply up to two direct same-host links.
The catalogue itself supplies no candidate text. Each target must confirm its
own name, edition, teaching interval and deadline before normal extraction.
These links share the existing eight attempts with other lead recovery and
the four-attempt supplement allowance.

Private reports record URLs, roles, fields and outcomes in `edition_links`.
When a request fails, `attempt_errors` keeps its exception type or HTTP
status even if a retry succeeds. Exception messages stay out of this report.
The manifest counts network attempts in `edition_link_attempts`, distinct
completed search records in `editions_completed` and fields filled from
linked documents in `supplement_fields_added`.
The private `provider_contribution` summary counts eligible discovery editions
by provider after audit and publication checks. It compares them with the
prior eligible snapshot, separates shared and exclusive additions and omits
independent rechecks. A missing baseline leaves additions unknown. The audit
report adds `provider_rotation` after four consecutive linked captures.
If a verified pair lacks subject tags, the site can derive browsing labels
from the approved overview summary and configured vocabulary. The original
audited fields, scanner records and RSS source remain unchanged.

Full scans with discovery enabled, including the Windows task, and manual audits
share `discovery_benchmark.score_capture`. It replays the existing capture
without new requests. The scan date, query round and result count must agree.
From `as_of` onward, a programme counts through its own deadline. The December
sample has 12 active calls on 2027-01-03, 10 on January 4, three on February 1
and none on February 2. `valid_until` is the last inclusive day with the current
denominator. Compare runs on the same reference subset.

The manifest scores the 12 original calls in `quality.discovery_sample` and
eight separately collected calls in `quality.discovery_holdout`. Both store
status and aggregate edition hits and recall for search, acceptance, selection
within the page budget, fetch, extraction, audit and publication. Older
captures without `selected_urls` omit the selection metric.
Live extraction, audit and publication hits require matching start, end and
deadline dates. A rejected review counts at the audit stage only if its dates
match. Linked pages can add editions missed in search. The historical replay
retains its original definitions and complete reference set.
The private `reports/YYYY-MM-DD.discovery.json` retains matches, misses and
edition mismatches. An expired or missing reference, interrupted capture or
absent search results produce a status without recall. A measured zero requires
actual results. This positive sample cannot measure precision or web-wide recall.

### Call boundaries and scan dates

For a registered `research_training_provider`, the listing and detail stages
share the same course checks. A dated card needs a single schedule and an
identifiable deadline to receive priority. A virtual course heading overrides
incidental mentions of on-site support in a footer. Participant prices retain
internal separators such as `4.500 €` and `85.50 EUR`.

On discovery pages with sibling programme panels, a single named training call
can supply its own text, application links and structured dates. Multiple
matching calls are left unresolved. Teaching ranges exclude labelled application
periods. Numeric day/month spans need an unambiguous day above 12. An explicit
opening notice is interpreted against its deadline and the evaluation day.
Conflicting dates or a separate hold notice prevent automatic reopening.

The Windows runner and manual cloud scan pass the same start day via
`--scan-date` to the scan and AI validation commands. Worker threads inherit
that day. A dated validation requires a healthy full manifest, the candidate
snapshot and four AI output files for that day. Actual fetch and cache times
continue to use the wall clock. A later status refresh evaluates a new day.

Perimeter's application portal also advertises an internship. For a 403 on the
school only, a cached school announcement up to 14 days old may be rechecked against
the live portal it links to. Require the same institution, open application link,
programme, dates and deadline. Keep the failed fetch and original page date. Neither
the internship pay nor its duration can enter the school record. This exception
does not change the shared HTTP cache policy or grant permission to publish.

ICTP-SAIFR currently points to the [2027 activities](https://www.ictp-saifr.org/2027-activities/)
listing. Check the next annual list at rollover. SISG uses the dated heading for each
module table. CSHL matches the course identifier and year to its application form.

### Recovery and single-programme sources

After the first registry pass finishes, a recent cache fallback caused by
an interrupted connection can trigger one additional conditional request.
The scanner waits a second, retries at most one URL per host and 24 in total,
and uses at most three workers. Certificate failures, HTTP rejections,
rendered sources, discovery and direct collectors do not qualify. Only a
valid live response or a conditional 304 confirmed against the cache restores
freshness. Cache counters separate `source_rechecks` and `sources_recovered`.

Set `follow_links: false` for a dedicated call to suppress automatic link
selection. Explicit `evidence_urls` remain active and identical targets are
fetched once. Keep the default for listings such as IBRO and Baltic Earth.
Recheck edition URLs for SAGI, the Max Planck Summer Academy for Legal History,
the ECSR–CCA–NASP Spring School and ENEOLI at rollover.

`registered_call.py` supplements named registry calls using visible date,
venue, eligibility and cost statements. A bilingual table needs one open
cohort. A separate award cannot turn housing into a cash grant. The provider
parser checks labelled calls individually and rejects combined cards.
Every record still passes the normal hard filters and publication audit.

If normal extraction fails on a registered single programme, `research_intake.py`
checks for supervised work, one teaching period and a student application
deadline. For a registered application page, `paired_intake.py` requires
matching official documents on the same host and records field-level URLs.
Separate course options retain their own dates. Neither path follows new links.
`registered_schedule.py` checks abbreviated local dates against visible
calendar endpoints and keeps post-admission registration separate from applications.
The ICTP parser uses the earlier aid cutoff while it is open. A fresh scan
after that date can retain regular registration without advertising expired grants.

The single-page research retry shares one registration check and requires
verbatim project, date and student deadline evidence. `disclosures.py`
admits a collapsed section only through its own active control. This leaves
the default page reader unchanged. A required closing symposium can corroborate
the end of a continuous programme. Contradictory years, unconfirmed attendance
and unrelated application windows still block publication. `reu_intake.py`
separates the sponsor, host institution and student application portal.
When a literal eligibility quote exceeds one audit snippet, the audit can
use a second snippet within the existing total budget to retain the final
language or attendance requirement.

For a sparse research call with registered companion pages, `programme_evidence.py`
checks the whole document set before reading the calendar, applicant criteria
or support terms. The pages must belong to one enabled registry entry, match
the exact same-host URLs and contain current, reciprocal links. Each retained
quotation must be present at its cited URL. A later reference deadline,
laboratory allocation or capped travel claim cannot stand in for the student
deadline, stipend or unconditional travel coverage.

For flexible laboratory stays the published duration range must agree with
the project description and fit inside the permitted visit window. The
calendar endpoints remain unset. The API and edition history expose
`duration_min_days` and `duration_max_days` only for these verified ranges.
The existing `duration_days` field uses the minimum for filtering.

For registered practical courses, the visible course label, single main
heading and neighbouring dates must agree with the page title, source name
and extracted period before they can supply the organiser and venue.
Keep the full award statement when travel grants and fee waivers depend
on abstract quality. Both benefits are competitive and the published
registration prices still apply. Conflicting award terms block this recovery.

For a listed undergraduate research call, use the visible application
action, a single period and matching cutoff in the page and main body.
Match supervised work to that period. Compare any labelled programme
length against the dates and the stipend duration. A confirmed lab stay
and campus housing can supply attendance evidence together. Expected pay
and unconfirmed accommodation cannot establish funding or attendance.

For training courses, cross-check numbered teaching days and weekdays
against the course header. Separate hotel dates and booking deadlines from
class dates and the application deadline. In a blended programme, preserve
the online phases in the quote while counting the compulsory on-site days.
The ordinary fee remains the reference price for eligibility checks when a
discount or waiver depends on student status, department or supervision.
ICTS classification uses the actual visible school heading and programme
body. A combined school and workshop needs separate teaching dates.

Scheduled discovery logs aggregate provider counts for a scan and, when
available, four consecutive scans. A missing baseline leaves the incremental
count unknown. Ten reference sets track 87 editions in total. Use
the active denominator for each set and keep previously inspected regional
cases separate from fresh holdouts.

The manual `paired_search` experiment uses the same configured query round
for both engines. A full pair uses at most 24 search requests. The normal
scan does not invoke this experiment. [Offline replay](../benchmarks/README.md#paired-search-comparison)
emits aggregate counts. Search matches cannot establish publication eligibility.

An entry in a query family can contain a pair of alternative wordings.
The 80 slots include 21 wording pairs. Change wording every four successful
rounds with one engine or eight with two. The request budget stays fixed.
Private reports identify each pair and wording. Offline replay compares
successful calls within an engine and query pair, including empty results.
An optional final-day public directory separates editions already listed
from those missing in both search and the directory. For a separate offline
comparison, run
`python -m research_school_radar.paired_search --wordings logs/recall-phase/wordings.json --day 2026-12-27 --depth 5`.
Each private JSON row has a `provider`, `old` and `new` query strings,
`old_hits` and `new_hits` arrays of ranked search results, and boolean
`old_failed` and `new_failed` flags. A failed arm excludes its pair.
An observed empty response counts. The output deduplicates reference
editions across providers and contains only aggregate counts.

An expiring `recheck_windows` entry in `config/queries.yaml` can supply a
URL from a separate audit. Previously verified calls have priority. A URL
found by search keeps its normal ranking. The remaining links share the
standard reserve and any available flexible places within the 40-page limit, undergo normal discovery
fetch validation and need a new evidence audit. The window controls only
retrieval. Unconfirmed links disappear after the window closes.

The `school_directory` collector reads typed school cards with explicit
application terms. It follows at most 15 same-host details by earliest
active deadline. A record needs matching title, country, schedule, deadline,
application portal and a link back to the shared terms. Visible dates and
machine timestamps must agree. The card supplies the city, the detail page
supplies the teaching description and the common application page supplies
the fee and funding restrictions. CIMPA registration is free. Travel funding
is conditional and may cover only part of the cost.
Labelled external and local organizers require complete role and affiliation
pairs. Where the school title and overview provide explicit topic evidence,
lecture headings cannot override it. The full page remains available to audit.

Single-cohort calls preserve complete eligibility lists. Inferring on-site
attendance from housing requires corroborating research at the same campus.
A meal card does not imply full board. One visible NSF ETAP application link
can identify a specific award on an academic REU page. A scholarship quota
is conditional even if each award covers the full cost. Abstract submissions
must explicitly concern admission to the school. Teaching dates are separate
from lodging and post-admission paper submissions.

### Search and application evidence

Discovery ranks closed calls, staff project requests and clearly expired
application titles after active opportunities. It keeps these results for
backfill. Snippets cannot establish a deadline. Up to three workers fetch
the selected URLs. Each original hostname, including its www alias, has a
serial queue. The scan date and input order survive concurrent requests.

The final step in `complete_editions` can use the remaining shared four
requests to verify a dated announcement against a specific programme page
or an institution's public form. Page names, dates, application routes and
terms must agree. A form without a year also needs matching public metadata
and the same mandatory document list. No form is submitted. Failed or
conflicting checks block the announcement. The final audit still needs
literal evidence from the application destination.

For supervised research cohorts, the audit can reserve space within its
existing three page windows for project assignment and the administering
office. The text must be present in the fetched page. A campus address by
itself cannot establish attendance. Residential schools require matching
teaching dates, included lodging and local participation evidence. Paired
registration rates preserve both deadlines and use the higher amount for
affordability. A selective award does not reduce the stated fee.

Registered calls, applications and venue notices share a visible HTML
filter that removes hidden and withdrawn statements. Verify the edition
and reciprocal application links before joining evidence. A separate
teaching address retains its own citation within the audit budget. Research
tutorials need dated in-person teaching, practical sessions, a live form
and a matching venue. This does not enable generic tutorial searches.
For CESM, recheck the logistics URL each year.

Keep the stated currency when a payment instruction includes an ISO code
and a dollar sign. A fee covering meals or housing is a participant cost.
An independent offer is required to report funding. A general tuition
waiver does not extend a restricted travel award to all participants.

### Full-scan diagnostics

The HTML collector checks for access challenges before storing a response,
renewing a 304 hit or returning stale content. A stale fallback still counts
as a failed live fetch. The private audit reports consecutive observed
full-scan dates per source for failures, stale fallback, failures without
fallback and successful visits with zero extractions. The last result
on a date replaces earlier attempts. A status refresh adds no observation.
A dated legacy snapshot establishes one date. The run-based warning and
publication thresholds are unchanged.

The private report groups persistent failures by the latest reason, with
last success, failed runs and observed dates in separate columns. Only
live sources are eligible for empty-source queries. If a registry page
failed to load, the same document cannot consume another slot as a search
hit, recheck, linked detail or application in this run. Other paths and
edition parameters on the same host remain eligible.

Discovery retains request and redirect history but extracts each final
URL once. A bare path and its HTML variant can share a registered record
only if the current registry fetch is fresh, has one identified record
and its title and full HTML match. Parameters and fragments rule out this
shortcut. The private report separates `known_after_fetch` from
`registry_unavailable`. Neither counts as a discovery publication.

### Application instructions on an edition website

A society announcement can name a dedicated school website using a visible
URL. Match that link to the society, school and year. Require matching
dates and city on the website and exactly one same-host application path.
The instructions must link back and corroborate the opening, application
deadline, both membership prices and payment deadline. Use the non-member
rate for classification. Both requests use the existing shared budget.
The audit needs literal evidence from all three documents. The scanner
links to the instructions and never opens the submission form in this route.
Missing documents, a conflicting charge or exhausted budget block publication.

For residential schools, keep attendance requirements with the reimbursement
quote. Participant-paid travel in the original scope can limit coverage even
when an older record kept only the accommodation offer in the evidence field.

Store explicit self-paid costs in evidence. Leave the award scope empty
when a free course suggests outside funding without promising an award.
An AI referral cannot override an explicit payer. For paid courses the
financial projection can mark room and board as `included` or
`included_except_weekends` only from the matching price clause. Neither
counts as aid. For schools followed by an optional conference, classify
topics from the teaching overview or programme description.

Source health retains `linked_failure_reasons` when a listing loses any
linked requests, even if other editions were extracted. Only counts by
reason are stored. A clean scan clears the previous counts.

### Comparing search hits and inventory

Use `python -m research_school_radar.discovery_coverage` offline. Supply
`--capture` with the private discovery report, `--manifest` with its full
scan manifest and `--directory` with the same run's public
`api/opportunities.json`. An optional `--previous` takes an earlier copy of
that public API. Preserve the files together, especially on days with
multiple runs. The command checks dates, query round and result count.
It cannot distinguish two same-day API exports from the date alone.

Active reference editions must match a listed official document or alias,
both programme dates and the application deadline. Only open records count.
Multiple matching edition IDs are ambiguous. A search can miss the fetch
queue even when the programme is already public via another route.
The comparison measures inventory changes, without attributing them to
search. The private discovery report records a bounded failure category
for unsuccessful requests when available. No additional fetches are made.

### Search budget and new editions

The discovery queue reserves up to six of 40 pages for verified or time-limited
rechecks. When six distinct verified URLs occupy the reserve, up to two
additional URLs can use vacant places or replace weak or deferred results.
Previously verified calls take priority over trials. The manifest records
the actual number in `flex_rechecks`. An organic match on a reserved document
uses one slot and retains priority for linked evidence. Active trial URLs and
verified calls are protected from demotion by recent misses. The scan manifest
separates `search_recheck_overlap` from `search_outside_reserve`.

After allocating across queries and hosts, keep the unaffected selections.
Give a new named call priority over a known third-party announcement or a
recently fetched, unchanged document that failed extraction, hard conditions
or an evidence-backed audit. Prefer academic research programmes among
otherwise comparable replacements. Keep the original page ahead of weak
snippets and auxiliary pages when there is no suitable alternative.

The private report carries document and title hashes for up to four rounds
and seven days. A skipped page does not renew this window. An approaching
deadline within seven days cancels the delay. Failed requests never create
a delay. Missing or mismatched reports disable history for this run.

`search_eligible_editions` counts distinct approved editions reached by search.
`search_new_editions` and `search_known_editions` compare them to the previous
approved display pool. Missing counts mean unknown. Same-day comparison needs
an audited snapshot and a healthy immediately preceding full scan. These
figures measure overlap and additions relative to one scan. They do not
establish lifetime novelty or the causal impact of a ranking change.

To include curated records, pair the two public exports with the offline
`discovery_coverage` command above. Its `search_inventory` section uses all
open entries, beyond the reference sample. It matches published search
outcomes by edition ID, with a unique document and date match for older
reports. A unique programme or official document with unchanged dates can
match across an ID change. Ambiguous matches and unmatched outcomes stay
separate. Rechecks alone earn no search credit. Pages that lead to another
document are exempt from the recent-miss rule even if the parent had no record.

### Scheduled scans during a Brave billing limit

Only an HTTP 402 with `USAGE_LIMIT_EXCEEDED` or `CREDIT_EXHAUSTED` produces
preflight exit 42. Auto checks for complete snapshots, a healthy production
manifest with a valid date and a valid candidate baseline before using this
path. Unknown errors, missing credentials and manual Full requests still
require a successful Brave preflight.

Auto passes `--brave-quota` to the regular scan and its validator. The search
session suspends Brave for this run. Serper can use the existing discovery
budget. Without a Serper key, the query round stays in place and no new
search queries are issued. Both paths keep registered sources, direct
official links and the bounded queue of previously verified or time-limited
URLs. Each recheck needs fresh extraction and approval. Private approvals
cannot enter the production batch.

The production manifest retains `mode: full` for the registry scan and
records `ai.brave_preflight` as `quota_exhausted` with refinement disabled.
Validation checks for zero Brave requests after preflight, matching site
and production manifests, and site integrity with build artifacts allowed.
The usual date, coverage, evidence, AI, translation and retention checks
still apply. Failure restores generated files even when a Windows copy
preserves the original size and timestamp.

Auto first synchronizes any queued Git push and checks the latest healthy
production run. A run covering the scheduled date only needs a status
refresh. After DeepSeek preflight and before paid collection, the fallback
reserves `logs/brave-quota-YYYY-MM-DD.started`. Same-day automatic retries
cannot start a second batch. A new day can catch up on missed production
work and checks Brave again.

The optional `quota_audit` command keeps an independent search rotation,
reports and preview under `logs/quota-audit/`. Its same-day attempt marker
also prevents duplicate automatic collection. Its `published: false`
marker cannot satisfy a production scan. Use the matching manifest and
preview with `discovery_coverage` for offline comparisons.

Discovery reports record an `extraction_skip` category on unextracted pages,
keyed by final URL across redirects. Paired event timestamps must share their
time zone and match the named school year. A field period with separate campus
preparation retains the full schedule evidence. Unresolved total fees or
overall duration keep the split programme out of public listings.

### Application pages found during link recovery

When a discovery announcement names the organizer and refers applicants to
another site, `recovered_calls` can associate that page within the existing
fetch budget. Both fresh documents must identify one edition by heading and
URL, share a contact on the publisher's domain and agree on teaching dates,
deadline, eligibility and charges. The notice must link directly to a page
with one explicit application action. Only the application URL changes.
The existing audit requires literal evidence from both documents. A matched
pair counts as one edition and increments `recovered_applications_linked`.
It confers no trust on the external domain.

An explicit student concession paired with an all-other-participants rate
keeps both prices and audiences. The regular rate determines fee thresholds.
Incomplete or inconsistent pairs require review. A named school network
can supply the organizer only from an explicit matching credit. The venue
and the application platform are not organizer evidence.

Search can defer numbered newsletters, opportunity-board reposts and
field-school directories. For a short acronym and matching school season
and year, a single active call on a matching institutional host can take
precedence over an identically named report. These comparisons affect
fetch order only. A streamed opening talk does not establish remote class
attendance. Require an explicit in-person teaching statement and no competing
remote option. Keep a complete registration quote apart from academic credits.

A dated school subsite can refer applicants to a university catalogue entry.
`university_call` uses the shared link budget and checks the university host,
visible application links, a reciprocal edition link, course heading, city,
teaching period, cutoff, tuition and submission instructions. Only an
explicit cancellation window may be excluded from teaching dates. A failed
referral blocks the candidate. Keep the stable instructions URL and never
visit or store the student portal session link. Record the receiving
institution and a corroborated coordinator separately from the organizer.

For a doctoral school, a named local team retains its exact role. A sponsor,
tutor or campus alone establishes no organizing responsibility. The audit
and detail page share the attendance label. Role credits must survive the
bounded official evidence packet with their original URLs. A guaranteed
room and meals can coexist with self-paid travel and a restricted travel
bursary. A limited fee discount keeps the regular price and remains
competitive. Neither case changes the discovery approval requirements.

### Evidence from registered calls

A registered call can describe a supervised cohort in prose, as a start
date and number of weeks, or with numeric dates. Check repeated values,
weekdays and the application route together. Keep the end date absent when
only a start and length are published. Interpret US numeric dates locally
only when a day exceeds twelve and both weekdays agree. Keep student calls
separate from faculty proposals. An unresolved attendance requirement still
blocks publication, even when a campus address appears elsewhere.

For inline registration, check the form and its submission destination.
Keep student exemptions separate from general fees, and partner waivers
separate from unconditional funding. Extract disciplines before the form
and retain complete organizer credits in the audit excerpts. A stipend
alone carries no promise of meals, accommodation or travel.

For healthy sources that yielded no records but show a future schedule,
the private manifest keeps the original `yield_signal=future_dates` and adds
`future_call_signal`. The latter distinguishes a date to check, an application
route, a pending announcement, an explicitly past cutoff and missing deadline
evidence. It never admits a candidate or changes source health. Conflicting
or multiple dated documents require inspection. Do not transfer a deadline
between unrelated pages.

Repeated student application windows must agree. A priority cutoff retains
its label and any late-application terms. The registered three-document
intake requires reciprocal links between the official overview, admissions
and programme instructions. Admission and recommendation timestamps, the
FAQ, the cohort dates and the residential placement must agree. The
application button can supply its exact visible label and safe HTTPS
destination to an audit of a registered single programme.

For research stipends, check weekly amounts against the stated totals.
Keep completion payments, packages that can include housing or travel,
separate grant applications and conference travel distinct in both languages.

### Registered evidence and dates on sparse calls

There are 1,017 active sources. For registered undergraduate research
programmes such as BMCC, inferring in-person attendance requires a unique
campus location, matching project dates, arranged housing and travel evidence.
An arrangement alone establishes no fee waiver. The NSF application link
must identify the correct cycle unambiguously.

For a supervised summer cohort, match the registered application and FAQ
to the programme by their visible links, document roles, institution and
edition. A yearless student cutoff needs the same weekday, date, time and
time zone in two independently dated statements. Keep each field's own
URL, including work authorization and pay. An explicit dual submission
keeps the official instructions as the application link. A later reference
deadline cannot extend the student application window.

For course notices, separate online preparation from teaching dates and
required charges from tuition exemptions. Keep the standard rate for an
applicant-specific waiver, and retain mandatory meal charges even with
free registration. On discovery pages, accept accommodation only for
the quoted nights when the stay agrees with the teaching calendar.

Future selection announcements cannot establish a completed decision.
Past cutoffs and explicit closures still take precedence. Agenda column
headings do not supply the venue. For a registered application offering
separate on-site and remote tracks, the dates, title, physical venue, form
options and eligibility must agree. Retain the original conditions on
housing and travel. An unverified form cannot confirm the on-site track.

For several research terms on one page, bind the heading to its own panel
before reading the deadline, award and dates. When a university hub links
to the programme and application documents, match the active track and
year across all three. Distinguish reference, priority and cancellation
dates from the student application cutoff.

Check a programme bill against the sum of its items for the same edition
and currency. A submission charge alone cannot establish tuition. Withhold
conflicting totals and unconvertible VAT prices from the ordinary directory.
Preserve conditions on partner exemptions, travel caps and staged payments.

The economics school index has one
registered edition page. Its unique open link, dates, reciprocal link, venue,
application form and repeated deadline must agree. All facts come from that
edition. Check the partial award against the full fee and the remaining
balance. The ordinary price determines the directory ceiling even when
the selected applicants' price would qualify.

For a flexible summer fellowship, the project, admissions and FAQ pages
must point to one another. Check the application banner against the dated
FAQ and require evidence of an on-site visit, research supervision and a
working application route. Both answers about duration must agree. Keep
the minimum and maximum in the public projection and leave exact dates
empty. Compare the submission time and time zone in both documents and
check for closure notices outside the article. Stale, missing or conflicting
documents cannot supply the join.

An overview can combine paragraphs for display. Only a contiguous excerpt
from the fresh document for that field may enter the audit as a summary
quote. Omit editorial ellipses and skip unverified summaries.

On a single registered page, distinguish programme dates from application
windows and early discounts. Mandatory application charges contribute to
the single-course total. A virtual open day does not determine teaching
mode. Online classes with an unknown in-person share remain unresolved.
Residential research calls require an identified, supervised cohort.
Numeric dates must be unambiguous. A total package value cannot be used
as the cash stipend, and housing alone cannot establish the venue.

For supervised summer calls, match a dated cohort to the work, mentor,
attendance and benefits in its own sections. Check weekday and week-count
agreement where available. A month/day deadline needs an explicitly open
call for the same named year. Do not substitute a secondary application
deadline or overwrite a conflicting date. For a course, distinguish the
on-site block from online preparation and separate a mandatory lodging
and meal charge from tuition or aid. A long eligibility quote can use two
bounded audit snippets when verified on the same fresh registered page.

In internal source health, a healthy, fresh source with no extracted
record and an `application_signal` gets an `application_hint`. Values are
`student_deadline`, `application_route`, `pending_call`, `closed_call`,
`keywords_only` and `check_call`. Multiple matching pages or conflicting
dates require inspection. These hints prioritize investigation only.
They provide no deadline, eligibility or funding evidence to publication.

When an application button survives the deadline, the private hint checks
the dated general registration window. A scheduled portal opening is only
a follow-up signal. Confirm the actual cutoff using a student submission
instruction or a named application period. Exclude reference submissions,
selection rounds, tuition balances and decisions from that cutoff.

For registered placements, `placement_calendar.py` reconciles a programme
calendar with the applicant window. `linked_placement.py` and
`placement_faq.py` use only the configured guide, programme and support
pages. A collapsed FAQ answer must belong to a unique, visible control.
Keep up to four verified eligibility quotes separate in the audit packet.
When one sentence supports both location and attendance, cite it once.

The course timetable can corroborate the on-site dates and fee schedule.
Compare the standard charge against the directory limits before applying
any student discounts. A credited deposit is part of that charge.
`session_options.py` preserves selectable periods for review when prices
vary by session or different sites require separate applications. Keep
unresolved conditions out of the public directory and feeds.

For a registered campus course, `course_sheet.py` checks the period, deadline,
venue, admission criteria and matching fee statements. The full charge includes
compulsory materials. A separate distance option needs its own explicit sentence
next to the campus venue. Preserve both in the audit and localized detail page.
An isolated history of earlier hosts may contain past years. A fixed quota
of automatic admissions needs a consistent total when a separate notice
allocates the remaining places. Quote that notice with its source. Conflicting
years, registration until seats run out and unexplained charges require review.
Independent units sharing dates and generic titles should have distinct
`programme_key` values. A past application cutoff takes precedence over a
stale opening notice.

### Measuring the effect of a registry change

```powershell
python -m research_school_radar.source_impact --previous logs/baseline.json --output logs/impact.json
```

Use a saved full-scan manifest as the baseline or pass its full Git object ID
with `--previous-commit`. Omit both for a single-scan report. The command
reads the latest manifest and active registry by default. A refresh points
back to its full scan. Records from deferred attempts are excluded and
`registry.not_in_scan` counts sources still awaiting measurement.

The comparison uses stable source IDs where available. It separates additions,
continuing and removed sources, search discovery and unattributed changes.
`public_open_records` counts open records on each scan day, including rechecks.
`fresh_public_open_records` further requires a healthy source fetch. These
counts do not confirm deployment or measure recall against an independent list.

The Windows job rejects an unexpected branch or a local revision that differs
from the last known `origin/main`. After pushing a new full scan it writes
`logs/source-impact-YYYY-MM-DD-SHA.json` against the preceding commit. The
12-character commit suffix separates same-day runs, including queued output
pushed after connectivity returns. A reporting error logs a warning without
retrying a completed scan.
