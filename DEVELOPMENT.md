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

The classifier boundary remains the versioned email renderer: it emits only
From/To/Subject/Date and inline text from the normalized original. Neither the raw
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
from mean provider-request latency (excluding backoff/journaling overhead).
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

## Local review workbench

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
