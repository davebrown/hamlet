# Evaluation log

Append one row per completed evaluation. Times include model loading and request
overhead. Token counts are as reported by the backend; local API fees exclude
electricity and hardware costs. Keep email content and per-message results in
the private data directory, not this log.

Positive means spam: TP = spam detected, FP = ham flagged as spam,
TN = ham accepted, FN = spam accepted as ham. Invalid outputs are counted
separately, not forced into the confusion matrix.
Recall is TP / all spam; FP % is FP / all ham, including messages with invalid
outputs in each denominator. Resilience retries eligible request failures, not
malformed classifications, so the Invalid count remains meaningful. Run IDs
link rows to private reports and let the writer prevent duplicate entries.
Durations are rounded to the nearest minute; per-email timings remain in seconds.

| Run timestamp (start, UTC) | Type | Model | Sample | Duration | Average per email | In tokens | Out tokens | API fees (USD) | Recall % | FP % | TP | FP | TN | FN | Invalid | Run ID |
| --- | --- | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 2026-11-26 16:40:32 | smoke test | Ollama `llama3:latest` (8B, Q4_0) | 1,000 ham + 1,000 spam | 1 hr 3 min | 1.90 sec | 1,549,901 | 12,121 | $0.00 | 74.5% | 2.0% | 745 | 20 | 941 | 252 | 42 | `54b080d897c9695aff6113af7520979282e722c08726f90d8c770e6398151bc7` |
| 2026-11-26 22:59:00 | hosted smoke test | `claude-haiku-5-5` | 1,000 ham + 1,000 spam | 0 hr 21 min | 0.621 sec | 2,515,825 | 22,000 | $0.26 (estimated) | 98.6% | 3.5% | 986 | 35 | 965 | 14 | 0 | `3c32113ee3389d5ea800726792fd0fddcce2095f01822f02e933e65cc6c2226e` |
| 2026-11-27 01:04:58 | hosted smoke test | `claude-opus-5-5` | 1,000 ham + 1,000 spam | 0 hr 33 min | 0.925 sec | 2,517,825 | 24,214 | $10.56 (estimated; plus unknown attempt charges) | 99.2% | 1.5% | 992 | 15 | 985 | 8 | 0 | `856f8191683b16d084012f05657aef26b5b00d42bb00080b84d9dee8bdc9c571` |
| 2026-11-27 06:34:36 | hosted smoke test | `gpt-6-luna` | 1,000 ham + 1,000 spam | 0 hr 32 min | 0.936 sec | 1,575,659 | 18,000 | $0.17 (estimated) | 98.7% | 4.0% | 987 | 40 | 960 | 13 | 0 | `07db603b6ed25b052f300d000ba1424dcf565c6f6d2a7d7e81cc0574665fa0da` |
| 2026-11-27 07:06:19 | hosted smoke test | `gpt-5.4-mini` | 1,000 ham + 1,000 spam | 0 hr 27 min | 0.807 sec | 1,575,659 | 18,756 | $1.27 (estimated) | 98.7% | 4.0% | 987 | 40 | 960 | 13 | 0 | `aaec4bcd607ef56009340e744860acd4c3d82f59d0f52093c04b884b7fe691b2` |
| 2026-11-27 07:33:43 | hosted smoke test | `gpt-6.1-terra` | 1,000 ham + 1,000 spam | 0 hr 45 min | 1.338 sec | 1,575,659 | 18,000 | $1.67 (estimated) | 96.2% | 1.0% | 962 | 10 | 990 | 38 | 0 | `2e48bf2ac109145df8b75e2e992d1fa151eee72d97a82447b61459ebcd7ab957` |
| 2026-11-27 08:18:53 | hosted smoke test | `gpt-6.2-sol` | 1,000 ham + 1,000 spam | 0 hr 43 min | 1.276 sec | 1,575,659 | 18,000 | $3.33 (estimated) | 98.8% | 1.5% | 988 | 15 | 985 | 12 | 0 | `ea1cd27159c830c7aa56cfaa0f904d86ca425b08b002db841d1b5cb8e480ec8d` |
| 2026-11-26 23:20:19 | hosted smoke test | `claude-sonnet-5-5` | 1,000 ham + 1,000 spam | 0 hr 41 min | 1.150 sec | 2,515,825 | 22,000 | $5.25 (estimated; plus unknown attempt charges) | 99.1% | 1.5% | 991 | 15 | 985 | 9 | 0 | `08330a086c842505148a1178d76c220a4456ed0122cf24fd5ec7ca12dcdc208a` |

## Run notes

- **Hosted smoke tests:** all seven models used the same frozen 1,000-ham /
  1,000-spam sample and `spam-v1` prompt as the local baseline. Labels remain
  provisional; these are not release evaluations. Hosted total runtime is active
  elapsed time across resumptions, excluding suspension and downtime. Average
  per email is mean request time, excluding journaling overhead. Reports and
  per-message journals are private at `~/hamlet-data/runs/hosted-<run-id>/`.
  Opus and Sonnet each have one earlier interrupted request whose usage and
  possible charge are unknown; their estimates exclude those charges.
- **2026-11-26 smoke test:** prompt `spam-v1`, provisional folder-derived labels,
  group-disjoint test sample. There were 20 ham classified as spam, 745 spam
  correctly detected, and 42 invalid outputs. This is not a release evaluation.
  The backend separately reported 361,172 cached prompt tokens; these are not
  added to the input count above.
- The first run's start timestamp was recovered from `parameters.json` filesystem
  creation time because the runner did not record an explicit start timestamp.
  Its report was written at 2026-11-26 17:43:55 UTC.
- Full reports are stored privately at
  `~/hamlet-data/runs/eval-<run-id>/report.json`.
- For illustration only, the first run's token counts would cost **$1.61** at
  $1/million input tokens and $5/million generated tokens, without cache discounts.
  This is not an incurred charge or a provider quote.

## Audited-label rescore - 2026-11-28 UTC

These are rescored **existing predictions**, not new inference runs. The original
table and private run reports above remain unchanged. Prompt, classifier
rendering, token usage, original inference durations and original fees are
unchanged. Additional API fees: **$0.00**. Rescore duration: **0 hr 0 min**
(under one minute).

The frozen human-label snapshot contains **1,126 resolved messages: 597 ham and
529 spam**, with no remaining unsure labels. Its SHA-256 is
`965e573d508a74e8cedf5069031690086bf0ca06c7cf97754f5651348ad0be23`.
Labels, prior review history and rescoring results are private under
`~/hamlet-data/runs/label-audits/<snapshot-sha256>/`, in `labels.json` and
`rescore.json`. The original benchmark manifest SHA-256 is
`465bd41eab7691b4fc89705a2f4c2afbe8211c20b7f918a9ff4654f0f922848d`.
All cached prediction identities and original confusion matrices were verified
against that benchmark and its original reports before rescoring.

### Full benchmark with audited overrides

Of the original 2,000 messages, **126 now have human-audited labels and 1,874
still have provisional labels**. The corrections are 11 ham-to-spam and six
spam-to-ham, making the revised sample **995 ham + 1,005 spam**. The separately
audited 1,000 random development messages are outside this frozen benchmark;
they have no predictions in these runs and do not enter these scores.

| Model | Recall % | FP % | TP | FP | TN | FN | Invalid | Original run ID |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Ollama `llama3:latest` (8B, Q4_0) | 74.53% | 1.61% | 749 | 16 | 940 | 253 | 42 | `54b080d897c9695aff6113af7520979282e722c08726f90d8c770e6398151bc7` |
| `claude-haiku-5-5` | 99.10% | 2.51% | 996 | 25 | 970 | 9 | 0 | `3c32113ee3389d5ea800726792fd0fddcce2095f01822f02e933e65cc6c2226e` |
| `claude-opus-5-5` | 99.70% | 0.50% | 1002 | 5 | 990 | 3 | 0 | `856f8191683b16d084012f05657aef26b5b00d42bb00080b84d9dee8bdc9c571` |
| `claude-sonnet-5-5` | 99.70% | 0.40% | 1002 | 4 | 991 | 3 | 0 | `08330a086c842505148a1178d76c220a4456ed0122cf24fd5ec7ca12dcdc208a` |
| `gpt-5.4-mini` | 99.30% | 2.91% | 998 | 29 | 966 | 7 | 0 | `aaec4bcd607ef56009340e744860acd4c3d82f59d0f52093c04b884b7fe691b2` |
| `gpt-6-luna` | 99.10% | 3.12% | 996 | 31 | 964 | 9 | 0 | `07db603b6ed25b052f300d000ba1424dcf565c6f6d2a7d7e81cc0574665fa0da` |
| `gpt-6.1-terra` | 96.62% | 0.10% | 971 | 1 | 994 | 34 | 0 | `2e48bf2ac109145df8b75e2e992d1fa151eee72d97a82447b61459ebcd7ab957` |
| `gpt-6.2-sol` | 99.40% | 0.40% | 999 | 4 | 991 | 6 | 0 | `ea1cd27159c830c7aa56cfaa0f904d86ca425b08b002db841d1b5cb8e480ec8d` |

Sonnet has the fewest combined FP/FN errors here (seven). Terra has the fewest
FPs, but misses substantially more spam. Its one FP out of 995 ham is
approximately 0.1005%, rounded above to 0.10%; this is not evidence that it meets
the release target, which uses a one-sided 95% upper confidence bound <=0.1%.
None of these results certifies that safety target. These are development
diagnostics with mostly provisional labels, not release evaluations.

### Human-audited benchmark subset only

This subset contains **74 ham + 52 spam**, selected because at least one hosted
model disagreed with the old labels. It is intentionally error-enriched:
**these rates do not estimate overall performance** and are not comparable
to rates on a representative random audit. Counts isolate errors against
human-reviewed labels. Invalid outputs remain in the relevant denominators.

| Model | Recall % | FP % | TP | FP | TN | FN | Invalid | Original run ID |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Ollama `llama3:latest` (8B, Q4_0) | 30.77% | 12.16% | 16 | 9 | 63 | 36 | 2 | `54b080d897c9695aff6113af7520979282e722c08726f90d8c770e6398151bc7` |
| `claude-haiku-5-5` | 82.69% | 33.78% | 43 | 25 | 49 | 9 | 0 | `3c32113ee3389d5ea800726792fd0fddcce2095f01822f02e933e65cc6c2226e` |
| `claude-opus-5-5` | 94.23% | 6.76% | 49 | 5 | 69 | 3 | 0 | `856f8191683b16d084012f05657aef26b5b00d42bb00080b84d9dee8bdc9c571` |
| `claude-sonnet-5-5` | 94.23% | 5.41% | 49 | 4 | 70 | 3 | 0 | `08330a086c842505148a1178d76c220a4456ed0122cf24fd5ec7ca12dcdc208a` |
| `gpt-5.4-mini` | 86.54% | 39.19% | 45 | 29 | 45 | 7 | 0 | `aaec4bcd607ef56009340e744860acd4c3d82f59d0f52093c04b884b7fe691b2` |
| `gpt-6-luna` | 82.69% | 41.89% | 43 | 31 | 43 | 9 | 0 | `07db603b6ed25b052f300d000ba1424dcf565c6f6d2a7d7e81cc0574665fa0da` |
| `gpt-6.1-terra` | 34.62% | 1.35% | 18 | 1 | 73 | 34 | 0 | `2e48bf2ac109145df8b75e2e992d1fa151eee72d97a82447b61459ebcd7ab957` |
| `gpt-6.2-sol` | 88.46% | 5.41% | 46 | 4 | 70 | 6 | 0 | `ea1cd27159c830c7aa56cfaa0f904d86ca425b08b002db841d1b5cb8e480ec8d` |

## Enhanced extraction: email-text-v2 — 2026-11-28 UTC

**New inference, unchanged `spam-v1` system instructions and 4,000-character final JSON limit.** Only local llama3 and hosted Haiku, Luna, Terra and Sol were authorized; no Opus, Sonnet or mini reruns.

HTML source is decoded up to 100,000 characters before removing markup/styles; only three clear plain-text placeholders may fall back to useful HTML. Sensible plain text, the four headers and their limits, raw-byte/MIME/attachment safeguards, provider settings and local model settings are unchanged. Link destinations are retained. The extractor is `email-text-v2`, independently of `spam-v1`.

Exact original manifest SHA-256: `465bd41eab7691b4fc89705a2f4c2afbe8211c20b7f918a9ff4654f0f922848d`. All five runs share ordered rendered-input fingerprint `8b556670f1706d8b6c5f01a143d7e967bd22b6e44ddc0713513223e9b2cd8464` and extractor SHA-256 `0db9764ca89ae2e3709c2462671b0522ef0e14feb5237eefca8c363ee3dbe698`. Frozen label snapshot: `965e573d508a74e8cedf5069031690086bf0ca06c7cf97754f5651348ad0be23`. Scores below use the same audited overrides as the corrected baseline above: **995 ham + 1,005 spam; 126 audited and 1,874 provisional**. The original manifests, reports and journals are immutable; new raw journals retain original expected labels and separate private rescoring reports apply the frozen snapshot. The separately audited 1,000 development messages are excluded. This remains exposed development data, not release certification. Invalid outputs remain separate and in denominators.

Offline comparison: **370 / 2,000 inputs changed**, 370 bodies became longer and 0 shorter; empty bodies changed from 51 to 3. 165 bodies went from fewer than 200 to more than 500 non-whitespace characters. These measurements do not establish causal classification improvement.

Durations are active runner elapsed time rounded to minutes; costs use known provider usage at frozen prices (local electricity/hardware excluded). Deltas are percentage points against the corrected-label baseline; negative FP deltas are safer. Each full run ID links to private `eval-`/`hosted-` reports. Batch provenance and rescoring are private under `runs/email-text-v2/`; original seven-model progress is preserved, with separate `hosted-progress-email-text-v2.json` for this batch.

| Model | Duration | Average/email | In tokens | Out tokens | API fees (USD) | Recall % | Δ recall (pp) | FP % | Δ FP (pp) | TP | FP | TN | FN | Invalid | New run ID |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `llama3:latest` | 1 hr 13 min | 2.184 sec | 1,753,663 | 12,263 | $0.00 | 76.32% | +1.79 | 1.81% | +0.20 | 767 | 18 | 897 | 235 | 83 | `1136c4bbdf97434cb6398ddbb9e74b30ec77851146c08db25cd4b6ab95cca471` |
| `claude-haiku-5-5` | 0 hr 28 min | 0.837 sec | 2,900,310 | 22,000 | $0.30 | 99.30% | +0.20 | 1.91% | -0.60 | 998 | 19 | 976 | 7 | 0 | `53ee5119d8af0bcd6c1ee88443a6ec292591a82033ec29fe0297e4eba2730370` |
| `gpt-6-luna` | 0 hr 27 min | 0.801 sec | 1,833,708 | 18,019 | $0.19 | 99.60% | +0.50 | 2.81% | -0.30 | 1001 | 28 | 966 | 4 | 1 | `ad1a165fd0ebe56cd5019626c06279a60faf315af37063efcb56cebaa4eb0736` |
| `gpt-6.1-terra` | 0 hr 32 min | 0.948 sec | 1,833,708 | 18,000 | $1.92 | 98.91% | +2.29 | 0.10% | +0.00 | 994 | 1 | 994 | 11 | 0 | `8c0fcf6b2557cb8d13f9e1e2f318757242745a8efad91a9cf77ecfe8826a7061` |
| `gpt-6.2-sol` | 0 hr 35 min | 1.045 sec | 1,833,708 | 18,000 | $3.85 | 99.80% | +0.40 | 0.50% | +0.10 | 1003 | 5 | 990 | 2 | 0 | `0f415b5db1c30e1fe40b5d6e80e58748d41e7da5bb05b30b9f34000747817d36` |

Completion: 5 / 5 verified runs. Release target remains one-sided 95% ham-FPR upper bound ≤0.1%, recall ≥95% (goal 99%); these mixed labels cannot certify release.

### Findings and verification

- **Terra had the clearest recall gain without increased observed ham errors:**
  FN fell from 34 to 11 (recall +2.29 percentage points), with one FP and no
  invalid outputs in both runs. Its 98.91% recall remains just below the 99% goal.
- **Haiku improved both observed rates:** FP fell from 25 to 19 and FN from
  nine to seven. **Luna** reduced FP from 31 to 28 and FN from nine to four,
  but introduced one invalid output on ham; invalids are not successful ham
  classifications.
- **Sol traded safety for recall in this run:** FN fell from six to two, but
  FP increased from four to five. **Local llama3 also worsened legitimate-mail
  handling:** FP increased from 16 to 18 and invalid outputs from 42 to 83
  (80 ham, three spam), despite FN decreasing from 253 to 235. These fixed-setting
  results do not support claiming an across-the-board safety improvement or
  adopting enhanced extraction for local llama3 on accuracy grounds.
- The paired offline comparison found prediction changes on **unchanged inputs**
  for Haiku/Luna/Terra/Sol: 8/16/2/3 respectively, versus zero for llama3.
  Hosted one-pass deltas therefore cannot all be attributed causally to extraction.
  On the 370 changed inputs, corrected/new errors were respectively 5/1 for
  Haiku, 5/2 for Luna, 24/1 for Terra, 3/1 for Sol and 23/48 for llama3.
  These comparisons include invalid outputs as errors and are private in
  `runs/email-text-v2/paired-comparison.json`.
- Terra's one FP out of 995 ham is **0.1005%**, rounded to 0.10% in the table;
  its one-sided 95% upper bound is **0.4759%**, not the ≤0.1% release target.
  Even zero FP in 995 representative ham would have a **0.3006%** upper bound.
  Mixed labels, prior exposure and this sample size preclude release certification.
- **Accounting:** exactly 2,000 unique predictions per model, 10,000 total;
  8,000 hosted requests, no retry attempts, complete reported usage and no unknown
  attempt charges. Total known estimated API fees: **$6.26**. Each hosted row's
  fee was independently recomputed from its usage counters and frozen prices.
  Overall batch elapsed time was **2 hr 3 min** with local and hosted work
  overlapping. The local model remained 8B Q4_0 with temperature 0, seed 42,
  `num_ctx=2048` and `num_predict=32`; provider settings/prices matched baseline.
- **Verification:** all source/effective hashes and ordered prediction identities,
  both raw and frozen-label confusion matrices, input fingerprints, unique run IDs,
  denominators and invalid counts were checked. Checksums confirmed **14,029
  original artifacts unchanged**, including old progress, reports, journals,
  manifest and label snapshot. All **132 tests passed** with ResourceWarnings
  treated as errors; `git diff --check` passed. No Opus, Sonnet or mini inference,
  relabeling, corpus resplitting, commits or pushes were performed.

## SpamAssassin input-isolation investigation - 2026-11-28 UTC

Follow-up to [issue #2](https://github.com/davebrown/hamlet/issues/2).
**No inference rerun was needed; additional API fees: $0.00.** Removing
SpamAssassin headers does not change any reconstructed benchmark payload, so
another model run would not constitute a with/without-evidence experiment.
All previous evaluation rows, Run IDs, predictions and audited-label results
remain unchanged.

The investigation reconstructed the same frozen 2,000-message benchmark for
both the original extractor (called `email-text-v1` here) and `email-text-v2`,
using the original implementation hash and verified source/effective bytes.
For each effective original, only top-level SpamAssassin header fields and their
continuations were removed, preserving every other wire byte. There was no MIME
reserialization, body modification, budget change, or system-prompt change.
Each exact serialized 4,000-character-budget email JSON was compared before and
after removal:

| Check | Original extraction | Enhanced `email-text-v2` |
| --- | ---: | ---: |
| Frozen messages | 2,000 | 2,000 |
| Archived sources containing SpamAssassin headers | 1,895 | 1,895 |
| Effective originals still containing SpamAssassin headers | 916 | 916 |
| Report-wrapped sources already unwrapped | 980 | 980 |
| Payloads changed by top-level header removal | **0** | **0** |
| Unexpected header keys in model JSON | **0** | **0** |
| Payloads matching investigated filtering-artifact markers | **0** | **0** |

Marker checks covered SpamAssassin mentions, known report prose/rule tables,
embedded or quoted `X-Spam*` header text, filtering-verdict phrases, and common
spam/junk subject decorations. None matched either version's selected headers
or body; none of the archived source subjects matched the investigated tags.
The 980 unwrapped inputs use inner message headers/body, not wrapper identities
or report prose. Synthetic regressions verify this path with distinctive
wrapper/score/report sentinels. Both local Ollama and hosted Anthropic/OpenAI
request construction were traced: they receive the same renderer's system/user
strings, not raw email bytes or separately appended SpamAssassin metadata.
Mocked request-boundary tests confirm those exclusions without network calls.

The reconstructed enhanced fingerprint remains
`8b556670f1706d8b6c5f01a143d7e967bd22b6e44ddc0713513223e9b2cd8464`,
matching its saved runs. The reconstructed original fingerprint is
`96bdb67b4bc10b3739f85f81194f425289893272c73cd185f6123a4871beee00`;
original reports predate input-fingerprint recording. The manifest hash is the
same one recorded above. Private aggregate reports and per-message evidence are
under `~/hamlet-data/runs/spamassassin-isolation/`.

Separately, schema 6 now indexes **166,492 distinct archived artifacts**:
122,551 sources and 43,941 derived originals. **117,284** contain matching
headers, totaling **398,385 ordered header observations**. The versioned SQLite
index preserves raw observations and parsed verdicts, scores (including legacy
`hits=`), thresholds, tests, checker versions and warnings, without promoting
them to trusted labels. New and resumed exports maintain the index automatically.
Backfill idempotence was verified. Full archive verification found no failures
across all 122,551 source files, 43,941 derived files and 164,860 normalization
records. Checksums confirmed all **13 pre-existing corpus tables** and **22,095
pre-existing private run/snapshot files** unchanged; the schema-5 backup is private.
All **143 tests** pass with ResourceWarnings treated as errors, and
`git diff --check` passes.

**Conclusion and limits:** no SpamAssassin-evidence exposure was found in the
examined frozen inputs, and there is no changed treatment from which to estimate
an effect on predictions. This is not a causal estimate of what exposing headers
would do, a guarantee about unrecognized custom artifacts or future messages, or
a claim that archives lack filtering headers. Authored/quoted filter discussion
and subject tags are intentionally not blindly deleted; regression tests make
that limitation explicit. Most benchmark labels also remain SpamAssassin-derived,
which is a separate label-quality concern, not model-input leakage. These findings
do not upgrade the benchmarks into release-safety evidence.
