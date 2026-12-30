# Summa pilot gold benchmark

Run `python -m research_school_radar.benchmark --output logs/benchmark.json`.
The pytest suite runs the same comparison against `baseline.json` offline.

The reference date is **2026-09-28**. There are 30 captured official-page cases
(29 distinct programmes; CERN includes its application and programme pages)
and 10 explicitly synthetic boundary cases. Official HTML comes from the local
HTTP cache; executable scripts, styles and SVGs are removed while JSON-LD is preserved. Each case records its source
URL, capture timestamp, expected extraction/publication and annotation rationale.
Initial annotations use the project eligibility policy and the captured edition
records, not the evaluator's current output. These are an initial agent-reviewed
gold set, not an independently human-adjudicated representative sample.

Cases cover open/closed calls, uncertain information, expensive fees, conditional
support, online training, conference workshops, degree admissions, short events,
and multi-session duration. The boundary cases are not real programmes.

Metrics distinguish extraction recall (known input pages producing records) from
publication recall and precision (eligible records correctly displayed). The
runner exercises the real extractor, hard filters and publication functions.
It does **not** simulate a successful LLM audit, use API keys or search the web.
Discovery evidence/audit/URL rejection is separately exercised in
`tests/test_discovery_publication.py`.

The initial baseline found 35 of 38 expected pages and displayed 6 of 9
expected listings, with zero false positives. The two groups of three
misses have different causes.

- `extraction_misses` lists pages expected to yield a record. The current
  misses are 015, 064 and 067. See each case's `extraction_blockers`.
- `publication_misses` (also available as `misses`) lists expected listings
  absent from the directory, including any lost during extraction. The
  three ECMWF records 003, 055 and 058 were extracted. All cite a deadline
  of 27 September 2026, one day before the fixed scoring date. They appear
  in `deadline_label_conflicts` so the original labels remain auditable.

For expected public official captures with a timestamp, `capture_day` replays
the same HTML on its recorded date under current rules. On 23 September
2026, 003 qualified for the low-fee tier. Cases 055 and 058 had daily fees
of EUR 235.20 and EUR 234 respectively, above the EUR 150 self-funded limit.
The daily price comparison alone never decides publication. These diagnostics
leave the scoring date, gold labels and historical denominators unchanged.

These numbers are **not whole-web search recall**, and 100% precision here does
not establish production precision. An end-to-end discovery recall estimate
requires frozen Serper result sets or a dated live run compared against a larger,
independently assembled set of known programmes. Add such captures as the next
evaluation layer. Do not lower the baseline automatically; explain intentional
label/policy changes in the development log.

Each discovery-enabled scan writes an ignored private
`reports/YYYY-MM-DD.discovery.json` with raw result URLs, accepted URLs and query
errors. Compare a real capture using
`python -m research_school_radar.benchmark --discovery-results reports/YYYY-MM-DD.discovery.json`.
This adds known-eligible-URL search coverage and prefilter retention separately.
The current eligible subset is small; it is a pilot indicator, not population
recall. Match capture/gold dates when interpreting closed-call changes.

October coverage cases are separate from the original gold set. Run
`python -m research_school_radar.coverage_benchmark --output logs/coverage.json`.
Five programme cases test actual multi-page joins, fees/eligibility and a
discovery record that must remain unpublished without an audit. Two listing
cases test ICTP/GFZ links within the production eight-link budget. The committed
before/after results compare identical supplied pages and source configuration;
they do not claim whole-web recall. See `docs/COVERAGE_AUDIT_2026-10-21.md`.

## December 2026 payment and registration replay

Run `python benchmarks/participation.py` from the repository root with the package
installed. The offline test suite checks the same metrics at **2026-12-22**.
Six hand-labelled cases use short reconstructed excerpts based on the linked
official pages and a synthetic course heading. The ELLIS case exercises its
collector with a frozen registration page. There are four separate scores,
each initially 6/6:

- Participant fee in EUR, excluding pay, cancellation charges and grant ceilings.
- Support status, distinguishing conditional awards from confirmed benefits.
- Public tier, including withheld listings under the configured price caps.
- In-person deadline or closure, independent of remote participation.

Seven selected title and URL pairs come from the 2026-12-21 Brave results.
Four are labelled for follow-up and three are negative controls. The archived
results omit search snippets. Replaying title and URL alone retains **3/4**
targets and admits **0/3** controls. IAIFI lacks an institutional or year signal
in those two fields and remains a visible replay miss. The live run did retain
IAIFI with richer input. A follow-up label says nothing about publishability.

This fixed sample measures specific regression risks. It cannot estimate
whole-web recall, model-audit precision, or the production publication rate.
The runner does not require network access or API credentials and does not
modify the September or October baselines.

## December 2026 independent discovery sample

Run this from the repository root using a private full-scan capture.

```powershell
python -m research_school_radar.discovery_benchmark --capture reports/2026-12-23.discovery.json --gold benchmarks/discovery-2026-12.json
```

The reference set contains 12 independently checked school and research calls open on
23 December 2026. The official URLs and verified aliases count once per edition. Keep
it separate from the search plan, registry, overrides and extraction rules. Replacing
a search term with a test title would invalidate the comparison.

- Search measures official URLs returned in primary, recovery and resolution queries.
  The accepted stage includes known pages and pages beyond the fetch budget.
- Selected counts direct provider hits that entered the bounded fetch queue.
  Older captures lack this observation. Verified open calls that are revisited
  only because they appeared in the previous snapshot are reported separately.
- Fetched includes verified destination URLs reached by one-hop partner links, even
  if the provider never returned them directly. Extracted means a deterministic
  candidate was produced. Audited includes records rejected by the audit.
- Published requires the final discovery candidate to pass the display gates and
  match the reference start, end and deadline. It measures eligibility at build time.
  Check the live API separately to confirm deployment.
- Missing observations are null, including downstream metrics for older captures.
  An unrelated URL on the same host does not count. Unlabelled hits outside a small
  positive sample cannot be classified as false positives or used to estimate precision.

`audit_report` looks for a matching same-day capture under the site's sibling
`reports/` directory. Live scores use only editions open on the scan day, including
that day's deadlines. Check `sample_size`, `reference_size`, `excluded_expired` and
`valid_until` before comparing runs. From extraction onwards the live report
requires matching start, end and deadline dates. A conflicting edition year in
a search title or a conflicting date on a fetched record does not count as a hit.
Missing queries, results or completed capture stages leave recall unmeasured.
The offline command above preserves the full sample and historical stage semantics.
Refresh the reference set with an independent search for future application windows.
Retain earlier sets for offline comparisons. Search result text and raw errors stay
in the ignored local reports directory.

The [December baseline](discovery-2026-12-baseline.json) contains counts and
matched sample IDs from three captures. The [scan review](../docs/source-recovery-2026-12.md)
distinguishes the two runs on December 23, the extra partner link, and the
unobserved stages in the older capture. Use a fresh holdout for future comparisons.

The [December 24 holdout](discovery-holdout-2026-12.json) adds eight official
calls outside the original sample and December 24 morning scan. They include
several US and Japanese undergraduate projects, so the two cohorts are scored
separately. The full scan and audit report use each call's own closing date.
Do not use a benchmark URL as an input to discovery. A search result matching
an official URL does not establish that its edition is open or publishable.

The [regional sample](discovery-regional-2026-12.json) adds six independently
checked calls from five countries. It is weighted toward Europe. Keep the
12 original calls, eight holdout calls and six regional calls separate when
comparing query rotations. All four sets are scored automatically on each scan
against open editions. For an offline replay, pass
`--gold benchmarks/discovery-regional-2026-12.json` to the same command.
Never use reference names or URLs to generate search queries. Compare a full
four-scan rotation and check the open denominators before drawing conclusions.

The [linked-page sample](discovery-linked-2026-12.json) contains eight more
calls in six countries selected from the December 24 non-search scan and
checked against official cached pages. None was a direct registry entry or
one of the other 26 editions. This sample favours pages reachable from
existing sources and English-language European calls. It includes expensive
programmes to test discovery independently of recommendation.

The [winter holdout](discovery-winter-2026-12.json) adds eight independently
selected calls, mostly US research cohorts. The [Asia regression set](discovery-asia-2026-12.json)
adds three calls already inspected during source trials. Keep the two scores
separate. For RIKEN, only the lecture course dates count. On December 26 the
18 reference addresses in these two files were disjoint from configured
entry and supplementary URLs. A provider listing may still link to one.

The [Americas](discovery-americas-2026-12.json), [Europe](discovery-europe-2026-12.json)
and [international field school](discovery-international-2026-12.json) samples
add 14, 14 and 11 calls verified on December 26. They skew toward US
undergraduate research, continental European schools and paid field training.
Four field calls share a provider. Distinct programmes do not necessarily
represent distinct website templates. The fixed CIMPA directory trial is
outside all three samples.

The [December 30 blind sample](discovery-blind-2026-12.json) adds three
independently selected calls after the wording choices were fixed. Its first
eligible capture is December 31. Earlier runs retain their denominators.

There are 87 distinct editions across ten positive samples. Each sample
starts on its verification date or a later `evaluation_from` date and
shrinks as calls close. Report the
active denominator and keep the measured stages separate. These samples
cannot estimate open-web recall or publication precision.

Run `python -m research_school_radar.discovery_replay` with the private
capture paths and `--directory site/api/opportunities.json --fail-on-loss`.
The optional directory must be from the last capture day. Use `unique_active`
and `unique_search` to count editions once across scans. An edition absent
from search may already have arrived through a fixed source. A double miss
still needs an eligibility check. Compare wording variants within the same
provider and query pair. A successful zero counts, a failed request does not.

### Paired search comparison

The normal scheduler gives each query to one provider. To compare identical
queries, the following optional experiment makes up to 12 requests per search
provider using the configured rotation. It requires both keys, does not fetch
results and never updates the production snapshot. Raw search results and
snippets stay in the ignored local logs directory. The command refuses to
overwrite an existing day.

```powershell
python -m research_school_radar.paired_search --collect --depth 5
```

Replay the same pair offline at the original or a shallower depth using the
actual capture date. A failed or missing request excludes that pair. A
successful request with no results remains in the comparison. The report
counts raw results and distinct accepted URLs separately. Each edition
gets one hit per provider and one hit in the union, including aliases.
Use `accepted_url_counts` to compare overlap and URLs unique to each
provider after tracking parameters and duplicates are removed. These
counts include pages outside the benchmark. Use `total.accepted` for
matches against active reference editions.

```powershell
$day = Get-Date -Format yyyy-MM-dd
$pair = "logs/paired-search/$day"
python -m research_school_radar.paired_search --serper "$pair/serper.json" --brave "$pair/brave.json" --day $day --depth 5
```

Only the search and pre-fetch acceptance stages are measured. Evaluate
the independent evidence audit and actual subsequent publication separately.

Once four consecutive discovery reports are available within a sample's
window, run the following from the scan checkout.

```powershell
$captures = Get-ChildItem reports -Filter '*.discovery.json' | Sort-Object Name | Select-Object -Last 4 -ExpandProperty FullName
python -m research_school_radar.discovery_benchmark --rotation $captures --gold benchmarks/discovery-linked-2026-12.json
```

Check that the days and round numbers cover the intended deployment.
The command also accepts a shorter sequence for diagnostics. It counts each
edition once per stage over distinct scan days and excludes calls closed by
the last scan, keeping deadlines on that day. A missing stage in any report
leaves the combined stage unmeasured. Use the per-scan counts to distinguish
repeat hits from new editions. The benchmark never issues searches.

`--capture` and `--rotation` also report `provider_contribution` from compatible
private captures. This covers all eligible search editions, independently of
the gold sample. Count each edition once, including when the URL moved or a
deadline changed. Independent rechecks do not earn search credit. A shared
edition counts for both providers and once in the combined total. Use
`exclusive_new` for the marginal count. A missing prior snapshot leaves
new counts unknown. Compare only observed providers over comparable rounds.
These counts measure additions relative to earlier eligible snapshots, not
global recall or a live check of the deployed website.

When one official URL lists several independently selectable tracks, the
private outcome keeps a single fetched page with nested track decisions.
Only a unique match on start, end and deadline can contribute extraction,
audit or publication credit. For instance, the Vienna BioCenter reference
covers the Open Program only. A decision for Talents for Future cannot
satisfy that reference. Keep the other track out of the denominator until
the reference design supports independent labels on a shared URL.


## Field evidence retrieval

`evidence-fields.json` contains 58 labelled excerpts on 15 official captures
and two synthetic boundaries. It is the development set. The separate
`evidence-holdout.json` contains 41 excerpts on 12 other official captures.
The labels were agent-selected from the stored HTML. They have not been
independently adjudicated by people. Keep these files out of search,
training and production ranking. Use fresh captures for a new blind test
after inspecting or optimizing against holdout errors. Both the 12-page split
and the 8-page, 17-excerpt `access-holdout.json` split now serve as regressions.
The latter includes two quotations from a multi-event calendar. Keep these
in the denominator even though the production page gate excludes listings.

With the semantic dependency installed and BGE-M3 already cached locally,
run these commands from the repository root.

```powershell
python -m research_school_radar.evidence_benchmark
python -m research_school_radar.evidence_benchmark --cases benchmarks/evidence-holdout.json
python -m research_school_radar.evidence_benchmark --cases benchmarks/access-holdout.json
```

For the optional experiment, pass `--cross-encoder` with a local Sentence
Transformers model directory. The experiment scores up to six blocks per
page against the overview query and returns the same three-block allowance.
It does not affect scans. The model-free CI check uses tied dense scores
to test structural extraction, BM25, field selection and source attribution.

A hit requires the exact whitespace-normalized quotation on the right page
in a single final snippet. The report also counts quotations in the selected
blocks before snippet selection. This test intentionally bypasses the global
page competition, calendar expiry, the LLM and publication. A paraphrase or
a fact split across two snippets can have the right meaning and still miss.
Search recall, publication precision and unique new listings require their
own measurements.
