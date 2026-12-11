# Hamlet acceptance protocol

## Summary

This is a **final exam for one fixed classifier**, not another tuning exercise:

1. **Align labels and prompt.** Vendor offers are generally ham with an existing
   relationship until unsubscribe; unsolicited offers without one, or after
   unsubscribe, are spam. Reconcile development evidence with that rule first.
2. **Freeze the classifier.** Pin the model, prompt, formatter, decision logic
   and failure handling.
3. **Choose representative untouched mail.** Proposed targets are **3,000 ham
   and 1,000 spam per user**. Related messages must not falsely inflate confidence.
4. **Label it blind.** Human reviewers do not see model predictions or prior spam
   verdicts. Resolve uncertain labels before running the classifier.
5. **Run once and apply the gates:** ham-error upper confidence bound **<=0.1%**,
   spam recall **>=95%**, zero critical-mail misroutes, zero technical failures,
   and acceptable cost and latency.
6. **Do not tune on the answers.** If the candidate fails and we change it,
   qualification needs fresh untouched mail.

**Nothing has started on the reserved mail.** The protocol is a draft; policy
alignment, candidate selection, sampling details and operational limits remain
to be settled.

## Detailed protocol

**Version:** `hamlet-acceptance-protocol-v1`, 2026-12-06.
**Status:** defined draft, not locked or authorized for execution.

This specifies how a candidate will be qualified, not a claim that one has
passed. It does not authorize sampling, opening, labeling, or evaluating reserved
mail. The existing reservation remains active. Run all gates independently per
user; the current corpus cannot qualify another user's mailbox.

The [lock template](acceptance-lock-template.json) records the required choices.
Null fields block their applicable phase; an executor may not guess their values.
The **pre-exposure lock** freezes the candidate, population, sampling and labeling
rules before selected mail is opened. The **pre-inference lock** adds the blinded
gold-label and critical-set hashes before model calls. Future gold hashes are
necessarily blank at the first phase; they do not authorize an incomplete second
phase. No acceptance executor consumes this draft today.

## 1. Classification policy

Use policy **`hamlet-label-policy-v3-vendor-relationship-permission`**, clarified
2026-12-10:

- Legitimate personal, transactional and administrative mail is ham.
- Promotional offers from a vendor with an existing relationship, such as a
  prior purchase, are generally ham until unsubscribe. Unsolicited offers with
  no relationship, and offers continuing after unsubscribe, are spam even from
  a genuine business. Evaluate relationship/permission at the message date.
- Unsubscribing from marketing does not make legitimate receipts, order updates
  or account notices spam.
- Phishing, impersonation, fraud, deceptive or malicious campaigns are spam.
  Sender claims do not prove a relationship or subscription. A third-party
  sending, reply-handling or tracking domain alone is not proof of deception.
- Human uncertainty is `unsure` until adjudicated with available recipient
  context. Do not invent authenticity or relabel by model agreement. Do not open
  links, execute HTML, or open attachments just to produce a binary label.

This supersedes the December 6 interpretation that all legitimate promotion is
ham. Missing relationship/unsubscribe context is unknown, not automatically no
relationship. Record recipient context explicitly; do not assume an email-only
classifier has access to it.

Historical `spam-v1` and the old human-label snapshots are **not automatically
aligned** with this rule.
Reconcile relevant development examples through explicit human review, preserve
the append-only history, and validate an independently versioned policy-aligned
prompt before selecting a candidate. Do not change prompt and formatter together
and then attribute all changes to HTML/link evidence. Do not retroactively stamp
the new policy version onto old reviews.

## 2. Freeze the candidate before acceptance exposure

Choose one candidate using development evidence. Record and hash:

- Model/provider, requested model revision, returned-version constraints,
  generation settings and provider API version. If immutable model pinning is
  unavailable, document that limitation and a returned-version drift stop rule.
- Exact system prompt, renderer/source hashes, input fields and budgets, URL and
  MIME limits, parsing/normalization behavior, output validation and dependencies.
- Decision policy: single model, cascade or agreement; exact handling of
  disagreement, uncertainty, sparse/image/attachment mail and unsupported input.
- Routing and operational-failure behavior, timeouts, concurrency, retry limits,
  billing/transfer ceilings, latency requirements and pricing snapshot.
- Policy-certified development label snapshot and the passed development and
  critical-ham regression results. The classifier's conservative fallback is not
  a substitute for human gold-label adjudication.

No tuning after acceptance examples or predictions become available. An alias
name is not proof that provider weights stayed unchanged. Record every returned
model version and stop on a violation of the predeclared version constraint.

Freeze a SpamAssassin comparator separately if it is part of the claimed result:
rules/plugins, version, configuration and Bayes state trained on development mail
only. Never run `sa-learn` on acceptance mail. Do not equate present-day scans or
user-curated folder locations with historical delivery-time predictions.
Filtering verdicts and corpus provenance stay outside model inputs.

## 3. Population and representative sampling

Before any reserved body/header is opened, declare the user, source-frame
manifest/hash, target date window, timestamp reliability, eligible mail types,
exclusions and intended population claim. An old imported archive is not
automatically representative of current incoming mail. If the existing reserved
pool cannot support the target claim, arrange a new untouched frame rather than
quietly broadening the claim.

Freeze the random seed, selection algorithm, ordered candidate identities and
sample-size/stopping rule before labels or predictions. Folder observations are
provisional, not ground truth. If sampling uses folder/time strata, retain the
frame counts and inclusion probabilities.

**Independence is a lock prerequisite, not a consequence of deduplication.**
Frozen components are heuristic and partly label-dependent. Uniformly selecting
components or retaining one email per component changes the estimand; it does not
automatically give an unweighted, message-representative sample. The lock must
specify the actual sampling design, dependence assessment, any sampling weights,
and a valid upper-confidence-bound method for the claimed per-message ham FPR.
Use the ordinary binomial bound only when its representative/independent-trial
assumptions are defensible. Otherwise require a predeclared, justified
design-aware method; no convenient bound may be selected after seeing errors.
This statistical design is currently an **unresolved lock blocker**.
Predeclare the spam-recall interval method under the same sampling design.

Proposed initial targets, to approve in the lock, are **3,000 independent,
representative human-verified ham and 1,000 verified spam**. For the unweighted
binomial design, at least 2,995 ham with zero FP is needed for the 0.1% gate.
Predeclared sampling may continue based only on blinded gold-label class counts
until its targets are met; never stop or add mail because model results look good.
Retain all selected primary-sample outcomes. An exhausted/underpowered frame is
inconclusive, not a pass. Repeated model calls do not add independent emails.

Current split eligibility excludes some uncertain normalization. Quantify such
coverage limitations and qualify the population claim. Unsupported or hard mail
must not silently disappear from the declared test population.

## 4. Blind human labeling and critical ham

Only after explicit approval of the frozen candidate and sampling lock may a
dedicated acceptance-labeling path open selected mail. Ordinary development
tools must continue rejecting reserved mail and its aliases. No blanket bypass
of `assert_not_reserved` is authorized by this document.

Labelers must not see model predictions, prior folder labels, SpamAssassin
verdicts or development-error matches. Show the effective message through the
offline viewer, including relevant headers and inert HTML link evidence. Record
the policy version, opened-body evidence, review ID, adjudication notes and
append-only corrections. Corrections must be independently justified, never made
just to improve a score.

Resolve disagreement/uncertainty before scoring. The primary sample cannot
silently drop or replace uncertain mail. If its labels remain unresolved, report
the acceptance result as inconclusive. Freeze and hash the final gold labels
before requesting model predictions.

Tag critical ham before predictions under predefined criteria:

| Category | Examples / boundary |
| --- | --- |
| Account access/security | Password resets, login verification, account recovery and actionable security notices. |
| Time-sensitive financial/service | Genuine payment problems, reservation changes or service deadlines requiring prompt attention. Ordinary receipts are not automatically critical. |
| Time-sensitive personal/administrative | Genuine personal, work or administrative messages whose delay has a concrete consequence, documented by the recipient. |

Include all tagged primary-sample critical ham in the zero-misroute gate.
Supplement it with a preselected challenge set so missing categories do not pass
vacuously. The proposed minimum is 20 independently adjudicated examples per
category, to approve before lock. Development challenge examples are permitted
but must be reported separately and never added to representative denominators.

## 5. Execution and technical reliability

Make one locked evaluation, journaling each attempt and prediction durably.
Alternate order only if a predeclared paired comparator is included; do not
choose among multiple production candidates using the same acceptance set.
Audit request hashes, model revisions, usage, latency and all failure attempts.
Never silently retry an uncertain possibly billed request or overwrite a result.

The proposed nominal acceptance policy has **no automatic retries**: stop at a
timeout, API/DNS failure, invalid/truncated response, version mismatch, missing
usage or routing failure and mark the technical gate failed. Preserve unknown
billing and in-flight work. A later authorized diagnostic completion cannot
erase that failure. Reusing an exposed failed set does not create a fresh test.

Do not silently treat an invalid classification or escalation as valid ham.
Predeclare any manual-review/abstention routing and report its frequency,
coverage, delays and ground-truth outcomes. Ham sent to spam or quarantine counts
as a misroute; manual-review delays affecting critical mail cannot be ignored.
The production failure fallback still requires an explicit design decision.

Run isolated routing/burst/fault-injection tests before any deployment. Expected
injected faults belong to a separately named suite; they do not justify hiding
unexpected failures from the nominal acceptance run. An offline API test alone
does not validate Postfix/procmail delivery.

## 6. Pass/fail and reporting

All applicable gates must pass; no overall accuracy score substitutes for them:

| Gate | Requirement |
| --- | --- |
| Ham safety | One-sided 95% upper ham-FPR bound <=0.1%, using the locked valid sampling/CI design. |
| Spam recall | Observed recall >=95%; 99% remains the improvement goal. Report a 95% confidence interval too; no new lower-bound gate is implied. |
| Critical ham | Zero observed critical-ham misroutes in both primary sample and declared challenge suites. |
| Nominal reliability | Zero observed technical/system failures, counting failed attempts even if a later call succeeds. |
| Cost | <=$20/user/month at approximately 100 incoming emails/day, including all model calls, fallbacks and failures; estimate using the declared representative mix, not an unexplained balanced sample. |
| Latency/delivery | Meets locked integration deadlines, burst/queue requirements and the selected latency statistic. These thresholds still need validation and cannot be guessed after a run. |

Report raw TP/FP/TN/FN, invalids, coverage, label uncertainty, confidence
intervals/assumptions, per-stratum and critical-category results, every newly
observed ham error, costs (including unknown charges), transfer accounting,
latency and failures. Prevalence-weighted deployment precision/cost needs a
declared population estimate; balanced gold counts do not supply one.

Keep acceptance predictions sealed from tuning until the locked pass/fail
report is complete. A failed gate means reject or diagnose on now-exposed data;
a materially changed candidate needs a new, disjoint untouched acceptance set.
Do not reopen labels or thresholds merely to obtain a pass. Classifier
qualification is not authorization to change production mail routing.

## 7. Current lock blockers

The relationship/permission policy is agreed; the following are not completed:
policy-certified development labels and a policy-aligned prompt; selection of a
production candidate and failure/escalation behavior; a defensible
representative/dependence-aware sample and CI design; critical-set approval;
validated integration latency limits; an approved acceptance-labeling path; and
explicit owner approval of the completed lock.

No final candidate, acceptance sample or fresh gold labels were selected while
defining this protocol.
