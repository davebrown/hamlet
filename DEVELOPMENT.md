# Development guide

Private email corpora for evaluating spam classifiers. Python 3.11+ with
`python-dotenv` for local configuration. Production classification and deployment
are not implemented yet.

See [project context and evaluation policy](docs/project-context.md) for goals,
release criteria, corpus assumptions, and the distinction between smoke tests
and final evaluation.

## Setup and corpus workflow

Install into a local virtual environment, then run from this directory:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
export PYTHONPATH="$PWD/src"
python3 -m hamlet corpus init
python3 -m hamlet corpus export --host mail.example.com --account user-a --limit 20
python3 -m hamlet corpus inventory
python3 -m hamlet corpus verify
python3 -m hamlet corpus review --account user-a --folder INBOX --limit 100
python3 -m hamlet corpus label --account user-a --sha256 HASH --label ham
python3 -m hamlet corpus snapshot
python3 -m hamlet corpus group
python3 -m hamlet corpus group-report
python3 -m hamlet corpus group-show GROUP_ID
```

Default storage is `~/hamlet-data`, outside this project. Override with
`--data-root PATH` before `corpus`, or `HAMLET_DATA_ROOT`. Metadata and append-only
human reviews live in SQLite; original messages are content-addressed `.eml`
files. All exported material, manifests, and reviews are private. Back up the
entire data directory while no Hamlet command is writing to it.

## Credentials

Both corpus and evaluation commands automatically read `.env` in the current
working directory. Run from the project directory to use its configuration.
Create this local file from `.env.example` if it does not already exist, set
`HAMLET_DATA_ROOT`, `HAMLET_IMAP_HOST`, `HAMLET_IMAP_USERNAME`, and
`HAMLET_IMAP_PASSWORD`, and restrict its permissions with `chmod 600 .env`.
The template contains placeholders only; never commit the real `.env`.

Precedence is explicit command-line options, then existing process environment
variables, then `.env` values, then built-in defaults. Values are parsed as data,
never executed; interpolation is disabled so dollar signs in credentials remain
literal. Loading configuration does not modify the parent or process environment.
`.gitignore` excludes `.env*` (including editor backups), then explicitly re-includes
`.env.example` with `!.env.example`.

For legacy shell configuration, explicitly supply `--credentials-file ~/.bashrc`
and `--username-var NAME --password-var NAME`. Only the two selected literal
assignments and their simple `$NAME`/`${NAME}` references are resolved. The file
is never executed; command substitution and other shell expansions are rejected.
Configured environment/`.env` values take precedence over this legacy fallback.
Keychain integration is deferred; no credential storage is implemented.

## Export behavior

- TLS certificate verification, IMAP read-only selection, and `BODY.PEEK[]`.
  No moves, deletions, flag updates, or expunges.
- Defaults to ham-sample, Junk, INBOX, spam; repeat `--folder` to select folders.
- `--limit` caps **new** downloads per folder, newest UID first. It is a smoke-test
  limit, not a random sample. Omit for a complete export.
- Default run download budget: 2 GB (`--max-bytes`). Reaching the budget stops
  safely; rerun to continue. A message exceeding the budget requires increasing it.
- Every completed message is committed. Reruns skip stored account/folder/
  UIDVALIDITY/UID identities; UIDVALIDITY changes retain the old observations.
- Temporary connection failures reconnect with exponential backoff (1, 2, 4
  seconds by default), reselect read-only, and retry the failed operation.
  `--retries N` controls the retry limit. A UIDVALIDITY change during reconnect
  stops the run, rather than downloading a different message under the old identity.
  Authentication and certificate errors are not retried.
- Export is an archive, not a live mirror. Moved/deleted source entries remain
  recorded. Do not treat combined historical folder observations as current counts.
- Run one writer/exporter at a time. Interrupted writes can leave harmless
  unreferenced blobs; never delete files simply because they look duplicated.
- Inventory lists exact-content deduplication and conflicting folder labels.
  Provisional component-based development/test partitions are available through
  `corpus split`; a validated final holdout is still deferred.
- Inventory dates are IMAP INTERNALDATE, not guaranteed original delivery dates:
  server migrations and imports may reset them. The original Date header is also
  stored, but can be inaccurate or forged. Audit both before choosing a time split.
- Malformed headers cannot block raw-message storage. Metadata extraction falls
  back to unstructured header text, or empty fields if header parsing fails
  completely. `messages.metadata_warnings` records defect/error types without
  pretending the fallback is validated. Derived MIME normalization follows raw
  archival; original bytes remain untouched (see below).
- Invalid/missing IMAP dates are retained in `entries.raw_internal_date` where
  available, with `date_warning` set and normalized `internal_date` left empty.
  Inventory groups those entries under `unknown`, not an invented date.

Logs are timestamped, structured events on stderr. Errors include stage, folder,
UID, exception class, and stack locations, but never exception text, mail header
values, bodies, passwords, or stack locals. Redirect stderr into the private data
directory, not the repository. Warnings are not dropped messages.

Schema version 6 automatically migrates earlier versions while retaining entries
and reviews, with a SQLite backup under `snapshots/`. Version 5 added append-only
review retractions so undo restores the prior state without deleting history;
version 6 adds a rebuildable SpamAssassin header index. Upgrading version 5 creates
`snapshots/pre-metadata-schema5.sqlite` first. As before, run only one writer at a
time and back up data before updates.

Folder labels are provisional: INBOX/spam reflect classifier decisions;
Junk/ham-sample reflect user curation. Human reviews remain separate and
per-account. A ham-sample entry does not imply a historical false positive.

`review` produces a seeded, reproducible random list of distinct, unreviewed
messages from the **local exported population**, not from all server mail.
Read `.eml` files in a trusted offline viewer without loading remote content.
The list is for development review, not a reserved final holdout. Do not provide
raw mail to external services without an explicit data-handling decision.

Snapshots record source observations and all label events, not train/test splits.
Keep final-holdout mail out of prompt tuning; existing SpamAssassin verdict headers
must be deliberately handled before constructing classifier inputs.

## SpamAssassin metadata and model-input isolation

Keep archived `.eml` bytes immutable, including their SpamAssassin headers.
Removing headers from archives would change source hashes, discard provenance,
and potentially break report-wrapper recognition. Instead, index observations
separately in private SQLite:

```sh
python3 -m hamlet corpus index-spamassassin
```

This offline, resumable command indexes all existing source and historical derived
artifacts without re-normalizing, regrouping, resplitting, or relabeling mail.
It verifies each newly indexed file's hash and commits batches of 500; rerunning
skips the current index version. `corpus verify` separately checks all archives,
including already indexed files. New downloads automatically index the source and
normalized original in their storage transactions. Resuming an export also repairs
missing index rows for skipped messages without downloading their bodies again.

`spamassassin_metadata` is keyed by `(artifact_sha256, index_version)`, currently
`spamassassin-headers-v1`. It records ordered, duplicate/folded top-level
`X-Spam`, `X-Spam-*`, `X-SpamAssassin`, and `X-SpamAssassin-*` header observations,
plus parsed verdict, score (including historical `hits=`), required score, tests,
checker versions and fixed-code warnings. Conflicting scalar observations become
null with a warning. Header parsing is bounded at 1,000,000 bytes; warnings identify
incomplete observations. The immutable archive remains the full-fidelity source.
These are **unverified observations**, not authenticated receiver verdicts,
human labels, or training targets. Join source/effective artifact hashes to their
existing provenance records. The auxiliary index is rebuildable and is not part
of label snapshots.

The classifier boundary remains the versioned email renderer: by default it emits
only From/To/Subject/Date and inline text from the normalized original. The paired
development experiment below explicitly opts into Reply-To for both arms.
Neither the raw
email, the SQLite index, nor corpus labels are added elsewhere in local/hosted
requests. Top-level SpamAssassin headers are excluded by this allowlist; a
byte-preserving removal helper supports offline comparisons without MIME
reserialization. It is not necessary to rewrite the archive or strip headers
before wrapper normalization.

This boundary does **not** automatically sanitize authored or quoted header text,
subject tags, or custom reports embedded in message content. Preserve genuine
discussion; investigate receiver-inserted artifacts before introducing a separately
versioned correction. Compare exact payloads before paying for another evaluation.
The frozen original and `email-text-v2` benchmark findings are recorded in
[`docs/evaluations.md`](docs/evaluations.md).

## Attached-email normalization

SpamAssassin `report_safe` messages can contain the real email as an attachment.
Exports automatically create versioned local normalized views after archiving each
download; resuming an export also fills missing/current-version views for skipped
entries without downloading them again. To normalize an existing local corpus:

```sh
python3 -m hamlet corpus normalize
python3 -m hamlet corpus normalization-report
python3 -m hamlet corpus verify
```

Run one writer at a time. `corpus group` ensures normalization is current first.
No credentials, network requests, models, or remote content are involved.
`messages/`, source hashes, folder observations, and review labels are never
rewritten. Derived messages live separately in private, content-addressed
`derived/` files; `normalized_messages` records source/effective hashes, statuses,
metadata, extraction paths, serialization provenance, and fixed-code warnings.
Private, content-free aggregate reports are stored under `runs/normalization-*.json`.
The normalization identity includes implementation hashes and the Python version;
algorithm changes retain older views. `verify` checks both original and derived
file sizes/hashes, including historical derived versions.

Recognition requires canonical report prose plus independent SpamAssassin
metadata. Subjects or forwarded `message/rfc822` attachments alone are insufficient.
Recognizable `message/rfc822`, original-described text attachments, and `.eml`
attachments with safe MIME types are supported. Multipart/mixed and recognizable
multipart/alternative reports can be recursively unwrapped. Recognition is not
sender authentication.

Each successful layer records source/extracted SHA-256, zero-based MIME child
indices, and a serialization indicator. `message/rfc822` uses stdlib
`BytesGenerator`, compat32 policy, LF line endings, no header line-length limit,
and no `From ` mangling: **it is not byte-exact extraction**. Text/octet-stream
originals retain their MIME transfer-decoded payload bytes. Originals remain
available for wire-level, signature, or forensic checks.

Statuses are `unchanged`, `unwrapped`, `ambiguous`, `malformed`, and `limited`.
Suspected/incomplete reports, multiple or missing originals, corrupt transfer
encodings, parser defects, and resource limits cannot silently fall back to
grouping report boilerplate. An unsuccessful layer preserves its input (or the
last successfully extracted layer); only `unchanged`/`unwrapped` are eligible for
grouping. Conservative limits are 5,000,000 bytes per message, eight wrapper
layers, 512 outer MIME parts, depth 32, and 100,000 bytes of report prose.
Unrecognized historical/custom report formats may remain unchanged.

Grouping uses effective content and inner reference headers while keeping source
hashes as membership identities. Matching safe textual CRLF/LF variants can share
a derived grouping identity; binary/unencoded non-text parts, signed/encrypted
containers, and parser uncertainty retain exact-byte identity. This is not a
source-identity or signature-equivalence claim. Conflicting labels across equivalent
effective content are reported and excluded, never corrected automatically.
Attached message subtrees in ordinary forwards are not included in body-text
grouping. Verdict headers remain in stored views: classifier inputs must remove
or deliberately handle this label leakage separately.

## Related-message grouping

Pause export and other writers before `corpus group`. Grouping proposes
relationships without changing labels or assigning any dataset splits. Each run
is tied to a corpus/label snapshot, parameters, implementation hash, and Python
version. Downloading more mail or reviewing labels requires a new run to include
those changes.

- **Ham:** connected components of Message-ID, References, and In-Reply-To links.
  Siblings sharing an absent ancestor are linked. Matching subjects or senders
  alone never merge threads.
- **Spam:** normalize visible text, HTML links, recipient local parts, numbers,
  and long hex tracking identifiers; compare five-word shingles. Exact normalized
  templates and near-duplicates become campaign *candidates*. MinHash/LSH finds
  likely matches without all-pairs comparisons. Candidate indexing is approximate,
  but each accepted near-match must meet the configured Jaccard similarity
  threshold against its group's anchor (default 0.85, `--spam-threshold`).
  Chained A~B~C similarity cannot merge C into A unless C also matches anchor A.
- Process each account separately. Latest explicit reviews override folder labels.
  Unreviewed conflicting folder labels and explicit `unsure` reviews are excluded
  and reported. Folder-derived labels remain provisional.
- Malformed encodings/MIME use defensive fallbacks. Attachments are excluded, and
  no scripts, remote images, links, or other remote content are executed/fetched.
  Too-short, unreadable, oversized, or truncated bodies stay singletons instead of
  receiving speculative matches. All limits and fallback counts are reported.

`grouping_runs`, `corpus_groups`, and `group_members` store versioned results,
membership evidence, and anchor similarity. Private JSON reports under
`~/hamlet-data/runs/grouping-<run-id>/report.json` show coverage, size distributions,
largest groups, conflicts, and parsing/limit counts without message bodies or
subjects. `group-report` defaults to the latest run; `--run-id` selects an older
run. `group-show GROUP_ID` lists hashes and local paths for auditing members.

These are not verified real-world campaign identities. Missing/forged reference
headers, shared boilerplate, approximate candidate retrieval, and content
normalization can produce over/under-grouping. Audit groups before using them to
prevent split leakage. Future pooled datasets must also keep cross-account exact
duplicates together where the systems share learned state. A partial export gives
only a partial view of groups.

## Validation

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Local model smoke evaluation

Completed runs are summarized in the [evaluation log](docs/evaluations.md).

Generate the current normalized grouping and provisional group-disjoint split:

```sh
PYTHONPATH=src python3 -m hamlet corpus group
PYTHONPATH=src python3 -m hamlet corpus split --test-fraction 0.2
```

The split joins related-message groups and global effective-content duplicates
into indivisible components, then assigns newer components to test within label
strata. It excludes unsafe extractions and unresolved/conflicting labels.
Reports include source-folder provenance and a seeded, identity-distinct sample
of 1,000 ham and 1,000 spam when sufficient test records exist. Internal dates can
reflect imports rather than arrival; this is not yet a certified final holdout.

The initial runner calls **only loopback Ollama**, with no hosted provider, judge
model, telemetry, or raw-mail logging. It uses the installed `llama3:latest` 8B
quantized model by default. This is a timing/token smoke test, not a release gate.
The versioned `spam-v1` prompt renders selected headers and bounded visible text,
excludes SpamAssassin verdict headers and attachments, and requests binary JSON.
The caller supplies normalized originals, never the outer SpamAssassin report.
Long messages are truncated; model context limits can further truncate input.

After generating a grouped split and its balanced benchmark manifest:

```sh
PYTHONPATH=src python3 -m hamlet.evaluation /private/path/to/benchmark.json
```

The benchmark must contain `records` with exactly 1,000 each `ham` and `spam`,
`partition: "test"`, source/effective hashes, account, and `effective_path`.
Only files inside `--data-root` (default `~/hamlet-data`) are accepted and their
effective hashes are checked. The model digest, prompt/runner implementations,
manifest, seed, and context limits identify the run. Private artifacts under
`runs/eval-<id>/` include parameters, resumable per-message prediction JSONL,
and aggregate `report.json`. They contain hashes/labels/timing/counters, not
email text or raw model output. Each prediction is flushed and fsynced.
Use one writer per run; rerunning the same command skips completed predictions.

Reports distinguish measured wall time, Ollama model/load/token timing, input
and generated token counters, cached tokens, invalid outputs, and confusion
counts. Local API fees are $0; electricity/hardware are not measured. To explore
hosted prices without making hosted calls, pass `--input-usd-per-million RATE`
and `--output-usd-per-million RATE`. These are hypothetical prices using Ollama
token counts, not a quote: provider tokenization/caching differs.

Even zero false positives among 1,000 ham gives a one-sided 95% upper bound of
about **0.299%**, which does not establish the 0.1% target. Labels are provisional,
group dependence matters, and this test set must not be called a final holdout.

Framework research favors retaining this minimal runner initially. Revisit
[Inspect AI](https://github.com/UKGovernmentBEIS/inspect_ai) (MIT, Python, Ollama,
custom scorers) when multiple providers/experiment tooling justify dependencies;
its default evaluation logs may contain samples and require private paths.
[Promptfoo](https://github.com/promptfoo/promptfoo) (MIT, Node, Ollama) is another
option, but disable telemetry/update checks for sensitive corpora.
[DeepEval](https://github.com/confident-ai/deepeval) (Apache-2.0) is more
judge-oriented and also needs telemetry opt-out. None provides Hamlet's
leakage-safe splits and statistical release criteria automatically.

## Hosted benchmark (paid, opt-in)

The separate hosted runner sends **real rendered email headers and body text to
each selected provider**. Confirm that this is permitted before running it.
It uses the same frozen 1,000-ham/1,000-spam provisional test manifest and
`spam-v1` / `render_email(max_chars=4000)`; it never resamples. This remains a
provisional smoke test, **not a release evaluation**.

```sh
.venv/bin/python -m hamlet.hosted /private/path/to/benchmark.json \
  --data-root /private/path/to/hamlet-data \
  --evaluation-log docs/evaluations.md
# Optional: repeat --model MODEL_ID to select a subset.
```

By default all seven IDs in `hamlet.providers.MODEL_SPECS` run. Models and
requests run **sequentially (concurrency 1)**. Exact model settings, prices,
provider/runner/prompt hashes and manifest hash are frozen in private parameters.
Set `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` in the project `.env` or process
environment; never commit them. Configuration precedence matches the local CLI.
No inference is performed by `--help`.

The first actual benchmark email is the persisted preflight for each model, not
an additional paid probe. Invalid preflight, missing billing usage, truncation,
authentication/quota/configuration errors and uncertain transport failures stop
the entire job. Only explicitly safe rejected HTTP 429 responses receive bounded
1/2-second backoff (at most three attempts); billable invalid labels are not
retried. Later invalid labels with complete usage are counted as invalid.

Classifier input extraction is versioned independently from the `spam-v1`
instructions: `email-text-v2` decodes at most 100,000 HTML source characters before
stripping markup/styles, and replaces only recognized plain-text placeholders
when useful HTML is available. The final JSON allowance remains 4,000 characters
for benchmarks, with unchanged header, MIME-part, raw-byte and attachment limits.
Both runners include the extraction version and implementation hash in run
identity; older runs are not resumed with the new extractor.

Use `--progress-path /private/path/to/hamlet-data/runs/hosted-progress-email-text-v2.json`
to isolate a new hosted batch from previous progress and review-UI discovery.
This optional path must be directly inside the private `runs` directory.
The evaluation log passed to the runner uses original manifest labels; audited
rescoring must be separately identified rather than mixing label bases.

Private `runs/hosted-progress.json` is initialized before inference and updated
after every result. Per-model `runs/hosted-<hash>/` contains parameters, aggregate
report, atomic per-row journals and a durable in-flight marker. Files are mode
0600, directories 0700; artifacts contain labels, hashes and usage metadata, not
mail, raw output, reasoning text or keys. A data-root-wide exclusive lock prevents
duplicate writers. Rerunning the identical command validates and resumes the
persisted prefix; completed requests are not sent again. An in-flight marker
without a durable result, or a blocked run, requires manual billing/configuration
review and explicit reconciliation before continuing. Do not delete markers or
change settings merely to bypass a block: billed work may otherwise be repeated.

For an unattended batch where retrying possibly billed requests is acceptable:

```sh
caffeinate -i .venv/bin/python -m hamlet.hosted /private/path/to/benchmark.json \
  --data-root /private/path/to/hamlet-data --resilient
```

`caffeinate -i` prevents macOS idle sleep only while the command runs; closing the
laptop lid or forced sleep can still interrupt requests. Omit it on other OSes.
`--resilient` reuses compatible saved runs even after runner-only changes,
validating the frozen manifest, prompt, model settings and every saved result.
Original parameters stay unchanged; execution files record the new code hashes
and retry policy. Completed predictions are never reissued.

Resilient mode journals each failed attempt before retrying transient network,
timeout, rate-limit and server failures, up to five attempts per email. Backoff
is 2/4/8/16 seconds or the provider's longer `Retry-After` (capped at 600 seconds).
Progress is written before backoff. An interrupted attempt is retained as
possibly billed work with unknown usage, not silently counted as zero.
Authentication/quota/configuration failures are not retried. Exhausted retries
or an invalid preflight block that model, but the batch continues other models.
Inspect the final status: process completion does not mean every model succeeded.
Safe diagnostic codes distinguish timeout, DNS, TLS and connection failures
without retaining provider error text. Fatal configuration failures need repair
before resuming; repeated retries are not a substitute for that repair.

Reports distinguish active wall throughput (excluding time between invocations)
from provider-request latency distributions (excluding backoff/journaling overhead).
Active timing also excludes periods when macOS suspends the process.
Costs are **estimates from actual returned usage and frozen prices**, not local
zero-cost assumptions or invoices; incomplete/uncertain usage is flagged and
known partial counts retained. Input already includes cached tokens; output
already includes reasoning, so neither is added again. Reasoning settings differ
by model; some providers do not expose a separate reasoning counter, which is
recorded as unknown rather than invented. Only completed runs append aggregate,
idempotent rows to the existing evaluation log; no private message IDs are logged.
Known usage from failed attempts is included once. Reports and log rows explicitly
warn when unknown attempt charges remain, even if every email was classified.

## Evaluation request latency

Future local and hosted `report.json` summaries persist `timing` fields
`request_sample_count`, `mean_request_seconds`, `p50_request_seconds`,
`p95_request_seconds` and `p99_request_seconds`, all durations in **seconds**.
Each model has its own report; paired reports also summarize each arm separately
(and each cohort/arm's recorded rows). Local `by_label` summaries use the same
calculation. No new inference is needed to aggregate recorded `wall_seconds`.

Percentiles use **inclusive linear interpolation (Hyndman–Fan type 7)**: sort
the `n` observations, locate zero-based rank `(n - 1) * p`, and interpolate
between its adjacent values, with `p` equal to 0.50, 0.95 or 0.99.
The mean is the arithmetic mean. Empty samples report count **0** and JSON
`null` for mean/percentiles; a singleton reports its sole duration for all four.
Small-sample tail percentiles are descriptive interpolations, not reliable tail
estimates or latency guarantees. `request_percentile_method` and
`request_latency_basis` identify the method and timing population in the report.

The population is **one observation per durable message-result row**, not one
per HTTP attempt and not just correctly classified mail:

- **Local Ollama:** includes valid/invalid outputs and terminal request-error
  rows. Its existing message timer includes retries, 1/2-second retry backoff
  and response-label parsing. A message interrupted before its row is durable
  contributes no sample. Do not pool this retry-inclusive definition with hosted
  call-only durations.
- **Hosted and paired:** include invalid or failed responses when a result row
  exists. A row sums timed provider calls made for that message **within the
  invocation that persisted it**, including failed retry calls. It excludes
  retry backoff and journal writes. Earlier invocations' failed calls are not
  folded into a later resumed row. A terminal failure or interruption with no
  result row contributes **no latency sample**, not a zero-second observation.
  Separate attempt timestamps are not precise request durations and are not
  used to invent missing samples.
- `request_rows_with_retries` counts rows whose recorded attempt count exceeds
  one, not independent samples. Hosted `failed_request_attempts` counts retained
  failure journals, and `journaled_failed_attempts_without_row` counts those
  whose request index has no result row. These counts overlap retry-bearing
  rows; **do not add them** to the latency count or sum. Default hosted safe 429
  retries are not individually journaled; their call times and attempt counts
  remain in the result row. Resilient hosted and paired failures are journaled.
  Inspect status, blocked reason and `unresolved_requests`/in-flight markers for
  interruptions not yet journaled; zero journaled failures does not prove that
  every attempted request completed.
- Paired arm failure/cost accounting uses the attempt marker's arm. Cohort/arm
  summaries describe result rows only; failure journals lacking a cohort remain
  in the model/arm totals, not attributed to a cohort by guesswork.

These are observed client-side **request-to-response** timings, including
serialization, network/provider overhead and response processing (plus the
explicit retry differences above), **not pure model reasoning time**.
Ollama model/load/token counters remain separate. Nor do these measurements
cover mail polling, queueing, filtering or delivery: active evaluation wall time
and end-to-end mail-delivery latency are different measurements.

Completed future hosted runs add a separate latency table to
[`docs/evaluations.md`](docs/evaluations.md), retaining the original ledger's
17-column format and run-ID duplicate prevention. Local and paired CLI JSON
reports expose their distributions without appending to that hosted ledger.
Historical tables/artifacts are not backfilled or represented as new runs;
paired offline verification retains support for the original report schema.

## SpamAssassin baseline and cascade simulation

Read-only; no model calls. Compares recorded SpamAssassin verdicts and folder
routing with saved paired-run predictions on random development audits, and
simulates score-band cascades:

```sh
.venv/bin/python -m hamlet.sa_baseline --data-root ~/hamlet-data
```

Prints a summary table and writes a frozen report to
`runs/sa-baseline-<sha256>.json`. `--run NAME=RUN_DIR` overrides the default
Sol/Terra runs.

## Input cap sweep (paid, opt-in)

Compares 4k/16k/32k input caps on reviewed development messages whose input
changes above 4k. `prepare` is offline; `run --execute` makes paid requests.

```sh
.venv/bin/python -m hamlet.cap_sweep prepare <domain-mismatch plan.json>
.venv/bin/python -m hamlet.cap_sweep run <plan_dir> --model gpt-6.2-sol --max-cost-usd 8 --execute
```

Without `--execute`, `run` prints an estimate. Runs journal each row, resume
safely and stop on ambiguous failures, like the paired runner.

## Prompt v2 comparison (paid, opt-in)

`spam-v2` (`src/hamlet/prompt_v2.py`) follows label policy v3 and returns
`{"label":"ham|spam","score":0-100}`; spam exactly when the score is 50 or more.
Parsing is strict: any other shape counts as invalid. The comparison sends spam-v1
and spam-v2 the same frozen 4,000-character inputs, alternating which goes first,
with labels from the latest human reviews:

```sh
.venv/bin/python -m hamlet.prompt_compare prepare runs/domain-mismatch-PLAN_SHA/plan.json \
  --variant spam-v2.1
.venv/bin/python -m hamlet.prompt_compare run runs/prompt-compare-SHA \
  --model gpt-6.2-sol --max-cost-usd 11 --execute
```

Without `--execute`, `run` prints an estimate. The report gives per-prompt
results, paired changes, and ham errors and spam caught at score thresholds.
`--base spam-v2.1` compares two v2 prompts instead of v1. For `spam-v2.2`,
`prepare` freezes each email's known-sender line from
`known-senders.sqlite` (rebuild it first with
`python -m hamlet.known_senders build --own-domain DOMAIN`).

## Recent development set (#20)

The split put 2025-26 ham in the test and reserved pools. Mail exported after the
split belongs to no partition, so it can be used for development. Export it
(`corpus export --folder INBOX --folder spam --folder Junk`), normalize the new
messages, then freeze a manifest:

```sh
.venv/bin/python -m hamlet.recent_set prepare --exported-since YYYY-MM-DD \
  --own-domain DOMAIN --exclude-recipient OTHER_LOCAL_PART
```

Only the recipient's own mail with safe normalization is used. Labels: latest
human review; else Junk is spam; else spam-folder mail scoring SpamAssassin 10+
is spam; the rest needs review. `known_senders build --recent runs/recent-dev-SHA`
adds the labeled mail to the sender history.

## Opt-in classifier HTML/link experiment

`hamlet.experimental_inputs.render_email` implements
`email-text-v3.2-html-links-experimental`. It is not the default classifier
formatter. `hamlet.prompts.render_email` and historical implementation hashes
remain unchanged.

The experimental formatter recognizes additional exact HTML-viewing
placeholders, using readable inline HTML only when useful text exists. Otherwise
it retains plain text and can supplement it with `html_links` JSON evidence:
displayed anchor text, actual hostname, and a bounded destination URL prefix.
It omits destinations already present in the legacy retained body. Truncated
URLs are marked; the actual hostname is recorded independently so a long
userinfo prefix cannot conceal it. The list is deliberately not exhaustive:
at most 64 candidate anchors are considered and at most eight entries fit.
Evidence uses at most one quarter of the total character budget, capped at
1,000 characters, and the body is shortened first to keep the total fixed.
Already-supported plain/HTML bodies retain their legacy formatting and retained
prefix. Version 3.1 removes incidental HTML whitespace normalization observed
in the initial version-3 diagnostic pilot.
Version 3.2 keeps the longest retained body prefix that fits after JSON escaping,
rather than unnecessarily discarding extra characters to make room for links.

MIME traversal, decoded text and HTML source are bounded. Attachments, attached
messages, scripts and styles do not provide evidence; no URLs or images are
fetched. Reply-To remains opt-in. The system prompt is unchanged: differing
domains are evidence to assess, not an automatic spam verdict.

[Issue #9](https://github.com/davebrown/hamlet/issues/9) tracks controlled
development evaluation and the retain/reject decision. Synthetic tests exercise
missing HTML content, anchor/destination associations, malformed and long URLs,
budget limits, isolation and unchanged legacy behavior. A targeted pilot can
find regressions but cannot estimate population recall or certify ham safety.

Audit a complete frozen development cohort without making model or IMAP calls:

```sh
.venv/bin/python -m hamlet.formatter_audit \
  --data-root ~/hamlet-data \
  --source-plan ~/hamlet-data/runs/domain-mismatch-PLAN_SHA/plan.json \
  --label-snapshot ~/hamlet-data/runs/label-audits/SNAPSHOT_SHA/labels.json
```

The audit verifies development membership and active acceptance exclusions before
opening mail, reproduces every legacy input, checks archive hashes, and freezes
candidate inputs plus a private structural report under `runs/formatter-audit-*`.
It counts link additions, placeholder replacements, body-prefix displacement,
avoidable truncation and exact serialized request-body bytes. No API credentials
are needed. Artifact-file sizes are not the same as API payload sizes; headers,
TLS, responses and retries are not included in the latter.

The input snapshots retain their historical human labels. The tool does not
relabel messages, score recall, authorize inference or certify that old labels
or the frozen historical prompt satisfy a later classification policy.

See the [acceptance protocol](docs/acceptance-protocol.md) and its non-executable
lock template for the separate release process. The clarified vendor-relationship
and unsubscribe policy is recorded in [project context](docs/project-context.md);
historical labels/prompts are not silently migrated.

## Local review workbench

Body viewing also lists up to 32 distinct HTTP(S) link hostnames found in inline
HTML, including when plain text is the primary view. These are unverified
destinations, not spam verdicts; legitimate mailing providers often use different
domains. The list omits paths and query strings and never opens a link.
Expand the other MIME text alternative when context is missing. This human-only
renderer is independent of frozen model inputs and does not change labels.

The app lives in `src/hamlet/review_ui/` and needs no additional dependencies:

```sh
.venv/bin/python -m hamlet.review_ui --data-root ~/hamlet-data
# Open http://127.0.0.1:8765
# Optional: --benchmark /private/path/to/benchmark.json --account ACCOUNT
# Optional: --random-limit 1000 --seed audit-pilot-1 --port 8765
```

The default benchmark is discovered from completed hosted runs. The first queue
contains their disagreements with provisional labels (126 in the initial runs).
The second is a seeded random sample from the full **development** partition in
that benchmark's split manifest, not just the benchmark's 2,000 messages. The test
partition stays out of the random queue. These are development audit queues, not
representative final-release evidence. Sampling is over distinct source messages;
campaign independence and representative stratified auditing remain future work.
Known ambiguous/limited extractions are not silently included.

### Marketing-offer policy review

Screen the existing frozen reviewed-development cohort, with no network or model
calls, and optionally create a separate persistent review queue:

```sh
.venv/bin/python -m hamlet.marketing_review \
  --data-root ~/hamlet-data \
  --source-plan ~/hamlet-data/runs/domain-mismatch-PLAN_SHA/plan.json \
  --create-queue
```

Omit `--create-queue` for a report only; use `--account ACCOUNT` for a multi-account
plan. The command verifies frozen development membership, full acceptance-alias
exclusions and effective archive hashes before screening. It checks both bounded
inline text alternatives for English offer wording, calls to action and list or
opt-out text, plus `List-Unsubscribe`/`List-Id` headers. Any signal selects a
candidate; offer/action matches precede list-only matches. Attachments and remote
content are not opened.

This broad retrieval includes newsletters and transactional false positives and
can miss marketing without these signals. It neither labels messages nor proves
legitimacy, relationship or unsubscribe history. Nonselected messages are not
certified policy-aligned; separate spot-checking remains useful. Private
`runs/marketing-review-*/report.json` files freeze identities, screening reasons,
ordering, counts and implementation provenance, without copying message content.

To spot-check the items you have not decided in a marketing queue, create a
seeded random sample of them as a new queue. Rerunning returns the same queue:

```sh
.venv/bin/python -m hamlet.marketing_review --data-root ~/hamlet-data \
  --sample-remaining QUEUE_ID --limit 100
```

Choose **Marketing offers - relationship review** in the workbench. Answer
whether it is a marketing offer, whether you already had a vendor
relationship and whether you had already unsubscribed **at that message's date**,
then select ham, spam or unsure. **Ham and spam can be saved without opening the body;
unsure still requires body viewing.** The saved provenance records whether
the body was opened. Unknown is explicit; not applicable is available
for non-offers. Questions never choose a label automatically, and previous labels,
predictions and matching reasons remain hidden. Use **Review unsure** from this
queue to retain the contextual questions on another pass.

The queue pins existing reviews and appends new decisions with structured
`marketing_context`, the classification-policy version and superseded review ID
in private review provenance. Undo retains history. Rerunning the same selection
resumes its queue instead of resetting progress or creating another labeling
pass; other queues and frozen evaluation artifacts are not replaced. This queue
does not launch neighbor discovery. The historical classifier prompt remains
unchanged; recipient context still needs an explicit classifier-input design
before a policy-aligned evaluation can claim to use it.

### Reviewing and resuming

Review the subject, actual sender header and date. **H** marks ham, **S** marks
spam, **U** records unsure, **Space** opens the body, and **Backspace** undoes a
decision. There is also an optional note. Labels and model votes stay hidden.
Decisions commit immediately to the existing private corpus, including whether
the body was requested. Unsure completes that queue item but remains unresolved
for corpus splitting. Undo appends a retraction; grouping, splitting and CLI
review selection all ignore retracted decisions. Existing reviews, source mail,
folder observations and frozen manifests are never rewritten. Stale submissions
are rejected, and an uncertain save response requires refresh before continuing.

Queues and their original order persist in private `corpus.sqlite` across server
restarts. An increased sample limit or a changed seed creates a new queue, excluding
already reviewed messages. UI queue progress is not a new IMAP folder or a model
proposal. Do not run other corpus maintenance writers during review.

Use **Review unsure** to create or reopen a snapshot queue of the current
unsure messages already encountered in your review queues. Relabeling appends a
new decision; it does not erase the earlier unsure review or reset completed
queues. Reloading resumes the same pass, and undo restores the prior unsure
decision. **U** can leave a message unsure while advancing this pass; use
**Review unsure** again for another pass over anything still unresolved.

Use **Find similar emails** on a completed queue to investigate other possible
folder-label errors. It first creates **Double-check starting emails** containing
the safely normalized development messages whose latest human labels disagree
with their unanimous recorded folder labels. Open each body before labeling;
these new decisions supersede the pinned earlier reviews without deleting them.
This second look is intentional: an accidental correction should not become the
basis for a large family of suspected errors. Reverted corrections and unsure
decisions are not used as starting examples.

When that check queue is complete, **Find neighbors of checked emails** invokes
`hamlet.label_neighbors` and creates a persistent **Similar emails - independent
review** queue. Candidates are unreviewed development messages in `INBOX` or
`spam` whose recorded labels differ from the checked starting example. Retrieval
combines sender/role/domain/display-name, normalized subjects, frozen families
and exact content identity; direct five-word body-shingle similarity and List-ID
provide corroboration. URL targets, recipients and numbers are normalized for
body comparison, so template matches are not proof of identical content.
Browser-link/footer-only messages cannot qualify as strong body matches.
Generic daemon addresses and detected first-party addresses are not used as
broad sender anchors. Sender claims, newsletters and subscription consent still
require judgment. Matching examples, old labels and suggested labels stay hidden
while each candidate is independently labeled. No labels are propagated.

Discovery defaults to the top 200 corroborated candidates. The private report
records selection limits, weaker-match counts, exact seed review IDs, the frozen
split hash and implementation/extraction identities. No new split, normalization,
model call or mail download is performed. Candidates stay development-only even
when the originating review queue also contains previously reviewed test mail.
Repeated clicks resume the same queue for the same discovery snapshot; reviewed
candidates are excluded from subsequent searches. These targeted queues cannot
estimate population error rates or replace a separate random audit.

The same reusable discovery can run offline, without opening the writable Store
or creating UI queues:

```sh
.venv/bin/python -m hamlet.label_neighbors \
  --data-root ~/hamlet-data --account ACCOUNT \
  --split-manifest ~/hamlet-data/runs/split-RUN_ID/manifest.json \
  --seed-queue REVIEW_QUEUE_ID
# Or: --seed-file ~/hamlet-data/corrected-source-shas.json
# That file is a JSON array of source SHA256s; current active human corrections
# are required. The CLI trusts those explicit seeds; the UI adds the second look.
# Optional: --limit 500 --include-weak
```

Reports are content-addressed under private `runs/label-neighbors-*/report.json`
(directory 0700, file 0600). The CLI prints counts and the report path, not mail
content. A sender/subject-only relative remains exploratory, not a confirmed error.

The server binds only to `127.0.0.1`, validates Host/Origin and requires a
per-process token for API requests. It has no mail/model API calls or external
assets, does not log requests, and returns no-store responses. Private content is
inserted only as text. Bodies load on demand after a content-hash check; HTML is
converted to inert text, never embedded as active markup. Other MIME alternatives
can be inspected, but attachments, links and remote images are never opened.
This fuller **human viewer is separate from the unchanged classifier renderer**.
It is a local single-user tool, not an authenticated multi-user or public service.

### Audit pipeline

![Six-stage label audit and rendering pipeline](docs/audit-pipeline.png)

[Editable SVG](src/hamlet/review_ui/static/audit-pipeline.svg), also available
from the workbench's **Audit pipeline** link.

The diagram distinguishes the planned broader audit pipeline from the first UI.
Human reviews, queues and safe body viewing are implemented here; corpus-wide
model proposals, family-label propagation, classifier renderer v2, and the prompt
optimizer are not. Reserve a new blind holdout before broad error-driven tuning.

## Blind acceptance reservation

Before further prompt tuning, freeze the latest human-label snapshot and reserve
untouched components from the existing frozen test partition:

```sh
.venv/bin/python -m hamlet.acceptance \
  --data-root ~/hamlet-data \
  --split-manifest ~/hamlet-data/runs/split-RUN_ID/manifest.json \
  --label-snapshot ~/hamlet-data/runs/label-audits/LABEL_SHA256/labels.json
```

The administrative command reads split/provenance metadata and SQLite review
history, **not email files**. It excludes every reviewed, queued or previously
evaluated source and its known frozen component, effective content and content
identity. Unresolved evaluation provenance or changed review history fails closed.
It does not regroup, resplit or change labels. Run with no concurrent corpus writer.

The immutable private manifest lives in `runs/acceptance-<sha256>/manifest.json`;
`acceptance-reservation.json` activates it. Identical retries are safe; an existing
reservation cannot be silently replaced. UI queue creation, neighbor discovery
and local/hosted evaluation reject reserved sources and known identity/family
aliases before reading mail or calling a model. These are application guards,
not filesystem access controls: do not open reserved archives through other tools
or use unguarded corpus commands to inspect or label them.

This reserves a pool, **not a human-verified release test**. Folder labels remain
explicitly provisional. Final representative sampling, blinded labeling, critical
ham cases and a fixed acceptance protocol still need to be established. Frozen
grouping cannot establish semantic independence or temporal representativeness.
Do not delete the registry to bypass protection.

## Company/domain mismatch experiment preparation

[Issue #7](https://github.com/davebrown/hamlet/issues/7) has a separate,
development-only preparation command:

```sh
.venv/bin/python -m hamlet.domain_mismatch \
  --data-root ~/hamlet-data \
  --split-manifest ~/hamlet-data/runs/split-RUN_ID/manifest.json \
  --label-snapshot ~/hamlet-data/runs/label-audits/LABEL_SHA256/labels.json
```

This requires an active acceptance reservation for the same split. It selects only
resolved, safely normalized, human-reviewed development sources, checks reservation
exclusions and archive hashes, and freezes private `inputs.jsonl` and `plan.json`
under `runs/domain-mismatch-<sha256>/` (0700 directory, 0600 files).
It **does not execute inference, contact providers or incur API fees**.
Historical benchmark validators remain unchanged apart from reservation guards;
do not feed this development set to the balanced test-only benchmark runners.

Both arms share the same ordered `email-text-v2` inputs, 4,000-character budget
and opt-in `email-input-reply-to-v1` header rendering. The baseline uses the
existing system prompt; the variant adds the company/From/Reply-To mismatch
instruction. Legitimate third-party mailing/reply domains and absent Reply-To are
not sufficient spam evidence. Only that instruction varies. Historical renderer
defaults and previously evaluated payloads remain unchanged.

The plan pins labels, input hashes, source-code identities, prompts and reservation.
Gold labels and provenance stay outside the `messages(plan, row, arm)` request
builder. Before execution, choose models and approve a cost estimate; hold model
revision, decoding settings, limits and retry policy fixed, alternating which arm
runs first per input. Each model needs twice the message count in requests.
The preparation command itself never executes requests.

Primary analysis is ham false positives, including every newly introduced ham
error. Also report spam recall, invalid/failure counts, paired changes, latency,
usage and fees. Report each random audit separately from enriched neighbor cases.
The development advance rule is no net increase in ham false positives or invalids
and spam recall at least 95%; it is not release qualification or proof of lift.
Adding Reply-To also changes inputs relative to historical runs, so only the two
new arms isolate the instruction's effect.

### Executing the frozen pairs

The separate runner defaults to a cost estimate with no network calls:

```sh
.venv/bin/python -m hamlet.paired \
  ~/hamlet-data/runs/domain-mismatch-PLAN_SHA256/plan.json
# Paid, explicit opt-in; Terra and Sol run sequentially, concurrency one:
caffeinate -i .venv/bin/python -m hamlet.paired \
  ~/hamlet-data/runs/domain-mismatch-PLAN_SHA256/plan.json \
  --execute --max-cost-usd 30
```

Omit `caffeinate -i` outside macOS. Keys come from the same local configuration
as the hosted benchmark. Both arms use existing provider settings and prices;
no gold labels or provenance enter requests. The estimate uses UTF-8 bytes / 4
plus request overhead and the prior nine-token output average, without cache
savings; it is neither a quote nor an upper bound. The cost ceiling reserves
byte-count input and maximum output allowances before each request. Unknown
charges from interrupted/ambiguous work remain explicitly unquantified.

Private `runs/paired-<run-sha256>/` directories contain frozen parameters,
atomic per-request journals, usage, attempt records and reports, not email or
provider response text. Batch progress has a separate `paired-progress-*.json`.
The shared hosted-writer lock prevents overlapping paid writers. Identical
commands validate and resume only completed prefixes; an interrupted request or
ambiguous attempt blocks rather than silently paying again. Only explicitly
unbilled rate-limit rejections receive up to three total attempts with backoff.
Invalid first inputs, missing usage and truncation also stop the affected model.

An explicitly approved retry of a journaled DNS failure can resume the same run
after runner-only changes with `--model MODEL_ID --resume-run RUN_SHA256
--retry-uncertain --execute`. Review diagnostics and obtain approval first.
The runner preserves frozen parameters, completed predictions and the original
possibly billed attempt; an append-only recovery record pins the authorization
and prior report. Unknown charges remain unknown, not zero. Provider/input/model
changes cannot use this recovery path, and a new uncertain failure needs review.
The cost ceiling includes known spending from other runs of the same plan/round.

Inspect ham false positives and new ham errors before deciding whether a repeat
is useful. A small apparent improvement can justify one additional complete
paired pass, not cherry-picked reruns of changed messages. Use `--round 2`
(and optionally `--model MODEL_ID`) to preserve the original journals, reverse
first-arm order, and otherwise retain inputs/settings. Repeated predictions
measure run-to-run stability; they do not increase the independent mail count.

After both models finish, verify journals, cohorts and billing before analysis:

```sh
.venv/bin/python -m hamlet.paired_analysis \
  ~/hamlet-data/runs/domain-mismatch-PLAN_SHA256/plan.json
# After a repeat: --round 1 --round 2 --model MODEL_ID
```

The immutable private analysis retains every new ham-error source for inspection.
Its repeat assessment first rejects variants failing the development rule or
showing no improvement. One complete additional paired pass is recommended for
a potentially useful but small effect (at most two fewer ham errors, or tied ham
errors with at most ten more detected spam), mixed evidence introducing new ham
errors, or weak descriptive paired discordance evidence. These are pragmatic
development/cost decisions, not statistical acceptance thresholds. Exact McNemar
p-values are descriptive only: campaign dependence and multiple comparisons
prevent treating them as release proof. No further automatic repeats are proposed.

## Deferred mail-host work

- [ ] Verify and harden inbound email authentication and filtering coverage
  ([issue #1](https://github.com/davebrown/hamlet/issues/1)).

This is deferred operational work, not authorization to change the mail host.
Verify SPF, DKIM and DMARC execution on all intended inbound routes, resolve
plugin/rule activation discrepancies, and define narrow relay and authentication
header trust boundaries. Correct reputation-provider error handling and scan
bypasses before tightening authentication scores or delivery policy.

Assess whether Postfix-stage verification adds value over post-acceptance
SpamAssassin checks. Test forwarding and mailing lists before introducing
stronger DMARC disposition or trusted ARC exceptions. Begin with observation
and scoring, preserve recoverable delivery, and establish filtering-health
monitoring. Optional MTA-STS/TLS reporting is separate transport-policy work;
DANE requires operational DNSSEC. Inbound TLS certificate remediation is being
handled separately and is excluded from this task.
