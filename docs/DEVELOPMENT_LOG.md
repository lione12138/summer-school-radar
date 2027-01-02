# Development Log / 开发日志

This file records product and technical decisions that came from real scan
experiments. It is intentionally more reflective than `TECHNICAL.md`.

## 2026-06-26: Reframing the Workflow

### Question

If ChatGPT Agent can be asked to scan a fixed source list every day and produce
a table, why maintain this project at all?

### Current Answer

This project should not try to beat a general-purpose agent at one-off research.
For a private, occasional search, ChatGPT Agent plus manual checking may be
enough.

The project is useful when the goal is a public, repeatable, auditable radar:

- stable source list and scan configuration
- deterministic collection and report generation
- preserved reports and review queues
- evidence-aware extraction rather than a one-time answer
- public README/site/RSS outputs
- human review before promotion into curated/public records

The project should therefore be treated as a publishing and verification system,
not as a fully autonomous research agent.

### Recommended Workflow

Use a hybrid workflow:

```text
fixed sources and controlled discovery
-> collect source pages and linked pages
-> deterministic follow-up fetch for application/registration/fees/funding pages
-> bge-m3 semantic ranking
-> DeepSeek advisory extraction from selected snippets
-> evidence validation and review queue
-> human confirmation
-> curated records and public tables
```

AI output remains advisory. It should not directly change `fully_qualified`,
hard filters, ranking, RSS, or public table status.

### What Worked

- `BAAI/bge-m3` improved semantic recall compared with
  `BAAI/bge-small-en-v1.5`, at acceptable runtime for weekly/manual use.
- DeepSeek API integration works through an OpenAI-compatible chat endpoint.
- DeepSeek with `deepseek-v4-flash`, JSON object mode, and disabled thinking can
  produce structured advisory extraction.
- Expanding the exploratory caps to 150 pages showed the actual current pool is
  smaller than the cap:
  - 212 pages considered by semantic ranking
  - 129 semantic chunks selected
  - 81 unique pages sent to LLM extraction
  - 81 AI extraction items produced
- The API found useful evidence that the rule extractor either missed or did
  not surface cleanly, including some deadline, fee, and funding snippets.

### What Failed Or Remains Weak

- Legacy local-model provider trials were not reliable enough for daily
  extraction. They were useful for validating the architecture, but produced
  too many omissions or malformed/weak outputs on real pages; that code has
  since been removed from the production branch.
- DeepSeek is not browsing. It only reads chunks the scanner has already
  collected and selected. It does not click links, open registration pages, or
  decide to visit fee pages by itself.
- The current page selection is too broad. In the 2026-06-26 run, many AI items
  were listing/index/testimonial pages rather than high-value detail pages.
- Raising caps alone is not the right long-term fix. It increases recall, but it
  also sends more weak pages to the LLM.
- API extraction can help review, but it does not make public qualification
  trustworthy without deterministic evidence and human checking.

### Next Engineering Priority

The next useful improvement is deterministic follow-up page expansion before
LLM extraction:

- detect and fetch links whose anchor text or URL contains application,
  registration, apply, fee, fees, tuition, cost, funding, scholarship, deadline,
  dates, or practical information
- deduplicate repeated pages
- deprioritize testimonials, generic archive pages, broad event listings, and
  pages with weak evidence
- group related pages from the same opportunity so the LLM sees overview,
  application, fee, and funding evidence together
- keep AI results in sidecars until a maintainer verifies the official source

This is closer to how a human or ChatGPT Agent searches: start with an overview,
then intentionally open the application/fees/deadline pages. The difference is
that the project keeps this process reproducible and inspectable.

### Cost Position

DeepSeek API costs appear low enough for weekly advisory runs because the model
only receives selected snippets, not all raw pages. The practical control should
be page and chunk selection quality, not simply minimizing the cap too early.

Current exploratory defaults:

- `max_pages_for_ai: 150`
- `max_pages_per_source: 8`
- `max_pages_for_llm: 150`
- `max_chunks_per_page: 3`
- `max_chars_per_chunk: 2200`
- `max_total_chars_per_request: 7000`

These are measurement caps. After several real weekly runs, reduce them to the
smallest values that preserve useful recall.

## 2026-06-27: Bounded Follow-up Retrieval Implemented

The deterministic follow-up priority above is now implemented in the optional
AI advisory path. Missing high-value fields trigger limited official-domain
link following, optional Brave `site:` search, semantic re-ranking, and a second
evidence-grounded extraction. The model does not receive a general browser and
cannot exceed the configured opportunity, query, result, page, round, chunk, or
character budgets.

This iteration also tightened extraction semantics after reviewing the first
DeepSeek run:

- application/registration deadlines are separated from payment,
  accommodation, scholarship, travel-grant, and abstract deadlines
- explicit open, not-yet-open, and closed wording is requested
- complete fee tiers are requested instead of only the minimum amount
- evidence snippets preserve the exact related-page URL
- deterministic validation checks whether cited fee/date values are supported
  and warns about non-application deadline risk
- a second extraction replaces the first only when it resolves at least as many
  critical fields

The remaining evaluation question is empirical: run the same known-page test
set again and measure whether follow-up retrieval improves deadline, fee, and
funding accuracy without increasing cross-edition merges. AI results remain
sidecar-only until that comparison is complete.

## 2026-06-28: Evidence-Gated Homepage Integration

The separate public AI Review page made users compare two parallel products and
did not present the best available record in the main tables. The AI-enabled
build now merges validated extraction into deep copies of homepage candidates.

The safety boundary is field-level rather than page-level:

- exact URL matches fill only unresolved fields
- missing or invalid evidence IDs block the affected value
- deadline, fee, funding, location, and eligibility context warnings block only
  their corresponding fields
- unmatched pages require an explicit `opportunity` or `application` page type
- legacy outputs without page type can enrich exact matches but cannot create
  standalone opportunities
- merged records pass through the existing hard filters and ranking
- original scan candidates, Markdown reports, RSS, state, and curated data are
  unchanged

A local audit against the existing 81-item AI sidecar initially exposed three
false standalone leads from a scholarship page, a fee page, and an index page.
Requiring an explicit page type removed all three. The same audit correctly
filled ICOS's deadline and moved it from High-Quality to Fully Qualified through
the normal rule filters. The public `AI Review` page and navigation entry were
removed; `site/ai_extractions.json` remains the evidence and warning trail.

## 2026-07-14: Recoverable Scheduled Publishing

Two consecutive Windows scheduled runs stopped before generation because a
single `git pull --ff-only` attempt could not reach GitHub. The earlier generic
HTTP HEAD precheck was not a reliable predictor of Git transport availability.
The machine also had a reachable per-user Windows proxy that browsers used but
Git did not, explaining why interactive web access and scheduled Git behaved
differently.

The local automation now retries `pull`, `fetch`, and `push` with bounded delay.
When Git has no explicit proxy setting, it first reuses a reachable Windows user
proxy through process-scoped Git configuration without changing global config.
If GitHub is unavailable before an otherwise clean run, one local generation may
still complete. When its generated commit cannot be pushed, the script records
the commit hash, base revision, message, and allowed generated paths under
`.git/summa-pending-publish.json`, returns `main` and the working tree to their
pre-run state, and exits non-zero so monitoring still reports “not published.”
After connectivity returns, the next run validates the queued commit and pushes
it before starting new work. It discards queued output if newer `main` already
changed any of those generated paths.

Full local scans now also make one tiny Brave Search request before source work,
alongside the existing strict DeepSeek health check. Serper remains excluded
from scheduled scans and is still audit-only.

The live scheduler acceptance check exposed a second operational blocker: the
task remained queued while the laptop was on battery. The registered settings
now allow starting and continuing on battery while retaining the network and
three-hour execution constraints.

## 2026-07-15: Denser Opportunity Browsing

The homepage now renders the full public result set and applies browser-side
pagination after filtering, with 15 records per page. Desktop layouts use a
sticky left filter sidebar so search and facets remain available while scanning
cards; mobile keeps search visible and collapses the lower-priority facets.

The scanner's internal `found` classification is unchanged, so deterministic
quality boundaries and audit data remain intact. Public cards no longer render
the warning-style `Found / 待核实` badge. The neutral `Listed / 已收录` wording is
used where a label is required, while official-source links, evidence, and the
general “verify before applying” guidance remain visible.

## 2026-07-30: Fail-Closed Public Opportunity Audit

A manual official-source audit found that unresolved records could still reach
the public `found` tier. The most serious cases confused an accepted-applicant
payment deadline with an application deadline, treated free account creation as
a zero course fee, or missed decisive fee/status information on linked official
pages. The public boundary is now fail-closed: only records that pass every hard
condition and have a safe application URL are rendered. Near-matches stay in
candidate JSON and the maintainer review queue.

Supporting changes include deadline-type validation, evidence-backed correction
of false zero fees, spelled-out Euro parsing, explicit not-yet-open wording,
same-event application-page deduplication, article-scoped topic matching,
publisher metadata for broad source directories, and higher priority for actual
participant-fee evidence over cancellation charges. SICSS location cards are
now verified against their detail/application pages and no longer equate zero
tuition with general funding. Known official application portals are fetched
across sibling subdomains during AI follow-up.

The scheduled Windows task also checks the last full-scan manifest. If a
Monday/Wednesday/Friday source scan was missed, the next automatic run performs
that full scan instead of selecting status refresh solely from the current day.

## 2026-08-11: Event-Date Consistency and Conditional Participant Support

An official-source audit found two independent display errors. Una Europa
summer-school pages had already ended, but an unrelated September date was
misclassified as their application deadline and kept them in the open list.
The final filter now closes a programme once its relevant start date arrives,
regardless of a conflicting future deadline, and rejects any deadline later
than the programme start. Multi-session records use the latest selectable
session start so earlier optional blocks do not prematurely close the series.

The ELLIS follow-up collector also treated only numeric Euro amounts as fees,
so HPI's labelled `Fee: None` remained unresolved. It now recognizes explicit
zero-fee labels and retains conditional participant support separately. For the
HPI/ELIAS CTO school the public summary states both the zero fee and that travel
and accommodation are covered only for ELLIS/ELIAS participants. Evidence-based
overrides apply the confirmed corrections immediately during daily no-network
refreshes, while the generalized extraction and temporal guards protect future
scans and other sources.

## 2026-08-11: Closed-Call Timing and Source-Specific Content Accuracy

The recurring-programme library previously used application closure as a proxy
for event history, labelling future and currently running schools as past
editions. Library cards now classify event timing independently as upcoming,
ongoing, or past while keeping the shared applications-closed warning.

The IHE Delft collector now strips API HTML fragments and preserves the `excl.
VAT` price qualifier. The raw IHE API, Study in NL, and the public programme
list agree on a 28 September 2026 start and 28 August 2026 application
deadline. A short-lived edition override that shifted these values back one
day was therefore removed. IHE dates remain the API calendar dates; no UTC
timezone correction is applied to date-only course fields.

Official-page review also tightened three programme records. Prob_AI is shown
as free with a small UK-only Access Fund instead of a generic travel grant, and
its venue no longer absorbs the following `Open to` label. UTN detail content is
replaced with the programme's actual audience and academic overview rather than
WordPress navigation. HPI now states that exactly 20 ELLIS/ELIAS-affiliated
PhD/postdoc places cover travel and accommodation, and exposes its AI,
entrepreneurship, startup, and technology-strategy topics.

A second organizer audit corrected HydRoData from the fee-category label IAHR
to the UNESCO Chair on Water-related Disaster Risk Reduction at the University
of Ljubljana, with Ljubljana, Slovenia as its venue and both member/non-member
fees retained. Its extracted 20 May deadline was also corrected to the official
17 May registration deadline. The HPI organizer is now HPI Engine and ELIAS Startup
Opportunities, while Prob_AI is attributed to the Prob_AI Hub and its venue to
the University of Bristol. The About qualification copy was also aligned with
the discipline-agnostic product policy: qualification requires a genuine
academic research-training programme, regardless of discipline.

## 2026-08-11: Evidence-Gated Whole-Record Audit

Field-level extraction validation could still miss cross-field mistakes such
as a publisher being presented as the organizer, a fee category becoming an
institution name, navigation text entering a venue, or an accurate date being
paired with the wrong application state. A final `record_audit.py` stage now
runs after AI field completion and before translation for every record that
would receive a current card or recurring-programme-library row.

The DeepSeek response is a strict issue list with field, severity, suggested
value, reason, and official evidence IDs. Unknown evidence IDs and malformed
issues are discarded. A DeepSeek high/critical `reject` must be evidence-backed;
deterministic high/critical contradictions can gate independently. Only the
homepage copy is removed; scanner candidates, RSS, reports, and curated data
remain unchanged. Deterministic cross-field checks run alongside the model. Audit
results are cached by record plus evidence hash, written to JSON/Markdown
sidecars, summarized in non-publishing audit artifacts, and required by the
production AI-output gate so an incomplete audit cannot replace the last-known-
good snapshot.

The first non-publishing production audit covered all 17 public/library
targets with no operational warning. It correctly gated a navigation-polluted
Prob_AI summary and surfaced additional evidence-backed corrections: DS-FOOD
was not universally free, several ELLS/ELLIS summaries contained listing
navigation, HydRoData and IEEE detail text needed cleaning, and Una Europa
locations/eligibility were incomplete. These were converted into deterministic
official-URL overrides before publication. The same run also showed that the
model could substitute an incorrect internal notion of the current year when
judging deadline status. Audit prompts now carry an explicit runtime audit date,
and any proposed `open` status that conflicts with a past deterministic
deadline/start date is discarded before it can become an issue or gate.

Two follow-up production audits were used to reduce advisory false positives.
The validator now checks a proposed open state against both the stored deadline
and any deadline proposed in the same response, rejects an invented ISO year
unless that year occurs in the cited evidence, ignores no-op corrections, and
does not treat absence from a selected snippet as proof that a stored value is
wrong. Evidence windows retain more leading table context. A dedicated
`fee_evidence` field now survives AI enrichment, candidate snapshots,
deduplication, review output, detail-page evidence, and final record audit so
tiered participant fees do not depend on an arbitrary page-window boundary.

The final audit run completed all 16 current/library records with zero
publication gates, 89.31% source-fetch success, complete artifacts, and no
translation warning. Remaining supported details were made deterministic:
Prob_AI's worldwide eligibility and Bristol venue, the local SICSS Stanford
hosts, the Czech University of Life Sciences role and Konitsa venue for
Exploring Your Eco, and the complete VAT-inclusive IEEE student/non-student fee
table. Prob_AI's yearless "Friday 9 July" wording remains intentionally
unnormalized; the explicit closed state is retained without inventing a date.

## 2026-08-11: Override-Aware Translations and Tiered Fees

Daily status refreshes reused translated fields from the last full snapshot.
When a maintainer override changed a canonical English value, an old Chinese
organizer or explanation could therefore survive beside the corrected English
record. Override application now invalidates the corresponding `_zh` field
whenever its English source changes, unless the same override supplies an
explicit replacement. Fields that affect derived ranking and risk copy also
invalidate those translations. In no-API refreshes, the small fixed vocabulary
used by score explanations is regenerated deterministically in Chinese; full
AI scans continue to translate other changed prose through DeepSeek and its
source-keyed cache.

The override whitelist now includes every candidate translation field, fixing
the previous silent rejection of `organizer_zh`. Confirmed Chinese organizers
were added for HPI/ELIAS, Prob_AI, and HydRoData. Financial summaries also retain
the official fee string whenever it contains multiple participant prices, so
member/non-member and student/non-student tiers are no longer collapsed to the
lowest EUR-normalized amount. EUR normalization remains available for filtering
and classification, while the public card shows the conditions users actually
need to pay.

## 2026-08-11: Conditional Scholarships and Public JSON Hygiene

A registration-fee scholarship does not imply that every participant attends
for free. Financial summaries now combine the conditional benefit with the
ordinary participant price when both are known. UTN therefore shows the
selected-participant registration-fee scholarship together with the current
post-early-bird rates of EUR 150 for students and EUR 200 for non-students, in
both English and Chinese.

Normalized EUR values continue to drive affordability filters, but ranking now
uses the configured affordability ceiling before adding a `low fee` reason or
score. A known EUR 2,600 fee can no longer be described as low while also
failing the EUR 400 recommendation threshold.

The public `candidates.json` is treated as a product surface rather than a raw
debug dump. Candidate snapshot loading and serialization now flatten HTML in
summary and eligibility fields, including their Chinese counterparts. This
also cleans legacy IHE records during a no-network status refresh instead of
waiting for the next full source scan; the IHE collector uses the same shared
HTML-to-text helper for newly fetched API records.


## 2026-09-12: Close the correction and withdrawal loop

The project review reproduced `Deadline: 15 Nov 2026` becoming 20 November through partial yearless matching. The same record's official organizer, location and deadline had already been flagged as high-severity audit corrections, but `needs_correction` did not gate publication. Complete-date masking and evidence-backed severity gating now prevent that chain; the official Al-Nour correction is recorded in overrides rather than rewriting source snapshots or curated data.

A two-build regression also demonstrated that a rejected record could survive in permanent detail pages and the programme catalogue. Withdrawal metadata now survives snapshots and daily refreshes, replaces existing public URLs with notices, and removes affected editions from programme/topic discovery. Missing historical editions remain preserved. A separate restoration regression covers a subsequent verified correction.

Coverage warnings now expose persistent failures independently of the 70% transport gate. Per-source yield and unresolved-field metrics support source maintenance without weakening public qualification rules. Publishing now depends on the reusable test workflow; wheel verification caught the previously omitted programme/topic subtemplates. The two pre-existing test failures were fixed by using explicit edition dates and matching the maintained compact date format.

## 2026-09-14: Repair responsive browsing and clarify page structure

The live UI audit reproduced zero-width title/location grid tracks on mobile, missing status labels after static localization stripped bilingual data attributes, hidden navigation/language links and coverage warnings, and filters that left archive cards visible below a zero-result message. Structural Python tests alone had not detected the rendered failures.

Cards now use real translated badges and a single mobile column. Open and archived records have independent search scopes with URL restoration, and archive titles consistently open edition details. Topic entry points moved up; methodology stays available through disclosures and hash links. Shared menus, readable dark-theme buttons, field-level evidence disclosures, common calendar popovers and a searchable responsive source registry complete the presentation changes. Browser screenshot review also caught a native `details` behaviour that hid the desktop menu; the menu now stays open at desktop widths and collapses on mobile.

Added an optional loopback-only Playwright check using both the latest snapshots and synthetic long-title / multi-page records. It catches layout, navigation, history and contrast regressions without fetching sources, invoking an LLM, or changing stored opportunities. The snapshot available during validation had no current public opportunities, making the additional fixtures essential.

## 2026-09-21: Repair verified recall gaps without weakening filters

Replayed cached IAHS/ECMWF entry pages and live detail pages. IAHS produced no candidate links; fetching its Academy article directly exposed a generic title and a conditional EUR 350 fee incorrectly replacing the EUR 650 general fee. ECMWF needed both the training-course vocabulary and the full event catalogue. Eurac needed its full-programme date sentence plus registered application and fee pages, with field provenance for audit. Regression coverage includes stale-edition fees and unregistered donor pages.

The 91 healthy sources with zero scanner records are not 91 proven discovery misses: output is counted after deduplication, and source availability is not extraction completeness. Added distinct pre-deduplication output and coverage states. No automatic empty-source alarm was introduced.

Retested all 16 previously failed sources. Climate Change AI, CERN and ESSLLI initially failed because Playwright's matching headless shell was missing. Installing it recovered the first two; ESSLLI still returns an access challenge, now rejected explicitly. SOLAS recovered without code changes. LASER's former ETH hostname no longer resolves and its official foundation confirms the school is paused; disabled it rather than treating workshops as schools. Other 403 and TLS failures remain visible and require upstream/network resolution; TLS verification and access challenges are not bypassed.

Scheduled task last result was 0xC000013A with no 9/21 log. Added hidden execution and three 15-minute retries to registration and the installed task, preserving its existing trigger. A missed-full-scan catch-up rule already existed. A full production-gated scan is run in an isolated output directory before any snapshot replacement.

Full-scan validation exposed two additional integration defects: the AI branch treated registered Eurac programme evidence as an unmatched new lead, and IAHS navigation contaminated the summary while its physical venue remained global. AI URL matching now includes field provenance, and the IAHS adapter reads the official venue/body description. ALPS is extracted from its application page but currently lists a provisional EUR 700 student fee with no explicit funding, so it is not a low-fee recommendation under the unchanged EUR 400 limit.


## 2026-09-22 — Targeted access repair

Replayed all 12 failed sources and relevant official alternatives. Restored SZN through explicit native certificate validation and its training catalogue; a live replay exposed navigation-date contamination, addressed by course-body extraction. Restored ESSLLI through the official Tartu host; instructor calls and benefits remain separate from student applications. Ten sources remain access-limited; accessible ATPESC history and AGU resource pages are not equivalent current catalogues. See SOURCE_REPAIR_AUDIT.md. Full-scan snapshots were not replaced by these targeted checks.


2026-09-22: Added SLMath, CRM Schools, TRISEP and Perimeter Undergraduate Summer School. Live replay: 15 raw candidates, 13 after cross-catalogue joint-series deduplication, zero collection errors. SLMath HTML Accept caused HTTP 406 on its content API; JSON Accept resolved it. Perimeter had multiple body fields, so selection targets the actual landing-page body block rather than the header update form. Production snapshots and deployment remain unchanged by onboarding.


2026-09-22: Second US batch enabled DL4SCI, ORNL NNS, Emory SISMID and Georgia Tech SISG. Live replay produced 35 candidates with zero errors; all 33 short modules correctly fail the four-day duration gate. DL4SCI required inline-span text repair (its role=main contains only a hero, not the whole programme), plus explicit limited-waiver evidence. FRIB's rendered challenge exposed another HTTP-success/non-content case and now fails content validation. USPAS, INT and FRIB were not enabled. Production snapshots are unchanged by this expansion.


2026-09-22: Enabled AMSI Winter School, ACAN Neuroscience and ACSPRI. Five live candidate records found. AMSI Summer School was retained disabled because the root lists 6 February 2027 while About and the official calendar list 5 February. ACSPRI required offering-level structured schedules and separate standard-price pages; early-bird dates and restricted discounts are not application deadlines/general prices. Exact fee overrides now use configured conversion unless explicitly supplied as unknown (such as GST-inclusive totals). Source snapshots were not replaced by this targeted onboarding.
## Australian source expansion — 2026-09-23

Added ANSTO-HZB-AONSA and UNSW Economics official school entries with scoped adapters and stable programme keys. Live fetches produced two candidates. ANSTO's EOI deadline is distinct from accepted-applicant payment registration; restricted AINSE flight assistance stays conditional. UNSW's full-programme dates use its full general price, not a half-course or student price; application status remains uncertain without affirmative evidence. Regression fixtures cover these distinctions and missing EOI evidence. See `docs/AUSTRALIA_SOURCES.md`. Production snapshots were not replaced by this onboarding replay.
## Asian source expansion — 2026-09-23

Enabled ICTS Schools and AstroAI Asian Network after live verification (three records, no fetch/extraction errors). ICTS needed bounded school-card discovery and article-only extraction because admissions navigation falsely excluded school pages. AstroAI needed an actual programme title in place of the centre's document title, and explicit conditional funding/venue evidence. NUS IMS is retained disabled: rendered listing works but the tested detail returns a challenge. Neither closed ICTS schools nor the ended AstroAI edition adds a recommendation. Production snapshots remain unchanged. See `docs/ASIA_SOURCES.md`.
## Asian source expansion, second batch — 2026-09-23

Enabled VIASM-IAMP Probability and Mathematical Physics 2027 and J-PARC Neutron and Muon School 2026. Both pass local hard-filter replay. VIASM needed scoped body/title/venue and explicit free-registration extraction. The Japanese school needed multi-page evidence, the extended rather than old deadline, language and radiation-worker requirements, and conditional domestic travel support. Its adapter fails on missing required evidence rather than claiming a generic international school. GAB2026 was deferred because dates are absent. No production snapshots or deployment changed.
## Further Asian onboarding after deployment — 2026-09-23

Added recurring IISER Pune CAMP and edition-scoped NCTS QFT locally. Both live pages returned candidates; 2026 editions have ended. CAMP's generic extraction confused the course start with the application deadline, fixed by the explicit extended-deadline label. NCTS requires fifteen teaching days rather than the nineteen-day outer window, hybrid mode for a final typhoon-related online class, and retained dormitory restrictions. Network-independent fixtures validate these distinctions. Published snapshots remain unchanged.

## CSHA course onboarding — 2026-09-24

Added two official Asian neuroscience courses with scoped banner/title/date/price extraction. Live verification found and fixed a paragraph-title vs location-heading error and a dual-currency amount pairing error. Optional stipend requests remain conditional. Both editions ended; no current recommendation increase or snapshot replacement.


## 2026-09-25 — Homepage semantic field corrections and normalization

- Reproduced hidden IAHS fees, conditional travel support receiving funded status, VIASM's satellite-event false topic, and lost Japanese fee/coverage details in Chinese rendering.
- Verified IAHS, ALPS, Eurac, VIASM and Al-Nour official pages. J-PARC's browser fetch timed out; its existing official-page HTTP cache confirmed the fee, domestic-only possible assistance, Japanese language and radiation-worker/health-check conditions. No deadline changed.
- Added a pure financial projection and evidence-scoped topic classifier, with source evidence retained separately. Ordinary scholarship mentions no longer erase participant fees. Known conditional support affects recommendation status, not the existence of the programme. IAHS therefore moves to the self-funded directory; low-fee courses can remain recommended on their price merits.
- Added same-edition ALPS page joins and edition-scoped maintainer corrections for the current homepage. Preserved price uncertainty, award limits and residual participant payments. Existing source snapshots are not rewritten by this repair.
- Added offline regression coverage for financial tiers, provisional-fee review, negative inclusion statements, topic context, AI evidence gates, cross-page merging, serialization and edition guards. The UI fixture now uses accepted-participant coverage to test the funded state; selected-only awards are tested separately as conditional.
- Scope: this introduces the requested normalization seam using existing cached documents, candidate evidence and review/audit infrastructure. It does not create a separate fact database or replace all domain adapters with an LLM. Coverage remains conservative and unknown values stay unknown.

Validation: `python -m pytest -q` — 523 passed. No-network status refresh completed; generated site integrity passed with build artifacts allowed. Bilingual homepage and public API assertions confirm the four priority programmes appear once with corrected topics, costs and support conditions.


## 2026-09-25 — Follow-up evidence and refresh validation

Reproduced three boundary errors: negative coverage interpreted as positive; included-course-materials clauses swallowing excluded accommodation/meals; AI topic enrichment dropping the primary role of legacy tags. Added per-benefit facts, conservative contradiction checks, and legacy-role preservation. Provisional fees now have an explicit card/detail label and cannot justify low-fee recommendations. Status refresh attaches a current normalization-review view to the private site queue while retaining the original full-scan queue and AI evidence without modifying the source queue. No publishing action was performed.
`python -m pytest -q`: 531 passed; after the final negative-claim hard-gate adjustment, 90 targeted tests passed. Site integrity, provisional card labels, live ALPS review entry, and preservation of the historical AI review queue were verified.

## 2026-09-25 — Topic filter boundaries and missing disciplines

Separated adjacent topic option text nodes while retaining independent option values. Added hydrology morphology and Japanese neutron/muon aliases with explicit related discipline mappings; corrected the existing IAHS/J-PARC editions and the future collector path. A counterfactual regression verifies Federalism qualifies as low-fee at EUR 400 but not at EUR 200; its limited scholarship never qualifies as recommendation funding.

Validation: 142 extraction/normalization tests passed, followed by 56 focused topic, localization, collector and UI tests. Rebuilt the bilingual site; public API and rendered Chinese DOM confirm both discipline sets and separate mathematics options. Federalism data-funding is low-fee. Site integrity passed.


## 2026-09-26 — GGI source expansion

Added four official edition roots: Theory Meets Experiment 2026 (id 571), Fundamental Interactions 2027 (572), Statistical Field Theories 2027 (570), and Nuclear and Hadronic Physics 2027 (579). All four pages fetched successfully in the local collector replay. The generic extractor previously returned no candidate for these school titles; a path/markup-scoped adapter now reads their identity and dates. Real-page replay exposed a false zero-fee inference from limited free accommodation; the adapter removes that benefit sentence before participant-fee parsing and retains the quota/request evidence. Other fees, delivery mode and venue are not invented. Edition URLs require annual review.

Imbizo (https://imbizo.africa/, application/fee evidence https://imbizo.africa/apply/) is a disabled watch source: 2027 applications open on 5 January, EUR 1650 with conditional bursaries. The African School of Physics website returned an anti-bot page during verification and was not enabled. No curated records, source snapshots or production deployment were changed in this batch.


## 2026-09-28 — Scheduled scanning, bounded discovery and pilot benchmark

Evidence: `logs/scan-2026-09-25.log` and `logs/scan-2026-09-28.log` both show the
scheduler started, then exited before scanning because the developer working tree
was dirty. Task Scheduler reported success (0), masking the missed scans. This was
not a 70% source-coverage, Playwright, retention or network failure. The solution is
an independent persistent production clone with a file lock, not weaker dirty-tree
protection or per-source snapshot reconstruction. An integration test modifies a
tracked script and adds an untracked file, then proves the production runner uses
committed code and leaves both developer changes intact.

Scheduled full scans now opt into Serper discovery, bounded to 24 base queries,
8 official-resolution queries and 40 result pages. Results remain ordinary Page
inputs. The existing final audit additionally validates discovery provenance and
research-training identity against literal fetched evidence, and confirms the
fetched application route. Missing or failed audit cannot authorize discovery
publication. AI-only candidates preserve discovery provenance; raw scanner/RSS
records do not inherit display approval. No registry promotion or extra LLM stage.

The 40-case pilot benchmark contains 30 cached official pages (29 programmes) and
10 synthetic boundaries, at fixed reference date 2026-09-28. Baseline: 35/38 known
extractable pages, 6/9 eligible publication cases, 0 false positives. The three
ECMWF misses remain visible. This is an offline extraction/publication benchmark,
not a measurement of whole-web search recall or independently human-labelled gold.
Full suite: 557 passed; two subsequent AI-origin preservation cases also passed.

Live verification: installed the isolated launcher as the existing Windows task action, preserving its trigger.
DeepSeek and Brave health checks passed. Serper was not configured, so the initial catch-up was deliberately
interrupted before AI extraction and restarted with bounded Brave discovery fallback. No API keys were printed.
Added private search-result capture and optional benchmark comparison of known URLs against raw search hits
and prefilter-retained URLs. Missing discovery verification now has an explicit private rejection reason.


## 2026-09-29 — Real-run recovery findings

The 28 September full scan actually passed source coverage (170/182), AI output
and snapshot retention, but the isolated clone lacked repository-local Git author
identity and failed at commit. The launcher now copies user.name/user.email from
the development repository and fails before scanning if either is unavailable.
The MSIX desktop environment virtualized LocalAppData while Task Scheduler used
the physical directory, yielding two runtimes and cold caches. Runtime now lives
under USERPROFILE/.summa, shared by both contexts.

The scheduled 29 September scan likewise reached generation with 170/182 sources,
but one IHE Delft record (Organizing Water) failed translation with JSONDecodeError.
The exact saved artifacts reproduce the AI-output gate failure. Multi-field JSON
translation now retries per-field only after malformed JSON exhausts its normal
attempts; single-field retries remain bounded and protected values still validate.
No malformed JSON is salvaged and no output gate is bypassed. Rebuild the saved
29 September generation with the existing record audit and scanner/display split,
translate the missing record, and rerun AI-output, retention and site-integrity
checks before publishing. The manifest now records the actual discovery provider
rather than unconditionally labelling Brave fallback as Serper.

Recovery validation succeeded: the missing translation was available in the desktop-side validated
cache, so no new API request was needed. Rebuilt 29 September output has zero translation warnings,
passes the 53-item DeepSeek output gate, retains all 196 scanner records unchanged as JSON values,
and passes snapshot retention and site integrity. Source scan date is the original 29 September.
Discovery used 20 base queries and 6 resolution queries: 43 hits, 13 URLs accepted, 11 pages fetched,
6 extracted candidates, no new qualified publication. None of the six eligible pilot-gold URLs were
returned; the search capture has not yet demonstrated a recall improvement.

## 2026-10-07 — Date-dependent tests blocked Pages deployment

The 7 October workflow failed six tests in test_semantic_normalization.py,
reproduced locally without network calls. Its shared school fixture had an
explicit 30 September 2026 deadline, but extraction, filtering and publication
read the real clock. From 1 October the school correctly became closed while
financial-normalization assertions still expected an open self-funded listing
or review record. Scans continued committing snapshots; the required test job
blocked site integrity and publication.

Use a module-local, automatically restored pytest clock fixed to 25 September
for this fixture's extraction-to-rendering path. Do not advance the deadline,
freeze production time, bypass CI, or rerun the scanner. Explicit boundary cases
exercise 30 September, 1 October, 7 October and the programme start date through
extraction, hard filtering and publication, preserving closure behavior.
The original module now passes all 31 cases, including the four new boundaries.
Full local validation: 568 tests passed; Ruff passed. Publication is rebuilt
from the existing 7 October source snapshots through the normal required CI gates.

## 2026-10-07 — VIASM registration semantics and record presentation

Verified the VIASM-IAMP 2027 official page against the live record. The adapter
hard-coded VIASM as sole organizer, generic summaries truncated headings and
navigation into prose, and financial presentation reduced free registration to
EUR 0. Extract the labeled organizing-institutions section and objective/talks
sentences, retain the exact registration evidence, and explicitly describe the
edition's unstated general-registration restrictions. Edition-scoped bilingual
overrides correct the existing snapshot at the next no-network refresh.

Free-registration records with unknown board/travel support now say precisely
that in both languages, with a free-registration badge. Existing funded/low-fee
qualification rules stay unchanged; actual support is not hidden by this label.
The reported empty evidence was not reproduced: live HTML and stored candidate
fields already contained three quotations. Evidence details now default open,
with tests preserving nonempty quotations through both localized page builds.

The official VIASM benchmark now checks 13 field values as well as publication.
Focused tests pass and the rebuilt snapshot passes site integrity. Historical
scan reports and source-scan timestamps are preserved; future scans use the
corrected extraction and overrides.

## 2026-10-07 — Useful programme detail beyond card summaries

Separate source-linked bilingual detail sections from short homepage summaries.
Rechecked the current five open programmes' official overview, programme and
application pages. Added specific curriculum/lecturer information for VIASM,
ALPS teaching and application requirements, ECMWF curriculum/prerequisites and
explicit absence of attendance funding, Federalism full-programme attendance,
essay and real-budget requirements, and Al-Nour selection/support conditions.
The ICTP page was fetched directly when the web reader timed out. Copy is
edition-scoped and explicitly distinguishes provisional, conditional and unstated
information. Existing short-summary navigation contamination was corrected for
ALPS and ECMWF, along with truncated eligibility text.

Optional detail sections survive snapshot round trips and status refreshes;
they require bilingual content and a safe source link, render as escaped
paragraphs, and do not change public qualification. Tests exercise malformed
sections, HTML escaping, localization, year guards and distinct programme vs
application links. Historical pages without reviewed sections remain honest
about the information actually available rather than receiving padded prose.

# 2026-10-22: bounded coverage recovery and field regression

Replayed the reported omissions against captured official pages. ICTP missed
Spring College both in vocabulary and link-budget ordering; Princeton's aggregator
lead used `Featured`; IMISCOE included unrelated calendar dates; MyClimate's
date-first milestone list incorrectly attached the deadline label to a later
acceptance announcement. Fixed these independently without relaxing publication
or fee gates. Added five scoped programme sources, including one that deliberately
retains discovery trust, and an explicit ICTP detail follow-up.

The additional fixed-date benchmark measures link retention, extraction and
semantic field correctness separately. On identical supplied pages: 4/5 to 5/5
records extracted, 0/5 to 5/5 annotated fields fully correct, 1/3 to 3/3 eligible
records correctly published, and one false positive reduced to zero. CoMaDe has
contradictory official years (2026/2027), retained as a hard publication failure.
Princeton needs
live audit; ICTP detail access is not inferred from listing discovery. ALPS history
merges only with complete same-edition identity evidence. See the dated coverage
audit for zero-output source findings and programme-specific limitations.

Live audit replay on 23 October exposed two operational problems: invalid JSON
was retried with an identical prompt, and failed extraction results remained in
the reusable cache. Retries now request valid JSON explicitly; failed cached
extractions are retried on subsequent scans. Overlapping evidence windows also
hid Princeton's organizers. Diversified excerpts and plural organizer matching
restore that evidence; the targeted Princeton record now passes the audit.

23 October release follow-up: the real ALPS catalogue had a legacy continent-only
venue, unlike the initial fixtures. Added a regression and an explicit-ID migration
exception for region-only values, while continuing to reject differing concrete
venues. The ICTP detail endpoint eventually responded; a captured-page adapter
now preserves its hosts, venue, eligibility and competitive grants. One Eurac
extraction also emitted unquoted evidence IDs; a single prompted retry resolved
the format error without heuristic JSON repairs or changing public facts.

The first live post-deployment check showed that ALPS was absent from the latest
scan, leaving both records only in retained history. Catalogue reconciliation
must therefore also compare historical fallback/explicit records, independently
of current candidates. A no-current-edition regression now covers this path and
preserves the prior edition alias and historical page files.

# 2026-11-18: three verified recurring training sources

Added FEBS Advanced Courses, EMBL Practical Courses and the IAC summer/winter
school directory. Live root and detail requests were checked on 18 November.
FEBS exposes named 2027 practical/lecture course links; EMBL complements EBI
while excluding duplicate EBI and editorial domains. Reject backslash-containing
URLs before link scoring so malformed EMBL edit links cannot consume the bounded
eight-link budget. IAC detail TLS succeeds with validated Windows system trust.

These checks establish source access and detail discovery, not programme
qualification or complete coverage. Keep workshop, date, mode, duration, fee and
funding gates. Competitive grants and organizer support are not universal
participant funding. Do not replace full-scan snapshots with this source probe.
IPSA navigation crowded out relevant links in the bounded probe; defer it until
its school detail selection is reliable. CIRM's year-specific listing and mixed
research calendar are also deferred rather than claimed as recurring coverage.

Release validation also reproduced the pre-existing 18 November CI failure in
`test_record_audit_rejects_open_status_that_conflicts_with_suggested_past_deadline`.
The fixture inherited rolling sample evidence whose year changed, so its fixed
2026 suggestion stopped citing a valid year. Supply explicit 2026 deadline
evidence and a fixed audit date; keep production evidence-year validation intact.

# 2026-11-23: seasonal programme recall and empty-source recovery

Reproduced Aalto being rejected by doctoral-admission navigation; scope its body
before classification. Add conservative summer research taxonomy, explicit opening
metadata, an isolated announced-call section and two-category browsing. Sources
with three empty scans get a rotating four-query same-host recovery allocation
within the existing budget. Recovery responses are untrusted discovery inputs.

Live official probes identified two affordability regressions: NCAS STORM parsed
its GBP 50 cancellation fee as tuition; Santa Fe CSSS missed USD 4500/6000 tuition.
Use specific evidence adapters and negative-publication regression cases. Point
these existing sources at their dedicated programme pages. Aalto retains its
flexible 12-week period rather than fabricating June/August dates; HZDR's official
page states eight weeks, with application/schedule/support pages followed as
registered evidence. No old EUR daily allowance or third-party travel claim is
imported. Do not overwrite full-scan snapshots with partial probes.

Opening-soon entries require an explicit future opening date. ESSAI/OxML notices
without that evidence remain unresolved, so this release does not claim full
coverage of every announced 2027 programme.

Production-path replay exposed two additional narrow vocabulary/identity gates:
semantic chunk selection still required a school/course token, and the explicit
programme evidence join discarded cohorts without a shared start day. Both now
retain evidenced seasonal cohorts, with regressions. HZDR merges its literal
2026/2027 application period and non-numeric monthly-salary offer only from the
registered official application/support pages, retaining field-level source URLs.
No support-page fetch means no financial completion; no application-page fetch
means no invented deadline. Salary evidence does not promise full housing/travel.

Final live-batch validation: the completed full scan (8a599ec8) attempted 192
sources, fetched 175 successfully and retained 223 scanner/209 homepage records.
After source-body cleaning and flexible-date protection, HZDR and Aalto were
re-extracted from freshly fetched registered official pages and both passed
whole-record DeepSeek audit without issues. The entire batch again passed AI
output, snapshot retention and site integrity checks. Preserve the original full
scan's coverage; release_reprocessing documents these two record corrections.
The release contains eight open public entries and one announced Aalto call.
The HZDR stipend amount remains unstated; only its current monthly salary offer
is reported, with no historical daily allowance or full travel/housing promise.
The full regression suite and added semantic/state tests pass. A dedicated regression prevents AI from turning a flexible
summer window into a continuous course or substituting the application period
for duration evidence.

Explicit application-period evidence also takes precedence over an advisory not-open/closed suggestion while the verified call is current. A regression reproduces the HZDR status override; final verification reads the generated public API rather than an intermediate candidate list.

## 2026-12-23 · Evidence boundaries and the structured catalogue pilot

The [architecture review](ARCHITECTURE_REVIEW.zh-CN.md) used commit `171b68d0`
as its baseline. The first migration preserves the v2 scanner and display pools,
separates discovery and trusted evidence, and binds offline admission to the
reviewed facts. A prior announcement without a review can remain a preview.
It cannot use a calendar transition to obtain approval. Explicitly curated
records keep their own verified opening windows.

The cost of an audit is measured in uncached records. A simulated 81-record
batch with 80 hits needed one fresh review. The same batch with no hits
stopped before spending the budget. Unavailable cached responses no longer
reset a source's failure streak.

The SLMath trial paired the [catalogue](https://www.slmath.org/summer-schools)
with the [linked admission notice](https://slmath-production-assets.sfo3.digitaloceanspaces.com/ckeditor_assets/attachments/3315/SLMath_Flyer_-_Summer_Graduate_Schools_2027_-_Nov_30_Update.pdf).
The JSON alone provided 11 rows but no confirmed deadlines or attendance modes.
Matching each full title and date range against the notice supplied both for
11 rows. The department nomination quota is material to support eligibility.
The prior year's indicative extra-student fee cannot establish the current price.
A failed PDF request left the 11 original rows unresolved. The retry succeeded.
An isolated run with a stub audit preserved the same 11 editions across a
next-day refresh. This measures extraction and handoff only. No trial records
were written to the production snapshots.

After the change the September replay still found 35 of 38 known pages and
admitted 6 of 9 expected positives with zero false admissions. The five October
cases matched all checked fields. Disabling domain dispatch still introduced
one false admission in October, so these tests support keeping the specialized
readers. The registered SLMath collector no longer constructs synthetic HTML.
The existing Business Data Science snapshot contains an older fee in a hidden
row. The corresponding correction now carries its edition year. A fresh
source scan is needed to replace the stored value.

## 2026-12-24 — Call extraction and discovery budget

Three separate replays used the December 23 evaluation day. None changed the
production snapshots or called a search or language model API.

| Replay | Before | After | Interpretation |
| --- | ---: | ---: | --- |
| Selected search pages | 40 | 40 | Nine choices changed among 53 previously accepted, unseen URLs. |
| Course candidates from 90 cached detail pages across 24 providers | 26 | 30 | All four additions were upcoming. Ten records still passed public channel checks. |
| Twelve official calls with exact start, end and deadline | 5 | 8 | The extractor received the same twelve pages directly. |
| Calls without a deterministic hard failure | 2 | 4 | All twelve remained unpublished without an audit. |

Search replay retained previously accepted hits because the capture omits
snippets. It exercised the new exclusions and title ranking, leaving the
query set unchanged. The extraction replay bypassed search. These counts do
not measure a change in live search recall or the number of new public listings.
This sample has now informed development. Use a fresh independent set for the
next estimate.

The [Washington programme page](https://www.ipd.uw.edu/undergraduate-research/)
contains separate research opportunities. Keeping only the named summer panel
removed an unrelated August deadline. The [Leuven call](https://www.kuleuven.be/english/summer-schools/history-of-education/history-of-education-summerschool-2027)
and [UIC schedule](https://undergradresearch.uic.edu/about-us/programs/summer-research-opportunities-program-for-undergraduates/)
exposed two date formats. The [ETH announcement](https://worldfoodsystem.ethz.ch/education/summer-schools.html)
kept a dated opening notice after registration had opened. The
[Vienna application page](https://training.vbc.ac.at/how-to-apply/) was
reachable from the school page, but two attendance windows prevented a
single-track inference. EERA lacked a deadline on the landing page. The
two Amgen calls still lack an unambiguous generic extraction path.

An additional [CAJAL detail](https://cajal-training.org/on-site/advanced-imaging-techniques/)
was absent from the cached cohort. Its live page reproduced two separate
errors. The price separator must be retained to read EUR 4,500. A later
description of partial registration support must also preserve the limited
grant offer. With both fixes the course is outside the competitive directory
price cap. Tests also cover a lower fee that can enter the competitive tier.

The Windows and manual cloud runners now carry one evaluation day through
their workers and validation stages. The live reference denominator drops
expired calls individually. The historical comparison retains all twelve.

### 2026-12-24 — Isolated scan and release rehearsal

Two full runs used the December 23 snapshot as their starting point. Only
the browser-enabled validation run supplied the next snapshot. In the first
run two open records disappeared. The VIASM announcement links to a form
whose title and dates match the school. Its organizer paragraph now has
priority in the audit packet. A third-party repost had made SustainERA's
original page look shared. The original discovery record may retain its own
page if the competing reference is only an outbound application link.
Shared listing pages and multiple field owners remain excluded.

The validation run fetched 171 of 193 sources, down from 175. Of these, 93
produced records and 78 yielded none. CAJAL, CISM and CISPA produced records
after repeated empty scans. Four other sources became unavailable. Sixteen
sources had failed five or more times in succession. The new site retained
all 15 open editions and added 11 SLMath schools with conditional funding.
The shared call requires departmental nomination. Quotas vary by institution
and places beyond the quota can incur costs. Catalogue display titles now
preserve punctuation without changing identity normalization or existing URLs.

Brave returned 150 results across 24 discovery and eight resolution queries.
The pipeline fetched 34 pages, extracted 18 candidates, audited five and
published one already listed edition. The live reference set matched 1/12.
The 11 additions came from the fixed catalogue. Record audit used 58 cache
hits and 13 misses for 71 records on the validation run. This measures
workload only. The first run had warmed the cache. No billing total is inferred.

The offline status build retained all 179 seeded historical pages. The 26
open edition IDs, titles, tiers and deadlines matched the full run. All three
feeds matched by GUID and the cleaned site passed integrity validation.

### 2026-12-24 — English entry, paired search and source recovery

The root now renders the English directory as static HTML at its own URL.
The header switches between corresponding English and Chinese pages.
Browser checks at 320, 390, 768 and 1366 pixels covered a Chinese browser
locale, a previously saved Chinese preference and a JavaScript-disabled visit.
Both explicit language trees and all 26 open editions were retained.

An invalid local environment variable name had left Serper unavailable.
After fixing it locally, the same 24 base queries and eight previously
generated resolution queries used by Brave ran through Serper. This design
keeps the queries fixed but favors leads previously found by Brave. The
provider responses were collected several hours apart. Brave recorded 150
results. Of 148 raw Serper results, 144 met the same host restriction on
targeted recovery queries. Twenty-seven raw results were Google redirect
URLs. Those URLs do not identify an official source and are now excluded.

On each channel, one of the original 12 editions appeared directly in the
results. Neither channel found any of the eight additional reference calls.
Both matches were for Vienna BioCenter. The earlier Brave queue missed the
main school page. With the revised 40-slot ranking the Brave replay selected
the school page and Serper selected its application page. The replay reused
recorded prefilter decisions where snippets were unavailable. Selection is
not evidence of extraction or publication. The comparison does not establish
superior recall for either provider.

The subsequent live Serper run used the next query rotation, with 24 base
queries and three resolution queries. Of 108 results, 59 passed the prefilter.
The scanner tried 39 new pages and rechecked one previously published
discovery. Three new records reached audit and all were rejected. The
SustainERA recheck passed, preserving its listing without crediting search
for an additional hit. Neither reference set registered a fresh match.

Sixteen persistently failing sources were retested. Only AIT had a confirmed
alternative. Its Extension course catalogue covers continuing education and
retains the source ID of the former events page. A navigation-only webinar
label no longer determines the format of a course. CINECA reached five
consecutive failures. CAJAL returned stale data. The successful source count
stayed at 171 of 193. Sources producing records rose from 93 to 97 and those
with details but no extraction fell from 22 to 18. The changed set comprises
three dated candidates (M2L, DHSI, Les Houches) and corrected attribution
of the closed Princeton call. Neither the review queue nor the benchmark
can promote an opportunity into the published directory.

## 2026-12-24 · Regional and subject discovery rotation

Replaced 23 templates with 80 in ten groups. Four scans cover the set under
the existing base budget of 24. Varying the empty-source allocation skipped
five searches in a four-round replay. The rotation now advances by the core
allocation even when recovery has spare capacity. Research fellowship,
studentship and REU names use the same academic project and schedule checks.

Two same-day Serper captures ran different query batches. The earlier one
returned 108 hits, fetched 32 new pages, extracted 17 by rule and audited
three. The isolated regional run returned 121 hits, fetched 30 new pages,
extracted ten by rule and produced four more records through enrichment.
All 14 failed hard conditions. Neither batch added a publishable discovery.
Only the second found an exact reference URL, the EERA application page.
Its missing course dates kept it out of the live extraction score. Neither
batch found any of the eight holdout or six regional reference calls.
The earlier verified discovery was rechecked separately in both runs.

Of 121 results, 38 were Google wrappers. A separate trial used the four
remaining resolution requests to search for named calls. It returned 20 hits,
including 12 additional distinct URLs passing the prefilter. These were not
fetched or scored as verified opportunities. Future runs share the existing
eight resolution slots and 40 page slots. The trial left production snapshots
unchanged. A full cycle is needed to assess recall.

## 2026-12-24 · Reciprocal evidence for a single edition

Replaying the EERA result corrected our initial diagnosis. The application
page had the dates in a sidebar outside the cleaned article. That sidebar
also listed a payment interval and an application window. The directly
linked overview had the dated name, teaching period and campus. The call
linked back through its breadcrumb. We kept the article boundary, checked
explicit sidebar dates for contradictions and joined only reciprocal,
edition-specific documents. The dated overview and the instructions can
each be the initial search result. Neither page gets permanent registry trust.

In the first isolated audit the host's role was unclear and the travel
obligation was absent from the selected excerpts. The revised packet retained
the venue and participant payment clauses alongside both dates. The second
audit passed. The two participant rates are preserved and the higher amount
controls affordability. The travel obligation supplies no funding credit.
This replay tests extraction and evidence verification, not search recall.

The subsequent full Serper scan returned the application page independently.
One supplemental request completed one edition. Of three new records audited,
EERA alone passed. The existing discovery recheck passed separately. The open
directory retained 26 earlier records and added one low-fee record. Search
matched one of twelve original references and none of the other fourteen.
Fixed-source health fell from 171 to 157 of 193. Twelve additional sources
used stale responses and two timed out. The full scan passed the 70 percent
gate. No stale response was credited as a successful fetch or used to join
the EERA pages.


## 2026-12-25 · Field evidence from dated programme subpages

Discovery can now use a directly linked calendar, fee schedule, funding
notice, eligibility page or structured FAQ. Link identity checks live in
`edition_links.py`. `linked_programme.py` shares the four-request limit
with overview/application pairs. `linked_fields.py` and `linked_costs.py`
read bounded claims, preserve field URLs and record literal excerpts.
A temporary record from an undated overview is discarded if the calendar
cannot supply an open cutoff and a single teaching interval. A future
opening phrased as “Applications open on” now prevents premature display.

An offline CLI test used one search result, three linked pages and a stub
audit response. The audit packet retained five field citations and the
original application route. A missing or truncated quotation blocked
verification in separate negative tests. The report counted one completed
edition. Existing search, model and one-hop budgets were unchanged.

The local replay used nine saved search results and the two EERA documents.
It retained the single EERA edition and found no additional qualifying
children. A separate path and link check over 627 cached documents identified
25 dated programme slugs and 10 matching page titles. No additional child
qualified. Some FAQ and scholarship links pointed to unrelated institution
sections. These checks exercise matching and rejection. They do not measure
live search recall. A status-only site build from the existing snapshots
retained 27 open listings and passed site integrity checks.


## 2026-12-25 · Field-aware evidence retrieval

The December 24 run ranked 429 pages, retained 150, then removed 65 before
the 80-page extraction pass. Fixed English gates and a four-word minimum
also discarded short prices and date labels. The revised order checks clear
rejections before encoding and evaluates detail evidence before applying
the 150-page limit. A replay of the prior 150 ranked pages with only the
page filter changed kept the original 85 and admitted two additional calls.
An expired IMISCOE edition stayed excluded.

Tests used the cached BAAI/bge-m3 model on CPU. The previous implementation
was replayed from commit 985e0304 with two windows. The revised version
uses three complementary blocks within the existing extraction limits.
The experiment measures the combined change, including the extra block.
Each count below is exact quotation retention in an initial evidence snippet.

| Sample | Previous | Hybrid | Hybrid plus MiniLM reranking |
|---|---:|---:|---:|
| Development, 17 pages | 38/58 | 58/58 | 55/58 |
| Held out until ranking was frozen, 12 pages | 10/41 | 27/41 | 26/41 |
| Scanner literals on 58 cached pages | 60/120 | 105/120 | Not run |

The development and holdout labels are agent annotations. The scanner
replay separately matched 127 cached pages to the saved ranking, with
120 unique URL, field and quote triples on 58 pages. It includes noisy
targets such as capacity text labelled as a price. Of 60 previously
retained quotes, 59 persisted. The new result gained 46 and lost one
travel-grant passage where a different grant took the slot.

The holdout preserved 31 quotes at block selection and 27 at snippet
selection. The final breakdown was 8/10 teaching dates, 8/9 deadlines,
4/8 eligibility statements, 3/5 charges and 4/9 funding claims. This is
below the 90 percent target. Prioritize support restrictions and eligibility
in the next review. Avoid tuning to these 12 pages without a fresh holdout.

The optional cross-encoder/ms-marco-MiniLM-L6-v2 experiment used local
safetensors from revision 233902d25c440f23af6f7d6e94d2946bac0bee0a.
Scoring six candidates against the broad query and retaining three lost
evidence on both splits, so the production path keeps field-aware selection.
The replay spent no search or DeepSeek calls. It cannot measure additional
public listings or changes to live publication precision.

## 2026-12-25 · Programme access, search leads and rechecks

The scheduled scan found no new published search records. In the December 24
and 25 captures, 54 of 91 regional results were opaque wrappers. The two
replayed plans replace generic mobility and date queries with four named calls
while retaining the eight-query ceiling. Four live Serper queries returned 20
results. The revised prefilter retained two, including an academic research
internship. A lead-only directory was excluded. One university returned an
HTTP error. The other supplied a duration, deadline, participation conditions
and a conditional scholarship. No exact start or end day was inferred. This
experiment did not run the final audit or update publication snapshots.

The missing EERA overview was recorded as a fetch failure. The original
exception type is unknown. In a local fault-injection replay, a single
timeout followed by success restored the dates and attendance evidence.
Persistent errors remain closed. No withdrawn record was restored.

### Literal quote recall

The December 25 baseline and revised selector used the same local BGE-M3
model, three blocks per page and up to 20 excerpts of 450 characters.
Labels never enter ranking. Scores require the full reference in one
excerpt from the correct page.

| Sample | Pages | Before | Revised |
| --- | ---: | ---: | ---: |
| Development | 17 | 58/58 | 58/58 |
| Previous field holdout | 12 | 27/41 | 41/41 |
| Access regression | 8 | 9/17 | 15/17 |
| Local cached pages, first batch | 11 | 22/38 | 34/38 |
| Local cached pages, second batch | 8 | 9/21 | 15/21 |

The first access run was unchanged at 9/17. The first cached batch initially
fell to 20/38 when audience cues displaced schedules. The second batch
initially stayed at 9/21. All 12 misses came from pages rejected before
encoding. Aggregate errors informed a structure-based retrieval path.
The looser version scored 17/21 but admitted generic home and funding pages.
Requiring a schedule span and rejecting unsuitable titles reduced additional
ranking inputs from 67 to 43 in a local 691-document cache replay. This
count is before global caps, date checks and publication. The two remaining
access-set misses are on a multi-event calendar.

Treat these as diagnostic replays after iteration. The two local batches
use private cache copies and agent-selected excerpts, and are not packaged.
Validate future gains on fresh calls. Neither exact quote recall nor a
successful recheck measures new public opportunities or publication precision.
Reprojection of the existing snapshot changed three support classifications
from offered to conditional and corrected two cost components. It added no
new guaranteed award.

## 2026-12-25 — Regional search and application-page selection

Of 91 regional results over two runs, 54 were Google redirect wrappers.
On the same ten December 25 regional queries, Brave returned 50 results
and Serper 43. After filtering, 28 and 22 distinct URLs remained, with
six in common. Split five regional queries to each service and swap the
assignments after four completed scans. Keep one request per query,
24 primary searches including recovery, eight resolution searches and
40 page slots. Replaced two fixed catalogue searches with open-call queries.
General Serper searches now consider positions six through ten as well.

Compared the scheduled capture with a same-day trial mixing saved and new
provider responses. Both had 38 search slots after reserving two rechecks.
The trial used the normal discovery fetcher and replayed saved HTML through
rule extraction. It omitted model review and snapshot writes.

| Stage | Scheduled | Trial |
| --- | ---: | ---: |
| Returned results | 122 | 175 |
| Unique accepted URLs | 57 | 94 |
| Selected search URLs | 38 | 38 |
| Successful fetches | 32 | 31 |
| Extracted candidates | 17 | 21 |
| Selected reference calls by sample (12 / 8 / 6 / 8) | 0 / 0 / 0 / 1 | 1 / 0 / 0 / 1 |
| Extracted reference calls matching all three dates | 0 | 1 |

Fourteen trial selections came from ranks six through ten, ten yielding
candidates. The VBC call still has two different periods across its pages.
Keep the conflicting schedule unresolved. ELIAS-ELLIS has several event
nodes and separate on-site and remote tickets. Matching the visible event
to its structured identity recovered the regular physical price and cutoff.
The same physical-ticket parser serves the structured collector. Separate
regressions cover labelled times and a joint application/reference cutoff.

Only one day was compared. Query wording, provider, result depth, ranking
and extraction changed together. Some candidates are third-party notices.
The additional eight reference calls are drawn from registry-linked pages.
Reuse these as regressions and measure complete rotations on fresh calls.
Neither a URL hit nor a rule extraction demonstrates a publishable listing.

## 2026-12-25 — One application page with separate eligibility tracks

The Vienna BioCenter research school has a yearless banner and a reciprocal
application guide. Its two mandatory periods start on July 1 and June 1,
respectively. Taking the first interval or aggregating the date range would
misstate attendance for one of the groups. Use the labelled admission blocks,
check the call and milestone dates, and link each track to its named form
within the official guide. The external form pages returned no readable text
to the HTTP client. No form was submitted.

In the December 25 trial replay, the same 38 selected search results yielded
31 fetched pages. One cached application guide within the existing link budget
increased the rule-based candidates from 21 to 23. Both new records have their
own evidence and detail path. Exact date matches increased from one to two
across the four reference sets. Only the Open Program is a benchmark case.
The two official search hits were unchanged.

The initial audit confused the general invitation with a track restriction.
Pinning the actual eligibility heading and account instructions exposed a
second issue. The verifier rejected a literal quote containing both the named
link and the sentence before it. It now checks inclusion in the exact track
section and overlap by full containment with that link. Replaying the same
two DeepSeek responses against identical record and evidence packets passed
the local publication gates. These are development replays of one school.
The scan snapshots and public records were left unchanged.

## 2026-12-26 — Cross-page evidence and search contribution

Replayed the 31 fetched pages from the December 25 development trial with
two direct official documents. The Vienna BioCenter guide still yielded two
independent tracks. The Paris-Saclay economics school already had a candidate,
so completing its terms left the total at 23. Its reusable home URL lacks
a year. A matching dated header, reciprocal navigation and the same form on
both pages established identity. The application cutoff was January 15.
March 1 was a registration deadline for accepted applicants. The venue label
previously ran into a financial support heading. Only the address and campus
statement on the application page now substantiate this venue.

The table distinguished a restricted student exemption, a €900 external fee
and a €2,000 package with housing. An isolated DeepSeek record audit passed
with the required excerpts. The ordinary external price gave a self-funded
classification. This replay changed no publication snapshot.

Separate cached ELLIS, Leiden, LOT and SZN listings yielded two, two, one and
zero eligible links respectively. These are leads awaiting independent detail
checks. No matching catalogue or labelled notice was found in the 31 pages.
PDF pagination, conflicting prices and separate calendar/application pages
were tested with fixtures. No new permanent sources or request slots were added.

Replaying the December 25 private scan yielded zero eligible search additions
across 57 Serper outcomes. One of two independent rechecks passed. Keeping it
separate avoids over-crediting search. The earlier captures lack the new
edition attribution fields. Provider comparisons need more observed rounds.

## 2026-12-26 — Source recovery and measured expansion

A separate check reached 22 of the 23 registry URLs served from fallback
cache on December 25. The remaining Wellcome request still failed. This
check happened the next day and cannot predict same-run recovery. Limit
extra requests to interrupted connections. Leave blocked sources visible
in health reports. The alternative DAAD listing also returned 403.

Of 15 sources with pages and no extracted records, nine lacked a current
participant call or adequate details (ACAN, IQMR, IEEE RAS, EurAI, UNICRI,
IAHR, EUMETSAT, EDUC and Bernstein). ECPR was online and OxML's on-site
segments were short. Four warranted entry or link review. We updated NCAR
and IBRO, followed the GEWEX lead to Baltic Earth and left the APECS grants
database outside the programme pipeline. NCAR's return notice alone yielded
no record. IBRO produced separate Sri Lanka and Kazakhstan schools.

The registry grew from 193 to 205 enabled sources. Eleven dedicated calls
disable automatic links. Bergen's two evidence roles share one page.
The twelfth addition is the Baltic Earth calendar. No change was made to
the search budget, fee ceilings, source coverage threshold or live snapshots.

With the proposed configuration, a bounded December 26 replay used 14
entry pages and six cached follow-ups. The prior code at `d62b4567`
extracted eight candidates. One used the Missouri start as its application
deadline. The revised parser extracted 14, held Missouri for its unavailable
portal and held Baltic Earth for inconsistent duration. A separate DeepSeek
record audit and publication check on the other 12 left four funded, six
competitive and two with unresolved costs. Six had non-blocking suggestions.
This trial used selected pages without the full production enrichment,
translation or deployment steps. It measures neither general recall nor
actual new public listings.

Eight new winter holdouts and three inspected Asian regression cases extend
the search reference sets from 34 to 45 distinct editions. Do not rescore
December 25 as if those calls had already been independently verified.
The next comparison needs live provider captures and their prior snapshots.

## 2026-12-26 — Paired search, application evidence and an open-school directory

We sent the same 12 queries to Serper and Brave at depth five. The selection
used the first query in each of the ten configured families and the final
two of round six. All 24 calls returned successfully. Serper returned 56 hits
and 45 distinct accepted URLs. Brave returned 54 and 25. Of 84 active
reference editions the union found one (EUPeace, Serper), unchanged at
depths one, three and five. One small batch cannot rank the providers.

The combined results had 64 accepted URLs. One matched a registry entry.
We selected 40 and fetched 36. Both revisions used these same pages in an
isolated replay, taking hard-filter survivors into BGE-M3, DeepSeek extraction
and record audit without external follow-ups or translation. At `a688f4e3`
six went to review and none passed the complete replay. On the revised code
eight went to review and three passed. A separate baseline without AI field
completion had accepted one. Model outputs vary, so keep the deterministic
fixtures and avoid treating the difference as a production recall estimate.

The three eligible calls were the AI spring school (Brave), the history of
education doctoral school (Brave) and ecological economics (Serper). All
three were outside the positive samples. We queued only their addresses
through December 30, with room for the existing verified return visit.
The EUPeace hit did not pass the final audit. The IB application notice
with a day split between text and a conflicting time tag was dropped.

The CIMPA homepage had no scanner records. Its application map had 15
dated calls. We cross-checked all 15 schedules separately from the search
benchmark. All eight earliest calls matched their official detail pages,
passed a bounded record audit and qualified for the competitive tier.
The other seven remain outside this round's detail budget. Replacing the
homepage keeps the registry at 205 enabled entries.

Eighteen other source failures without stale fallback included 14 HTTP 403s,
one 405, one access challenge and two TLS failures. No reliable replacement
was confirmed. Keep failures visible and retain normal transport checks.
The WHOI GFD page and annual flyer are a possible future cross-page case
when the source becomes reachable again.

## 2026-12-26 — Compare search variants and recover application evidence

Compared the earlier 12 paired queries with 12 alternatives for the same
families. Each engine returned up to five results per query. Both runs used
24 requests each. The second run reused nine existing page captures.

| Measurement | Prior queries | Alternatives |
| --- | ---: | ---: |
| Raw results | 110 | 114 |
| Unique accepted URLs outside registry | 63 | 62 |
| Programme titles with the cohort year in that pool | 32 | 36 |
| Readable pages out of 40 selected | 36 | 29 |
| Reference editions found out of 84 | 1 | 0 |
| Candidate rows on the same captures with 7fb2d017 | 23 | 15 |
| Candidate rows on the same captures after changes | 23 | 17 |
| Rows passing hard conditions before cross-page checks, old / new | 8 / 8 | 3 / 5 |

The alternative plan lost reference coverage. Keep the regional rotation
and the broad calls. Adopt only the economics deadline variant, which
retained the ecological economics call and surfaced the AGH and field
experiments pages. These two sets overlap and do not measure global recall.
The separate trial also surfaced several stale local-language results and
a Hong Kong programme with contradictory end dates. Leave those out.

Two controlled reviews of the captured pages used the local semantic model,
DeepSeek field completion and record audit with search follow-up disabled.
The baseline retained its three approvals. The alternative yielded three,
one shared. A second pass using just the five URLs as recheck inputs gave
two funded and three competitive records. Pittsburgh's assigned project
had been cited as a field extract. Its official page now supplies the
literal passage within the original evidence budget. AGH's two rates
remain intact alongside the explicit resource-dependent award.
Fresh requests for both pages matched the capture text. The other concerns
still block publication, including the Oxford funding conflict and missing
organizer evidence. A matching EUPeace form alone did not earn approval.

These five URLs and one prior open call are eligible on December 28 and 30.
Reserve up to six of the existing 40 slots, returning unused places to search.
The five temporary URLs expire after December 30. No trial record enters
the public snapshot, curated data or source registry through this change.

Of the 18 sources without fallback on December 25, 15 had no live success
across the last eight distinct scan days. Count multiple commits for one
day once. A native WHOI request also failed before an HTTP response.
Keep normal certificate checks and avoid extra requests to blocked sites.

### 2026-12-26 — Compare topic retrieval and separate participant costs from awards

The next untested subject, research and open-call rotation had ten paired
queries at depth five. Serper returned 50 hits and Brave 41. Initially the
filter kept 39 distinct URLs. After removing one school-pupil result and
three syndicated pages, 23 Serper and 15 Brave URLs remained, three in
common. Two syndicated titles still qualify for the bounded official
lookup. The new routing also selected the Brave-only AGH call in this
replay. No extra search request is needed in a scheduled round.

None of those ten pairs hit the 84 active reference editions. Replaying
all three independent query batches captured today at depth five gave
34 distinct pairs, 146 accepted URLs, 17 shared and just one reference
edition. This shows different index coverage. It does not establish a
gain in programme recall or publication precision.

The GOOD-OARS call requires USD 800. Its package includes accommodation.
The prior extraction missed the fee and inferred a housing grant. The
replay now keeps the amount and withholds funding. Its uncertain deadline
and attendance still block publication. A browser verification page also
returned HTTP 200 in the sample. Validate the body before cache replacement.

The December 25 snapshot has 193 observations, 23 stale responses, 18
failures without fallback and 65 live sources with no extraction. The new
diagnostic counts distinct observed dates without guessing older history.
The registry now has 207 enabled sources. Two new calls and a corrected
CESM entry passed the local semantic and DeepSeek evidence replay using
six official pages. FORCE qualified as funded. Hi-Intelligent Minds and
CESM qualified for competitive support. The next full scan must verify
them again. No experiment data replaced the production snapshot.

### 2026-12-26 — Test partner searches and verify the full application path

The 15 sources without live success on eight observed dates differ from
the 16 at the five-run alert threshold. On December 25 the latter group
included 14 access restrictions, one TLS failure and one HTTP 405. No
equivalent live replacement was verified. Keep all of them visible.

Two engines each answered 12 off-site partner queries. Serper returned
58 hits and Brave 60. Seven per engine survived the prefilter. Follow-up
checks included a 2025 call, an undated referral, an unopened cohort and
unavailable pages. No new publication was verified from the pilot. Leave
these searches out of the schedule. Use the existing recovery slots for
live sources and skip repeat requests for failed registry documents.

Two IAIFI results resolved to identical HTML at the same destination.
The live registry capture already had the same document on the bare path.
Neither search URL supplies a new programme. The revised financial
projection keeps the dorm reimbursement and marks travel as self-paid.

A separate EurOMA capture confused the payment year with the price. The
announcement now preserves both member and non-member rates. Its dedicated
site had an empty main landmark and a separate, dated heading. The official
application instructions matched the dates, EUR 550 and EUR 650 fees and
the April payment date. An intermediate audit rejected the missing society
name and flagged a relative summary and narrow topics. Corroborating the
society with the publisher, member rate and edition name, retaining the
theme and updating subject labels led to a verified self-funded result.
Schedule a temporary recheck through January 15 within the existing six
slots. No edition data or AI results are copied into production.

### 2026-12-26 — Prioritize official calls and reduce repeat requests

The December 25 full scan had 65 live sources without records. Of these,
57 had the same outcome on all eight observed dates. The 65 included 48
with no eligible input, 15 with 28 pages but no extraction, one empty
listing and one empty direct collector. A successful response could still
be an Anubis challenge or a missing-page notice.

Five new entries bring the enabled registry from 207 to 212. ESO combines
the overview and dated eligibility notice. The two US undergraduate
programmes preserve enrolment and nationality restrictions and link to
distinct NSF ETAP awards. Trier accepts abstracts for admission and covers
some local costs for early-career participants. Viadrina explicitly denies
scholarships this year. It qualified only for the self-funded directory.

We changed five existing entry points. Friday Harbor now follows the
REU–Blinks programme, scheduled to open January 11. Its separate credit
courses have different fees and dates. KITP's compulsory room and board
exceeded the limit. The Physalia directory yielded one on-site course
without a closing date. Both stayed out of public listings. The Cyprus
and LSA links now target institutional programme pages. The alternate
ORNL page returned 403 and was left out.

All seven remaining CIMPA cards matched their individual pages. The
directory can now check up to 15 same-host details, in deadline order.
The earlier eight and the additional seven share the same conditional
funding rules. We kept the full documents for audit and scoped subject
classification to the title and overview where supported.

An isolated December 26 replay of the five additions, 15 CIMPA schools
and Friday Harbor used 23 captured pages, BGE-M3 and DeepSeek with network
follow-ups disabled. It yielded three funded, 16 competitive, one
self-funded and one upcoming entry. Twenty records received a pass and
one a non-blocking session suggestion. The latter counts individual
instructors' lectures within a single school. They have no separately
selectable enrolment periods. These are pre-publication checks on a
selected sample. Eight of the 15 CIMPA schools were already in the
previous replay. No live snapshot was replaced.

Thirteen reviewed page entries now wait 30 days after a persistent 403
without fallback. Replaying the last manifest deferred 13 on December 28,
leaving 199 attempts and 212 in the publication denominator. The next
scheduled full scan after the wait is January 25. The five oldest
observations lack HTTP reason codes, so the history establishes only
that the sources were repeatedly unavailable.

## 2026-12-26 — Expanding single-programme coverage

Reviewed 136 programme entries and enabled 103 across 111 distinct captured
URLs. The 315 active entries include 37 additional US research cohorts,
25 UK and North American programmes, 22 further schools across several
regions and 19 continental European calls. The new entries disable link
expansion. They use ordinary programme identities and the existing evidence
pipeline. The search holdout URLs were excluded.

Replayed the same 103 inputs at 2026-12-26 against a98f6bbd and the revised
rules, without model calls. Dated candidates rose from 56 to 67 and candidates
with a deadline from 26 to 36. Nineteen records reached a provisional
publication channel, including one upcoming programme. This selected sample
measures extraction yield. It cannot estimate population recall or the final
number of approved listings. Thirty-six calls still lacked an extractable
edition. Some announced the next cohort without a complete schedule.

Common errors included a menu heading preceding the programme name, a
deadline label introducing an entire application period and allowances
being interpreted as fees. Regression tests cover the distinct milestones,
mentored project evidence and the original exclusions. The production limit
for uncached final audits rises from 80 to 120 to accommodate a cold start.
The extraction, search, concurrency and retry budgets stay unchanged.

The 2026-12-26 production run reached all 103 new sources. Across the full
registry it fetched 291 of 302 attempted entries successfully and deferred
13 under the existing 403 rule. All 140 requested records were audited,
including 102 cache misses. Four follow-up fetches failed. Two of the 27
audited records from the new entries had blocking issues.

Post-scan review found a high-price interest form in the ordinary directory.
The scanner now recognizes a price like SGD2,725.00 without a space and
keeps an explicit tax qualifier. The ordinary directory rejects a recognized
price even when EUR normalization is missing. A notice that the interest
form is not an application and that the portal will open later also blocks
an open status. The 2027 NTU edition was excluded. Corrected venue, mode
and organizer facts on four other editions need fresh audit approval.

## 2026-12-27 — Expanding coverage to 600 enabled sources

The review covered 345 distinct single-programme entries. We added 285
across 270 hostnames and kept the ten previously disabled sources disabled.
The new entries have eight explicit additional evidence URLs. They never
expand to an institution-wide crawl. We set aside conflicting calendars,
misleading membership and partial-award prices, mixed project schedules
and other weak or ambiguous calls. The 403 retry interval is unchanged.

Replaying the final 285 entries on the same saved pages at 2026-12-27 gave
100 dated candidates under 36504a07 and 116 with the updated rules. Explicit
deadlines increased from 42 to 47. Fourteen candidates reached a preliminary
public tier before AI enrichment and audit, up from thirteen. These are
measurements on the expansion sample, not independent recall estimates or
counts of live opportunities. The other 102 extracted records stayed in
review, and 169 inputs still lacked an extractable edition.

The first regression run caught a compact abbreviated month range taking
its year from the next programme heading. A conflicting edition label now
blocks that reading. Student awards and weekly stipends are checked separately
from participation charges. The deployment retains the audit and snapshot
validation requirements.

## 2026-12-27 — Separate the shortlist, full directory, archive and personal tools

The old homepage embedded every open and archived listing together with a
bilingual search string. Filtering hid most of these rows after the browser
had already parsed them. The new homepage selects a small organizer-balanced
sample of funded and competitive calls. Search, tier counts and explicit
deadline sorting operate on all approved open editions. The directory,
archive and source registry each have static next/previous links. A separate
keyword map keeps translated text out of initial HTML and excludes ranking
rationale. Local saved searches and calendar exports work without user accounts.

A deployment rehearsal combined the last-known-good scan with history from
Pages commit `3536f809`. It retained 159 programme records, with 96 open,
four announced and 59 archived listings. In the same local measurement,
Chinese homepage HTML fell from 860,105 to 92,225 bytes and the English
registry from 1,037,645 to 87,797 bytes. These are document sizes before
compression. The browser tests also exercise the static fallback, blocked
index requests, deep links, return focus and user-controlled backup import.

With the same 96 open records, structured country filters covered 78 and
study-stage filters covered 63, up from 23 each. Missing evidence is kept
separate. We tracked source health with stable registry IDs while retaining
existing scanner and programme identities. All 600 active sources could be
linked to the previous observations and the 13 deferred retries stayed intact.

## 2026-12-27 — Recover missed calls under the existing request budget

At 58799fa6 the snapshot had 574 healthy sources. Of these, 218 had an input
to extraction but no record, and 46 had no eligible page. We replayed the
registered homepages separately from linked pages. On those 218 inputs the
old extractor returned two candidates and the revised extractor returned
13. This isolated comparison does not count a fetched link as a publication.

For 163 replayable listings, the same per-source cap selected 381 links
instead of 393. Four new targets replaced 16 menu and non-application links
that had produced no records in the capture. Search reordering on the three
December 25–27 captures retained all 13 previously audited and three
previously published direct hits. The new queries must be evaluated on
future live results. The reference samples are excluded from the query plan.

Review of attendance evidence found an information-session date, a virtual
first week and site navigation about hybrid equipment. These require distinct
treatment. Date-bound physical evidence now keeps its quote. We also check
dated application openings, including whitespace before a colon. One initial
test caught an adjacent year being borrowed across conflicting editions. The
parser now rejects that range. Added negative tests cover competing dates,
unrelated addresses, stale pages, remote participation and ambiguous rooms.

The first live validation exposed a later payment deadline on a Pisa course.
The scanner had chosen July 9 instead of the July 2 application cutoff. We
pushed the date fix during the run so the existing branch check discarded
the outdated output. A synthetic July 3 replay now closes the application.
Only one of eight cached pages mentioning limited grants gained a competitive
label. A different school listing a past aid deadline stayed in the free
registration tier. Of 410 registered provider pages replayed, only Vienna
needed removal of an unrelated sidebar announcement about a past congress.

The live discovery audit also caught a 500-character eligibility cutoff in
a multi-page application. The FAQ answer now retains the subject requirement
and the exception for graduates. The EERA example belongs to the initial
reference sample, so report this as a known regression case and keep the
untouched holdouts separate. No reference URL was added to the query plan.

The December 27 live release contained 115 open calls, up from 96. Comparing
raw IDs suggested 20 additions and one loss. A manual check showed that the
Vienna school had moved to its registered identity. The scanner shortened
the long heading and used a slash between city and country. Replaying the
published catalogue with the exact truncation and source checks merged only
that pair, reducing 179 history entries to 178 without removing an open call.

## 2026-12-27 · Review the yield of the 600 existing sources

Freeze the four groups from the pre-change manifest for comparison. There
were 29 sources with dates and a call, 24 missing attendance, 44 with future
dates and 87 with an application signal. Counting the new groups alone would
lose the sources which moved between stages. Keep the registry size and
search budget fixed. Attribute extraction skips to the source that supplied
the page and count repeated reasons only once.

Some apparent exclusions came from degree and language links in navigation.
Only remove standalone menu labels on registered pages whose visible text
matches their HTML. Keep article text and closure notices. A replay also
exposed false attendance matches inside “application site” and “on Sitemap”.
Require complete words and preserve conflicts about teaching mode. Evidence
for a venue, a stipend or a travel subsidy has a separate scope in each case.
The timing tests distinguish applying, paying and attending, including two
calls for one teaching period and an application spanning New Year.

The first pass moved 16 of those 184 sources into the open directory.
Reviewing its published records uncovered incomplete sentences at the end
of “U.S.” before college names and capitalized citizenship requirements.
Check the next word before splitting, retain international authorization
requirements and linked footnotes, and allow “U.S.” to end a real sentence.
Keep a school website as the application route only when the announcement
and its application instructions link to that same address. A FAQ with no
such link remains a source of instructions.

In the topic projection, cookie notices and clearly labelled historical
editions are poor evidence about the current curriculum. Require a passage
linking AI to policy or regulation before assigning AI governance. A scoped
overview with line breaks can also supply complete sentences when there are
no paragraph elements. These changes do not lower the evidence audit gate.

## 2026-12-27 · Check dated calls and compare query wording

The twenty still-empty sources with both dates and an application signal
were joined by two others. The previous manifest classified the NTU
interest form as a missed extraction because an explicit exclusion ran
before the metrics. Counting before the override makes that distinction
without allowing the listing through. In the cached replay, five of the
22 source pages now produced an initially eligible record. Other cases
included a scholarship date without a general deadline, a registration
weekday that contradicted the date, an application charge without tuition,
and an archival course date in a current calendar.

In a private wording test we held provider and top-five depth fixed for
twelve pairs, six per engine. Both arms returned 55 hits. Normal URL
filtering retained 27 with the original wording and 31 with the alternative.
The original set matched zero of 84 active reference editions, the other
matched two. Incomplete requests were retried, then only complete pairs
were scored. This measures search and prefilter coverage only. The two
reference hits and repeated descriptions of the same course are not
evidence of a corresponding increase in publication. Preserve both
wordings, rotate them independently of the engine swap and leave the
production request and fetch caps intact.

The first full run stopped before snapshot replacement when the Utah and
IEEE audits both lost their TLS connections. The audit loop previously used
its second attempt for malformed output but stopped immediately on every
transport error. Reuse the existing interruption classifier and attempt
limit. Only a completed, validated audit may enter the audit cache.

Replaying the actual audit surfaced a second problem. The joint student and
workshop call stored self-paid expenses in the award scope and triggered
the contradiction gate. Preserve that gate and move the payer statement to
evidence only. Validate normalized costs after advisory merging and after
the deterministic audit, including the weekend exclusion in paid field
sessions. Restrict teaching topics to the course overview so navigation
and the sponsoring department do not create extra subjects.

A subsequent full run passed all 190 record audits but stopped on malformed
extraction JSON for one social sciences school. The same snippets parsed on
isolated replay. No invalid response was retained, so the exact syntax error
is unknown. Request a compact object on a formatting retry and count a
transport interruption against the same two attempts. Empty responses now
follow the invalid JSON path and cannot silently survive the gate.

## 2026-12-28 · Search hits already in the directory

Four of round 12's five matching reference calls were already open. The
Vienna application page missed the queue but its July track was present
via the programme page. The June track shared the page and deadline.
Compare dates and official aliases before interpreting lost budget as
missing coverage. Treat changed edition IDs and ambiguous matches separately.
Concordia was the single missing call among these five hits. A later
isolated check timed out. The original capture recorded only fetch failure,
so retain a bounded reason code for future runs without adding retries.

### 2026-12-28 · Protect existing calls when reallocating search slots

In a replay of rounds 9–12, giving all academic summer research pages
priority over undated calls displaced a published Paris-Saclay school.
Changing query allocation also exposed weak brochure results. Keep the
original queue and reallocate only identified secondary or recent miss
slots to strong alternatives. The revised replay retained all five
published URL hits and all 24 reserved slots across 160 fetch slots,
including three search matches on reservations. Four previously skipped
university pages entered the queue. Their publication yield is unknown.

Keep the history in the private discovery report, with an expiry independent
of skips. Report newly eligible search editions separately from URL counts.
The previous same-day comparison lacked ordering evidence. Require an adjacent
healthy full scan and an audited display pool before publishing that delta.

The December 27 display snapshot held 135 eligible editions. The public
directory held 138, including three curated entries outside that snapshot.
Compare approved search outcomes with both complete API exports to measure
actual directory additions. Round 12 reached two previously listed editions.
Preserve discovery paths where an empty parent points to an application.
The next production preflight returned HTTP 402 from Brave. Keep the strict
gate, explain the failure in the log and separate exploratory results from
production releases.

### 2026-12-28 · Inspect the missed field school

The separate Serper audit selected two replacement pages. One yielded
no extracted record and the other returned HTTP 406. The two reached
programme pages represented three existing editions. None were new.

The Curaçao field school at Simon Fraser University was fetched but
excluded because the department's nested side navigation included a
doctoral admissions link. Restrict cleanup to marked side navigation
where every word belongs to a link. Keep the tuition paragraph and any
recruitment language in the body. In an isolated replay the application
deadline was extracted, but the field component and preparatory classes
still lack a verified duration as a single programme. Keep it unpublished.

### 2026-12-28 · Continue private collection through a Brave quota outage

The provider identified a monthly usage limit. A missed production scan
keeps triggering catch-up while the approved snapshot stays unchanged.
Handle confirmed billing limits after the strict checks in scheduled Auto
mode only. Use a separate audit workspace and stop before Git staging.
Guard the paid batch by calendar day and the validated audit by scheduled
date. Recheck Brave on the next due or catch-up run. A temporary Git remote
and simulated provider exits exercise quota, failure and recovery paths.

For the NeurotechEU winter school a 2026 news date preceded the March 2027
start and end labels. Binding the timestamps to the school year recovered
five days without relaxing evidence review. The Curaçao field school gave
26 days for its off-campus component. Preserve separate tuition and
preparation requirements as publication blockers. Keep per-page extraction
reasons in private discovery reports to distinguish these cases from a
failed HTTP request.

### 2026-12-28 · Verify an announcement and its application portal together

Replaying the winter school exposed two independent problems. The first
amount was a concession for master's students. The application page pointed
to its host university, while the announcement credited the organizing
network and its collaborators. Neither page alone supported every claim.

Preserve both rates, apply the ordinary rate to the fee limit and pair only
fresh, unambiguous referrals already fetched by recovery. The real pair passed
an isolated evidence audit with one low-fee edition. The replay did not change
the earlier private scan, the live directory, the registry or the snapshot.
An incomplete rate table, a hidden referral, a conflicting cutoff and a
missing application citation are covered by offline regression tests.

### 2026-12-28 · Rotate private searches and reuse weak fetch slots

Two private runs of round 13 repeated 23 of 24 queries and 27 of 34
nonreserved URLs. None of those repeated URLs passed publication in either
run. Reseeding the private workspace from the published data also reset
search rotation. Advance the search plan alone from a matched, healthy
private audit. Keep the production scan baseline for every other decision.

The six active verified URLs filled the normal reserve. Allow up to two
further revisits from spare or weak slots without expanding the 40-page
budget. Alternate the India fellowship and summer student queries with a
dated school query and an undergraduate research fellowship query. Defer
likely relays only when a replacement is available.

Offline replay of seven captures from rounds 8–13 (including two private
runs) retained all 41 previously successful page occurrences. These are
repeated observations, not 41 distinct programme editions. Four
unsuccessful slots changed in the latest queue. Replacements need fresh
evidence and audit. In the Pisa replay, the updated learning objective,
audience, on-site classes and registration charge were supported, but
organizer and location remained unresolved in the record audit.

### 2026-12-28 · Keep application, teaching and funding roles distinct

The Pisa announcement linked to one university entry twice. The entry
included a cancellation period, a coordinator and a session-specific portal.
Validate the reciprocal course references and the regular price, preserve
the campus city and identify the application institution without guessing
the organizer. A first audit still queried the streamed opening lecture.
Sharing the full displayed attendance label with the audit preserved the
in-person filter and the qualification about streaming.

The EERA call described a school as a conference in the invitation. Its
teaching and doctoral feedback paragraph, local team and travel restrictions
are now cited separately. A narrowly clipped credit could displace the
school heading, so test this case with a short synthetic call.

Isolated replays on the two fetched examples passed record audit and the
ordinary publication checks. Pisa qualified for competitive support, EERA
for provided accommodation and meals. These targeted checks do not measure
organic search recall. Give the earlier closing call first place among
temporary rechecks, keeping the same page limit and full scan requirements.

### 2026-12-28 · Bound paid follow-up and isolate provider failures

The last retained 27 December report listed eleven same-domain searches
and six HTTP 402 warnings. Stopping at the first denial would have avoided
five more attempts in that sequence. Across twelve dated December reports
there were 173 planned searches. An eight-query limit would bound the
same plans at 96 before page capacity and ambiguous ownership checks.
Daily files can be overwritten by reruns. These figures describe saved
plans, not invoices or measured changes in recall.

Keep the two-engine discovery rotation. An engine outage should never
assign its unused work to a second paid API. The same run remembers the
failure across primary search, resolution and refinement. A fresh run has
no inherited suspension. Record actual attempts separately from the
planned searches and direct page fetches. The scheduler tests include
duplicate Auto triggers, private-only runs, delayed pushes, and restored
health checks. Private results cannot advance the production scan date.

## 2026-12-28 · Replay empty sources against the same captures

The 27 December production scan and 28 December private scan shared 225
healthy sources with zero extractions. Replaying 461 cached pages from
427 registered sources, including 167 of those empty sources, changed the
extracted count from 260 to 266. All original records kept their tier and
hard checks. Two private records gained structural biology metadata.
Three new records cleared the deterministic checks. Three more had student
dates but insufficient evidence of physical attendance and stayed private.

The Grenoble call was checked separately because its official registration
page replaced the general training page. The initial audit cut off a joint
credit and read a form option as a subject. Prioritize the labeled organizers
and classify the course description. Keep the in-page application form.
After corrections, the four eligible examples passed isolated record audits.
No private records or approvals were copied into production.

For an offline planning comparison, substitute the private source health
into the last production manifest and hold it constant through rounds
13–22. Both plans used 40 distinct hosts. The new rotation reached all ten
priority hosts, up from two. This measures planned coverage only. The live
manifest lacked enough separate days for the same priority set.

## 2026-12-28 · Review the 37 sources with future dates

The two empty-source cohorts shared 37 entries with future dates and no
recognized current deadline. The 42 cached pages suggested 14 date checks,
ten application routes, nine pending calls, one past cutoff and three
missing deadlines. Those are routing hints. Individual review found four
closed cases, including an old call whose navigation advertised another
course. In ten cases the evidence conflicted or remained insufficient.
For example, the ISPAD school and registration form differed by 30 days.

Holding 427 registered sources and 461 page captures constant, the four
new single-page recoveries brought the record count from 266 to 270.
Baylor needed the two additional official evidence URLs in the registry.
The graduate school overview alone lacked the dated time and eligibility
evidence. Use the programme description in the summary and retain the
composition of compensation in funding evidence. A previous Grenoble fix
was counted separately. The remaining eight sources were pending and nine
fell outside scope or affordability limits. No scan snapshot was replaced.

## 2026-12-28 · Keep source scans running when Brave reaches its limit

The scheduled job previously exited after a private audit on a confirmed
Brave billing limit. A successful audit left the last public scan date
unchanged. Auto now suspends Brave for one run and uses the same production
collection, review and Git publishing steps. Other preflight failures and
manual Full runs remain strict. The first fallback requires a valid baseline.

Removing discovery entirely would also remove the official URL rechecks.
The 27 December snapshot still had seven open discovery editions on six
official documents the next day. Replaying the queue for 28 and 29 December
with both search providers unavailable kept all six URLs within eight slots.
The separate 28 December private preview matched 137 of the 138 previously
open editions by ID, including all seven from discovery. One registered
source had only a stale response. This comparison measures retention on
one day. It does not measure recall or approve a new snapshot.

Windows integration tests use a local Git remote and simulated providers.
The rollback test exposed an equal-size, equal-timestamp copy that Git
treated as unchanged. Refresh the file timestamps on the generated paths
before restoring them. Compare the site manifest and production manifest
directly so the scheduled PowerShell environment needs no extra cmdlet.

## 2026-12-28 · Confirm delivery of the expected Pages build

A successful push to the Pages branch does not tell us when visitors can
read that release. Dates alone cannot distinguish two builds on the same
day. Check the candidate and source dates before deployment. Include the
snapshot revision and the digests of the three finalized homepages in the
release manifest alongside the existing API digests.

The publisher supplies its digest of the release file to a separate,
read-only job. Check that file first, then fetch only the known homepages
and public indexes. A stale marker, mixed files, redirect or transport
failure causes a bounded retry. No scan credentials are passed to this job.
The job can be rerun independently after delayed propagation. Neither the
private audit path nor a skipped build starts a public probe.

## 2026-12-28 — Expanding the source directory to 750 enabled entries

We checked 187 proposed entry points against the existing registry, evidence
URLs, the last scan and the short-lived discovery rechecks. We kept 150
official entries across ten regions. They include five in Africa and eleven in
Latin America. Each has a stable health key and bilingual notes. Link following
is off for this batch. Seven sources name nine additional documents for the
same programme. The disabled entries and collector settings are unchanged.

On 28 December, a replay of the captured HTML using the normal programme
evidence join and hard filters produced 53 candidates. Of these, 22 had an
open deadline status and 12 passed the initial hard filters. This experiment
used no model, audit, translation or publication step. It cannot establish
the number of publishable opportunities or measure recall. The other 97
sources need follow-up, particularly the 42 with unconfirmed programme types
and the 20 missing both a usable schedule and a deadline.

We left out 37 entries, including duplicates, schools shorter than four days
and cases where the parser
confused the application period with teaching dates, used a host call as a
student deadline or treated a materials fee as the full cost. A registry
test checks normalized entry points, programme roots and separate evidence
URLs. Only a successful full scan can update the recorded scan history.

## 2026-12-28 — Replaying the 97 new sources with no candidate

We replayed the same 150 registered pages and nine supporting documents
against `125ef65f` and the revised parser with the evaluation date fixed to
28 December. We kept all 750 sources and the existing publication thresholds.
Neither run made network or model calls. All 53 prior candidate records
matched field for field. Each non-empty duration, deadline, mode, fee and
funding excerpt on the 27 recovered records matched its attributed page.

| Stage | Before | After |
| --- | ---: | ---: |
| Sources producing a candidate | 53 | 80 |
| Candidates with an open deadline | 22 | 37 |
| Candidates passing the initial hard filters | 12 | 24 |
| Candidates with a provisional directory tier | 12 | 23 |

The 27 recovered records include nine supervised single-page calls, two
paired intakes, six Spanish or Portuguese schools and ten calendar, scope
or ICTP cases. Fifteen failed an initial gate. The Swiss school also
exceeded the daily fee cap at its regular rate. The other eleven had
five funded, four competitive and two self-funded classifications before
audit. Funded includes partial support with explicit participant costs.

Several false positives informed the tests. A remote sensing lecture in
the navigation provides no evidence of remote delivery. A local doctoral
waiver or online price cannot replace the regular on-campus fee. The later
registration date for admitted students cannot extend the student call.

Of the 70 that still produced no record, 26 lacked a confirmed programme
type, 18 lacked a usable schedule and deadline, 11 lacked a confirmed
research cohort, six lacked an edition match, five hit exclusions, three
had ambiguous periods and one lacked an academic placement match. These
are parser decisions on a selected development sample. An independent
holdout is needed for recall. Only a full scan with the normal audit and
snapshot gates can establish new public listings.

## 2026-12-28 — Checking the remaining 70 programme pages

We kept the previous 150-page sample, nine supporting documents and
28 December evaluation date. Against `572e6111`, the revised run raised
candidate count from 80 to 89, open deadline count from 37 to 46,
initial passes from 24 to 31 and provisional directory classifications
from 23 to 30. Of the prior 80 candidates, 79 were identical. One gained
an explicit audit excerpt for a funding restriction. Recomputing financial
terms and tiers on the 27 December snapshot produced identical results
for all 507 display and 522 scanner records.

The new candidates came from one Japanese, two European and six US pages.
Six had explicit support and one had conditional support. Rice lacked
evidence for on-site attendance. LMU linked laboratory availability to a
different year. Both stayed private. We kept the conflicting schedules at
Karolinska, the incomplete research period at Cambridge and ambiguous
student application portals out of this sample's results.

The default HTML parser still discards hidden text. The opt-in parser checks
the adjacent control and panel before extracting selected sections. We also
checked the audit payload for each new candidate. A one-snippet limit had
cut the compulsory symposium from the end of a long eligibility paragraph.
The revised audit preserves both halves of an exact quote within the same
snippet and total character budgets. No search or model calls were made
in the replay. A fresh production scan must still validate public entries.

## 2026-12-28 — Recovering calls from registered companion documents

The same 150 programme pages were replayed against `d37887ea` on 28 December.
We registered nine additional official documents for five existing sources,
keeping 750 enabled sources. This measures the combined change in input
coverage and extraction on a development set. Candidates rose from 89 to
94, open deadlines from 46 to 50, initial passes from 31 to 35 and
provisional directory classifications from 30 to 34. All 89 previous
records matched field for field. Financial terms and tiers were unchanged
on the 507 display and 522 scanner records in the 27 December snapshot.

The four initially eligible calls were Cambridge, Fribourg, Colorado State
and Rhode Island. Oregon State opens on 25 January and remained outside
the open directory. Each new candidate had a complete evidence packet with
no deterministic audit issues. We retained the separate symposium at
Cambridge and the project-dependent 8–11 week interval at Fribourg. The
other 56 sources produced no candidate. The TIIP application system and
revised notice supersede the opening date in an older timetable. Its
different hosts and award descriptions need separate reconciliation.
This replay did not call a model, promote a curated record or alter a
production snapshot. Actual additions require the next audited full scan.

## 2026-12-29 — Expanding the registry to 1,000 enabled sources

We reviewed 367 candidate pages in four batches. The 250 additions span
204 hostnames, including 180 absent from the previous registry. Each
returned HTTP 200, passed the content check and contained a reference to
2027. The year alone establishes neither an open application nor a dated
cohort. Each new entry has a distinct health ID, programme key and official
URL, bilingual notes and link following disabled. The existing ten disabled
entries remain disabled. The A3Net school moved to the 2027 host at Peking
University under its existing key and does not count toward the 250.

We excluded duplicate notices for the Vienna drug design and Hamburg
materiality schools, remote-only training and ambiguous charges such as
application fees or accommodation being read as tuition. Some practical
courses had a section heading in place of the title. Their award notices
also continued beyond the first sentence to specify selection by abstract
quality. Requiring the visible header and full terms yielded six competitive
classifications. Replaying the 27 December snapshot at the previous
evaluation date left the financial terms and tiers of all 507 display
and 522 scanner records unchanged.

We replayed the saved HTML through the collector and ranked the 250 pages
together on 29 December. Of 46 candidates, 19 had open deadlines and 12
passed the initial directory rules. Seven had competitive support, one
was self-funded and four had unresolved costs. The audit packets retained
all 50 populated date, duration, attendance, price and support quotes for
those 12 records. None had a deterministic audit issue. The 204 pages
without records include 96 with unconfirmed programme type and 31 with
unconfirmed research cohorts. These are diagnostics for a selected batch.
The replay made no model calls and changed no production snapshots.

## 2026-12-29 — Reviewing 28 unextracted calls with future date signals

We examined the 28 pages flagged by `future_dates_and_call` in the
250-source expansion. The offline replay used the same saved HTML and
evaluation date before and after the changes. A future range can describe
supervisor matching, room reservations or a window for completing research
hours. A future deadline can belong to a separate scholarship.

| Measure on the 250 pages | Before | After |
| --- | ---: | ---: |
| Extracted records | 46 | 57 |
| Open deadline status | 19 | 30 |
| Provisional directory entries | 12 | 19 |
| No record | 204 | 193 |

Seven new records reached a provisional tier. The two funded placements
have explicit stipend and housing evidence. Two courses have competitive
awards, one is self-funded and two have unresolved prices. The other
four new records stayed out because of a conflicting duration, a high fee
or missing attendance evidence. Seventeen flagged pages still had no
record. These results measure recovery on a selected development set.
They do not estimate recall across all 1,000 sources.

All 46 prior records in this batch and the earlier 150-source replay
remained unchanged. Across the 19 provisional records, all 78 populated
deadline, schedule, attendance, fee and funding quotes were present in the
audit packets. We checked the 14 localized detail pages for the seven new
records and compared financial terms and tiers on the 507 display and 522
scanner records from 27 December. This check did not call a model or
replace snapshots. Only the normal audited full scan can publish new records.

## 2026-12-29 · Registered evidence and missed calls

Of the latest 250 sources, the previous replay left 39 with a future date
signal and 72 with an application signal. We replayed this group using the
captured pages and three registered companion documents for two sources.
The fellowship now uses the verified canonical URL with its existing health
ID. The FAQ confirms the dates are flexible and independently corroborates
the length through the weekly stipend. For the economics school, the active
edition confirms the application deadline. Its recommended visa date does
not close the call. Its standard price exceeds the directory cap even though
selected applicants can pay less.

On 29 December the 250-source replay went from 57 to 65 extracted candidates
and from 19 to 22 provisional listings. Eight recoveries included three
funded placements, three courses awaiting their opening dates, one research
programme without sufficient attendance evidence and one above the price
limit. The 103 remaining flagged sources cannot be counted as missed
opportunities without checking their calls. This is a development sample.

All 57 existing candidates and the previous 150-source regression set
were unchanged. All 90 populated date, duration, delivery, fee and funding
quotes on the 22 provisional listings were present in their audit packets
at the expected URLs. Six localized details for the new provisional records
were rendered and checked. The 27 December display and scanner snapshot
projections retained their financial terms and tiers. No model was called,
no snapshot was replaced and the registry still has 1,000 active sources.

Checking the entire evidence packet uncovered five non-contiguous summary
excerpts. Display summaries can still combine paragraphs, but the audit now
receives only a literal prefix from the cited page. After this change all
69 snippets for the eight new candidates matched their respective captures.
The fellowship also checks the time zone and submission clock against the
FAQ and retains the additional subject-interest requirement.

### 2026-12-29 — Supervised placements and course enrolment

Replayed the same 250 registered pages and three companion pages against
29 December, focusing on the 103 remaining application or calendar signals.
Extraction went from 65 to 72 records. Open deadlines went from 35 to 42,
and provisional directory classifications from 22 to 28. Three funded
placements, one competitive placement, one fee-free course with membership
restrictions and one course with a required EUR 530 room and board charge
passed deterministic checks. A seventh record lacked evidence of attendance.
Application hints are internal and do not change the public gates.

All 61 snippets for the seven recovered records matched their own captures.
The 28 provisional records had 114 of 114 applicable date, mode and financial
quotes in their audit packets. Checked 12 localized detail renders. The 65
prior records, previous 150-source replay and financial and tier projections
for 507 display and 522 scanner records were unchanged. These are offline
comparisons on a selected sample. Model audit and publication of candidates
remain with the full scan. The registry and production snapshots were left intact.

### 2026-12-29 — Following 29 student deadline and application signals

Replayed the same 250 source pages with nine registered supporting pages.
Added six official companions across three existing sources, keeping the
registry at 1,000 entries. The 29 selected signals yielded eight additional
records. UIC and Virginia qualified provisionally as funded, Dayton as
competitive and Bio3Ms as self-funded. UC Scholars lacked attendance and
confirmed opening evidence. Fox Chase had conflicting matriculation years.
The NIST site options and Santa Susana tuition options remain private.
Another three leads had dated closure or pending-opening evidence.

On the 250-source replay, extraction rose from 72 to 80 and open deadline
status from 42 to 49. Provisional classifications rose from 28 to 32.
All 130 applicable cutoff, duration, mode and financial quotes reached
the audit packets. A duplicate attendance and location quote had displaced
the Virginia summary. Deduplication now preserves the summary alongside
four eligibility excerpts, including exceptions for international students
and recent graduates. Checked 70 literal snippets and one HTML application
anchor for the new records and rendered eight localized detail pages.

The earlier 150-source replay, the original 72 records and financial
projections for 1,029 snapshot rows stayed unchanged. Historical fixtures
retained 35/38 page detections and 6/9 eligible classifications, with zero
false positives. The three known ECMWF misses remain. No live model audit
or production snapshot replacement was performed in this replay.

## 2026-12-29 — Reconcile source growth with directory output

The prior ECMWF interpretation confused extraction with publication. The
three expected publications were extracted, but their September 27 cutoffs
had passed on the September 28 evaluation date. Replay at capture time
finds one low-fee course and two above the daily self-funded ceiling. Keep
the original labels and scores for comparability. The three missing extractions
are different cases, all labelled ineligible for publication.

Replayed 400 recently added sources and 27 companion documents together
at a fixed December 29 date against commit `72e6d89c`. Both versions
extracted 174 records. An explicit programme identity kept two independent
UQ departments from merging, raising retained records from 173 to 174.
The original opening notice could no longer override an expired cutoff.

The preliminary directory count went from 66 to 70. Five additional
self-funded course sheets passed. One previously included sheet with a
seat-dependent cutoff went back to review. A separate distance option
needed both the physical address and an explicit remote attendance offer.
Verified 16 localized detail renders and the audit evidence for eight
course sheets. No LLM verdict or live deployment is implied by this replay.

The local comparison tool reconciled 11 consecutive historical manifests.
Between December 26 and the last December 27 scan, the 51 additional open
records comprised 39 from new sources, 10 from continuing sources and two
from discovery. Comparing only the directory totals would overstate the
contribution of new sources. Preserve reports per synchronized full-scan
commit, including queued pushes, and keep them outside the published site.

The independent December 29 catch-up reached the final audit and stopped
before any new record review. Of 266 candidates, 184 needed uncached reviews,
above the configured 120. The preceding production manifest remained intact.
Brave had returned HTTP 402, but Serper discovery and extraction completed.

The maintainer chose a 300-record production ceiling to cover a cold start.
The regression fixture simulates all 266 records without a cache and a
repeat with 82 reusable and 184 new reviews. A 301-record cold batch still
stops before any model calls. No changes to per-record retries, concurrency,
extraction limits, evidence requirements or the publication gate were needed.

The production retry completed all 265 record audits with 79 cache hits, 186
fresh reviews and 17 publication gates. The scan kept 698 scanner records
and reported 205 open records. The public directory contained 208 including
three curated entries. Comparing the two same-day public releases identified
15 unchanged CIMPA editions whose URLs differed only by an index.php path
segment. Excluding those pairs left 78 additions and eight departures.

Two departures exposed gaps in the registered course sheet checks. One host
listed earlier editions in a separate historical paragraph and repeated the
same city. Another placed an admissions policy and faculty contacts before
the venue. Check the repeated city, admission notice and totals independently.
Keep staff contact details out of the attendance quote. The follow-up replay
used 16 current University of Pisa pages. Both records passed deterministic
checks and still require the normal live audit before returning to the site.

## 2026-12-29 · Moving Summa to summamap.com

The publisher replaces the entire Pages branch tree. Generate its CNAME on
every build and reject a missing or different hostname before publishing.
Keep the English root and both language paths. An isolated rebuild with
626 previous pages exposed 93 HTML files with old event metadata. Retarget
the site-owned event and image URLs during archive rendering while preserving
official sources and identifiers. The second rebuild kept all 208 open
editions, passed site integrity and had no old base URL in HTML, XML or JSON.

## 2026-12-29 · Indexing after the domain switch

The live sitemap listed 2,004 routes, including 204 pages that requested
no indexing. It also advertised three copies of each bilingual page family.
Keep all working routes, give each language a single preferred URL, and
validate the sitemap against an independent inventory of generated pages.
Retain closed editions as searchable history. Withhold uncertain calls
from indexing until their status resolves. Replaying the previous deployment
also revealed English summaries on some Chinese archive pages and ticket
offers based on converted fees. Use localized archive facts and keep the
official source distinct from an application form.

## 2026-12-29 · Search citations and funding comparisons

The public release had 208 open editions. Of those, 72 linked to a different
application destination from the organizer's source page. Label the actions
separately and pair each quoted passage with a link that survives plain-text
extraction. Named fragments survive changes to the order of the fields.
Keep legacy URLs, RSS identifiers and the restrictions on training crawlers.
The bilingual funding guide reuses public edition data so expired examples
drop out during status refreshes. No new scan or model call is required.

## 2026-12-29 · Application guides

Replaying the public snapshot yielded 10 supported European summer schools,
41 undergraduate summer research opportunities with explicit eligibility
and five Asian programmes with free registration. Only one of those five
was a summer school. We label the other four as research training.
The European listings did not establish universal coverage of fees, meals,
lodging and return travel. Keep award conditions visible and link directly
to the relevant evidence. The selection rules affect these guides alone.

## 2026-12-29 · Eligibility, location and funding across guides

On the same 208 open editions, the venue changes increased the number with
a country from 101 to 122. The worldwide, Germany and mathematics grants
guides returned 6, 7 and 19 entries respectively. All six guides together
covered 80 distinct editions. They overlap because a school can welcome
applicants worldwide but limit travel support to partner universities.
Use the same selection for the comparison links on edition pages.

Where a registered source provided a separate eligibility page without a
literal quotation, the previous link went to the general announcement.
Preserve the specific link with the summary without inventing a quotation.
The JRC school was the only open edition to change funding tiers. Its travel
grants are separately administered by external organizations.

## 2026-12-30 · Application checks and cost evidence

Applicant questions uncovered several distinctions that a single funding
summary obscured. A request for referee contacts can precede a letter, a
preference can coexist with worldwide admission, and a registration waiver
can leave participants paying for travel. Show one source per checklist item
and keep the original eligibility text and evidence visible for exceptions.

The Anchorage REU announcement had current support terms alongside a prior
year's FAQ. A replay of the existing snapshot removed that edition from open
results without reclassifying other listings. A fresh scan can cite the
current section and exclude research purchases paid directly to vendors.
No stored approval or published snapshot was edited by hand.

Mobile checks with scripting disabled exposed an expanded navigation menu
covering page anchors. The native menu now starts closed and can be opened
without scripting. Desktop navigation expands when the layout script loads.

## 2026-12-30 · Recovering application evidence across pages

The single-page extractor retained the required documents but programme
assembly replaced their URL map. The detail page correctly suppressed the
unattributed excerpt. Preserve the original map and test a round trip through
assembly, serialization, audit evidence and rendering. A materials FAQ must
leave the original edition intact even if fetching the FAQ fails.

On the 29 December snapshot, 170 of 207 open editions had at least one
checklist entry, up from 147. The 45 additional entries covered enrolment or
age (22), fees (12) and nomination (11). All funding tiers stayed unchanged.
Separately, a replay of 154 registered editions recovered additional document
or reference details for 21 of them, 14 from the main page and seven from
linked pages. These included the UW–Madison application instructions and the
Carnegie Mellon REUSE FAQ. Replayed facts still need a regular scan and audit
before publication. No snapshot was rewritten.

## 2026-12-30 · Participant pay and reimbursement terms

An English summary reduced a stipend range of $15k–$20k to $15, while the
Chinese version said that the amount was unspecified. Both languages now
use verified payments with their units and conditions. The first currency
token in an offer might instead be a meal allowance or a travel cap.

The refresh against the 29 December snapshot produced 441 checklist items
across 188 of 206 open editions, including at least one item for every
edition in the funded tier. The previous release had 324 items across 170
of 207. No previously displayed item was removed from a retained edition.

The [Kent State mathematics REU](https://www.kent.edu/math/research-experiences-undergraduates)
had a scholarship menu label in its funding evidence and a citation to a
paper in the attendance field. The department listed 13 February, while the
[NSF application portal](https://etap.nsf.gov/award/8301/opportunity/12269)
shows that submissions close at 11:59 pm Eastern on 12 February 2027.
The edition-specific correction uses the portal deadline, cites both pages
and explains the discrepancy. Its previous approval does not carry over.
The next audited scan must evaluate the corrected facts before the listing
can return. No source snapshot or approval was edited.

## 2026-12-30 · Applicant scope and funding eligibility

On the 206 open editions in the morning release, a country-of-study list
appeared on one Vienna BioCenter track while the other shared the same URL.
HI-CS welcomed applicants worldwide and reserved DAAD travel and accommodation
support for partner universities. We therefore derive hints for each edition
and keep award rules separate from applicant scope. Discovery summaries must
agree with attributed extracts, including numbered extracts for a single
application track. A missing excerpt left one potential bursary rule unconfirmed.

The resulting directory identifies applicant scope for 63 editions, age or
enrolment conditions for 22 and award eligibility for 19. These counts overlap.
Existing subscriptions retain their parameter order. The two new controls
retain valid options when availability drops to zero, so reopening a saved
filter cannot quietly show every opportunity. No financial tier, publication
gate or source snapshot changed.

## 2026-12-30 · Verify applicant rules across programme documents

The release at `07b8ce41` had 40 of 82 funded calls without a confirmed
applicant scope. Existing evidence resolved five of them. Across 206 open
editions, scope hints rose from 63 to 68 and study checks from 22 to 28.
Aid checks stayed at 19. No financial tier or source snapshot changed.

A separate replay of the official call pages and four configured documents
recovered additional text for 16 of the 40. Fifteen supported an applicant
scope. CMU REUSE described a separate funding route that made a single
admission label misleading. The replay tested evidence packets locally.
Publication of newly collected facts still requires the next audited scan.

An annual call can link to an undated FAQ, a regional university list or a
page that also contains archived material. Tests cover reciprocal links,
the host next to the dates, conflicting headings, missing and shared pages,
budget truncation and a cited critical audit finding. A nationality answer
alone must leave room for a separate academic requirement.

## 2026-12-30 · International applications and saved searches

Of 206 open calls in release `8040c5b9`, 68 had a verified scope hint.
Twenty-one more had usable text, including 15 CIMPA calls with a limited
exception for admission and a separate condition for aid. All 68 prior
hints remained intact. The international shortcut matched 11 calls, six
of which explicitly invited worldwide applications. Seven offered funding,
including three of the six worldwide calls.

The funding strip used to discard a worldwide search, showing all 82
funded calls. It now preserves the intersection. Saved links for expired
months keep the inactive criterion to prevent silently widening a search.
Fixtures exercise both cases. The planner and directory use one route list
and preserve the original scope citations.

On a separate replay of 135 registered pages, one current call had two
alternative requirements in the sentence following its main eligibility
statement. The additional quote is subject to the existing record audit.
No scan snapshot or paid model budget changed.

## 2026-12-30 · Check academic conditions and award evidence separately

Replayed the 206 open editions from Pages release `8c52092d`. Existing
citations added 12 academic notes and four aid notes. The AstroTech call
explicitly offers all admitted students travel and housing assistance
without specifying an amount. All 89 application-scope hints and funding
tiers stayed unchanged. Thirty-five funded entries still lacked a verified
scope in this snapshot.

Six offline programme replays checked the next full scan. CMU kept the
overseas and NCA alternatives. Two Stanford calls distinguished visiting
undergraduates from award-specific rules. Harvard and Montana retained
document and referee requirements. Montana and Rhode Island preserved
meal quantities and travel terms. All six fit the normal audit packet.
They still need the production audit. No generated records were edited.

A separate replay found 21 material and reference excerpts in 20 of 156
candidates. None was truncated. Reject missing or incomplete registered
proof before cache lookup to prevent a partial audit on later runs.

## 2026-12-30 · Recover one failed review and align filters with the checklist

The 10:00 scan reached 950 of 987 attempted sources. Brave exhausted its
quota and discovery retained Serper. The 10:39 publication gate stopped
on one invalid JSON result among 275 audits. The failure alone did not
identify the model's reason for stopping. Rechecking the original page
reproduced all nine evidence entries and the audit key. A single retry
rejected the repost. The 251 approved records and their proof hashes
were unchanged. The final audit had 24 rejections. We validated the
recovered snapshot with the production gates and regenerated the daily
report with a collection summary after rollback. Subsequent format retries
retain the full audit packet and reject length-limited completions.

On the same 211 open editions, 57 gained at least one searchable support
type. Travel went from 62 to 103, housing from 46 to 67 and meals from
8 to 29. No edition moved tiers. The checklist grew from 582 to 597
notes. All 85 funded editions have at least one linked note. A split airfare
and lodging offer requires both cost tables and matching caps, dates and
routes. The directory can filter 32 documents, 15 reference and 17 English
entries. Saved searches now use the directory order even when API ranking
differs. Three additional dated calls need fresh collection and audit
before their document notes can be published.

## 2026-12-30 · Admission, residence and selection conditions

On the same 211 open editions, 21 checklists changed. Attributed notes
grew from 597 to 619. Applicant scope rose from 107 to 110, age or
enrolment from 43 to 51, funding conditions from 24 to 34 and references
from 15 to 16. Two more of the 85 funded editions have an applicant
scope note, leaving 18 unconfirmed. Funding tiers stayed unchanged.
A department and its NSF portal describe US nationals differently.
The checklist preserves both descriptions and directs affected applicants
to the department. A separate AB 540 route remains visible.

A local replay recovered four more disclosures for the next full audit.
NIG links nationality to residence, ECSR describes an admissions preference,
the Spring AI school pairs its international invitation with a visa
document limitation, and EERA describes applications from outside Europe.
The replay checks evidence delivery. These four additions are excluded
from the published counts until the normal audit and publication gates pass.

## 2026-12-30 · Programme pages and application instructions

Replaying five discovery captures from December 25, 26, 27, 29 and 30
with the same 40-page cap increased independent benchmark selections
from 8 to 9, counting a programme once per capture. All seven existing
published hits remained selected. On December 30, three forwarded notices
gave way to programme leads, including CEMFI. This measures selection
only. A new selection still needs fetching, extraction and audit.

The Vienna BioCenter form directs people outside one track's country
list to the Open Program. A two-page replay kept that sentence only with
the named track. Neither its dates nor its admission conditions transfer
to the other track. The next full audit must verify the new evidence.

The same 211 open editions now have 623 checklist notes. Perimeter's
FAQ explains the meal credit. Changing the eligibility field in a status
refresh invalidated the record's approval in a trial build. We kept the
approved field and linked the new FAQ evidence to the next full audit.
The two pages have to agree on the date and portal before the worldwide
invitation can be used. DESY's exclusion concerns the university of
enrolment. AstroTech
requires current US study or employment and uses a questionnaire for
new participants. These changes leave 16 funded editions without a
confirmed scope. AstroAI's description of an international cohort does
not establish a visa policy or unconditional access.

## 2026-12-30 — Deadline clocks and search replay

Ten of 211 open editions supplied unambiguous clocks. We kept date-based
status and added checks for daylight saving transitions, day rollover,
missing citations and multi-session schedules. NIG, Tulane and Stanford
SSRP each gained two edition-bound checklist entries. The resulting 629
entries retain every earlier check. Funding summaries for 27 editions now
include other evidenced benefits alongside stipends.

Five private captures from December 25, 26, 27, 29 and 30 contained 370
eligible programme observations based on labels available each day.
Twelve appeared in results, three were known and nine competed for seats.
Current ranking selected eight versus seven originally, seven versus six
after deduplication. A later SFU label would have inflated both totals.
All seven published entry points survived. The earliest three captures
lack some historical ranking hints.

The EnergyEconLab timeline exposed only one milestone. The Rome announcement
sat outside a navigation-only main element. Both pages now yield candidates
in isolated replay. Home-institution selection dates and daily living costs
cannot supply personal deadlines or tuition. The EAN cross-year application
period is separate from the May event. Replayed leads still require audit.

### 2026-12-30 — Search coverage across rounds

Five private captures yielded 12 hits in 370 active edition observations.
Across 84 distinct editions, nine appeared in search. Of the 75 never seen,
18 already appeared in the final open directory and 57 need investigation.
Match registered aliases only when edition dates and deadline agree. Three
older captures lack some ranking inputs, so replay remains approximate.

In 26 exploratory public web query pairs, the first five results per query
matched two distinct references for the original wording and nine for the
alternatives. Using titles and URLs alone with 40 page slots per side left
one and seven matches respectively. Removing repeated controls gave the
same counts. Ten changes were selected after inspection. Provider yield
and publication impact still need fresh scheduled observations. Three new
blind references start on December 31. Further local-language expansion
needs corresponding page signals and independent tests.

BMCC lists three summers of plant chemical biology research. The live page
provided a New York venue, a dated mentored project and a cycle-specific
NSF link. Keep the stipend separate from arranged housing and capped
travel. The real scan and audit remain responsible for publication.

### 2026-12-30 — Future selection notices and physical attendance

Five scanner records had a future cutoff and closed status. Two had already
started. In three, a planned result announcement matched the completion
pattern. Replay keeps past cutoffs and explicit closures. The two EMBL pages
now use the event location instead of an agenda cell and preserve all three
fee categories, mandatory payment and limited grants. The TBAE call needs
its registered form to establish a matching venue and two usable attendance
choices. Keep the physical seat limit, transcript, housing conditions and
international travel exclusion together. The form was read without submitting.

The WSL German and English listings and the alternate TBAE call URLs
describe the same respective editions, verified against dates and deadline.
Including these aliases left the five-round search totals unchanged.
Three other programmes shared the solar REU dates without sharing its
identity. Matching dates alone would have given a false positive.

### 2026-12-30 — Following up 44 unmatched calls

Eight recurring official entry points passed a local replay with all three
reference dates matching. Four had direct support, two required separate
funding applications, one had free registration and one had partner
exemptions. These inspected cases are regressions. Keep them separate from
the blind sample. Count actual new listings after a full scan and audit.

Waterloo accepts references after applications close. Leuven distinguishes
the on-site school from online meetings. Washington publishes several terms
in separate panels. Tokyo distinguishes the active undergraduate programme
from subsequent graduate funding. Two US REUs needed the matching NSF
portal. Florence has an earlier cancellation cutoff. Vienna's grants are
limited and need-based.

Four field schools exposed a shared error. A USD 45 application charge
hid bills of USD 6,345 to 7,320. Reconcile the full amount before selecting
a price. Padova's EUR 750 package is a temporary check within the normal
discovery budget. Three HTTP 403s remained blocked.

## 2026-12-30 — Second review of 16 deferred calls

Replayed the official documents for eight manually selected entries.
All eight matched the reference dates and passed deterministic checks
locally. Four had participant support, three had competitive awards and
one retained the standard paid rate with exemptions. This is a regression
set selected after inspection. It cannot estimate search recall or predict
the outcome of the separate whole-record audit.

The two multi-page cohorts require visible links and corroboration. An
undated clock on a student form needs the same dated FAQ. A university
work requirement and a wage commitment keep separate citations. A solar
REU mentions degree programmes in two enrolment exceptions. Check the
whole list for eligibility and keep unrelated recruitment exclusions.
Negative replays cover conflicting cutoffs, a closed notice outside the
article, selective awards, and housing mistaken for free participation.

Reserve one bounded recheck for the Saclay photosynthesis school. A
contradictory dinner date provides no basis for claiming full board.
Keep seven other calls deferred for unresolved deadlines, seat availability,
eligibility, on-site attendance or separate flyer terms. No snapshot or
manual opportunity was changed.

## 2027-01-01 — Checking application guidance against one scan

Rebuilt snapshot `64b05146` with the previous presentation and the new
one. Both builds listed the same 230 open editions with identical fees,
funding and directory tiers, deadlines and application links. The number
with a form or document note rose from 89 to 153. Reference guidance rose
from 55 to 95. These counts include instructions about optional letters
and referee contact details. They measure how much guidance is available.

Of 68 edition-specific updates, 66 matched the scan and supplied 229
bilingual sections. NYU SURP and UFSCar had failed fetches and remained
out of the open directory. The eleven SLMath schools share a verified
nomination notice. The form checklist keeps those nominations separate
from reference letters.

The same scan exposed a release failure. The worldwide guide validator
read the HTML fragment `evidence-track-scope` as an unknown field and
lost a Vienna BioCenter admission route. Resolve fragments through the
registered evidence keys and check the citations on both language trees.
Regression cases remove the citation or change the linked FAQ to confirm
that an unsupported guide entry still blocks deployment.

## 2027-01-01 — Application steps across sessions and tracks

On the same 230 open calls, the number with a form or document note
rose from 153 to 198 and the number with reference guidance from 95 to
117. A form note can explain how to submit without claiming to list
attachments hidden behind a login. The 39 newly annotated calls have
141 bilingual sections. Five existing pages also received updates,
including the separate in-person and virtual registration windows at
Brunico. Both Vienna BioCenter routes now identify their own form.

RIKEN offers overlapping courses. Pisa and BGU offer separate sessions.
The shared instructions depend on the complete schedule and a common
cutoff, without changing how duration is calculated. In the pricing
summary, Tours separates a competitive registration grant from included
board, while KTU retains both eligibility groups after the early rate
ends. None of these changes alters a scanned amount or publication tier.

## 2027-01-01 — Application routes on the remaining 32 open calls

The same 230 open editions now have a short, cited instruction about
submitting an application or obtaining a nomination. This measures the
presence of instructions, not complete access to every application form.
Eleven SLMath schools share one departmental procedure. The director
ranks nominees, so these instructions do not count as recommendation
letters. Three more calls have separate references, bringing the count
to 120. Five pricing summaries now keep all verified payment tiers.

Seventeen of the updates use a read-only application note bound to the
existing reviewed facts. Initial rendering lost four notes because the
directory folds topic aliases and fills primary topics. The input still
has to match the entire reviewed record. After that match, both sides
of the render check use the same topic projection. Regression tests
cover changes to prices, dates, sources, discovery verification, repeated
reviews and attempts to restore notes from a snapshot.

## 2027-01-03 — Course preparation and the cost of attending

The 1 January snapshot yielded 230 open editions. We added 136 sections
across 41 of them. Eleven SLMath schools share nomination instructions
but have different prerequisites and classes. All 11 now cite the
corresponding school pages. The two Vienna tracks share an application
page and have different study dates, experience rules and documents.
Each track's notes use its own reviewed facts.

In a trial build, editing a navigation aside out of the UC Irvine English
summary invalidated the approval and removed that edition from the site.
Cleaning the display text after review restored all 230 editions. The
Qualia Structure announcement and application form replace a retired
host while preserving the published paths and catalogue ID.

The expense worksheet leaves every amount blank. A missing meal price
must not look like free meals, and an applicant awaiting a travel grant
still needs to plan for the trip. The worksheet shows a subtotal until
all five costs are known. Only the visitor can enter approved support.

## 2027-01-03 — Comparing selection requirements, places and costs

The January 1 snapshot contains 230 open editions at this review date.
We checked 188 bilingual entries across 84 editions, including 75 selection
or preparation notes, 40 on capacity or funding limits, 7 on prior cohorts
and 66 on expenses. The comparison table and edition pages use the same
checklist and link each comparison cell to the corresponding cited row.
Two missing cost summaries could be filled for display without changing
the underlying price, award, eligibility or recommendation.

The first build omitted three entries for the Vienna crime and justice
school. Its application policy mentioned AI-assisted language editing.
Filtering before merging aliases kept one tag on the first pass, then
removed it on the next, invalidating the reviewed record. Canonicalising
before filtering now gives consistent results and keeps genuine AI course
titles. The final build matched all 376 localised checklist entries and
retained all 230 editions with the same fee fields and funding tiers.

## 2027-01-03 · Reusing approved evidence for application decisions

The first pass recovered all required terms for 6 of 18 positive excerpts.
It rejected all 12 negative excerpts. After tightening scope and extending
the parsers, the same 30 examples passed. They are now a regression set.
This result measures performance on those short quotations only.

The January 1 snapshot added 38 checklist entries across 37 open editions
in an isolated January 3 rebuild. The 188 previous entries stayed intact.
Coverage of at least one of the four items rose from 84 to 109 of 230 open
editions. The diff contained 29 budget notes, seven selection notes and two
capacity notes. Rechecking SLMath's funding limits showed why the budget
note must identify funded students explicitly. Arranging a room also says
nothing about a right to reimbursement.

An offline replay of 188 cached pages with the display records found seven
additional paragraphs under the single-page and packet limits. They remain
proposals for the next audited scan. No live model calls or snapshot edits
were needed to evaluate them. The capture code keeps the first available
context window per document and never evicts required evidence for a tip.
