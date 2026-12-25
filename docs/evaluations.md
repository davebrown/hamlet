# Evaluation results

## Current status - 2026-12-25

- **Sol beats SpamAssassin on development mail**, and a cascade behind
  SpamAssassin keeps that while cutting model calls. Development ham is almost
  all pre-2025, so ham error rates on recent mail are still unmeasured.
- **Keep the 4,000-character input cap:** 16k and 32k showed no benefit.
- **spam-v2.2 (known-sender history) cuts ham errors with no spam loss** in a
  same-run pairing with v2.1: Sol 4 vs 14, Terra 6 vs 8. Sol's v2.1 count drifted
  from 6 to 14 between runs, so compare only within a run.
- **spam-v2.1 fixes most of v2's ham errors but not all.** Sol: 6 ham errors
  vs v1's 3, 1,001 spam vs 998. Terra: 8 vs 2, 998 spam vs 983. v1 still has
  the fewest ham errors; v2.1 adds a usable score. spam-v2 is rejected.
- **Sol baseline leads the single-model development comparison**, but no
  classifier is release-qualified. Requiring both Terra and Sol to say spam
  avoids the observed ham errors while missing fourteen spam messages Sol catches.
- **Do not adopt the extra domain-mismatch instruction:** it improved neither
  model's ham-error count and both variants detected less spam.
- **HTML/link formatting remains experimental.** A small pilot fixed one
  HTML-placeholder case but established no general or link-only benefit.
  The current v3.2 formatter has passed an offline audit, not a cloud evaluation.
- **Policy alignment comes first:** vendor offers are generally ham with an
  existing relationship until unsubscribe; unsolicited offers without one, or
  after unsubscribe, are spam. Historical prompts and labels are not
  automatically aligned. The marketing re-review of the 429 strongest
  candidates changed 6 labels (1.4%); see below.

These are development findings, not population performance estimates or release
evidence. The [acceptance protocol](acceptance-protocol.md) remains an unlocked,
unauthorized draft; its sampling design, candidate and operational limits still
need decisions. No reserved acceptance mail has been selected or opened.

## Prompt v2.2 (sender history) vs v2.1 - 2026-12-25

`spam-v2.2` is v2.1 plus one trusted known-sender line before the email JSON
(#15, [design](known-senders.md)): earlier kept and spam-marked mail from the
sender, counted only before the email's delivery, from development mail only.
Same 2,125 emails and inputs; both arms scored. No invalid replies or retries.
Cost $15.51 (Sol $10.34, Terra $5.17).

| Model | Prompt | Ham errors | 95% upper | Spam caught | Recall |
|---|---|---:|---:|---:|---:|
| Sol | v2.1 | 14 | 1.96% | 1,001 | 98.9% |
| Sol | v2.2 | 4 | 0.82% | 1,001 | 98.9% |
| Terra | v2.1 | 8 | 1.29% | 997 | 98.5% |
| Terra | v2.2 | 6 | 1.06% | 998 | 98.6% |

- **Changes vs v2.1:** Sol 11 ham fixed, 1 broken; spam 2 fixed, 2 lost.
  Terra 3 ham fixed, 1 broken; spam 2 fixed, 1 lost.
- **Remaining v2.2 ham errors score 65-99.** Shared by both models: a survey
  sender with 1 kept and 3 spam-marked emails, a list address with only spam
  history, a university with kept history that ended in 2008, and a hosting
  provider with no history. The history line can't fix the last kind.
- **Spam lost to history:** 4 per model come from senders with kept history
  (government, insurer, a recruiter), where the recipient marked this one email
  spam.
- **Model drift:** Sol v2.1 on identical requests had 14 ham errors here vs 6 on
  2026-12-14; 8 ham emails moved from scores 19-39 to 53-72, and Sol got faster
  (p50 0.88s vs 1.04s). Same model name, so likely a provider-side change. Terra
  moved by 5 emails in both directions. Only same-run paired comparisons are
  reliable; single-run error counts drift.

| Threshold | Sol v2.1 | Sol v2.2 | Terra v2.1 | Terra v2.2 |
|---:|---:|---:|---:|---:|
| 30 | 14 / 1,002 | 4 / 1,003 | 8 / 998 | 6 / 999 |
| 50 | 14 / 1,001 | 4 / 1,001 | 8 / 997 | 6 / 998 |
| 70 | 7 / 998 | 3 / 1,000 | 7 / 995 | 6 / 998 |
| 80 | 1 / 993 | 3 / 996 | 4 / 991 | 4 / 992 |
| 90 | 1 / 985 | 2 / 988 | 2 / 979 | 2 / 981 |

  Cells are ham errors / spam caught. v2.2 is flat from 30 to 60; its errors
  score high, so raising the threshold buys little.
- **Latency** (seconds, p50/p95/p99): Sol v2.1 0.88/1.13/1.56, v2.2
  0.88/1.14/1.58; Terra v2.1 1.12/1.44/2.22, v2.2 1.12/1.42/2.31. The line adds
  no measurable latency.
- **Limits:** no DMARC gate (forged senders get history; 9 forged own-address
  spam saw kept history and were still caught); history ends where development
  mail ends (2024 for ham).

## Prompt v2.1 vs v1 - 2026-12-14

`spam-v2.1` keeps v2's score and rules, but tells the model it cannot see the
recipient's history: routine mail from a real business on its own domain is ham
unless there is concrete spam evidence (lookalike or unrelated sender domain,
affiliate deal-pushers, credential or payment requests, deceptive urgency,
disguised links). Same 2,125 emails, inputs and pairing as the v2 run. No reply
was invalid; Sol's one 503 was resent within the run.

| Model | Prompt | Ham errors | 95% upper | Spam caught | Recall |
|---|---|---:|---:|---:|---:|
| Sol | v1 | 3 | 0.70% | 998 | 98.6% |
| Sol | v2.1 | 6 | 1.06% | 1,001 | 98.9% |
| Terra | v1 | 2 | 0.56% | 983 | 97.1% |
| Terra | v2.1 | 8 | 1.29% | 998 | 98.6% |

- **Changes vs v1:** Sol 3 new ham errors, 5 spam fixed, 2 spam lost. Terra 6
  new ham errors, 15 spam fixed. v2.1 fixed none of v1's ham errors.
- **Remaining v2.1 ham errors score 64-99**; 2 of Sol's 6 and 3 of Terra's 8
  are vendor mail you marked as a relationship. A known-sender signal (#15) targets these.
- **Scores are now well separated:** nothing changes between 30 and 60.

| Threshold | Sol ham errors | Sol spam | Terra ham errors | Terra spam |
|---:|---:|---:|---:|---:|
| 30 | 8 | 1,003 | 8 | 998 |
| 50 | 6 | 1,001 | 8 | 998 |
| 70 | 3 | 996 | 7 | 998 |
| 80 | 1 | 993 | 3 | 988 |
| 90 | 1 | 987 | 1 | 981 |

  Against v1, Sol v2.1 at 80 trades 2 fewer ham errors for 5 fewer spam; Terra
  v2.1 at 80 matches v1's ham errors within one and catches 5 more spam.
  Thresholds were read off this data.
- **Latency per request** (seconds):

| Model | Prompt | p50 | p95 | p99 |
|---|---|---:|---:|---:|
| Sol | v1 | 0.98 | 1.39 | 1.95 |
| Sol | v2.1 | 1.04 | 1.42 | 2.00 |
| Terra | v1 | 1.04 | 1.53 | 2.24 |
| Terra | v2.1 | 1.29 | 1.78 | 2.50 |

- **Fees $12.49**: Sol $8.33, Terra $4.16. v2.1 costs about 37% more per
  request than v1.
- Plan: `runs/prompt-compare-90016c5424fbf99379e74783f6dc521e767684979e463d2bbc0e1e3c2131050b/`.

## Prompt v2 vs v1 - 2026-12-14

`spam-v2` states label policy v3 (relationship, unsubscribe, main purpose,
donation and political appeals) and returns a label plus a 0-100 spam score;
the label is spam exactly when the score is 50 or more. Both prompts saw the same
2,125 development emails (1,113 ham, 1,012 spam) with the same 4,000-character
inputs, alternating which went first. Labels are the latest human reviews,
including the policy-v3 marketing re-review. No reply was invalid.

| Model | Prompt | Ham errors | 95% upper | Spam caught | Recall |
|---|---|---:|---:|---:|---:|
| Sol | v1 | 3 | 0.70% | 998 | 98.6% |
| Sol | v2 | 32 | 3.84% | 1,006 | 99.4% |
| Terra | v1 | 2 | 0.56% | 982 | 97.0% |
| Terra | v2 | 42 | 4.85% | 1,004 | 99.2% |

- **v2 only moved predictions toward spam.** Sol: 29 ham became errors, 8 missed
  spam were caught, nothing went the other way. Terra: 40 and 22.
- **The new ham errors are mostly scored 52-78**, just over the line. Of Sol's 32,
  13 are vendor mail you labeled as from a relationship and 14 have no recorded
  context. The prompt tells the model relationship claims are not proof, and the
  model cannot see your history, so legitimate vendor mail gets a middling score.
- **The score is useful as a dial.** Ham errors and spam caught at score
  thresholds:

| Threshold | Sol ham errors | Sol spam | Terra ham errors | Terra spam |
|---:|---:|---:|---:|---:|
| 50 | 32 | 1,006 | 42 | 1,004 |
| 60 | 17 | 1,006 | 37 | 1,003 |
| 70 | 4 | 1,004 | 14 | 1,001 |
| 80 | 2 | 997 | 3 | 998 |
| 90 | 1 | 993 | 2 | 988 |
| 95 | 1 | 990 | 1 | 982 |

  At 80, Sol v2 has 2 ham errors and 997 spam against v1's 3 and 998: about
  even. Thresholds were read off this same data, so this is descriptive.
- **Latency per request** (seconds; v2 adds about 250 input tokens):

| Model | Prompt | p50 | p95 | p99 |
|---|---|---:|---:|---:|
| Sol | v1 | 1.01 | 1.37 | 1.84 |
| Sol | v2 | 1.08 | 1.46 | 2.04 |
| Terra | v1 | 1.01 | 1.41 | 1.92 |
| Terra | v2 | 1.27 | 1.66 | 2.08 |

- **Fees $12.23**: Sol $8.15, Terra $4.08 (estimate $12). v2 costs about 32%
  more than v1 per request. One Sol request got a 503 with no usage and was
  resent after the resume fix.
- **Next:** keep v1's ham behavior and the score. Options: soften the
  relationship rule so brand mail that looks routine scores low, add the
  known-sender signal (#15) so the model is not guessing relationships, or use
  v2 only as a high-threshold score inside the SpamAssassin cascade.
- Plan: `runs/prompt-compare-e4e7823e27aeb6f93e1c7795f35e7eb159e8a9b6824efbe077a268cb89816dab/`;
  Sol run `930dd183...`, Terra run `f02716e3...`.

## Marketing re-review under policy v3 - 2026-12-13

The first 429 candidates in the marketing queue, the ones with offer or
call-to-action signals, were re-reviewed with recipient context recorded.

- **6 labels changed (1.4%):** 3 ham to spam and 3 spam to ham. All six are
  random-audit messages, so the class totals stay 1,065 ham and 935 spam.
- **Context:**
  - 234 commercial offers with no relationship were labeled spam.
  - 36 offers with a relationship, and 1 with an unknown one, were labeled ham.
  - 143 were not commercial offers and were labeled ham.
  - Zero messages were marked as arriving after an unsubscribe, so the
    after-unsubscribe rule has not been exercised.
- **Baseline effect:**
  - Sol alone went from 1 to 2 ham errors and from 921 to 920 spam caught.
  - "SA>=10 spam, SA<0 ham, else Sol" went from 0 to 1 ham error. Both
    models call the newly relabeled ham spam, and its SpamAssassin score is
    between 0 and 10.
  - Requiring both models to say spam, with SA>=10 spam, also went from 0
    to 1 ham error.
- **Random 100 of the other 687 candidates**, the weaker ones matched only on
  list or unsubscribe text: no labels changed. One email was first marked
  spam despite a relationship and no unsubscribe; on recheck it is ham, as
  before. Stopping there as planned. The one-sided 95% upper bound on the
  change rate in the 587 unreviewed candidates is 3.0%.

## Input cap: 4k vs 16k vs 32k - 2026-12-13

Paired run on the 451 reviewed development messages (354 ham / 97 spam) whose
input changes above 4,000 characters; the other 1,674 would send identical
text. spam-v1 prompt, `email-text-v2` extraction and settings fixed; cap order
rotated per message. Labels are latest human reviews. See
[#16](https://github.com/davebrown/hamlet/issues/16).

| Model / cap | Ham FP | Spam caught | Input tokens/request | Fee | p50 / p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Sol 4k | 0 | 95 | 1,318 | $1.23 | 0.88 / 1.10 s |
| Sol 16k | 1 | 95 | 2,906 | $2.66 | 0.89 / 1.14 s |
| Sol 32k | 1 | 95 | 3,508 | $3.20 | 0.89 / 1.15 s |
| Terra 4k | 0 | 91 | 1,318 | $0.61 | 0.93 / 1.25 s |
| Terra 16k | 0 | 92 | 2,906 | $1.33 | 0.95 / 1.29 s |
| Terra 32k | 0 | 92 | 3,508 | $1.60 | 0.94 / 1.25 s |

- **No benefit from longer inputs.** Each model changed one prediction, which is
  the same as the repeat-4k noise (one flip per model against saved predictions).
  Sol's new ham error is the same message at 16k and 32k.
- **Decision:** keep the 4,000-character cap for prompt v2.
- Total fees **$10.64** ($7.10 Sol, $3.55 Terra), about 25% over the $8.49
  estimate; zero failed requests or retries.

## SpamAssassin baseline and cascade simulation - 2026-12-12

Offline: saved Sol/Terra baseline predictions, recorded SpamAssassin scores and
latest human labels on the two random development audits (1,065 ham / 935 spam).
No model calls. See [#12](https://github.com/davebrown/hamlet/issues/12) and
[#13](https://github.com/davebrown/hamlet/issues/13).

| Policy | Ham FP | Spam caught | Model calls | Est. $/user/month |
| --- | ---: | ---: | ---: | ---: |
| SpamAssassin verdict | 3 | 669 (71.6%) | 0% | 0 |
| Delivered to spam folder | 6 | 818 (87.5%) | 0% | 0 |
| Sol alone | 1 | 921 (98.5%) | 100% | 5.02 |
| SA >=10 is spam, else Sol | 1 | 922 (98.6%) | 78% | 3.91 |
| SA >=10 spam, SA <0 ham, else Sol | 0 | 890 (95.2%) | 32% | 1.61 |
| SA >=10 spam, else Terra and Sol must agree | 0 | 910 (97.3%) | 78% | 5.87 |

- **Time confound:** 1,060 of 1,065 ham predate 2025; 688 of 935 spam are from
  2025-26. The spam folder is purged, so older spam survives only where
  SpamAssassin missed it, which lowers its overall recall. On 2026 spam,
  SpamAssassin caught 534/567 (94.2%) and Sol 566/567.
- No ham scored >=10. Trusting SpamAssassin below 0 removes the observed ham
  error but loses 32 spam.
- Folder routing includes procmail sender rules, not only SpamAssassin.
  Unscored mail (78 messages) goes to the model.
- Thresholds were chosen on this data: descriptive, not release evidence.

## Future evaluation request latency

Future summaries record **sample count, mean, p50, p95 and p99 in seconds**
per model and per paired arm. These describe recorded message request timings,
not pure reasoning or full mail-delivery time. Percentiles use inclusive linear
interpolation; small samples are descriptive only. Failures without result rows
have no latency sample, and local/hosted retry timing differs.
See the [timing definitions and failure accounting](../DEVELOPMENT.md#evaluation-request-latency).
No new evaluation or historical latency backfill is implied.

Completed future hosted runs populate this table separately from the immutable
historical summaries and original-label ledger. Failure columns count journaled
attempts (not all safe rejections); retries within an invocation contribute call
time but not backoff. Local and paired distributions remain in their JSON reports.

| Run ID | Model | n | Mean (s) | p50 (s) | p95 (s) | p99 (s) | Rows with retries | Journaled failures | Without row |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |

## Latest reviewed-development results

The domain-mismatch experiment made **8,500 classifications** across two models
and two prompt arms on the same 2,125 messages. Both arms used identical
Reply-To-inclusive `email-text-v2` inputs, a 4,000-character JSON budget and
alternating first-arm order. Only the extra company/From/Reply-To mismatch
instruction differed. See [issue #7](https://github.com/davebrown/hamlet/issues/7).

**The table uses saved predictions rescored after three contextual rechecks,
not new inference.** One shared apparent ham error was human-corrected to spam;
the other two labels were confirmed ham. The resulting cohort is
**1,113 ham / 1,012 spam**.

| Model / decision policy | Ham FP / 1,113 | Spam detected / 1,012 | Spam recall |
| --- | ---: | ---: | ---: |
| Terra baseline | 1 | 984 | 97.23% |
| Terra mismatch | 1 | 968 | 95.65% |
| Sol baseline | 1 | 998 | 98.62% |
| Sol mismatch | 1 | 996 | 98.42% |
| Both baselines must say spam | 0 | 984 | 97.23% |

**Decision:** retain the baseline prompt for development; no confirmation repeat
of the mismatch instruction is warranted. Sol's two-spam difference is small
and may reflect variability, not a reliable harmful effect. The agreement policy
is a safety/recall tradeoff, not an approved production choice.

The cohort combines two 1,000-message random development audits with 125 targeted
neighbors. It excludes the 126 reviewed historical benchmark messages.
Targeted selection is enriched, and related messages may remain dependent.
The [original cohort breakdown](https://github.com/davebrown/hamlet/blob/95a481a8d111656fa1a100cad709f627a3c1adc9/docs/evaluations.md#completed-paired-results---2026-11-29-utc)
uses the original labels, before the contextual correction. It also shows Terra's
mismatch arm below 95% recall in random audit 2 alone; pooled scores can hide this.

Descriptive one-sided 95% upper ham-FPR bounds are **0.4255%** for either baseline
and **0.2688%** for agreement, above the **<=0.1%** release threshold even before
selection and dependence limitations. Zero observed errors is not certification.

**Operations:** zero invalid classifications; one Sol DNS failure, explicitly
authorized for retry, with unknown billing retained separately. Known estimated
fees were **$3.811601 Terra + $7.623202 Sol = $11.434803**, plus that uncertain
attempt. Active elapsed time was about **149 minutes**, excluding the recovery
gap. Zero invalid classifications does not mean zero operational failures.

## HTML/link formatter experiment

### Diagnostic pilot - 2026-12-06

A fresh paired Sol pilot compared legacy inputs with experimental v3 on
**24 messages: six ham / eighteen spam**, using the same baseline prompt,
4,000-character budget and decoding settings. The sample deliberately included
17 prior diagnostic error sources and seven controls; it was not representative.

| Result | Legacy | Experimental v3 |
| --- | ---: | ---: |
| Spam detected / 18 | 5 | 6 |
| Ham incorrectly flagged / 6 | 1 | 1 |
| Invalid classifications | 0 | 0 |

One spam correction exposed substantive content hidden behind an HTML-mode
placeholder. Another correction involved only whitespace changes, not new link
evidence. A lost detection had **identical inputs**, demonstrating model
variability. The same legitimate-mail false positive persisted in both arms.
**No general recall, link-only benefit or ham-safety improvement was established.**

All **48 requests** completed in about **53 seconds**, without failed attempts
or retries, for **$0.078822**. Exact serialized request-body upload was
**145,782 bytes**, excluding network overhead and downloads. This pilot evaluated
v3 at commit `e14ed72`, not either subsequent formatter revision.

### Full offline audit - 2026-12-06

The current **`email-text-v3.2-html-links-experimental`** formatter preserves
legacy formatting unless HTML fallback or additional link evidence requires a
change. Auditing all **2,125** frozen development sources reproduced every legacy
input and verified the candidate's structural changes:

| Structural finding | Count |
| --- | ---: |
| Inputs changed, all with supplemental links | 1,136 / 2,125 |
| Additional HTML placeholders replaced | 5 |
| Bodies unchanged / shortened to an existing prefix | 1,751 / 369 |
| Empty-body regressions / header changes / other nonprefix changes | 0 / 0 / 0 |

The remaining five bodies are the placeholder replacements. An earlier v3.1
audit exposed avoidable over-truncation; v3.2 fixes it and retains the longest
existing body prefix fitting the serialized budget. **225,723 body characters
are still intentionally displaced for evidence.** Important tail content could
be lost; structural correctness is not classification improvement.

With the historical prompt and current provider settings, paired request-body
uploads would be **14,019,555 bytes for Terra** and **14,011,055 for Sol**:
**28,030,610 bytes combined**, excluding headers, transport, responses and retries.
A prompt/settings change requires remeasurement.

**Decision:** keep opt-in only. No v3.2 model evaluation has run.
[Issue #9](https://github.com/davebrown/hamlet/issues/9) tracks broader validation
and the final retain/reject decision. The audit command and formatter details
are in the [development guide](../DEVELOPMENT.md).

## Historical benchmark

These results use a different, exposed 2,000-message benchmark. Human overrides
cover only **126 messages**; **1,874 labels remain provisional**. The corrected
composition is **995 ham / 1,005 spam**. Do not compare its rates directly with
the fully reviewed development cohort above.

### Original extraction, rescored - 2026-11-28

Saved predictions from the November 26-27 smoke tests were rescored with frozen
human overrides; no inference was repeated. All runs used `spam-v1`.
Fees and mean request times are from the original inference, not rescoring.

| Model | Spam detected / 1,005 | Ham FP / 995 | Invalid | Mean request | API fees |
| --- | ---: | ---: | ---: | ---: | ---: |
| Local llama3 8B Q4_0 | 749 | 16 | 42 | 1.900 s | $0.00 |
| Haiku 5.5 | 996 | 25 | 0 | 0.621 s | $0.26 |
| Opus 5.5 | 1,002 | 5 | 0 | 0.925 s | $10.56 + unknown |
| Sonnet 5.5 | 1,002 | 4 | 0 | 1.150 s | $5.25 + unknown |
| GPT-5.4 mini | 998 | 29 | 0 | 0.807 s | $1.27 |
| Luna | 996 | 31 | 0 | 0.936 s | $0.17 |
| Terra | 971 | 1 | 0 | 1.338 s | $1.67 |
| Sol | 999 | 4 | 0 | 1.276 s | $3.33 |

Sonnet had the fewest combined FP/FN errors; Terra had the fewest ham errors but
missed more spam. Opus and Sonnet each had one interrupted attempt with unknown
usage/charges, excluded from their estimates. Local fees exclude hardware and
electricity. Mean request times exclude journaling and are not end-to-end
production latency measurements.

### Enhanced extraction (`email-text-v2`) - 2026-11-28

New inference kept `spam-v1`, settings and the 4,000-character budget unchanged.
Improved HTML decoding/fallback changed **370 / 2,000 inputs**; empty bodies fell
from **51 to 3**. The same frozen label overrides apply.

| Model | Spam detected / 1,005 | Ham FP / 995 | Invalid | Mean request | API fees |
| --- | ---: | ---: | ---: | ---: | ---: |
| Local llama3 8B Q4_0 | 767 | 18 | 83 | 2.184 s | $0.00 |
| Haiku 5.5 | 998 | 19 | 0 | 0.837 s | $0.30 |
| Luna | 1,001 | 28 | 1 | 0.801 s | $0.19 |
| Terra | 994 | 1 | 0 | 0.948 s | $1.92 |
| Sol | 1,003 | 5 | 0 | 1.045 s | $3.85 |

Terra showed the clearest recall gain without increased observed ham errors;
Haiku improved both counts. Sol gained recall but added a ham error. Local
llama3 gained recall but worsened both ham errors and invalid outputs.
Hosted predictions also changed on some **unchanged inputs**, so one-pass
differences cannot all be attributed to extraction.

There were **10,000 predictions**, including **8,000 hosted requests**, with no
retry attempts or unknown charges and **$6.26** total estimated API fees.
Luna's invalid output was on ham; invalids are not successful ham classifications.
No Opus, Sonnet or mini reruns were performed.

## Label quality, input leakage and acceptance limits

**Labels:** two random development audits found **8/1,000** and **20/1,000**
folder-label errors after human rechecks. The second sampled the remaining
unreviewed development population, not an independent whole-corpus replicate.
Targeted neighbors found **49/125** folder-label errors; that enriched fraction
is not a population estimate. The latest human snapshot contains
**2,251 messages: 1,187 ham / 1,064 spam**, including the later contextual
correction. None is automatically certified against the clarified promotion
policy. See [classification policy](acceptance-protocol.md#1-classification-policy).

**SpamAssassin input isolation ([issue #2](https://github.com/davebrown/hamlet/issues/2)):**
we checked whether models were being shown SpamAssassin's answer. Removing its
top-level headers changed **zero model inputs** across the frozen 2,000-message
benchmark in both extraction versions. No investigated report or verdict markers
were found in those inputs; wrappers had already been unwrapped. A header-removal
rerun would therefore have identical inputs. This is not a guarantee about every
future message. Many reference labels still came from SpamAssassin-classified
folders, a separate label-quality concern. This investigation is distinct from
inbound authentication/filtering reliability in issue #1.

**Acceptance:** **17,071 untouched test sources in 15,263 heuristic components**
are reserved and guarded against development use. Folder counts are provisional,
not acceptance gold labels; heuristic grouping does not establish independence.
The [acceptance protocol](acceptance-protocol.md) defines the required independent
qualification, critical-ham checks and operational gates. Development comparisons,
including zero observed ham errors, do not replace it.

**Metric conventions:** positive means spam; FP is ham flagged as spam, and recall
is detected spam / all labeled spam. Invalid outputs remain separate and stay in
the relevant class denominator. API fees are usage-based estimates, not invoices;
unknown attempt charges are explicitly additional. Email content, per-message
predictions and raw evidence remain private.

## Provenance

Private paths below are relative to `~/hamlet-data/`. Frozen reports, inputs,
labels and journals remain unchanged. The
[detailed historical log](https://github.com/davebrown/hamlet/blob/95a481a8d111656fa1a100cad709f627a3c1adc9/docs/evaluations.md)
preserves superseded label views, cohort tables, execution chronology, full
accounting and implementation-verification notes.

<details>
<summary>Artifact identities and report locations</summary>

- Historical benchmark manifest SHA-256:
  `465bd41eab7691b4fc89705a2f4c2afbe8211c20b7f918a9ff4654f0f922848d`.
  Corrected benchmark label snapshot:
  `965e573d508a74e8cedf5069031690086bf0ca06c7cf97754f5651348ad0be23`;
  see `runs/label-audits/<snapshot>/labels.json` and `rescore.json`.
- Enhanced-extraction evidence: `runs/email-text-v2/`, including
  `paired-comparison.json`. Shared input fingerprint:
  `8b556670f1706d8b6c5f01a143d7e967bd22b6e44ddc0713513223e9b2cd8464`.
  Reports are `runs/eval-<run-id>/report.json` for local runs and
  `runs/hosted-<run-id>/report.json` for hosted runs.

| Enhanced-extraction model | Run ID |
| --- | --- |
| Local llama3 | `1136c4bbdf97434cb6398ddbb9e74b30ec77851146c08db25cd4b6ab95cca471` |
| Haiku | `53ee5119d8af0bcd6c1ee88443a6ec292591a82033ec29fe0297e4eba2730370` |
| Luna | `ad1a165fd0ebe56cd5019626c06279a60faf315af37063efcb56cebaa4eb0736` |
| Terra | `8c0fcf6b2557cb8d13f9e1e2f318757242745a8efad91a9cf77ecfe8826a7061` |
| Sol | `0f415b5db1c30e1fe40b5d6e80e58748d41e7da5bb05b30b9f34000747817d36` |

- Input-isolation evidence: `runs/spamassassin-isolation/`.
- Domain-mismatch plan: `runs/domain-mismatch-ac63f24f1c36048a94075bc64a7c790e65002f688e001a4ecd9b8c3463aa4425/plan.json`.
  Combined original-label report beside it:
  `analysis-814b19ec1c34c23b4a2ac8878f75729971ca31d16973b51218343a4da6eb5aac.json`.
  Terra run ID:
  `760ebc976c6b89ef8559f6c161983969da2fe8a7be7d29fcb0e7d6ae41eec5ba`;
  Sol run ID:
  `ebae5b721f14dfb198f20aed6c2d51e13903d8e3a8c466c4ec89a55a4aaaf177`.
- Latest human snapshot:
  `runs/label-audits/3e2f26675094ded79f9f391f4d518844c024a0fddc84be28bc618c0a9a45c4a8/labels.json`.
  Its sibling `context-rescore-<sha256>.json` contains the corrected development
  scores; the original experiment retains its original labels.
- Pilot: `runs/formatter-pilot-14b2956028fbdbe1a9f568870b8297c23baa195ed56503dbed72c0b93260480e/`;
  verified analysis:
  `analysis-4b51158209f0d11983916d60cce659b678eeac1357b2dbc790fd71acb4216bf3.json`.
- Full v3.2 audit:
  `runs/formatter-audit-594a8ecf8225a53f534f179f4fd056a1c0391bd25ba8764c5af3cad8f2b82a8c/`,
  containing `report.json` and frozen candidate `inputs.jsonl`.
- Acceptance registry: `acceptance-reservation.json`, referencing
  `runs/acceptance-62893de33496ef7f1b8148199d1d3382717d1c8b861f23de7f38aeb0f7796b96/manifest.json`.

</details>

<details>
<summary>Original-label smoke-test ledger (runner append target)</summary>

This table retains the header/row format required by the hosted runner, including
full run IDs for duplicate prevention. It records **original provisional labels**
(1,000 ham / 1,000 spam), not the human-override scores above. Append one row per
completed run here; summarize findings in the relevant section above. Duration
includes loading/request overhead; hosted active time excludes suspension.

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

</details>
