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

## Label-quality checkpoint and second random audit - 2026-11-28 UTC

This is a human-label QA checkpoint, **not a new model evaluation or rescore**.
The new immutable snapshot contains **1,251 resolved messages: 649 ham and
602 spam**, with no unsure labels. Its SHA-256 is
`fc4c3d66a1012c86d7e70a9fe3b9b04c7826746b5aa3efd032bfd676b077de99`.
Private artifacts are under `~/hamlet-data/runs/label-audits/<snapshot-sha256>/`:
`labels.json` retains the latest active labels, complete prior review history and
retractions; `qa-summary.json` records aggregate findings and provenance;
`next-audit-queue.json` pins the next queue's ordered source/effective identities.
Earlier snapshots and their published results remain unchanged.

Double-checking the 16 starting examples and resolving one subsequent consistency
check revised **eight earlier human labels**: six spam-to-ham and two ham-to-spam.
These are changes to previous human decisions, not the folder-label correction
directions below. The 16 examples were already part of the original random
1,000-message audit; rechecking them does not add unique reviewed messages.

| Reviewed set | Messages | Folder ham, reviewed spam | Folder spam, reviewed ham | Agreed with folder label | Unsure |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original random development audit, updated human labels | 1,000 | 4 | 4 | 992 | 0 |
| Targeted similar-message review | 125 | 1 | 48 | 76 | 0 |

Thus the original random audit now has **8/1,000 confirmed folder-label errors
(0.8%)**, rather than the 16 initially indicated by the first-pass human reviews.
Targeted neighbor review found **49 additional folder-label errors**. Its error
fraction is deliberately enriched and must not be used as a population estimate.
Sender, template similarity and newsletter/consent context do not automatically
determine labels; every final label was a human decision.

The 141 unique messages in the starting-example/neighbor workflow have **zero
overlap with the frozen 2,000-message benchmark**. Its 126 audited labels are
unchanged from the previously published label snapshot; the remaining 1,874 are
still provisional. Consequently all published model scores remain unchanged.
No inference or paid reruns were performed; additional API fees are **$0.00**.
No archived emails or recorded IMAP folder observations were changed.

**Next random queue:** `Random development audit 2`, seeded with `audit-pilot-2`,
contains 1,000 messages sampled without replacement from **95,837 remaining
unreviewed development sources** in the same frozen split. All previously
reviewed sources, including retracted review history, were excluded. The saved
order, absence of prior-review overlap, development-only membership and all
1,000 effective archive hashes were verified; the queue began at 0/1,000 reviewed.
Previous queue contents, reviews and retractions were preserved.

This is a fresh, source-disjoint audit of the **remaining unreviewed development
population**, not a new held-out release test or a campaign-independent sample.
Related messages can still occur across audit batches. Keep this queue's random
findings separate from targeted neighbor results and do not simply pool them into
an unqualified whole-corpus error estimate.

## Completed label audits and blind reservation - 2026-11-29 UTC

The second 1,000-message random development audit and its 27 starting-example
double-checks are complete. Seven first-pass human decisions were revised.
Final audit labels are **539 ham / 461 spam**: 532 folder-ham agreements,
448 folder-spam agreements, **13 folder-ham messages corrected to spam and
seven folder-spam messages corrected to ham**. The resulting 20/1,000 (2.0%)
folder-error fraction describes this remaining-population batch, not the targeted
neighbor set or an independent pooled estimate for the whole corpus.

The new immutable human-label snapshot contains **2,251 unique resolved messages:
1,188 ham / 1,063 spam**, with no unsure labels. Its SHA-256 is
`9360a66441c3b77518d224c71a295b81105e5e680dabddd3afde52c2b23a39fa`.
Private `labels.json` and `qa-summary.json` are under
`~/hamlet-data/runs/label-audits/<snapshot-sha256>/`. All prior decisions,
retractions and snapshots are retained. The frozen benchmark's 126 human labels
are unchanged, so **all published model scores remain unchanged**.

Before further tuning, an administrative reservation excluded all known
reviewed/queued/evaluated sources and their frozen components, effective hashes
and content identities from the existing test partition. **17,071 untouched test
sources in 15,263 components** remain reserved. Their folder labels are provisional:
11,092 ham / 5,979 spam, **not human-verified acceptance labels**. No reserved email
headers, bodies or attachments were opened. The reservation SHA-256 is
`62893de33496ef7f1b8148199d1d3382717d1c8b861f23de7f38aeb0f7796b96`;
its immutable manifest lives under `runs/acceptance-<sha256>/`, activated by the
private root registry `acceptance-reservation.json`.

Ordinary review-queue creation, neighbor discovery and local/hosted evaluations
now reject this pool and known identity/family aliases before opening mail.
This is a reserved candidate pool, not release evidence: representative final
sampling, blinded labels, critical-mail cases and a locked run protocol remain
necessary. Frozen families are heuristic, not proof of semantic independence.
No further general development-labeling queue was created.

## Prepared company/domain mismatch A/B - 2026-11-29 UTC

[Issue #7](https://github.com/davebrown/hamlet/issues/7) is **prepared, not run**.
The immutable plan SHA-256 is
`ac63f24f1c36048a94075bc64a7c790e65002f688e001a4ecd9b8c3463aa4425`,
under private `runs/domain-mismatch-<sha256>/`, with shared `inputs.jsonl`.
An earlier preparation artifact is retained rather than overwritten.

The set contains **2,125 reviewed development messages: 1,114 ham / 1,011 spam**.
The 126 reviewed benchmark/test messages are excluded:

| Development cohort | Ham | Spam | Total |
| --- | ---: | ---: | ---: |
| Random audit 1, final labels | 527 | 473 | 1,000 |
| Random audit 2, final labels | 539 | 461 | 1,000 |
| Targeted neighbors | 48 | 77 | 125 |

Both arms share exact ordered Reply-To-inclusive `email-text-v2` inputs with a
4,000-character budget. Only the extra company/From/Reply-To mismatch system
instruction differs. The instruction explicitly accounts for legitimate mailing
providers and reply-handling domains; mismatch alone or absent Reply-To does not
establish spam. No gold labels or corpus provenance enter model messages.
Historical default inputs retain their original fingerprint
`8b556670f1706d8b6c5f01a143d7e967bd22b6e44ddc0713513223e9b2cd8464`;
the 27 tracked historical evaluation-provenance files are unchanged.

The plan freezes inputs, labels, prompts, implementation identities and acceptance
exclusions. Execution would require **4,250 requests per model**, a model/cost
decision first, fixed decoding/retry settings and alternating first-arm order.
The primary comparison is ham false positives and newly introduced ham errors;
secondary reporting covers spam recall, invalids/failures, paired changes,
latency, usage and fees. Random cohorts and enriched neighbors must be reported
separately. The development advance rule requires no net increase in ham false
positives or invalids and at least 95% recall; it is not a release-safety test.

**No new inference occurred; additional API fees: $0.00.** There is no measured
lift yet. Historical comparisons cannot isolate the new instruction because
Reply-To rendering itself differs; only the paired new arms do so. No mail was
moved, no labels were propagated, and no new split was created.

## Authorized paired execution started - 2026-11-29 UTC

The user authorized the prepared baseline/mismatch comparison for
`gpt-6.1-terra` and `gpt-6.2-sol`, including assessing whether repeat runs are
needed. The first pass has **8,500 planned requests**, with both models and arms
using the same 2,125 reviewed development messages. The blind acceptance pool
remains excluded.

Before any calls, the no-network planning estimate was **$3.71 Terra + $7.41 Sol
= $11.12 total**, based on UTF-8 bytes / 4 input tokens, the prior nine-token
output average and frozen standard prices, with no cache credits. This is not a
quote or upper bound. A **$30 first-pass safety ceiling** is enforced before
requests; actual usage and any uncertain charges are journaled separately.
Execution is sequential with one outstanding request, alternating which arm
runs first per message. Original benchmark runs/results are not overwritten.

**Initial status: running; final results are recorded below.** Review ham errors, recall and
failures before choosing a variant. Repeat only to investigate a small,
potentially useful effect; preserve complete first-pass results and report
stability separately rather than treating repeats as additional independent mail.

### Terra completed; Sol DNS recovery

Terra completed all 4,250 requests with complete reported usage, no failed
attempts and no invalid outputs. Known estimated fees were **$3.811601**.
Both arms had **2/1,114 ham false positives (0.1795%)**, on the same messages:
the instruction introduced no new ham false positives and fixed none.
Baseline detected **983/1,011 spam (97.2305%)**; the variant detected
**967/1,011 (95.6479%)**. Of 18 changed predictions, one spam miss was corrected
and 17 new spam misses were introduced. This is no improvement; retain the
baseline for Terra and do not spend on a confirmation repeat.
The development rule's recall floor is not itself evidence that a variant helps.

Terra's journals, confusion matrices and costs were independently reconstructed
in a private immutable paired analysis. These are development diagnostics, not
blind release evidence or scores directly comparable to the old benchmark.

Sol paused after **1,493/4,250** completed requests following a DNS lookup
failure. At that point total known fees were **$6.466193**, plus one failed
attempt with unknown billing. After DNS resolution recovered, the user explicitly
approved retrying that one uncertain request. Recovery retains the same Sol run,
frozen parameters, every completed prediction and the original possibly billed
attempt; a separate recovery record archives the authorization and prior report.
Checksums were saved for **5,746** pre-recovery artifacts. No completed prediction
is reissued, and the unknown attempt is not silently assigned zero cost.

### Completed paired results - 2026-11-29 UTC

**Recommendation: retain the baseline prompt for both models.** All **8,500**
planned classifications completed, with zero invalid outputs. Neither added
instruction arm improved ham false-positive counts, and both missed more spam.
There is no apparent beneficial effect to confirm, so no additional paid repeat
is warranted under the declared repeat policy. This does not prove that every
possible domain-mismatch instruction is ineffective.

Each arm used the same **1,114 human-labeled ham / 1,011 spam**, including the
enriched targeted-neighbor cohort:

| Model / arm | Ham FP | Ham FPR | Spam detected | Spam recall | Invalid |
| --- | ---: | ---: | ---: | ---: | ---: |
| Terra baseline | 2 | 0.1795% | 983/1,011 | 97.2305% | 0 |
| Terra mismatch | 2 | 0.1795% | 967/1,011 | 95.6479% | 0 |
| Sol baseline | 2 | 0.1795% | 997/1,011 | 98.6152% | 0 |
| Sol mismatch | 2 | 0.1795% | 995/1,011 | 98.4174% | 0 |

Terra changed 18 predictions: one spam miss corrected and 17 introduced; its
two ham errors were unchanged. Sol changed four: one ham false positive fixed,
one new ham false positive, and two additional spam misses. The newly introduced
ham error was privately inspected against its frozen human label: a promotional
message using a different sender domain, not sufficient grounds to overturn the
human decision. No label was changed. The error illustrates legitimate-mail risk,
but model reasoning was not collected, so the precise cause is not established.

Report the cohorts separately rather than interpreting the mixed total as a
population estimate. Entries below show **ham FP / ham count; spam TP / spam count**:

| Cohort | Terra baseline | Terra mismatch | Sol baseline | Sol mismatch |
| --- | --- | --- | --- | --- |
| Random audit 1 | 1/527; 463/473 | 1/527; 454/473 | 1/527; 465/473 | 0/527; 464/473 |
| Random audit 2 | 1/539; 443/461 | 1/539; 436/461 | 1/539; 455/461 | 2/539; 454/461 |
| Targeted neighbors | 0/48; 77/77 | 0/48; 77/77 | 0/48; 77/77 | 0/48; 77/77 |

Terra's mismatch arm fell below the 95% recall floor in random audit 2 alone
(436/461, 94.5770%), despite clearing it in the mixed full-set summary.
Sol's two-spam difference is small and may reflect run-to-run variability; it is
not evidence of a reliable harmful effect. However, neither model shows a useful
benefit that would justify adopting the instruction or spending on confirmation.

Known estimated fees were **$3.811601 Terra + $7.623202 Sol = $11.434803**,
plus the single DNS attempt with unknown billing. All 8,500 completed responses
had complete billing counters: **7,240,702 input / 76,500 output tokens**, with
zero cache reads/writes or reported reasoning tokens in those completed responses.
Sol's aggregate billing remains explicitly incomplete because of the unknown
attempt; zero invalid labels must not be confused with zero operational failures.
Active elapsed time was about 149 minutes across both models, excluding the gap
between Sol invocations.

Original run IDs:

- Terra: `760ebc976c6b89ef8559f6c161983969da2fe8a7be7d29fcb0e7d6ae41eec5ba`
- Sol: `ebae5b721f14dfb198f20aed6c2d51e13903d8e3a8c466c4ec89a55a4aaaf177`

The immutable combined analysis is
`analysis-814b19ec1c34c23b4a2ac8878f75729971ca31d16973b51218343a4da6eb5aac.json`
under the private prepared-experiment directory. Journal identities, every
confusion matrix, cohorts and usage-based costs were independently reconstructed.
All **5,746** pre-recovery checksummed artifacts, the **27** historical evaluation
provenance files, human-review history/retractions and the acceptance reservation
remain unchanged. The implemented runner/recovery/analysis checks pass the full
**169-test** suite.

**Not release qualification:** these are reviewed development messages, known
families can remain dependent, and targeted selection is enriched. The descriptive
one-sided 95% ham-FPR upper bound for 2/1,114 is **0.5641%**, above the <=0.1%
release requirement even before those limitations. The baseline is the better
development choice, not a certified classifier. The reserved acceptance pool
was not opened or evaluated; historical benchmark scores remain unchanged.

## Baseline error inspection and readiness - 2026-12-04 UTC

The three unique baseline ham-error sources and all fourteen Sol baseline spam
misses were inspected privately. Each effective archive hash, reproduced frozen
4,000-character input and latest human review matched the completed experiment.
No labels were changed. Private immutable inspection and readiness artifacts
are under `runs/development-errors-<sha256>/`; no message content belongs here.

The shared ham error has strong phishing indicators, including HTML-only link
destinations absent from the model's preferred plain-text body. It had been
human-labeled ham twice. This warrants recipient-context adjudication, not an
automatic correction based on model agreement. The other two ham errors concern
consent-dependent promotion and a payment notification; one prior review did not
open the body. Neither authenticity nor subscription consent can be established
from the model votes. Three pinned, body-required development context checks
were prepared with prior labels and predictions hidden.

The fourteen Sol spam misses were grouped descriptively:

| Inspection category | Messages |
| --- | ---: |
| Marketing/newsletter/survey consent or recipient context | 8 |
| Excluded attachments | 2 |
| Excluded inline image | 1 |
| Sparse visible text | 2 |
| Unrecognized HTML-mode placeholder hiding useful HTML | 1 |

These are inspection categories, not new labels or verified threat diagnoses.
Two spam inputs had truncated bodies. One ham input lost only a final policy
footer, not substantive context. Increasing the text budget alone would not
resolve most errors. Attachments and images were not opened, and no URLs or
remote content were fetched. The existing HTML extractor retains hrefs when
HTML is selected; the issue is plain-text preference and incomplete placeholder
recognition, not wholesale removal of links from HTML.

An offline agreement-policy comparison reused the saved baseline predictions:

| Development policy | Ham FP / 1,114 | Spam TP / 1,011 | Spam recall | Descriptive 95% upper ham FPR |
| --- | ---: | ---: | ---: | ---: |
| Terra baseline | 2 | 983 | 97.2305% | 0.5641% |
| Sol baseline | 2 | 997 | 98.6152% | 0.5641% |
| Spam only when both say spam | 1 | 983 | 97.2305% | 0.4251% |

Agreement gives up fourteen Sol spam detections while retaining the unresolved
shared apparent ham error. It is not a justified production choice. These
development bounds are illustrative only: selection is enriched, sources can
be dependent, and the same data informed the policy comparison.

**Decision: do not freeze a production classifier or open acceptance mail yet.**
Sol baseline remains the leading single-model development candidate, not an
approved deployment. Preserve labels until the contextual rechecks, then prepare
one separately versioned renderer experiment for HTML placeholders and bounded
HTML-only link-target evidence. Keep historical defaults and prepared input
hashes unchanged. No repeat of the rejected mismatch instruction is warranted.

The human viewer now surfaces bounded, unverified HTML link hostnames even when
plain text is primary, and recognizes the newly observed HTML-mode placeholder.
This changes review evidence visibility only, not classifier inputs or labels.
The updated implementation passes **171 tests**, JavaScript syntax checking and
whitespace validation.

A private readiness outline records the remaining acceptance prerequisites:
freeze the exact classifier and routing/failure behavior; define critical-ham
categories and consent/ambiguity adjudication; predeclare a representative,
component-aware sample; label it blind; and lock pass/fail and technical-failure
rules before predictions. At least 2,995 independent representative ham with
zero false positives is needed for the stated <=0.1% one-sided 95% bound.
The untouched reservation is still only a candidate pool, not acceptance evidence.
No acceptance samples were selected, no reserved email was opened, no historical
result was overwritten, and this investigation made **zero new model calls**.

## Completed context checks and corrected-label rescore - 2026-12-06

All three recipient-context checks are complete, with bodies opened. The shared
apparent ham error was corrected by the human reviewer to **spam**; the other two
messages were confirmed **ham**. No model vote was used as an automatic label.
The new immutable human-label snapshot contains **1,187 ham / 1,064 spam**, still
2,251 unique reviewed messages. Its SHA-256 is
`3e2f26675094ded79f9f391f4d518844c024a0fddc84be28bc618c0a9a45c4a8`.
Prior snapshots, review history and retractions remain intact.

Verified saved predictions were rescored without inference. The same 2,125
development sources now have **1,113 ham / 1,012 spam**:

| Policy / arm | Ham FP / 1,113 | Spam TP / 1,012 | Spam recall |
| --- | ---: | ---: | ---: |
| Terra baseline | 1 | 984 | 97.2332% |
| Terra mismatch | 1 | 968 | 95.6522% |
| Sol baseline | 1 | 998 | 98.6166% |
| Sol mismatch | 1 | 996 | 98.4190% |
| Both baselines must say spam | 0 | 984 | 97.2332% |

The safety-oriented agreement policy now has no observed ham false positives,
but misses fourteen spam messages caught by Sol alone. It remains a candidate
for development comparison, not a certified production policy. Its descriptive
one-sided 95% upper ham-FPR bound is **0.2688%**, versus **0.4255%** for either
single baseline, still above the <=0.1% release threshold. These exposed,
partly targeted development data cannot certify release safety even with
zero observed errors; an independent acceptance sample is still required.

The mismatch instruction still shows no benefit and needs no confirmation
repeat. Sol remains the leading single-model candidate; the two genuine
single-model ham errors and fourteen Sol spam misses remain development concerns.
The next step is a separately versioned renderer correction and a controlled
development comparison, not another general labeling batch. No more manual
review is requested at this checkpoint, and no classifier has been frozen.

The immutable `context-rescore-<sha256>.json` is saved beside the new private
`labels.json`. Original run reports, journals, prepared inputs, the earlier
label-based results above and historical benchmark scores are unchanged.
The correction is development-only. **No new model calls or API fees** were
incurred, and no reserved acceptance email was opened or selected.

## HTML/link formatter diagnostic pilot - 2026-12-06

The opt-in `email-text-v3-html-links-experimental` formatter was committed and
pushed in `e14ed7219b2a1c746f6974de684f2e2a5acfab60` before inference.
The historical formatter and default input fingerprint remained unchanged.
A frozen, deliberately targeted pilot then compared fresh legacy/new inputs
on **24 reviewed development messages using Sol: 48 total requests**.
The sample comprised all 17 prior diagnostic error sources, plus four ham and
three spam controls selected deterministically from messages both historical
models classified correctly. Current labels were **six ham / eighteen spam**;
one of the original apparent ham-error sources had since been corrected to spam.
Controls were component-distinct from prior selections, but this is not an
independent or representative population sample.

Both arms used the unchanged baseline system prompt, Reply-To-inclusive inputs,
the same 4,000-character total budget and frozen Sol decoding/provider settings.
First-arm order alternated by message. There were no automatic retries.
A 16-KiB response-body safety cap bounded downloads without changing model
generation settings. Thirteen message inputs changed; eleven included new link
evidence. The other changes only normalized already-readable HTML whitespace.

| Targeted pilot result | Legacy | Experimental v3 |
| --- | ---: | ---: |
| Spam detected / 18 | 5 | 6 |
| Ham incorrectly flagged / 6 | 1 | 1 |
| Invalid classifications | 0 | 0 |

Two spam misses were corrected and one detection was lost, but their inputs
matter more than this small net count:

- The HTML-placeholder case changed from ham to spam when the real HTML content
  and destinations became visible. This is a useful diagnostic success.
- A second spam correction involved only whitespace changes, with no new
  information. Do not attribute it to improved link evidence.
- The lost detection had **identical legacy/new inputs**, demonstrating
  classification variability rather than a formatter-induced information loss.
  The fresh legacy result also differed from its historical prediction.

The pre-existing legitimate-mail false positive remained the same in both arms;
no new ham false positive was introduced in these six cases. This small, enriched
sample cannot establish a recall improvement, link-only benefit or ham safety.
The most concrete finding is the successful HTML-placeholder correction.

All 48 requests completed in about **53 seconds**, with no failed attempts,
missing usage or reported reasoning/cache tokens. Known estimated fees were
**$0.078822**, for 37,251 input and 432 output tokens. Successful serialized
API request bodies totaled **145,782 bytes** (about 146 KB). That is exact
payload upload, not a meter of headers, TLS/TCP, responses or retransmissions.
No further cloud calls were made.

After inspecting the pilot, experimental **v3.1** was refined offline to preserve
legacy formatting and retained body prefixes except where new evidence requires
a change. This removes incidental whitespace differences and avoids unnecessary
retruncation of long plain text. One focused regression test was added; the
complete suite now has **181 passing tests**, with JavaScript and whitespace
checks passing. The original pilot remains tied to commit `e14ed72`, not
silently relabeled as a v3.1 evaluation. Four of its new-arm inputs differ under
v3.1; that revision has been checked offline, not rerun as a complete cloud pilot.

Private frozen artifacts are under
`runs/formatter-pilot-14b2956028fbdbe1a9f568870b8297c23baa195ed56503dbed72c0b93260480e/`.
The verified immutable analysis SHA-256 is
`4b51158209f0d11983916d60cce659b678eeac1357b2dbc790fd71acb4216bf3`.
Original labels, historical results and the acceptance reservation remain
unchanged; no reserved email was opened. Retain the formatter as opt-in only.
[Issue #9](https://github.com/davebrown/hamlet/issues/9) remains open for a
controlled broader comparison and final retain/reject decision; no full run
or production promotion was performed.

## Full offline formatter audit - 2026-12-06

All **2,125** frozen reviewed development sources were audited locally using the
latest frozen label view, still **1,113 ham / 1,012 spam**. Every effective archive
hash and legacy input reproduced correctly; the legacy aggregate fingerprint and
active acceptance reservation remained unchanged. No model or IMAP calls were
made, and no reserved email was opened.

The audit found avoidable body over-truncation in experimental v3.1:
**8,401 characters across 311 messages** were unnecessarily lost when reserving
link evidence under JSON escaping. Experimental **v3.2** now retains the longest
existing body prefix that fits. The original audit is preserved; a complete
new audit verifies zero remaining avoidable loss by that criterion.

| Structural result, experimental v3.2 | Count |
| --- | ---: |
| Inputs changed / total | 1,136 / 2,125 |
| Inputs unchanged | 989 |
| Inputs with supplemental HTML links | 1,136 |
| Supplemental link entries | 2,519 |
| Entries explicitly marked URL-truncated | 408 |
| Additional HTML placeholders replaced | 5 |
| Bodies unchanged | 1,751 |
| Bodies shortened to an existing prefix | 369 |
| Empty-body regressions / header changes / other nonprefix changes | 0 / 0 / 0 |

Intentional body displacement to make room for evidence totals **225,723
characters**; keeping the longest prefix is not a guarantee that important tail
content is preserved. These changes still need controlled classification testing.
No v3.2 model evaluation was run.

Exact serialized upload sizes, **using the historical baseline prompt and current
provider settings**, are:

| Model | Legacy pass | Candidate pass | Paired total, 4,250 requests |
| --- | ---: | ---: | ---: |
| Terra | 6,847,815 bytes | 7,171,740 bytes | 14,019,555 bytes |
| Sol | 6,843,565 bytes | 7,167,490 bytes | 14,011,055 bytes |

Both paired comparisons together would upload **28,030,610 bytes** of JSON.
This is not total transfer: HTTP/TLS/TCP, replies and retries are extra. A changed
system prompt or provider settings requires remeasurement.

The immutable report and candidate `inputs.jsonl` are under private
`runs/formatter-audit-594a8ecf8225a53f534f179f4fd056a1c0391bd25ba8764c5af3cad8f2b82a8c/`.
They are structural artifacts, not authorization for paid inference.

**Policy limitation:** the user clarified that legitimate unwanted promotion is
ham. Neither the old label snapshot nor the frozen `spam-v1` instruction is
automatically certified against that rule. The audit preserves them without
claiming a recall estimate. Human policy reconciliation and a separately
versioned, policy-aligned prompt are prerequisites to policy-aligned evaluation.
