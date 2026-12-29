# Changelog

All notable changes to Tracegraph are documented here.

The **artifact** schema version and the **report**/**review-candidate** JSON schemas are
separate contracts from this version number; changes to any of them are called out
explicitly.

## 0.13.0 - 2026-12-29

### Before you upgrade

Compared with 0.12.0 on the same input:

- **Releases up to 0.12.0 cannot read an artifact in which `ingest --graph` now records
  `schedule_graph.pending_tasks`** (#205). It has schema version 10. 0.12.0 refuses such a file:
  exit 1 from `validate`, exit 2 from `inspect`, `analyze` and `check`. In a directory, `query`,
  `summarize` and `export-review-candidates` skip it with a warning and can still exit 0, unless
  `--strict` is given. Upgrade every place that reads these artifacts before the place that writes
  them.
- **The same LangGraph run then has another `artifact_digest`** (#205). So has a run for which
  `ingest --graph` now leaves out a scheduled step (#261), whose artifact keeps its schema version.
  Ingest both sides again before comparing digests.
- **`check --rule topology-unchanged:shape` can answer `FAIL` for one unchanged run** (#261) when
  the baseline artifact is from 0.12.0 and this version leaves out its scheduled step. Ingest the
  baseline again.
- **`check --rule failures-not-increased` can answer `PASS` or `FAIL` where such a step made it
  insufficient** (#261). Use one version on these artifacts: 0.12.0 does not know their new capture
  gap, `langgraph.untriggered_task`, and can answer `INSUFFICIENT_EVIDENCE` where this version
  decides.
- **A checkpoint whose `updated_channels` is neither a list of strings nor null is refused** (#261),
  with exit 2 from `ingest`, with or without `--graph`. 0.12.0 read it. LangGraph itself writes no
  such value.
- **For a `Pregel` with an empty `trigger_to_nodes`, as `auto_validate=False` leaves it unless one
  is passed, `topology-unchanged:shape` is insufficient between an artifact of 0.12.0 and one of
  this version** (#261), because the graph's fingerprint changed. Ingest both sides again.
- **`check --rule pattern-not-increased:<preset>` can answer `FAIL` or `PASS`, exit 1 or 0, where it
  answered `INSUFFICIENT_EVIDENCE`, exit 3** (#243). A CI job that let exit 3 through can now fail
  on an increase, and one that stopped on exit 3 can now pass. An answer that was already `PASS` or
  `FAIL` stays. One that stays insufficient can list fewer `reasons` in the JSON report, and
  `coverage.traces_may_hide_matches` in the `summarize --out` report can go down.
- **`analyze --baseline --json-out` can hold an empty `pattern_count_deltas` and only `null` in
  `metric_deltas`** (#256), when a step may be missing from either trace. A script that reads
  `pattern_count_deltas["error"]` must allow for the missing key; do not read it as 0.
- **`inspect`, `explain`, `query --explain`, `analyze` and the incident memo print a new warning for
  a trace with a capture gap that may omit a step** (#242), other than `otlp.missing_span_parent`,
  which they already reported. `query --explain` repeats it under each match. `explain` and `query
  --explain` then say "no recorded causes" instead of calling a step a root. This matters to a
  script that compares their text.
- **An older copy of `contracts/check-report.schema.json` refuses a report that selects
  `run-complete`** (#205). Update the copy before selecting the rule.

### Added

- **`check --rule run-complete` says whether a LangGraph run had anything left to run.** It passes
  when nothing was left, fails when a task was (the recursion limit, a killed process, a breakpoint,
  `interrupt()`, an exception), and is insufficient when the artifact does not record it, or records
  none left while a capture gap could hide one. It is opt-in and needs an artifact ingested with
  `--graph` by this release. It judges the current run alone, but `check` still requires a
  `--baseline`. **Give `--graph` the graph that ran the thread**: the answer is for that graph, and
  another one can turn a stopped run into `PASS`. `PASS` does not mean that the last call returned
  normally. The check report stays version 1, but an older copy of
  `contracts/check-report.schema.json` refuses a report that selects this rule, because it does not
  know the `rule_id`. (#205)

### Changed

- **`ingest --graph` writes artifact version 10**, which adds `schedule_graph.pending_tasks`: how
  many tasks LangGraph lists at the newest root checkpoint. **Releases up to 0.12.0 refuse such an
  artifact**, and its `artifact_digest` differs from the one they gave for the same run: ingest both
  sides again before comparing digests. No number is recorded for a thread without a root checkpoint
  or that loses its newest one during ingest, a `Pregel` built without `StateGraph`, a graph with a
  node whose input is one value instead of named keys, or a graph with a trigger that is set before
  anything wrote to it (a join over no nodes), nor when nothing is listed although a task's result
  was never applied or the saver omits `pending_writes`; those artifacts keep their version, and
  also their bytes unless #261 below changes them. Artifacts ingested without `--graph` and existing
  files keep both. The topology rules of `check` compare the graphs and ignore the number, so by
  itself it does not stop `topology-unchanged:shape` from comparing an old artifact with a new one;
  #261 below can. (#205)
- **`analyze --baseline` gives no pattern count, token, cost or duration difference when a step may
  be missing from either trace.** A step lost from the export used to read as a fixed failure or as
  saved tokens. The text says "unavailable"; in the JSON report `metric_deltas` holds `null` and
  `pattern_count_deltas` is empty, so **a script that reads a preset from it must allow for a
  missing key**. Topology and behavior changes are still reported, marked as covering the recorded
  steps only. This applies to every capture gap that means a step may be missing, and to codes this
  version does not know; `otlp.missing_span_parent` is refused as before. The report schema version
  and exit codes do not change. (#256)
- **`check` and `summarize` count an unknown field as hiding a match only when a match could
  exist.** An unknown kind, name, status or message used to count when it could satisfy one step of
  a preset, even if no recorded step could satisfy another. It now counts only on a causal path that
  would match as a whole. A capture gap that may hide a step or a failure still counts for every
  preset. `check --rule pattern-not-increased:<preset>` can therefore answer `PASS` or `FAIL` where
  it answered `INSUFFICIENT_EVIDENCE` (exit 0 or 1 instead of 3), so **a CI job can newly fail** on
  an increase that such an unknown in the baseline used to excuse. `PASS` and `FAIL` answers do not
  change. The example LangGraph run without a failure, compared with itself, passes for all nine
  presets, where five were insufficient. "May hide matches" in `summarize` can go down. (#243)
- **`inspect`, `explain`, `query --explain`, `analyze` and the incident memo say that a step may be
  missing for every capture gap that means it.** They all reported only spans kept without a missing
  parent (`otlp.missing_span_parent`), though six other codes, and any code a newer release may add,
  can leave `check` with `INSUFFICIENT_EVIDENCE` for the same reason. A new warning names those,
  under each match in `query --explain`, in the `warnings` of `analyze --json-out` too. The memo
  counts codes it does not know instead of naming them. On such a trace, `explain` and `query
  --explain` say "no recorded causes" where they called the step a root. Output for other traces and
  exit codes are unchanged. (#242)

### Fixed

- **`ingest --graph` no longer reports a scheduled step for a task that a resume would not start.**
  LangGraph's `get_state` lists a node whose trigger is available although nothing just wrote to it:
  a node behind a join over no nodes, or one that subscribes to an aggregate with a default value.
  Apart from `Send` tasks, which are always kept, a run starts only the nodes triggered by the
  channels the last step updated or by input still waiting to be applied, and ingest now applies the
  same condition. The task is counted as the new capture gap `langgraph.untriggered_task`, which
  does not mean that a step is missing. Where the graph has no trigger map (`auto_validate=False`),
  the checkpoint records no updated channel (as after `update_state`) or its writes cannot be read,
  the step is kept. An artifact from which a step is left out changes, and with it its
  `artifact_digest`; **releases up to 0.12.0 do not know the code, so their `check` may answer
  `INSUFFICIENT_EVIDENCE`**. No `pending_tasks` is recorded when a task is left out, so
  `run-complete` is insufficient there. The graph fingerprint changes only for a `Pregel` whose
  `trigger_to_nodes` is empty, which changes the digest of its artifacts too. A checkpoint whose
  `updated_channels` is neither a list of strings nor null is refused, without `--graph` too. (#261)
- **On macOS, an input could be overwritten when it was named by a descriptor path** such as
  `/dev/stdin` or `/dev/fd/3`, e.g. `tracegraph analyze /dev/stdin --json-out input.json <
  input.json`. While other processes look up `/dev/fd`, macOS can fail or misreport `stat` on such a
  path. The check that refuses to write over an input could then miss it (seen on Python 3.12) or
  refuse a valid command with `cannot resolve a path`. It now finds the open descriptor without
  relying on that `stat`. Linux was not affected. (#253)
- **On macOS, an input could also be overwritten through two unusual spellings of a descriptor
  path**: `/DEV/fd/0`, because the file system ignores case there, and `/dev/fd/4294967296`, because
  the number is taken modulo 2**32. The check now opens such a path to learn which file is behind
  it, instead of relying on its spelling. This also covers a descriptor path reached through a chain
  of links too long to follow by name, which could still be missed while macOS misreported
  `/dev/fd`. Linux was not affected. (#260)

## 0.12.0 - 2026-12-26

### Before you upgrade

Compared with 0.11.0 on the same input:

- **Some files that were read are now refused**, with exit 2 from `ingest-otlp`, `analyze` and
  `check`:
  - a JSON object that repeats a key (#231), and an OTLP object in which both spellings of a
    container, such as `resourceSpans` and `resource_spans`, hold a value other than `null`
    (#222). 0.11.0 read one of the two and dropped the other without a message;
  - an OTLP JSON Lines file whose records are separated by something other than CR or LF, such as
    U+2028 or a form feed (#225). Write one record per line.
- **An OTLP span with an empty `parentSpanId` and a value in `parent_span_id`, or a Phoenix span
  with the same in `parent_id` and `parentId`, is read with that parent** (#238). It was read
  without one. The artifact can then have other edges and another `artifact_digest`, so ingest
  both sides again before comparing. On the same two exports, `check --rule topology-unchanged:shape`
  can go from `PASS` to `FAIL`. A trace can also be refused now, because that parent
  is missing, malformed or part of a cycle. The other way round, an OTLP trace refused because `graph.node.parent_id`
  could not be resolved can now be read, with this parent in its place.
- **`analyze --baseline` can report a token or cost delta where it reported none** (#235). A
  token total outside signed 64 bits, and any delta that needs it, is unavailable (#216).
- **`query` and `diff` can write a warning to stderr** (#230). The warning changes neither
  standard output nor the exit code, so it matters only to a script that treats any stderr
  output as an error.
- **`--backend ladybug` exits 2 on a lone surrogate it cannot store, where it exited 1** (#215),
  and `LadybugStore.from_trace` raises `ValueError`, where it raised `RuntimeError`.
- **Use one version on artifacts that record `otlp.missing_span_parent`.** On the command line
  only `--allow-missing-parents` records that gap. 0.11.0 reads such an artifact without knowing
  the code. Its `analyze` does not say that a step is missing and compares it with a baseline,
  which this version refuses (exit 2), and its `check` can answer `INSUFFICIENT_EVIDENCE` where
  this version answers `PASS` or `FAIL`.
- **`OTLPSpanAdapter.from_json` raises `TypeError` for `bytes` or `bytearray` holding several JSON
  Lines records** (#225), which it used to read. Decode them first: the declared type is `str`.

### Added

- **`ingest-otlp --out-dir DIR` ingests every trace of an export**, one artifact each, reading
  the file once. A trace that cannot be read is reported on stderr with its reason and the
  others are written; `--strict` writes nothing and exits 2 instead. A file that cannot be parsed,
  or in which no trace can be read, exits 2 with or without `--strict`. Files of the same name are
  replaced, as with `--out`, so the command can be repeated on an export that is still growing.
  Two traces that would share a file name, or an output that is the input, are refused before
  anything is written. Warnings that differ only in their count are printed once, with the
  summed count and the number of traces. Each artifact is byte-identical to the one `--trace`
  writes. Without the option nothing changes except the error for an export of several traces,
  which now names it.

- **`--allow-missing-parents` on `ingest-otlp`, `analyze` and `check` reads an OTLP trace in
  which a span names a parent span that is not in the export.** Without the option such a trace
  is refused whole, as before. With it the span is kept without that parent, no edge is put in
  its place, and the trace records a new capture gap, `otlp.missing_span_parent`, counted per
  such span. `inspect`, `explain`, `query --explain`, `analyze` and the incident memo say that
  a step is missing, and `analyze` reports the duration as a lower bound. `check` treats the
  gap like any other that may omit a step: rules it could change give
  `INSUFFICIENT_EVIDENCE`. `analyze --baseline` refuses to compare (exit 2) when either side
  carries the gap and points to `check`; the library raises `ValueError`. A trace in which any
  span declares `graph.node.parent_id` is still refused, because with a span missing a node
  id no longer names one span. So is one in which a span fills both `parentSpanId` and
  `parent_span_id` and the parent that `parentSpanId` names is missing. The option does nothing on an artifact, where every reader goes
  by the gap the artifact records, and a Phoenix export is refused as before. The artifact schema
  version is unchanged; an older `check` or `summarize` reads the new code as a gap that may
  hide anything, while an older `analyze` compares such an artifact without a warning.

- **A Claude Code quick start and a Collector configuration for it.**
  `docs/claude-code-quick-start.md` goes from no telemetry to the failed tool call, and says how to
  stop. `examples/otel-collector-claude-code.yaml` drops the e-mail address and the account,
  organization and session ids Claude Code puts on every span, and keeps what tracegraph reads:
  for one day of real exports (885 traces) every artifact was byte-identical to the one made
  without the filter.

### Changed

- **`query` and `diff` say when their answer may miss something.** After `no matches`, `query`
  prints on stderr how many of the traces searched may hold a match that is not visible, because a
  step or a failure may be missing or a value the pattern reads is unknown. On 885 real Claude Code
  traces ingested with `--redact-errors`, `query timeout` printed only `no matches`; it now adds
  that 106 of them could not be judged. `diff` names on stderr a run that may be missing a step,
  with the capture gap, whatever the verdict. The warnings change neither standard output nor exit
  codes. (#230)
- **The documentation no longer says that a refused Claude Code trace is a prompt still
  running.** In a sample of 1,521 traces from one machine, 50 of the 57 refused for a missing
  parent were turns that had ended, missing one tool span; running the command again later
  does not read them. `--allow-missing-parents` does.
- **`analyze --baseline` gives token and cost deltas for traces whose usage sits on model
  calls.** A delta needed the value on every step, so a Claude Code turn that called a tool
  never had one. It is now also given when both traces carry usage on `LLM`, `EMBEDDING` and
  `RERANKER` steps only and each of those carries the value; token totals must fit signed 64 bits, and a cost still needs the same known
  currency on both sides and an exact difference. A trace that may hide usage elsewhere keeps
  the old rule, and the two rules are never mixed in one comparison (#235). In the JSON report
  the schema is unchanged: `metric_deltas` holds an integer (tokens) or a decimal string (cost)
  where it held `null`, and one warning naming the fields and the number of steps compared
  replaces their "delta unavailable" warnings.
- **`analyze` lists a failed Claude Code request once.** Claude Code marks the interaction
  around a failed request failed as well, so one failure was listed as two. The terminal now
  lists the interaction under the request, as "also marked failed", when it is the only
  failed request directly inside, nothing else is recorded as its cause and the interaction
  recorded no message of its own (not checked in an artifact ingested with
  `--redact-errors`). Both step ids and `explain` commands stay, and `--limit` counts the
  pair as one entry. Phoenix input is listed as before. The JSON report, the failure
  classification and every other command are unchanged. (#217)

### Fixed

- **An empty `parentSpanId` no longer hides the parent that `parent_span_id` names.** The span was
  read as having no parent, without a message. An empty spelling is now skipped as `null` is, so
  the other one gives the parent. If that parent is missing the trace is refused, or the gap is
  recorded with `--allow-missing-parents`, and a malformed one is refused. The same holds for
  `parent_id` and `parentId` in a Phoenix export, where a missing parent is always refused. (#238)
- **An OTLP JSON Lines export of several records with U+2028, U+2029 or U+0085 inside a string
  is read.** `ingest-otlp`, `analyze` and `check` broke lines at those characters, which JSON
  allows unescaped in a string, and refused the whole file as "not valid JSON". Records are now
  separated by CR and LF only, so a file that used another of these characters between records is
  refused. (#225)
- **An OTLP object with both spellings of a container is refused.** When one object held both
  `resourceSpans` and `resource_spans`, or both `scopeSpans` and `scope_spans`, only the first
  was read and the spans under the other disappeared without a message. `ingest-otlp`,
  `analyze` and `check` now exit 2 and name both. An empty array counts as a value, `null` does
  not. Either spelling alone is read as before, and so are separate objects that differ in
  spelling. (#222)
- **A JSON object that repeats a key is refused.** Only the last value was read, so a failed
  span or step under the first could disappear without a message and `check` could answer
  `PASS`. Commands now treat such an artifact, OTLP export or Phoenix export like any other file
  they cannot read, and name the key: most exit 2, `validate` reports it as invalid and exits
  1, and a directory input skips it with a warning or fails with `--strict`. Output from the
  Phoenix CLI is refused as invalid JSON. The library's text and file readers raise
  `ValueError`. Objects the caller already decoded cannot be checked. (#231)
- **`analyze` no longer ends in a traceback when token counts add up to a very long number.**
  Python refuses to write out an integer of more than 4300 digits, so counts that could each be
  read could have a sum, or a `--baseline` delta, that the report could not hold. A token total
  outside the signed 64-bit range is now "unavailable" with a warning, as is any delta that
  needs it. That includes a single count past the range, which was printed in full before.
  What `ingest-otlp` writes is unchanged. (#216)
- **`--backend ladybug` refuses a lone surrogate instead of ending in a traceback.** LadybugDB
  cannot store one (JSON `"\ud800"`), and `query`, `explain` and `export-review-candidates`
  ended with exit 1, which `query` also returns for no match. They now exit 2 and name the step
  or trace and the field, also when one artifact of a directory holds it. Values stored as JSON,
  such as a step's evidence, can hold one and are still read.
  `LadybugStore.from_trace` raises `ValueError`. The memory backend reads such an artifact as
  before. (#215)

## 0.11.0 - 2026-12-25

### Changed

- **`ingest-otlp` and `analyze` read Claude Code's own spans.** A span with one of the names
  Claude Code documents for its trace export (`claude_code.interaction`,
  `claude_code.llm_request`, `claude_code.tool`, `claude_code.tool.blocked_on_user`,
  `claude_code.tool.execution`), a `span.type` attribute sent as text and equal to that name
  without `claude_code.`, and no `openinference.span.kind` used to be a `CHAIN` step with
  `kind` in `unknown_fields`, named by its span name, with none of the tokens or cost Claude
  Code sends. It is now read by that convention: the interaction is an `AGENT` step, a request
  an `LLM` step, the tool call and its permission wait `CHAIN` steps, and the execution span,
  which is where Claude Code records a failed call, the `TOOL` step, named by its `tool_name`
  attribute. A request's `gen_ai.usage.input_tokens` and `gen_ai.usage.output_tokens` are its
  prompt and completion tokens, their sum its total when both are readable, and its `cost_usd`
  its cost in USD. On a real export of a run whose first Bash call failed, 0.10.0 printed
  `10 steps · 0 tool · 1 error`, `✗ claude_code.tool.execution (CHAIN, step 4)` and
  `tokens=unavailable · cost=unavailable`, and `query tool-failure` found nothing (exit 1).
  The same export now reads `10 steps · 2 tool · 1 error`, `✗ Bash (TOOL, step 4)` and
  `tokens=81129 · cost=0.075603599999999996 USD`, and `query tool-failure` finds that call.

  The convention is read the way `openinference.span.kind` is: which program exported the span
  is not checked. Every other span is read as before, and so is a span that declares an
  OpenInference kind, whatever its value. Tokens and cost are selected separately: a request
  that carries a value under one of the OpenInference token attributes has its tokens read
  from those alone, and one that carries a value under an OpenInference cost attribute or
  `llm.cost.currency` has its cost read from those alone, so `cost_usd` never takes a currency
  from another attribute. Only the selected attributes are looked at: a selected
  `gen_ai.usage.*` count or `cost_usd` that was sent but cannot be read is disclosed under the
  existing `otlp.unreadable_token_count` and `otlp.unreadable_total_cost`, and such a cost
  withholds the run's total. These two counts must be sent as OTLP integers and `cost_usd` as an OTLP
  number: numeric text under another value type, a boolean or an integer outside 64 bits is
  unreadable. A tool step whose `tool_name` is missing, blank or not sent as text has no name
  and lists `name` in `unknown_fields`. Edges, status, span links and the
  schema version an artifact needs are read as before, and 0.10.0 `validate` accepts the
  artifacts. Phoenix exports are read as before.

  Before you upgrade:

  - **Ingest both sides again before comparing.** An export ingested by this version gives
    another artifact, and another `artifact_digest`, than the same export ingested by 0.10.0.
    Measured with one side from each, on the export above: no `check` rule fails; of the
    twelve, eight pass with the new artifact as the current run and two the other way round. `failures-not-increased`, `pattern-not-increased:tool-failure`,
    `pattern-not-increased:error` and `topology-unchanged` answer `INSUFFICIENT_EVIDENCE` in
    both directions; the other presets' rules pass with the new artifact as the current run
    and, `timeout` aside, are insufficient the other way round; `topology-unchanged:shape`
    passes. `diff` reports the renamed execution steps (`--structure` does not), and
    `analyze --baseline` reports the run's ten steps as missing on one side and new on the
    other, with one more `tool-failure` match.
  - **A CI gate can answer differently on the same exports.** `check` on two raw exports now
    decides rules it could not decide before. On two real exports,
    `pattern-not-increased:tool-failure` for a run with a failed call against a run without one
    went from `INSUFFICIENT_EVIDENCE` (exit 3) to `FAIL` (exit 1), and for the failed run against
    itself from exit 3 to `PASS` (exit 0). `summarize tool-failure` on such a run goes from no
    match (exit 1) to a group (exit 0), and `export-incident-memo` names the failed step
    `step_5_tool` instead of `step_5_chain` and lists the `tool-failure` pattern.
  - **`export-review-candidates tool-failure` can now refuse such a run.** A failed Claude Code
    tool call matches the preset, so a run that gave the empty report (exit 0) is refused
    (exit 2, nothing written): with `has no run_id` when the trace carries no
    `syncmill.run_id`; with one, a named tool that is not server-qualified, such as `Bash`,
    with `without a server-qualified tool_key`, and an unnamed one with
    `an unnamed or non-TOOL endpoint`. With a run ID and a `server::tool` name that meet the
    candidate schema, that `tool_name` is the candidate's `tool_key`. A run without a failed tool call still gives the
    empty report, unless the command refuses its inputs, as `--strict` now can (#204, below).
  - **A tool step's name is the `tool_name` attribute, not the span name.** The artifact
    stores it as sent, also under `--redact-errors`, and `inspect`, `explain`, `query` and
    `diff` print it unredacted. For an MCP tool it holds the server name
    (`mcp__<server>__<tool>`). A `safe-v1` report keeps a name of up to 200 ASCII letters, digits and
    `_.:/#@-` as it is, which covers an ordinary MCP tool name, and replaces any other by an
    alias, so check tool names before sharing one. The `ingest-otlp --redact-errors` help, README, SECURITY and `docs/USAGE_KO.md` said
    names are recorded as given and now say this.
  - **The Collector example keeps none of this.** The allowlist in
    `examples/otel-collector-phoenix-tracegraph.yaml` drops `span.type`, `tool_name`, the token
    counts and `cost_usd`, and clears status messages, so Claude Code spans sent through it are
    read as before.

- **`summarize` and `export-review-candidates` name a directory artifact left out as the
  `--out` file** (#204). When a `*.json` file in a directory input is the `--out` file under
  another name in another directory (a hardlink), it is left out of the run, as in 0.10.0, but
  now with a stderr warning naming it: `⚠ left out 1 file(s) that are the --out file under
  another name (a hardlink): a.json`. In 0.10.0 it was left out silently, also under
  `--strict`, so the report covered fewer traces than the directory held. In 0.9.1 it was
  loaded. `--strict` now refuses it, exit 2, after any skipped-file refusal and before
  anything is written. The warning is printed even when the command then fails on another
  input. One case hides it: an `--out` that is also named on the command line before the
  directory, because the command stops there.

  A file is reported only when it has more than one name on disk (a link count of 2 or more)
  and the scanned name is in another directory than `--out`. Directories are compared, never
  names. So the `--out` file's own entry stays silently left out however it is reached: by its
  path, through a symlink, through a symlinked directory, or by a spelling the filesystem
  treats as the same name (on macOS, case and Unicode normalization). For the same reason, a
  hardlink under another name in the `--out` file's own directory is still left out silently.
  A file with a single name is never reported, whatever path reaches it, such as a symlink to
  a descriptor path like `/dev/fd/3`.

### Fixed

- **`ingest --sqlite` refuses msgpack values nested more than 1024 containers or 128 extensions
  deep, down from 2048 and 256** (GHSA-p537-6gx2-cw8p). ormsgpack 1.13 uses more C stack per level than the 1.12.2 the
  old limits were measured with: on 1.13.1 a crafted value just inside them needed up to 1.5 MiB,
  so reading it on a 1 MiB thread could still kill the process, which 0.10.0 said it would not.
  On an 8 MiB stack, the usual size for the CLI's main thread on macOS and Linux, such values
  decoded. A value between the old and new limits is now refused with `checkpoint history cannot
  be decoded (msgpack nesting too deep)` (exit 2). That includes legitimate state: LangGraph
  writes each nested dataclass or frozenset as an extension of its own, so a checkpoint holding
  129 of them inside one another no longer ingests. A value without extensions that decoded
  before still does: ormsgpack's own limit is lower than 1024.
  The limits also apply to `ingest_snapshot`, which raises `ValueError`. As before, a saver you
  pass to `LangGraphCheckpointAdapter` yourself is not checked.
- **`ingest --sqlite` measures checkpoint metadata in the rows the saver reads** (#207). The
  saver parses metadata with its own `json`, so its depth was checked beforehand by a separate
  query. When `checkpoints` is a view or a virtual table that returns a different value on each
  read, that query could see a shallow value and the saver a too-deep one: Python 3.12 then
  reported `cannot be decoded (RecursionError)` and 3.14 parsed it and read the thread (exit 0).
  The separate query is gone; each metadata value is measured in the row the saver fetches,
  before the saver parses it, and refused as `checkpoint history cannot be decoded (JSON
  nesting too deep)` on every interpreter. A thread holding a too-deep metadata value and a
  too-deep msgpack value now reports whichever the saver reads first, newest checkpoint first;
  before, the metadata one was always reported. A deadline that passes while an empty thread
  is listed is still reported as `SQLite snapshot deadline exceeded`.

- **`ingest --sqlite` measures JSON checkpoint bodies and writes where the saver decodes them**
  (#203). Their depth was checked beforehand with SQL that selected writes by the requested
  thread id, while the saver reads each checkpoint's writes by the thread id stored with it.
  When the `checkpoints` thread column compares case-insensitively and the stored id differs
  in case from the requested one, a too-deep JSON write went unchecked, and the saver's own
  `json` decided: Python 3.12 and 3.13 reported `cannot be decoded (RecursionError)` for one too
  deep for that parser (10,001 levels; 9,001 were parsed), and a write that parsed, as any did on
  3.14, ended in no checkpoints for that thread (exit 2 either way). Bodies and writes
  are now measured in the serializer, as msgpack values already are, and refused as
  `checkpoint history cannot be decoded (JSON nesting too deep)` on every interpreter.
  Checkpoint metadata, which the saver parses outside the serializer, is covered by #207
  above. A thread holding both a too-deep msgpack value and a too-deep JSON body or write
  now reports whichever the saver decodes first; before, a JSON one that the SQL check had selected was always reported.
  A too-deep write that only that check selected, because its ids differ in case from the
  checkpoint's, no longer refuses the thread: the saver never reads it.

## 0.10.0 - 2026-11-14

### Changed

- **A LangGraph trace read without `--graph` now says that a stopped run may go undetected**
  (#195). Tasks scheduled at the newest root checkpoint that recorded nothing are listed only
  when `ingest --graph` names the compiled graph. Such tasks come from stops like the recursion
  limit, a killed process, or an `interrupt_before`/`interrupt_after` breakpoint. Without a
  graph, such a run can look like a finished one: a root-graph recursion-limit stop and an
  `interrupt_before` stop both gave the same trace status and the same `analyze` warnings as
  the finished run. Now:
  - `ingest` without `--graph` prints a `note:` to stderr naming `--graph`.
  - `analyze` adds one warning after the existing LangGraph warning, for each of the current
    run and the baseline whose trace records no schedule graph.

  The artifact bytes do not change, and the report schema version is unchanged. Only the
  report's `warnings` list gains those entries.

### Fixed

- **A crafted checkpoint database can no longer crash `ingest --sqlite`** (GHSA-8hc3-mf6m-fh5r).
  LangGraph's checkpoint serializer unpacks each msgpack extension payload with a new
  `ormsgpack` call, and ormsgpack's limit of 1022 nested levels applies per call. So extensions
  stacked inside each other could nest until the C stack overflowed and killed the process
  with no Python exception and no error message. On an 8 MiB stack, 85 extensions each holding
  1000 nested lists did this on Python 3.12 and 3.13 (SIGSEGV), and 170 did on 3.14 (SIGABRT).
  `ingest --sqlite` and `ingest_snapshot` now walk each msgpack value the saver decodes, at the
  point it decodes it, so the walk covers exactly the values read, whatever rows the saver's
  queries select. A value with more than 2048 nested containers on one path (counted across
  extension payloads, map keys included) or more than 256 nested extensions is refused with
  `checkpoint history cannot be decoded (msgpack nesting too deep)`, exit 2. A long walk is
  charged to the snapshot deadline.

  Some values that decoded before are now refused: anything past either limit, e.g. 10
  extensions each holding 1000 nested lists. A value without extensions that ormsgpack can
  decode is never refused, since ormsgpack stops it at 1022 levels. At the limits, every shape
  we measured decoded on a 1 MiB stack on Python 3.12, 3.13 and 3.14 (Linux; macOS was measured
  at its default stacks). A saver you pass to `LangGraphCheckpointAdapter` yourself is not
  scanned. JSON values keep their limit and their `JSON nesting too deep` message, and are
  checked first.

- **`ingest_snapshot` refuses a `timeout` it cannot use with `ValueError`** (#192, #194).
  In 0.9.1 the library function did not check `timeout`. A NaN was accepted and the read
  never expired, `True` was taken as one second, a string or `None` raised `TypeError`, and an
  int too large for a float, such as `10**400`, raised `OverflowError`. Each of these now
  raises `ValueError("SQLite snapshot deadline exceeded")`, which a caller catching
  `ValueError` sees. `float("inf")` is still accepted and means no deadline, and a finite int
  or float is still accepted, though the deadline it sets now bounds more of the read (#192,
  below). The CLI never passes `timeout`, so only library callers were affected.

- **An output path that is the file stdin reads from is refused** (#193). Commands already
  refuse an output that is one of their input paths, but two ways of naming stdin slipped past
  that check, and the input was replaced with exit 0:
  - An input given as `-` has no path. This affected `analyze`, `check`, `ingest-otlp` and
    `ingest-phoenix`, e.g. `tracegraph analyze - --json-out input.json < input.json`.
  - A descriptor path such as `/dev/stdin` or `/dev/fd/0`. This affected those four commands
    and also `export-incident-memo`, `summarize` and `export-review-candidates`. On macOS that
    path's `stat()` reports a virtual device, so `samefile` never matched the redirected file.

  Each input is now also compared by the device and inode of the file its descriptor reaches,
  and for `-` by the file stdin is redirected from. This also catches a hardlink or a symlink
  to the input. The command exits 2 with the usual "must not overwrite" error and leaves the
  input unchanged. A pipe or a terminal has no file to compare, so piped input behaves as
  before.

- **Output paths and a few library inputs give clean errors** (#192).
  - A path whose name is too long for the filesystem made a command exit 1 with a traceback,
    whether it was an output path or an artifact given to `query`, `summarize` or
    `export-review-candidates` (measured on Python 3.12 and 3.13). On 3.12 so did a symlink
    loop given as an output path, or as an input to a command that also writes one: `analyze`
    with `--json-out` (the input or its `--baseline`), `export-incident-memo`,
    `ingest --sqlite`, and `summarize` or `export-review-candidates` with `--out`. All of these
    are now usage errors, exit 2, and nothing is written. On 3.13 and later a looping output
    path does not raise: the output replaces the dangling link, as in 0.9.1. `validate` given a name that is too long
    now reports the file as `INVALID` (exit 1, as for any invalid file) instead of a traceback.
  - On Python 3.12, a directory input holding a `*.json` symlink loop made `summarize` and
    `export-review-candidates` with an `--out` exit 1 with a traceback. The file is now skipped
    with a warning like any other unreadable file (`--strict` refuses it, exit 2), as 3.13
    already did.
  - `summarize` and `export-review-candidates` refuse an `--out` that is a hardlink to an
    artifact named on the command line, exit 2. In 0.9.1 the report replaced that name. The
    input file itself was left as it was, because the output is written to a new file and
    renamed over the link. Found inside a directory input instead, such an artifact is now
    left out of the run, as a directory already left out the `--out` file itself by path,
    and the command goes on with the other artifacts.
  - `ingest_snapshot` accepts a `str` source (0.9.1 raised `AttributeError`). On Python 3.12 a
    source that is a symlink loop raises `OSError` (`ELOOP`) instead of `RuntimeError`. Its
    deadline now also bounds the adapter's own queries, and is checked once more after they
    return; in 0.9.1 it covered only the snapshot copy and the JSON scan. The `timeout` checks
    have their own entry above.
  - `build_incident_memo` refuses an `artifact_digest` that is not a `str` with `ValueError`
    (0.9.1 raised `TypeError`).
  - Faster on large inputs, with the same output: OTLP and Phoenix parents chosen among many
    executions of one graph node are found by binary search instead of a scan of every
    candidate, and LangGraph task names on a checkpoint with a wide `Send` fan-out are
    resolved once per checkpoint instead of once per task. Normalizing and validating a trace,
    `check` with several pattern rules, and motif summaries also do less repeated work.

## 0.9.1 - 2026-11-04

### Fixed

- **A LangGraph failure stored as an allowed constructor call this machine cannot run is no
  longer dropped** (#184). The checkpoint serializer stores some objects as a call to rebuild
  them, such as a `pathlib.WindowsPath` written on Windows; read on macOS or Linux, that call
  raises. langgraph-checkpoint before 4.3.0 read such a value in the error channel as `None`,
  so the failing step came out `ok`, the trace `ok`, with no capture gap. The new
  `langgraph-checkpoint>=4.3.0` floor (below) means the serializer returns the call's stored
  argument instead: the step is recorded as an error whose message is that argument's text
  (`['C:\\', 'data', 'failed-input.csv']` for the path above).

  Only that case changed. An error value that fails to decode any other way can still read
  as `None` and be dropped — measured on langgraph-checkpoint 4.3.1 for a `WindowsPath` in an
  older `json`-format checkpoint — and so can a stored argument that is itself empty or
  otherwise falsey. Where the error is recorded, nothing in the artifact says the value could
  not be rebuilt. These are tracked in #188.

### Dependencies

- `langgraph-checkpoint` now requires `>=4.3.0` (was `>=4.1`), for the fix above, and
  `langgraph-checkpoint-sqlite` requires `>=3.1.2` (was `>=3.1.1`), the first release with the
  fix for GHSA-6hmw-9432-67qq, where store namespace labels containing `.` reached other
  namespaces. Tracegraph never uses the store. 3.1.2 itself requires `langgraph-checkpoint>=4.3.0`.
  The install range is narrower: an environment that pins `langgraph-checkpoint==4.1.1` or
  `==4.2.0` resolves with 0.9.0 and not with this release.

## 0.9.0 - 2026-10-24

### Changed

- **JSON nested more than 9000 levels deep is refused on every Python version** (#167). Whether
  deep input was refused depended on the interpreter: 3.12 and 3.13's `json` refuse at about
  10,000 levels less the C frames already on the stack (9,984 through the CLI), while 3.14's
  parses far deeper, so 3.14 accepted input that 3.12 refused. `input_validation.MAX_JSON_DEPTH`
  (9000) is now checked on the text before it is parsed, wherever tracegraph parses JSON:
  artifacts, OTLP JSON and JSONL, Phoenix exports and `px` output. It counts the text rather
  than the parsed value, so a deep value that a later duplicate key overwrites still counts, and
  brackets inside strings do not. `ingest --sqlite` checks each checkpoint's metadata, each
  checkpoint body stored as JSON, and each JSON write the saver reads in the same way, before
  decoding, and refuses with `checkpoint history cannot be decoded (JSON nesting too deep)`. The
  scan counts against the snapshot `timeout`. The message for text input is unchanged,
  `JSON nesting too deep`. On 3.12 and 3.13 this newly refuses nesting from 9001 levels up to
  their own limit; on 3.14 it refuses everything above 9000. Objects already decoded by the
  caller (`artifact.from_obj`, the adapter constructors, a caller-supplied checkpoint saver) are
  not checked (#168). The scan adds about 2.4 s to `ingest-otlp` on a 120 MB input dense with
  brackets and quotes (3.5 s before); the artifact is byte-identical.
- **The Phoenix + SyncMill E2E runs against Phoenix server 20.24.0** (#129), pinned by its index
  digest in `contracts/phoenix-runtime.json`; it was 18.0.0. The body-free evidence (diagnosis
  `tool-retry-failure@v2`, the diff, one review candidate and the board import) is the same under
  both servers once run-specific ids and timings are masked. The Phoenix CLI pin stays 1.18.8.
- **CI runs the suite on Python 3.13 and 3.14** (#128), which `requires-python = ">=3.12"` already
  allowed, and the package now lists both classifiers. A new `full suite (Python 3.13|3.14)` job
  runs the `[cypher]` suite on each; the existing jobs and their names are unchanged and stay on
  3.12. Both versions failed before: a test docstring with a lone-surrogate escape does not compile
  on 3.13 and later, and Python 3.14's `json` parses nesting that earlier versions refuse with
  `RecursionError`; the explicit nesting cap above makes every version refuse the same input.
- **`analyze` and `export-incident-memo` show recorded task markers** (#127). A run paused by
  `interrupt()` or stopped by the recursion limit has trace status `ok` unless a step failed,
  because the status reports whether a recorded step failed; `inspect` marked the recorded ones
  (a recursion stop has a marker only when ingest is given the graph), but `analyze` and the
  memo said nothing. When a trace records any, `analyze` adds the warning `<label>: recorded
  task markers: 1 interrupted · 1 scheduled · 1 undecided interrupt; trace status reports
  whether a recorded step failed, not whether the run completed.` (non-zero parts only, for the
  current trace and the baseline), and the memo adds a `Recorded Task Markers` line after Trace
  Status. `undecided interrupt` counts the `langgraph.undecided_interrupt` capture gap. The
  markers are records, not completion: see README. This change leaves the artifact, its schema
  version, the trace status and the report schema as they were, and adds nothing to a report or
  memo of a trace without markers.
- **`ReviewCandidateReport` and `ReviewCandidate` drop fields they do not know** (#126). Both
  kept them, so reading a review-candidate document that carried, say, a `prompt` or `error_msg`
  and writing it back with `dumps` passed the text through. They now discard unknown fields at
  both levels, as the SyncMill and Toolgraph readers do, and a `ValidationError` from either model
  no longer prints the rejected input; `errors()` still includes it unless called with
  `include_input=False`. From the same artifacts, `export-review-candidates` writes the same
  output; re-ingesting a source can change the artifact, and with it each candidate's
  `artifact_digest`. The contract schema stays at version 1 and still allows additional fields.
  When `build_report` builds a candidate that fails model validation, it still raises
  `ValidationError`, now titled with that candidate's trace, since the rejected value is no
  longer shown.
- **A LangGraph subgraph return is recorded on its edge** (#150). When the parent graph continues
  after a subgraph, LangGraph declares the checkpoint that launched the subgraph as the
  continuation's parent, and ingest links the continuation to a subgraph checkpoint instead. That
  edge used to say `checkpoint_parent`, like a parent LangGraph declared. It now has origin
  `checkpoint_subgraph_return`. `analyze` still counts it as explicit ancestry and the derived
  tree ranks it as a declared checkpoint parent, so the new origin by itself changes neither
  classification nor the tree (the return-edge entries under Fixed can);
  the memo prints the new origin, and `summarize` groups it apart from a declared checkpoint
  parent.
- **Artifact schema 9.** An artifact with a `checkpoint_subgraph_return` edge declares
  `schema_version` 9, so 0.8.0 and earlier refuse it by version instead of failing on the new
  origin value. An artifact written by 0.8.0 keeps its version and bytes when it is loaded and
  saved again, and its return edges still say `checkpoint_parent`; a schema 1 artifact is still
  migrated when it is loaded.
  This entry changes nothing else in a fresh ingest; the OTLP and LangGraph entries in this release
  can.
- **`explain` and `query --explain` describe fan-in as "more than one recorded cause" for every
  lossy chain** (#143). A trace without a heuristic-parent disclosure used to print "multiple real
  causes … trust this raw chain, not the tree", and `query --explain` said the lossy step was "in
  this match" although it can be an ancestor outside the match. Both now print the wording that
  traces with `otlp.graph_parent_by_timing` or `otlp.graph_parent_fallback` have printed since
  0.8.0, because a recorded cause may have been reconstructed by the adapter without a mark. The
  heuristic-parent caveat itself is unchanged and still appears only for those traces.
- **A loop parent chosen by start order is recorded on its edge, and `analyze` no longer treats
  it as declared ancestry** (#142). When several spans carry the `graph.node.id` a span names as
  its `graph.node.parent_id`, OTLP and Phoenix ingest take the nearest preceding one by start
  time or start number. That edge used to say `graph_parent`, like a parent with one candidate,
  so a failing loop run that happened to be picked made the child's failure "propagated" instead
  of primary. The edge now has origin `graph_parent_heuristic`: `analyze` splits primary and
  propagated failures only through declared origins, the edge still appears among a finding's
  causal steps and edges with that origin, the memo writes it "preceded by (graph parent, chosen
  heuristically)", and `summarize` groups it apart from a declared graph parent. The derived tree
  is unchanged (the origin ranks as a graph parent does). When the span also links to the parent
  that was picked, the link declares the edge: it stays `graph_parent` and is not counted under
  `otlp.graph_parent_by_timing`, so a trace whose every timed choice is linked no longer carries
  that code, and loses its heuristic-parent warnings unless it also has
  `otlp.graph_parent_fallback`. The `otlp.graph_parent_by_timing` gap is otherwise recorded as
  before.
- **Artifact schema 8.** An artifact with a `graph_parent_heuristic` edge declares
  `schema_version` 8, or 9 if it also has a `checkpoint_subgraph_return` edge, so 0.8.0 and
  earlier refuse it by version instead of failing on the new origin value. As far as this change
  goes, every other artifact keeps the version it had, and its bytes too, except a fresh ingest
  whose timed choices are all linked, which drops that gap as above. Artifacts written by
  earlier releases are read as before: their timed edges say `graph_parent`, so `analyze`
  classifies them as it did, and the memo keeps qualifying every graph parent in a trace with
  `otlp.graph_parent_by_timing`.

### Fixed

- **`--backend ladybug` no longer hangs on gap patterns or slows down on long ones** (#176,
  #173). `LadybugStore` ran every pattern the Cypher compiler accepts as one native query. A
  bounded gap compiles to a variable-length relationship, and LadybugDB enumerates every causal
  path within it, exponentially many once steps have several causes: `query
  tool-retry-failure-near --backend ladybug` (`gap=(2, 30)`) gave no result within 120 s on a
  200-step trace with two causes per step, where the default backend takes 0.02 s. A large
  result could also end in `RuntimeError: Buffer manager exception`. Planning cost also grows
  with the predicate count: 17.5 s for 32 predicates on a one-step trace, and a `RuntimeError`
  at 1000. `LadybugStore` now runs a pattern as Cypher only if it has no gap after its first
  predicate and at most six predicates (`MAX_NATIVE_PREDICATES`); every other pattern runs on
  the pure-Python matcher, with the same matches, and `fell_back_to_python` is set.
  `compile_to_cypher` is unchanged and still compiles bounded gaps.
  - `query tool-retry-failure-near --backend ladybug` now prints the fallback note on stderr.
    It used to run as Cypher without one. The other presets behave as before: the strict ones
    run as Cypher, and the two with an unbounded gap already fell back.
  - The note now reads `LadybugDB does not run patterns with a gap or more than 6 predicates;
    ran the pure-Python matcher over the raw causal graph — the results are the same.` It
    said `pattern not Cypher-compilable (unbounded gap)`.
- **A `PathPattern` of about 1000 or more predicates no longer fails with `RecursionError`**
  (#170). The pure-Python matcher behind `find_matches`, `iter_matches` and `search` recursed
  once per predicate; it now walks the predicates with an explicit stack. Matches and the order
  `iter_matches` yields them in are unchanged. CLI `query` and `analyze` run short presets and
  were not affected. `LadybugStore` runs long patterns on the same matcher (#173).
- **Deeply nested input no longer crashes ingestion with `RecursionError`** (#168). An entry point
  that reads a document now reports a `RecursionError` raised while reading it as the
  `ValueError` it promises, so the CLI exits with a usage error (2) instead of a traceback.
  - The entry points are `artifact.from_obj`, `OTLPSpanAdapter.from_documents`, `.discover` and
    `.ingest`, `PhoenixExportAdapter(document)` and `.ingest`, and
    `LangGraphCheckpointAdapter.discover` and `.ingest`, which `ingest --sqlite` runs.
  - Messages: `artifact cannot be read: recursion limit exceeded`, `trace document cannot be
    read: recursion limit exceeded` (OTLP and Phoenix), and `checkpoint history cannot be read:
    recursion limit exceeded`. They name the limit, not a cause, because a caller-supplied saver,
    graph or object can recurse on its own.
  - Reached from the CLI: `ingest --sqlite` on a crafted checkpoint body that decodes to a value
    nested past the recursion limit, which then crashed while the error channel value was
    formatted. The limit is about 10,000 levels on 3.12 and 3.13 and about 70,000 on 3.14,
    where it is the C stack.
  - Reached from the library: documents the caller decoded, which the #167 text cap does not see,
    with a deep `exception.message`, a deep `schema_version` (formatted into the refusal),
    a deep error channel or pending-write value, or a schedule graph whose `get_state` returns a
    deep config.
  - Decoded documents still have no explicit depth cap: within the recursion limit they are read
    as before. The analysis functions are outside this guarantee.
- **A copy written after an edit inside a LangGraph subgraph no longer returns through the edit**
  (#158). 0.8.0 returned a `__copy__` of a checkpoint that applied a subgraph's output through
  the invocation's last subgraph checkpoint when that checkpoint preceded the copy, so an edit
  made in between, which the copied checkpoint never saw, could become its cause, with any error
  that edit wrote. A copy now returns through that checkpoint only when every earlier return
  recorded from the same launcher into the same subgraph namespace went through it too, or none
  was recorded. Otherwise nothing records which result it holds: it keeps its declared parent
  without that return, and ingest records the new gap `langgraph.ambiguous_subgraph_return` (one
  per return left out), which makes `check`'s multi-step path rules and `topology-unchanged`
  insufficient evidence; the failure count rule is unaffected, since a copy records no new error.
  The rule applies only to copies: loop checkpoints, which run the subgraph on from its latest
  checkpoint, and `update_state` checkpoints, which apply the caller's values or the launcher's
  stored output, are not withheld, though the other LangGraph entries here change how they
  return. The gap needs no newer schema by itself, but a history that records it also has return
  edges, so its artifact declares schema 9, which 0.8.0 and earlier refuse.
- **A later run of a LangGraph persistent subgraph is in its continuation's ancestry** (#154). A
  subgraph compiled with `checkpointer=True` keeps one checkpoint namespace across the parent's
  runs, so a later run's input checkpoint declares the previous run's last checkpoint as its
  parent. Ingest treated that run as part of the first one: the parent graph's continuation was
  linked straight to the checkpoint that launched the subgraph, and the later run was missing
  from its ancestry. A subgraph checkpoint whose `metadata.parents` names a launcher the
  namespace has not had yet now begins a new run, which gets that launcher as a second
  `checkpoint_parent` (an error the launcher held is not counted as inherited), and the
  continuation returns through the run's own checkpoints with origin
  `checkpoint_subgraph_return`. This also covers a loop calling the subgraph again, a resume
  after a root `update_state`, and time travel into a subgraph checkpoint. One case is still
  missed: a run finished by editing a subgraph checkpoint after a root `update_state` records
  the original launcher, so the continuation, which declares the root edit, is not linked
  through the run. A persistent subgraph inside a plain subgraph has a namespace without the
  enclosing call's task id (`mid|inner`); it is now linked to that call's checkpoint, which
  launched it, instead of the root's, so the enclosing subgraph's continuation returns through
  it, on the first run too. A replay or edit of a persistent subgraph's launcher is judged by
  `versions_seen` as for other subgraphs (#155). Re-ingesting such a history adds these edges. A
  caller's edit of an earlier run's checkpoint still joins the run in progress, since LangGraph
  resumes from the namespace's latest checkpoint.
- **LangGraph time travel from a subgraph's launching checkpoint no longer gains the subgraph**
  (#155). An `update_state` of the checkpoint that launched a subgraph as another node, or the
  fork a replay from it writes, holds the state from before the subgraph ran, but ingest linked
  it to the subgraph's last checkpoint. Such a checkpoint now returns through the subgraph only
  if its `versions_seen` shows it applied the subgraph node's task, as an
  `update_state(..., as_node=END)` applying the finished subgraph's output or a copy of the
  continuation does; otherwise it keeps its declared parent. An `update_state` there that writes
  the error channel is therefore recorded as introducing the error even when the subgraph had
  failed. Such a checkpoint has no return edge, so it does not by itself make an artifact
  declare schema 9. `Send`-launched invocations, and nodes whose task id the adapter cannot
  recompute (a plain-channel trigger, some barrier configurations), skip this check; the
  return-checkpoint choice in the #150 entry below still applies to them.
- **A later edit of a subgraph checkpoint no longer rewrites an earlier return** (#150). The
  return used to go through the subgraph invocation's last checkpoint overall, so an
  `update_state` of one of its checkpoints after the run made the original continuation lose
  the subgraph from its ancestry on the next ingest. A continuation that returns through the
  subgraph under the rules in the entries above now returns through the last subgraph checkpoint
  written before it, which is also what LangGraph resumes from after an interrupted subgraph is
  edited.

## 0.8.0 - 2026-10-20

### Changed

- **`analyze` and the incident memo say when a causal parent was chosen heuristically** (#138).
  Ingest records `otlp.graph_parent_by_timing` (a loop parent taken by start time or, since #136,
  by start number) or `otlp.graph_parent_fallback` (a declared graph parent not honored, so the
  span parent is used) in the artifact, and `check` and `summarize` read those codes, but
  `analyze` and `export-incident-memo` did not, so a report or memo built from the artifact did
  not say that a parent may have been chosen heuristically, and the memo wrote a graph parent
  taken by start order as "caused by". `analyze` now adds a warning for each side that
  carries either code, and the memo adds a fidelity disclosure. The record does not say which
  edge was chosen that way, so in a trace with `otlp.graph_parent_by_timing` the memo writes every
  `graph_parent` edge in its causal ancestry graph as "preceded by (graph parent, possibly chosen heuristically)" instead of
  "caused by"; checkpoint parents and span links keep "caused by". Reports and memos of traces
  without these codes are unchanged.

- **`explain`, `query --explain` and `inspect` say when a causal parent was chosen heuristically**
  (#140). They read the same two codes: `inspect` prints the caveat `analyze` uses under its
  tree, and `explain` and `query --explain` under every chain with at least one cause (a root
  step has no parent to qualify). In such a trace their fan-in note no longer says "multiple real
  causes" or "trust this raw chain, not the tree"; it says the single-parent tree drops some
  recorded causes and the raw chain lists every recorded ancestor, and the `query --explain` note
  says "in this chain" rather than "in this match", since the step with several causes can be an
  ancestor outside the match. Output for traces without these codes is unchanged. `analyze` still
  classifies failures through a `graph_parent` edge as it did.

- **A Phoenix loop parent is chosen by start numbers whose unit is unknown again** (#136). Since
  0.7.0 a Phoenix time given as a number below 10^17 is reported as unavailable, and with it the
  only evidence for choosing among several spans that carry the `graph.node.id` a span names as
  its `graph.node.parent_id`. The span then fell back to its `parent_id`, or the export was
  refused without one. Now, when that span and every candidate start at such a number, the
  nearest preceding candidate by those numbers is taken. 0.6.1 also chose by them, read as
  nanoseconds, but it dropped a float's fraction first, so with fractional seconds (`a` at
  1783987200.25, `b` at 1783987200.75, the span at 1783987200.5) it took `b` where this release
  takes `a`. The times themselves stay unavailable. The choice is counted under the existing
  `otlp.graph_parent_by_timing` gap with its own warning line, which says it assumes the export
  gives every time in one unit; `check` treats it as a heuristic edge, as it does a choice by
  readable time. Exports with ISO or nanosecond times are read as before, and so is a set of
  candidates where any one has a readable time, no start, or no number below the floor. The
  0.7.0 example (spans `a` and `b` at 1783987200 and 1783987201, `c` at 1783987202 with no
  `parent_id`) is accepted again with `b` as `c`'s parent. Where 0.7.0 fell back to the span's
  `parent_id`, the parent taken now can differ, and so can what follows from it. Each case below
  is a separate export built from that example, adding only what it names:
  - The export can be refused if the new choice closes a causal cycle. Add a root span `r` at
    1783987199 and give `c` the `parent_id` `r` and `b` the `parent_id` `c`: 0.7.0 kept `r` as
    `c`'s parent and exited 0; this release takes `b`, so `ingest-phoenix` and `analyze` exit 2
    and `phoenix diagnose` exits 1 (0.6.1 refused that export too).
  - `analyze` can classify failures differently, because the edge is now a `graph_parent`, which
    it reads as explicit ancestry (#142). Give `c` the `parent_id` `b` and let `b` and `c` fail:
    0.7.0 reported both as primary failures; this release reports `b` as primary and `c` as
    propagated.
  - Step numbers can change. Add spans `x`, `y` (`parent_id` `x`) and `z` with no start time,
    and give `b` the `parent_id` `y` and `c` the `parent_id` `z`: 0.7.0 numbered `c` 3 and `b` 5;
    this release numbers `b` 4 and `c` 5.

  Ties are still broken with these spans at time 0, so step order can also differ from 0.6.1.

## 0.7.0 - 2026-10-20

### Added

- **`--redact-errors` on `ingest-otlp` and `ingest`** (#125) leaves error messages out of the
  artifact. The OTLP and LangGraph adapters record the producer's error text by default
  (`status.message` and exception events; the error channel's value and a raised exception's
  `repr`), and `inspect` and `explain` print it; until now only Phoenix ingestion could drop it.
  With the flag a failed step keeps its `error` status and lists `error_msg` in
  `unknown_fields`, and nothing else in the artifact changes. A rule that reads the message
  therefore treats it as unknown, not absent: `check --rule pattern-not-increased:timeout` reports
  `INSUFFICIENT_EVIDENCE` for a redacted current run, and against a redacted baseline it can still
  pass but not fail. Names are still recorded as given. The default is unchanged. In Python,
  `LangGraphCheckpointAdapter` and `ingest_snapshot` take `include_error_messages=False`, as
  `OTLPSpanAdapter` already did.

### Changed

- **`phoenix diagnose` exits 1, not 2, when `px` is unavailable or its answer cannot be used**
  (#122). That covers a `px` that is missing or cannot run, fails, times out, prints too much,
  prints output that is not UTF-8 or not valid JSON, reports no recognizable version or one
  older than the supported floor, or returns an export tracegraph cannot read, and a project
  with no traces. The command now
  prints `FAIL <reason>` on stderr, as `phoenix doctor` does, instead of the usage banner.
  `diagnose` used 2 for these, the same code as an invalid invocation, so a wrapper could not
  tell "called wrong" from "Phoenix is not reachable". Some exports 0.6.1 accepted are now refused
  as unreadable, so `diagnose` goes from 0 to 1 on them; see the Phoenix time fix below. 2 still
  means invalid arguments or output paths, such as `--limit 0`, two outputs naming the same file,
  or a destination that cannot be written. `doctor` is unchanged.

### Fixed

- **A Phoenix time given as a number too small to be epoch nanoseconds is no longer read as one**
  (#124). The Phoenix adapter took every numeric `start_time` / `end_time` as nanoseconds, so a
  time in seconds, milliseconds or microseconds became a moment near 1970, with its sub-unit
  digits truncated and no warning: a 500 ms span given in float seconds was recorded at
  `1970-01-01T00:00:01.783987+00:00` with a duration of 0.0. A number is now read as nanoseconds
  only from 10^17 (1973-03-03T09:46:40Z) up. Below that, seconds, milliseconds and microseconds
  for any date before the year 5138 cannot be told apart, so the time is reported as unavailable
  and disclosed as `otlp.unreadable_timestamp`, the code an unreadable time already uses, which
  0.6.x readers know. That applies to numbers, digit strings, and strings `int()` reads with a
  sign, surrounding whitespace or underscores. ISO strings are read as before, including compact
  forms such as `20260714_123456`, and so are nanosecond values. Phoenix's own `trace get` export
  uses ISO strings, so artifacts change only for exports that carried such numbers.

  For an export that carries such numbers, the step sequence, the parent chosen among several
  spans sharing a `graph.node.id`, and whether the export is accepted at all can also differ from
  0.6.1, which read the numbers as nanoseconds and ordered spans by them. For example, take spans
  `a` and `b` with `graph.node.id` `loop`, starting at 1783987200 and 1783987201, and a span `c`
  starting at 1783987202 with `graph.node.parent_id` `loop` and no `parent_id`. 0.6.1 took `b` as
  `c`'s parent and exited 0; now `ingest-phoenix` and `analyze` exit 2 and `phoenix diagnose`
  exits 1.

## 0.6.1 - 2026-10-20

### Dependencies

- `langgraph-checkpoint-sqlite` now requires `>=3.1.1` (was `>=2`), the first release with the
  fix for GHSA-47pj-3jcm-6whg, where store namespace prefixes could match across segment
  boundaries. Tracegraph reads checkpoints through `SqliteSaver` and never uses the store; the
  floor keeps an install from resolving a flagged version. The source, commands and JSON
  contracts are the same as 0.6.0, but the install range is narrower: an environment that pins
  `langgraph-checkpoint-sqlite==3.1.0` resolves with 0.6.0 and not with 0.6.1.

## 0.6.0 - 2026-10-20

### Added

- **`tracegraph summarize <preset> <artifacts...>`** (#60) groups a preset's matches across an
  artifact batch by observed shape, so an operator can pick the recurring failure shape to look at
  first. A group's signature (`motif-signature/v1`) is the matched steps' kind, status, source and
  safe-v1 name, the `CAUSED_BY` origins between them, and the trace's source kind, causal
  fidelity, link setting and whether it discloses heuristically chosen edges (per trace, not per
  edge). It has no ids, error text or artifact file paths; an identifier-shaped name that looks
  like a path is kept, as in `analyze` reports. Each group reports its match count and trace count
  separately, plus up to three representatives (artifact digest and step ids). Only matches
  confirmed by `check`'s rule are grouped; the rest are counted as unconfirmed. Fields that are
  not known are kept as unknown. A coverage section always reports skipped artifacts, traces that
  may hide a match, disclosed capture gaps, traces with no capture record and unconfirmed matches.
  `--out` writes the `tracegraph.motif-summary` schema-v1 JSON with the same input protection as
  `export-review-candidates`. Only strictly adjacent presets are accepted; the three gap presets
  exit 2. Memory holds one trace and one entry per group, never the matches. A 160-wide retry fan
  (25,600 matches) adds about 27 KiB over a 40-wide one, where collecting the matches adds about
  2 MiB. The issue suggested validating demand first; this is the minimal version.

### Changed

- **`query --limit` no longer holds every match of the trace it is reading** (#79). Each
  trace's matches were collected and sorted in full before the cap was applied, so one trace
  with millions of matches took about 1 GiB at `--limit 1`. The matchers now produce matches
  one at a time and `query` keeps only those still under the cap. The footer's total stays
  exact, so every match is still counted. Measured on macOS/arm64 at `--limit 1` with
  synthetic traces: a 2500-step chain of failing `x` agents (`repeated-agent-failure`, 3.1M
  matches), and 1500 tools feeding one `retry:x` step that feeds 1500 failing tools
  (`tool-retry-failure` and `tool-retry-failure-near`, 2.25M matches each):

  | trace, preset | memory backend | `--backend ladybug` |
  | --- | --- | --- |
  | chain, `repeated-agent-failure` | 976 → 70 MiB, 5.5 → 2.8 s | 1226 → 308 MiB (Python fallback) |
  | fan, `tool-retry-failure` | 1097 → 74 MiB, 2.8 → 1.6 s | 1753 → 757 MiB (Cypher) |
  | fan, `tool-retry-failure-near` | 927 → 74 MiB, 3.2 → 2.1 s | 1470 → 613 MiB (Cypher) |

  The Cypher rows stay high because LadybugDB buffers the full result set; an empty store
  already takes about 300 MiB. The matches selected, their order, the footer total, exit codes
  and error precedence are unchanged, and `find_matches` returns the same list for every caller.
  Time still grows with the match
  count. A mode that stops early and reports no total was considered and not built.
  `LadybugStore` gains `first_matches(pattern, n)`; `tracegraph.analysis.patterns` gains
  `iter_matches` and `first_matches`.

### Fixed

- **Boundaries that promise `ValueError` no longer leak an error from describing the one they
  caught** (#109). Naming a caught exception runs caller code: `str(exc)` calls its `__str__`,
  and a metaclass can make the type's `__name__` a property. When that raised, its error
  escaped instead: from LangGraph ingest when the saver's listing or a supplied `schedule_graph`
  fails, and from `--graph` when the module fails to import. The validated copy that
  `artifact.dumps()` and `analyze()` use since #82 and #93 (both in this release) named its
  caught exception the same way and is hardened too. These now describe the exception through
  one internal guard (`tracegraph._errors`) that falls back to fixed text, and uses only a name or
  message that is a plain `str`.
  Ordinary exceptions are described exactly as before. `artifact.from_obj()` on a schema-v1
  payload also refuses, as `ValueError`, an edge sequence that raises `SystemExit` or another
  `BaseException` (the current schema already did for `SystemExit`), or whose type check
  raises; `KeyboardInterrupt` still propagates.

- **`--graph` loads a module file whose path is not valid UTF-8** (#110). On POSIX such a path
  arrives surrogate-escaped, and naming the module from its strict UTF-8 encoding refused it:
  `ingest --graph` exited 2 with a `UnicodeEncodeError` for a file it could import. Such a path
  is now named from its file-system bytes, under its own prefix so it cannot take another
  file's name. Every path that loaded before keeps its module name.

- **Cost totals and their baseline delta are exact** (#111). They were computed at `Decimal`'s
  default precision of 28 significant digits and rounded without a note, while the total was
  still reported as complete: a cost of `0.12345678901234567890123456789` was totalled as
  `0.1234567890123456789012345679`, and `10000000000000000000000000000` plus `0.01` as
  `10000000000000000000000000000`. They are now computed at a precision of 160, which is exact
  for any sum of costs within the 64-character bound up to about 10^32 steps. Past that, the total
  (or only the delta) is withheld with a note instead of rounded. Ordinary costs report the same
  digits as before (`1.00 + 1.00` is still `2.00`).

- **A cost too long to write out is no longer summed or stored** (#100). A few characters of
  exponent stand for a number of any size. A model-valid `total_cost` of `"1e1000000"` made
  `analyze` fail with `decimal.Overflow`, an `ArithmeticError` rather than the promised
  `ValueError`, with or without a baseline; `"9e999999"` did not overflow but wrote a
  million-digit total into the report. OTLP ingest wrote such a value out in full, so a 10-byte
  attribute `"1e99999999"` became a 100,000,000-character `total_cost` in the artifact. A cost is
  now read only if, written out in full, it is at most 64 characters (`model.MAX_COST_CHARS`),
  checked from its digits and exponent without writing it out (`model.cost_is_bounded(Decimal)`).
  `analyze` withholds the total
  with its own note, as for an unreadable cost; OTLP ingest treats a longer cost as unreadable,
  so the total and component costs are disclosed as `otlp.unreadable_total_cost` and
  `otlp.unreadable_component_cost` as before, and a readable alias is still used. Artifacts are
  not refused at load. The bound is on each cost read, not on the total: summed exactly (#111),
  two 64-character costs can make a 127-character total, and a million of them 133.

- **A lone surrogate in a producer string no longer ends a command in a traceback** (#101). JSON
  can carry one (`"\ud800"`), and the artifact loads and validates, but strict UTF-8 refused it
  in several places: `analyze` (and `check` and the new `summarize`, which share the helper)
  hashing a name into its `redacted:` alias; `ingest-otlp` without `--out` hashing the trace id
  into the default file
  name; `export-incident-memo` hashing the run id; `inspect`, `explain` and `query` writing the
  name to the terminal; and LangGraph ingest hashing a routing channel into a candidate task id.
  The three hashes now encode with `surrogatepass`, so every other string hashes to the same
  alias, file name and digest as before. The LangGraph candidate is skipped, because LangGraph
  could not have produced a task id from it. The CLI escapes what its output streams cannot
  encode instead of failing.

- **CLI output prints an emoji code in a producer string as written** (#102). The CLI's Rich
  consoles kept emoji substitution on, and escaping markup does not turn it off, so a step named
  `:ok:` printed as 🆗 in `query`, `inspect`, `explain` and `analyze` while the artifact and the
  JSON reports held `:ok:`. Both consoles now have it off, so the new `summarize` prints the same
  way. No text the CLI prints itself used an emoji code.

- **`artifact.from_obj()` on a schema-v1 payload raises only `ValueError`** (#103). When reading
  a caller-supplied lazy edge sequence failed, the migration formatted the exception into its
  message, so an exception whose `__str__` raises escaped as that error instead. The message no
  longer formats the exception at all (its type's name can run caller code too, through a
  metaclass); the original stays on the chain as `__cause__`. `loads()` and the CLI parse JSON
  into lists, so neither could reach this.

- **`analyze()`, `check.evaluate()` and `build_incident_memo()` raise only `ValueError` on a
  trace the model refuses** (#93). On a trace changed in place after it was built they raised a
  raw `TypeError` or `AttributeError` (`seq = "zero"`, `steps = None`, `trace = None`, a step
  `kind = "bogus"`, an integer `error_msg`), mostly from analysis code past their structural
  check, and the memo rendered a step `status = "maybe"` without complaint. Each now analyzes the
  copy the model validates, the same one `artifact.dumps()` and the writers use, so a value the
  model coerces (`"0"` for a `seq`) is analyzed as it would be read and the caller's trace is
  left unchanged. `analyze()` and the memo still accept structurally sound but non-canonical
  traces; `check.evaluate()` still requires the canonical form. The validated copy does not change
  the report for a valid trace; cost totals change separately in this release (#100, #111). That
  copy is now made from a Python-mode dump: the JSON-mode dump
  turned a NaN in `trace.run_id` or `trace.links_preserved` into `null`, which validated, so
  `dumps()` and both writers erased the value instead of refusing it. It no longer depends on
  the warnings filter either: under `-W error` a coercible value used to be refused through
  pydantic's serializer warning. Cost on a 6000-step chain, best of 7, measured in PR #95 against
  its parent `2eaa403` (which already had #82): `analyze()` 0.25–0.27 s
  → 0.30–0.32 s, with a baseline 0.57–0.58 s → 0.69–0.70 s, `check.evaluate()` 0.65–0.67 s →
  0.78–0.79 s, `build_incident_memo()` 0.016 s → 0.044 s.

- **`artifact.dumps()` raises only `ValueError`** (#82). A trace changed in place after it was
  built (pydantic does not revalidate on attribute assignment) could make it raise a raw
  `TypeError` (`seq = "zero"`, `steps = None`, `edges = None`) or write a field the readers
  reject (`status = "maybe"`, an integer `step_id`). `dumps()` now serializes a copy the model
  has validated, as the writers already did, and raises `ValueError` for anything the model
  refuses or cannot serialize: pydantic's `ValidationError` for a mistyped field, a
  serialization error (also a `ValueError`) for a value it cannot dump at all, such as
  `trace = None`. A value the model coerces (`"0"` for a `seq`) is written as it would be read.
  A lazy sequence that fails while being serialized, through `dumps()` or either writer, is now
  reported as a `ValueError` too, instead of whatever it raised. `dumps()` still checks fields,
  not structure: a dangling edge or a stale trace status is written. Checking structure there
  would refuse the structurally sound but non-canonical traces that `analyze()` digests, such as
  one with a stale trace status (`analyze()` itself refuses a dangling edge). Unknown-field flags
  without a capture record now reach a `dumps()`
  caller as `ValidationError`, as they already did for the writers. A valid trace is
  serialized byte for byte as before. Cost on a 6000-step chain, measured in PR #94 (its helper
  was changed again by #93): `dumps()` 0.15 s → 0.20 s;
  `analyze()` digests the current trace through it, a baseline comparison and `check` digest
  both.

- **An error already in the parent graph is no longer recorded again around a subgraph** (#85).
  A LangGraph checkpoint is an error where the error channel holds one and none of the
  checkpoints it was built from did, but the check read only a checkpoint's causal parents, and
  three shapes hid the earlier error from it. A subgraph's `__start__` was compared only with
  the subgraph's input checkpoint, which holds its values as pending writes. A persistent
  subgraph (`checkpointer=True`) entered again was compared with its previous invocation, not
  with the outer checkpoint that launched it. And the parent-graph checkpoint after a subgraph
  was compared only with the subgraph's exit, so a subgraph whose state has no error channel, or
  that cleared its own copy, made the outer error look new. One failure was recorded two or more
  times: three with nested subgraphs, or when the subgraph cleared its copy. The check now also
  reads each checkpoint's declared parents, and for a `__start__`, its input checkpoint's
  declared parent and its launch parent (`metadata.parents`). A former duplicate written by a
  node that rewrote the still-set channel is disclosed as `langgraph.rewritten_error_channel`
  instead, with its stderr line, as for any such write since #47; `check` reads that gap as
  before.

- **A fork copy is no longer a second failure.** `update_state(..., as_node="__copy__")`
  copies a checkpoint and runs no node, but it is linked to the copied checkpoint's parent, so
  copying the checkpoint where an error first appeared (in the root graph, or a subgraph's
  `__start__`) recorded that error again. A fork now never records an error.

  For both: steps, edges, names and kinds are unchanged; what changes is which steps are errors
  (with their `error_msg`) and the disclosure above. An error first written inside a subgraph, a
  `Send` payload error below a clean state, and an error a caller's `update_state` writes are
  recorded as before. Artifacts change only for histories that held such a duplicate. The
  schema stays v7, and the committed fixtures are byte-identical. One shape still records the
  error twice: a fork copy of a subgraph's *input* checkpoint, then resumed (#90).

### Known limitations

- Resuming after a fork copy of a subgraph's input checkpoint
  (`update_state(..., as_node="__copy__")` on it) records an error again at the subgraph's next
  start: one the parent graph held (#90) or one a `Send` payload carried (#96). Four ways of
  recognizing such a copy were tried. Three classified the fork by its content: an unread
  `__start__` value, a `__start__` version absent from `versions_seen`, and pending writes from
  LangGraph's `__start__` task. The fourth matched it to an input checkpoint with identical
  `channel_values`, `channel_versions` and `versions_seen`, and compared its run with the
  original's. Each hid a genuine failure on a plain `Pregel` graph, so none shipped. A
  `Pregel` input's first step can run a user node, and a no-op `update_state(...,
  as_node="__input__")` can write an input identical to a loop checkpoint.

## 0.5.0 - 2026-10-18

### Added

- **Dropped OTLP span links are disclosed** (#49). A link the OTLP importer could not record as a
  cause was skipped silently, while the header still read `causal_fidelity=declared_dag` and
  `links_preserved=true`. Each kind now prints one stderr line with its count and becomes a
  capture gap: `otlp.unresolved_span_link` (names this trace but no span in the export,
  possibly a partial export), `otlp.unscoped_span_link` (names no trace, missing or empty `traceId`; it may
  refer to a span of this trace, so it is no longer treated as foreign) and
  `otlp.foreign_trace_link` (names another trace). `check` treats the first two as gaps that may
  have left a step out (one-sided for the count rules, insufficient for topology) and the third
  as having no effect. The schema stays v7. Only artifacts ingested from exports with such links
  change, and with them the digests of reports made from them; every committed fixture resolves
  all its links. An artifact holding none of these codes reads and checks as before.
- **`--strict` for `query` and `export-review-candidates`** (#50). A `*.json` file in a directory
  that is not a valid artifact is skipped with a warning, so a truncated artifact holding the
  failure let a "pattern must not appear" gate pass with exit 1 ("no matches"), and let
  `export-review-candidates` write a report without it. With `--strict`, any skipped directory
  file fails the command with exit 2 (`--strict: N discovered file(s) could not be loaded as
  tracegraph artifacts`) after the usual skip warning, and no report is written. An explicitly named bad
  file still fails first, as before; `--strict` is checked before "no valid artifacts" and
  duplicate trace ids. Without the flag nothing changes, and with it and no strays the output
  is byte-identical.
- **`tracegraph check`, an explicit regression verdict** (#59): one current run, one baseline the
  caller names, and rules the caller names (`failures-not-increased`,
  `pattern-not-increased:<preset>`, `topology-unchanged[:shape]`; no default set). Exits 0 PASS,
  1 FAIL, 3 INSUFFICIENT_EVIDENCE, 2 invalid input (no report written). Rules compare counts
  per step `(kind, name)`; unknown evidence the selected rule depends on — an `unset` status, a
  substituted value or missing name on a step it could count, a capture gap that may have
  left a step out of the artifact — blocks PASS on the current side and
  FAIL on the baseline side instead of counting as zero (a step-omitting gap on either side makes
  the topology rule insufficient, since it compares trees, not counts). Pairs from different
  sources, or with either artifact lacking capture provenance (written before artifact v7),
  are insufficient for every rule, and pairs read with different causal settings for the
  rules that read causal structure. New contract `tracegraph.check` v1
  (`contracts/check-report.schema.json`), bound to both canonical artifact digests and each
  rule's id, version and parameters. `diff`, `query` and `analyze` keep their exit codes.
- **Capture provenance, artifact schema version 7** (groundwork for #59): every ingest now
  records in the artifact what the adapter could not observe, so a later comparison can tell
  "recorded, nothing disclosed" from "not recorded". `trace.capture.gaps` keeps one fixed code and count
  per ingest disclosure (the stderr text is unchanged and stays out of the artifact; the code
  carries no checkpoint id, task id or producer value), and `capture` is present with an empty
  list when the read raised no disclosure; values substituted on one step are recorded
  separately. `steps[].unknown_fields` names values an adapter substituted:
  `kind` and `name` (a span without a recognized OpenInference kind or a usable name, including
  Phoenix names dropped as non-identifiers; an unattributed LangGraph task; and every LangGraph
  checkpoint step except the input checkpoint and the loop step that applies it, named or not,
  because a checkpoint does not record its writer and its name is inferred from the parent's
  routing) and `error_msg` (OTLP's `"error"` fallback, withheld messages, LangGraph's
  unserialized-exception label). Task, interrupt and scheduled steps named from LangGraph's own
  task ids are not flagged. Two OTLP parent resolutions that were silent are now recorded too: a `graph.node.parent_id` resolved by start time among
  several spans, and one not honored in favour of `parentSpanId`; each also prints a new stderr
  warning. Every newly ingested artifact declares 7 and 0.4.x refuses it by name; an artifact
  written by an earlier release re-serializes exactly as the previous release wrote it (v2–v6
  byte for byte, v1 migrated to v2 as before) and never gains provenance. Newly ingested
  artifacts therefore have new digests, as do analysis reports and incident memos built from
  them; report and memo shapes, other CLI output and exit codes are unchanged.
- **`analyze` reads OTLP span exports directly** (#57): a JSON or Collector JSONL export
  (`resourceSpans`) is diagnosed in memory with the same adapter settings as `ingest-otlp`, so
  the report is byte-identical to analysing the ingested artifact; `--trace` selects one trace of
  a multi-trace export and `--baseline` accepts an OTLP export too. Inputs are routed by shape
  before any adapter runs (`schema_version` → artifact, `resourceSpans` → OTLP, `spans` or a
  root `traces`/`data` list → Phoenix); record validity stays the adapter's call, so the direct
  path accepts and rejects what the explicit ingest commands do. A payload carrying both OTLP
  and Phoenix records exits 2: a single object names the ingest command that reads each format,
  and a list, JSONL or Phoenix envelope says to extract one format's records first. An unknown
  shape exits 2 listing the supported ones instead of failing as a Phoenix export.
  `ingest-otlp --file -` reads stdin, and stdin now goes through the same
  `TRACEGRAPH_MAX_ARTIFACT_BYTES` ceiling as files for `analyze`, `ingest-otlp` and
  `ingest-phoenix` (the stdin half of #53; the `px` output half is the "Phoenix `px` output is bounded" entry below);
  `ingest-phoenix` reads its input with the Phoenix adapter only (its accepted inputs are
  unchanged). Next investigation steps after a direct OTLP
  diagnosis print an `ingest-otlp` save template. No file is written without `--json-out`;
  analysis JSON schemas, exit codes and privacy boundaries are unchanged.
- **Guided investigation after `analyze` and `phoenix diagnose`** (#58): displayed failure
  candidates include full step IDs, with POSIX-quoted `explain` commands for existing artifacts
  or explicitly labelled save/replay templates for exports, stdin, and unsaved Phoenix traces.
  Evidence IDs, paths and commands preserve literal emoji-like tokens and are not forcibly
  line-wrapped; consumed pipe inputs and descriptor aliases (`/dev/stdin`, `/dev/fd/N`,
  `/proc/<pid>/fd/N`, or a symlink to one, including regular-file stdin redirects; a symlink
  to a directory descriptor is not detected) require replay. Nonprinting arguments are shown as
  escaped data instead of copyable commands. Hidden
  candidates show the required `--limit`; report paths are acknowledged only after successful
  writes, without duplicate report-path notices. Existing edge-origin/fidelity warnings and
  missing-telemetry disclosures continue to distinguish evidence from causal claims; this
  change adds navigation, not new causal inference. Analysis JSON schemas, exit codes, and
  artifact privacy boundaries are unchanged.
- **`ingest --graph` reports LangGraph tasks that were scheduled but recorded nothing.**
  Given the compiled graph (`path/to/file.py:attr` or `pkg.module:attr`), LangGraph's
  `get_state` lists the tasks it schedules at the thread's newest root checkpoint, and each one
  with no write there becomes an `unset` step with the new source value `scheduled`, linked by
  `CAUSED_BY` to that checkpoint: the recursion limit, a killed process, a static breakpoint,
  one step per `Send` packet. Finished, failed and paused tasks are still read from the
  checkpoint's writes, so these steps never duplicate `task` or `interrupt` steps. The result
  is LangGraph's answer for the supplied graph; the trace header records its structural
  fingerprint as `schedule_graph`, also when nothing is scheduled. An unapplied
  `Command(goto=...)` input and `Send` packets to a node the graph lacks are disclosed at
  ingest. `--graph` imports the module and runs the graph's state callbacks while reading,
  but no node. `inspect` marks such a step `◌ scheduled` and adds `· N scheduled` to the
  summary.
- **Artifact schema version 6**, stamped by content: an artifact read with `--graph` (it has
  `schedule_graph`, or a `scheduled` step) declares 6, and 0.4.x refuses it by name. The header
  field is omitted, not written as `null`. (A fresh ingest by this release declares 7 for its
  capture record, which outranks 6.)
- **A hands-on getting-started notebook in Korean**, `examples/getting_started_ko.ipynb`, for
  first-time users working from a repository checkout. It runs the example agent and the
  offline commands other than `check` and `export-review-candidates`, interprets each output, and works through two applied scenarios:
  checking a change against a baseline, and aggregating failures across many runs from
  `analyze --json-out` reports. Its outputs are committed, and `tests/test_notebooks.py`
  executes it so its commands and exit codes cannot drift from the CLI. `nbclient` and
  `ipykernel` join the development dependencies. Nothing ships in the wheel or sdist, and no
  artifact or report contract changes.

### Changed

- **`artifact.save()` and `artifact.save_atomic()` refuse a trace the readers would reject**
  (#67). Pydantic does not revalidate on attribute assignment, so a `NormalizedTrace` changed in
  place could be written in a form tracegraph's own readers refuse: `save()` wrote a mistyped
  `status`, and both wrote a `CAUSED_BY` edge to a missing step (which `artifact.load` accepted
  and only `validate` / `analyze` rejected), a trace status that disagrees with its steps, a
  wrong `projection_lossy` flag, or a missing `TREE_PARENT`. Both writers now round-trip the
  model and run `validate_normalized`, the check the stores and `validate` apply on load
  (legacy projections included), before touching the destination, and raise `ValueError`
  (pydantic's `ValidationError` is one), leaving an existing file untouched. A mistyped `seq` used to escape
  every writer as a raw `TypeError`; it is now a `ValidationError` too. A valid trace is written
  byte for byte as before, from the validated copy, so a value the model coerces (`"0"` for a
  `seq`) is written as it would be read. Cost on a 6000-step chain: `save()` 0.16 s → 0.29 s,
  `save_atomic()` 0.19 s → 0.30 s; `ingest` already validated before saving, so it now checks
  twice. Because the model now checks first, a capture-provenance
  violation reaches a writer's caller as pydantic's `ValidationError` rather than the
  `check_provenance` message (`artifact.dumps()` still raises the latter). `artifact.dumps()`
  stays a serializer without the model and structure checks (its `TypeError` on a mistyped
  `seq` is #82).
- `inspect` marks a step paused by `interrupt()` as `⏸ interrupted`, in yellow rather than
  the green used for finished steps, and the summary line gains `· N interrupted` when there
  is one. The output for every trace with neither interrupted nor scheduled steps is unchanged.

### Fixed

- **A LangGraph node writing the error channel while it is still set is disclosed** (#47). A
  checkpoint is an error only where the error channel is set and every causal parent's is
  empty, so a node failing again before the key was cleared stayed `ok`, silently, and the
  retry presets could not match. The rule is unchanged: a checkpoint does not record which
  node raised, and both a value-change rule and the issue's version rule were measured to
  invent failures (a node returning the whole state, a reducer that grows the value, a
  handler rewording the error). Instead, a node-written checkpoint whose error channel was
  written again while set (its `channel_versions` entry moved, or without versions its value
  changed) counts toward a stderr disclosure and the capture gap
  `langgraph.rewritten_error_channel`. `check` reads it for the count rules (one-sided on that
  side) and for success-dependent patterns such as `gate-failure-after-success` (insufficient
  on either side), not for topology. Input, `__start__`, update and fork-copy checkpoints, and
  parents in another namespace (a subgraph's entry or exit), are not compared, so propagation
  and a caller's input disclose nothing; a propagated error recorded again at a subgraph's
  `__start__` is pre-existing and filed as #85. Measured on LangGraph 1.2.2 and 1.2.15 with
  InMemorySaver and SqliteSaver. Artifacts change only for histories with such writes; the
  committed fixture has none. Schema stays v7.
- **`analyze --trace` and `--baseline-trace` no longer ignore the selector on an artifact**
  (#64). An artifact holds one trace, and a selector naming a different one was accepted: the
  command exited 0 with a report on the artifact's trace, not the one requested. It now exits 2
  with `Invalid value for --trace: <input> holds trace '<id>', not '<selector>'` (or
  `--baseline-trace`) and writes no report, as `check` already did and as a missing trace in an
  OTLP or Phoenix export does. A selector naming the artifact's own trace is still accepted, and
  the report is byte-identical to the one without it.
- **`ingest-phoenix --trace` no longer ignores the selector on a Phoenix-sourced artifact** (#69).
  Re-ingesting such an artifact with a selector naming another trace exited 0 and re-saved the
  artifact's own trace. It now exits 2 with the same message as `analyze` and writes nothing, to
  `--out` or to the default path. A matching selector re-saves the artifact byte for byte, as
  before. An artifact from any other source keeps its existing error, `--file must contain a
  Phoenix CLI trace export`.
- **`phoenix doctor` and `phoenix diagnose` no longer crash when `px` cannot be run** (#56). A
  `px` on PATH without the exec bit, a directory named `px`, or a file the OS cannot execute
  raised `PermissionError` or `OSError` with a traceback. They now report that `px` failed with
  an OS error, naming the operating system's text for the error number and never the exception
  message: `doctor` prints `FAIL` and exits 1, `diagnose` exits 2, as for their other `px`
  failures. When the OS refused to launch `px`, the message adds a hint to check that `px` on
  PATH is an executable file.
- **Phoenix `px` output is bounded** (#53, the half #63 left open). `phoenix doctor` and
  `phoenix diagnose` held all of `px`'s stdout and stderr in memory with only a time limit. Stdout
  now goes to an unlinked temporary file held to the same `TRACEGRAPH_MAX_ARTIFACT_BYTES` ceiling
  as file and stdin input (default 256 MiB, `0` disables it). `px` is killed and reaped once the
  file passes the limit, and the command reports `... output exceeded the N-byte limit` without
  echoing the output: doctor `FAIL` exit 1, diagnose exit 2. Stderr is discarded; it was never
  shown. Two smaller changes come with it. Output that is not UTF-8 is now reported as such:
  before, `doctor` printed the codec error and `diagnose` crashed with a traceback. And a
  descendant of `px` that keeps stdout open no longer holds the call until the timeout, and
  the capture stops at the size sampled once `px` has exited, read by position on POSIX so a
  descendant's later writes cannot overwrite it. Such descendants are not
  stopped: `px` is trusted like any installed executable. Timeout, nonzero-exit and
  launch-error messages are unchanged.
- **`SECURITY.md` now states the `ingest --graph` trust boundary** (#55). It said tracegraph
  "does not execute graphs" and called a checkpoint database the one input that can run code,
  but `--graph` imports the module you name, running its top-level code, and then runs the
  graph's state callbacks while reading. A new section says what runs (no node does), that
  checkpoint payloads stay under the empty serializer allowlist while the named code itself is
  unsandboxed, and that the graph is never inferred. A table at the top separates JSON parsing,
  hardened checkpoint deserialization and explicitly supplied graph code. The same file no
  longer says piped stdin is read without a size cap: since direct OTLP analysis (#63), `-` goes
  through the same `TRACEGRAPH_MAX_ARTIFACT_BYTES` ceiling as a named file. Documentation only.
- **`query` no longer keeps every trace and every match in memory** (part of #54). It loaded
  and validated all artifacts, matched them all, and only then sliced the result to `--limit`,
  so `--limit 1` over 200 artifacts of 2000 steps (248 MB on disk) peaked at 1374 MiB. It now
  loads, validates and matches one artifact after another, keeps only the matches it prints
  (and, with `--explain`, the traces they belong to), and builds labels only for those. With
  `--limit`, peak memory grows with the number of artifacts only by a small per-file record:
  70 MiB for the same query. Without `--limit` it holds the matches it prints: 105 MiB. Output, exit codes and error precedence are
  unchanged: every input is still validated, a later file's load error or a duplicate
  trace_id still wins over a matching failure, and the footer's total stays exact. Matches past
  `--limit` are counted but no longer labelled, so a labelling fault there (an internal bug:
  labels look up step ids the matcher just returned) would no longer surface. One trace
  with very many matches still enumerates them all (3.1M matches: 971 MiB, down from 986 MiB
  but 5.4 s instead of 17 s); bounding that needs a decision about the `--limit` total and is
  tracked as #79. An interrupt or `MemoryError` now surfaces at the artifact being read,
  after the skip warnings collected so far, rather than after every file has loaded.
- **`repeated-agent-failure` no longer takes quadratic time when no names can match** (#52).
  The unbounded two-step matcher it shares with `tool-repeat-failure-heuristic`, and which
  `analyze` runs on every trace, walked and sorted every failing endpoint's whole causal
  history before checking the name back-reference: a 2000-step chain of failing agents with distinct names
  took 1.3s for zero matches, 4x per doubling. It now skips an endpoint no earlier candidate
  can pair with and walks back only as far as the earliest one (2000 steps: 0.001s; a chain
  whose only repeats are disjoint adjacent pairs is linear too). The longest-path pass also stopped rescanning a
  high-fan-out cause once per endpoint. Matches, their order and every report are unchanged.

## 0.4.0 - 2026-10-14

### Added

- **LangGraph tasks paused by `interrupt()` are reported.** A task whose only write on the
  thread's newest root checkpoint is `__interrupt__` — it paused and the history holds no
  resume and no result — becomes an `unset` step with the new source value `interrupt`,
  linked by `CAUSED_BY` to that checkpoint and named by the same task-id reconstruction as
  failed tasks. The step describes the recorded history, not whether LangGraph would resume
  the task now. An interrupt recorded beside a resume or an error and no result is ambiguous
  in the checkpoint (under LangGraph 1.2.2 a resumed task that wrote nothing looks exactly
  like one paused twice; 1.2.15 marks it finished), so it is disclosed at ingest instead. Trace `status` is unchanged: a pause is not an error.
- **Artifact schema version 5**, stamped by content: only an artifact carrying an
  `interrupt` step declares it, so every other artifact serializes byte for byte as before.
  0.3.1 and earlier refuse a version 5 artifact by name; this build reads versions 1 to 5,
  and still rejects an envelope that declares less than its content needs.

### Known limitations

- Tasks scheduled but never started — the recursion limit, a killed process, an
  `interrupt_before`/`interrupt_after` breakpoint — leave no write and are still not
  reported. Telling them apart from finished work needs the compiled graph.
- An interrupt inside a subgraph is reported as the subgraph's node at the root, not as the
  node inside the subgraph that paused.

## 0.3.1 - 2026-10-13

### Fixed

- **An unreadable cost no longer understates the run's total.** The importers dropped a
  `llm.cost.total` that was not a finite non-negative decimal (`"abc"`, `-1`, a boolean), so
  `analyze` summed the remaining costs and printed a total that was knowably too low, with no
  warning. The documented rule that a single unparseable cost withholds the whole total only
  applied to artifacts built by hand. An unreadable total cost is now stored as the fixed
  marker `"unreadable"`, never the producer's value, and the report withholds `total_cost`
  and its delta with the existing note.
- Token counts, prompt and completion costs, cost currencies and Phoenix evaluation scores
  that cannot be read were dropped without a trace. They are still reported as unavailable,
  and `ingest-otlp`, `ingest-phoenix`, `analyze` and `phoenix diagnose` now say so on stderr,
  naming the kind of value and how many spans (for scores, evaluations) carried it, never
  the value itself. A boolean score still reads as `1.0` or `0.0`, as before.
- An OTLP `intValue` sent as a fractional JSON number was truncated before validation:
  `1.5` became `1` and `-0.5` became `0`, so an invalid token count looked valid. It is now
  validated as sent.
- **A checkpoint history LangGraph could not have written is a usage error, not a
  traceback or a different trace.** About half of 64 one-field mutations of a real history
  (a non-object `metadata` or `channel_values`, a numeric `checkpoint_ns`, a boolean `v`, an
  unhashable parent checkpoint id, ...) crashed `ingest` with a traceback, and several were
  read silently as something else: a malformed parent config or `metadata.parents` dropped
  the declared parent and made the checkpoint a root, and `metadata.step` of `true` or `1.5`
  was read as step 1. Each checkpoint is now checked against the types LangGraph declares
  for the fields tracegraph reads, strictly, and rejected with a message naming the field.
  A config `checkpoint_id` that disagrees with the checkpoint's own id is rejected too.
- A checkpoint row the saver cannot decode (an unknown serialization type, metadata nested
  past the recursion limit, a non-string metadata column) crashed `ingest` and `discover`
  with a traceback, except that `discover` reported an unknown serialization type as "does
  not support listing all threads". Both now report the history as undecodable.
- Pending writes that are not a `(task id, channel, value)` triple were skipped without a
  word, and any 3-character string was unpacked as one (`"abc"` became task `a`). They are
  still ignored, but `ingest` now says how many on stderr, since one could have carried a
  task failure.

### Compatibility notes for imports

- An artifact imported from a span with an unreadable total cost now carries
  `"total_cost": "unreadable"` instead of no cost, and its reports withhold the run's
  total cost. No schema change: 0.3.0 reads such an artifact and withholds the same way.
- Because `intValue` is no longer truncated, `llm.cost.total = {"intValue": 1.5}` is stored as
  `"1.5"` instead of `"1"`, and a `toolgraph.graph_generation` of `{"intValue": 1.5}` is
  rejected like any other invalid generation instead of being read as `1`.
- The committed Phoenix fixture carries an unreadable `llm.cost.prompt`; reading it now prints
  one stderr disclosure. Every committed fixture's artifact, report, memo, candidate file and
  CLI stdout is unchanged.
- LangGraph histories that `ingest` used to accept with a malformed field listed above are
  now refused. Histories written by LangGraph's own savers are unaffected: the checks cover
  only fields tracegraph reads (`counters_since_delta_snapshot`, which savers return as
  lists although it is declared as tuples, is not checked), a missing `updated_channels`
  and a legacy `pending_sends` are accepted, and an unknown `metadata.source` string still
  reads as a loop. The committed LangGraph fixture is byte-identical.

## 0.3.0 - 2026-10-13

### Fixed

- An artifact whose content was not canonical (for example a stored trace status that
  disagreed with its steps) was stamped `schema_version` 4 even when it carried no edge
  origins. Version 4 is now stamped only when the file's TREE_PARENT edges are the
  origin-priority projection of its causal edges and that differs from the temporal one; the
  rest of the trace does not affect the stamp. **Digest impact:** canonical artifacts are
  unchanged, but re-serializing a non-canonical trace (one `validate` rejects) whose tree is
  not the origin-priority one, such as a trace with its derived edges missing, now writes
  version 2 or 3 instead of 4. Any digest computed from that re-serialization changes,
  including the `artifact_digest` that `analyze` reports for such a trace.
- Loading now rejects an envelope that understates its content: a `schema_version` 2 file
  holding an origin-priority projection or derived task steps. Every reader that trusts the
  envelope would have read such a file under the wrong rules, and a re-save rewrote it as a
  different file. An envelope may still overstate what its content needs.
- `schema_version` must be an integer. `true`, `1.0`, `2.0` and `4.0` were accepted because
  they compare equal, and `true` was migrated as a version 1 file.
- Evidence floats (`duration_ms`, evaluation `score`) must be finite, and the writer refuses
  to emit `NaN`/`Infinity`, which are not JSON.
- `--backend ladybug` crashed with a raw traceback on a step `seq` outside the INT64 range
  the backend stores. It now exits with a usage error naming the limit.
- `InMemoryStore.upsert_edges` accepted a `CAUSED_BY`/`TREE_PARENT` edge whose endpoint was
  not a stored step, or a `BELONGS_TO` edge pointing at another trace; the failure surfaced
  later as a `KeyError` from `ancestors`. It now raises `ValueError` and inserts nothing from
  that batch, matching the LadybugDB store. `WROTE`/`READ` channel edges are unchecked as
  before, and node upsert still replaces by ID.
- OTLP and Phoenix imports crashed with a raw traceback on a timestamp of `Infinity`, `NaN`
  or a number beyond the representable date range, on a `spanId`/`parentSpanId` given as a
  list, and on Phoenix `annotations` that were not an array. A timestamp that cannot be read
  — including garbage text, which was silently dropped before — is now reported as
  unavailable and disclosed on stderr by `ingest-otlp`, `ingest-phoenix`, `analyze` and
  `phoenix diagnose`. Malformed ids and annotations are rejected with a usage error.
- An OTLP `status.code` of `true` was read as OK because `true == 1`, and `false` as UNSET
  because `false == 0`; both are now rejected, for OTLP and Phoenix imports alike.
- LangGraph: two derived task steps could receive the same id (checkpoint `A` with task
  `x#task:y`, checkpoint `A#task:x` with task `y`); the second silently replaced the first
  and gained a second cause it never had. The collision is now rejected like a collision
  with a checkpoint.
- LangGraph: a failed task that no candidate node reproduces is still reported unnamed, and
  the read now says so on stderr. An unnamed failure is also what a change in LangGraph's
  task-id algorithm would look like, so it is no longer silent.

- `diff` and `validate` printed producer text through Rich markup: a step named
  `tool[bold]` showed as `tool`, and an invalid edge naming `ghost[red]X[/red]` showed as
  `ghostX`. Both now print the text literally, as `inspect`, `explain` and `query` already
  did. Output paths are printed literally too: an `--out` path containing `[/]` used to
  raise a markup error after the file had been written, so the command exited 1 for work
  it had completed.
- `diff --structure` paired any two leftover subtrees because every label is empty under
  that option, then reported them under an empty path (`only in B under  > : subtree ·`).
  An empty label is no longer treated as evidence of correspondence, and the reported
  subtrees now show step names so they can be found, while the comparison still ignores
  them. The identical/not-identical verdict and exit code are unchanged.
- `explain` and `query --explain` labeled a nameless step by its `source`, which for
  OTLP and Phoenix spans is always `loop` and for LangGraph is checkpoint metadata
  (`input`, `loop`), not what the step was. They now use the step kind, like every other
  view.
- `export-incident-memo` wrote `links_preserved` as `true`/`false`/`null` in its front
  matter but as `True`/`False`/`None` in its summary. Both now use the front-matter form.
- The Phoenix CLI version-floor message is derived from the floor constant instead of
  repeating it.

- `analyze --baseline` published token deltas, and cost deltas, from totals that covered
  only some steps on one side: with tokens on 3 of 3 steps in the baseline and 1 of 3 in
  the current run it reported `-200`, although the silent steps could have used any amount.
  Like the duration delta, these deltas are now withheld with a note unless every step on
  both sides reports the metric. In traces where only model calls carry token counts this
  withholds the token delta. A cost total or delta withheld because steps or runs report
  different or unknown currencies is now disclosed too; before, `analyze` printed
  `cost=unavailable` with no reason.

- Writing an artifact or an analysis report left a hidden temporary file behind when the
  write or fsync failed, because the temporary name was recorded only after writing. All
  four output writers now share one helper that removes it on every failure.

### Compatibility notes for imports

These change what an input that imported successfully before now produces or whether it
imports at all. No committed fixture is affected.

- An OTLP token count given as a boolean (`true`, or `{"intValue": true}`) was stored as `1`;
  it is now unavailable, matching how an unusable cost is already treated. A non-finite
  token count is unavailable too instead of crashing the import. An `intValue` holding a
  boolean is no longer converted to `0`/`1` for any attribute.
- Raw OTLP input could inject evaluation summaries through the private
  `_tracegraph_evaluations` span key, bypassing the length limit the Phoenix importer
  applies. Only the Phoenix importer reads that key now.
- An empty-string `traceId` or `spanId` is rejected. A `parentSpanId` of `0`, `false` or
  `[]` used to be read as "no parent", which made a span with a malformed declared parent a
  root; it is now rejected. A missing, `null` or empty-string `parentSpanId` still marks a
  root span.
- A Phoenix evaluation score too large to represent crashed the import; it is now
  unavailable, like a non-finite score.
- When several spans carry the `graph.node.parent_id` a span declares (a loop), the importer
  picks the nearest execution that started earlier. A span with a missing or unreadable
  start time sorted as time 0 and could win that choice, so a timestamp nobody recorded
  decided a causal edge. Such spans no longer take part: the choice is treated as
  ambiguous, and the span falls back to its declared `parentSpanId`, or the import is
  rejected if it has none.
- The CLA workflow refused every pull request from the maintainer's own commit-author
  account, which is not the account that owns the repository. Both are allowlisted now.
- The release documentation asked for a personal access token with *read* access to pull
  requests. Posting the CLA comment failed with that configuration and succeeded after
  raising it to write; the cause remains unconfirmed, since GitHub documents either Issues
  write or Pull requests write as sufficient. The documentation now asks for write on
  Contents, Issues and Pull requests alike and records the observation rather than
  inferring a rule.
- It also did not say that a Trusted Publisher's "Environment name" is the GitHub
  environment rather than the index, which failed the first 0.2.0 rehearsal.

### Dependencies

- The optional `[cypher]` extra now accepts LadybugDB `>=0.18,<0.22` (was `<0.19`), and the
  lockfile moves to 0.21.2. The full test suite and every fixture's output are unchanged
  on 0.21.2.
- CI now tests against Phoenix CLI 1.18.8 (was 1.8.1). The runtime floor stays 1.0.4: this
  pin is what CI proves, not what tracegraph requires.

### Added

- `tracegraph export-incident-memo <artifact> -o memo.md` writes a Markdown post-mortem
  intended for long-term memory stores. Its output is a strict allowlist: the run id appears
  only as a truncated SHA-256 `run_digest`, steps appear as `step_<n>_<kind>` aliases, and
  no step name, error message, evaluation label or payload is written. Edges that only show
  containment or have no recorded origin are rendered as "preceded by", never "caused by".
  The memo carries the SHA-256 of the exact artifact bytes it was built from.

### Changed

- **Artifact schema version 4.** When a step has several causes, its single TREE_PARENT is
  now chosen by edge origin first — a declared graph or checkpoint parent over span
  containment, over a span link, over an unknown origin — and only then by time. An artifact
  whose tree differs from the purely temporal choice is stamped version 4; every other
  artifact serializes as version 2 or 3, byte for byte as before. **Readers from 0.2.0 and
  older refuse version 4 files** with an explicit unsupported-version error. This build reads
  both projections, and the LadybugDB store re-emits a legacy file unchanged. The derived
  tree feeds `inspect`, `diff`, and `analyze --baseline`, where it decides both the topology
  changes and how steps are matched between the two runs: a step whose tree parent moved
  can now appear as one removed and one added behavior change, and its logical step key
  changes. Raw causal queries (`explain`, `query`) are unaffected.
- Phoenix timestamps without a timezone are now read as UTC rather than in the local
  timezone of the machine running the import. **Digest impact:** artifacts built from such
  exports now hash the same on every machine, and differ from any artifact previously built
  where the local timezone applied a nonzero offset to those timestamps. Timestamps that
  carry a `Z` or an offset are unchanged.
- **Phoenix artifacts no longer carry free-text annotation names or labels.** The Phoenix
  import is documented as body-free and already kept only identifier-shaped span names, but
  annotation names and labels were kept as free text (whitespace-collapsed, cut to 200
  characters), so an evaluator's note such as `user said: my password is hunter2` reached
  the artifact. They now pass the same identifier filter as span names: an evaluation whose
  name fails it is dropped, and a label that fails it becomes `null` while the score is
  kept. **Artifact content change:** a re-import of a Phoenix export with such annotations
  produces different bytes and digests. Identifier-shaped text, which can still be personal
  data such as an e-mail address, is kept.

## 0.2.0 - 2026-09-12

First published release. `0.1.0` was tagged but never uploaded.

### Fixed

- **A LangGraph node that raised an exception was reported as a successful run**
  (`status=ok`, `error_count=0`). LangGraph does not route such a failure through a state
  channel: it records it in the checkpoint's pending writes and writes no further checkpoint,
  so reading channel values alone could not see it and no `--error-channel` value recovered
  it. Each failed task now becomes its own step, hanging off the checkpoint that scheduled it
  rather than marking that checkpoint — which is named after the node that *produced* it, so
  marking it reported the wrong node.
- A task cancelled because a *sibling* failed is no longer counted as a second failure.
  LangGraph records sibling cancellation through the same `__error__` channel as a genuine
  fault; those tasks are reported as `unset` with no message, so one fault stays one failure
  and a healthy node is never a primary candidate.

### Security

- **Reading a checkpoint database no longer executes what it contains.** LangGraph's
  deserializer revives stored objects by importing a module and calling a name, both taken
  from the payload, and by default an unrecognized target is logged and then called — so a
  crafted checkpoint naming `os.system` or `subprocess.run` ran on the machine doing the
  analysis (both verified against the pinned dependency). `tracegraph ingest` now passes a
  serializer with an empty allowlist.

  **Behaviour change:** objects outside the framework's registered types no longer revive
  through `ingest`; they come back as their raw arguments. If you were relying on a custom
  class being reconstructed from checkpoint state, it will now surface as plain data.
  Constructing `LangGraphCheckpointAdapter` yourself is unaffected — the serializer is
  whichever one your saver carries.

### Added

- The failing node's name, recovered by recomputing LangGraph's task id from checkpoint data.
  The match is self-verifying, so a task nothing identifies keeps no name rather than
  borrowing a neighbour's.
- `StepSource.TASK`, marking a step derived from pending writes rather than from a checkpoint.
- `RawTrace.ingest_warnings`, printed by `ingest` to stderr — disclosures about the *read*
  (for example `Send` packets that could not be decoded), which are not part of the run and so
  never enter the artifact.
- First public release metadata: Apache-2.0 `LICENSE`, `CLA.md`, `CODE_OF_CONDUCT.md`,
  `CONTRIBUTING.md`, `SECURITY.md`, and PyPI classifiers, keywords, authors and project URLs.
- `tracegraph --version` (`-V`), which prints the bare version and nothing else. There was no
  way to ask an installed build what it was.
- An sdist allowlist. Previously the source distribution shipped everything git tracked —
  tests, docs, CI workflows, the lockfile and the checkpoint fixtures.
- A tag-triggered release workflow publishing through PyPI Trusted Publishing: `test-v*`
  rehearses against TestPyPI, `v*` publishes to PyPI. Only the publishing job holds an OIDC
  token, and it checks out nothing, installs nothing, and uploads only files whose digests
  match what the build job recorded. Before any of that, the build refuses a tag whose
  commit is not on the default branch, has no green `tests` run of its own, disagrees with
  the packaged version, or has no dated changelog entry.
- `scripts/verify_artifacts.py`, which checks that the built distributions are exactly the
  two files that will be uploaded and that the source distribution carries only what the
  packaging allowlist intends. It also refuses tests, docs, CI configuration and the
  lockfile outright, so widening that allowlist cannot quietly start shipping them, and
  refuses any archive member whose path does not go where it reads — a `..` segment is
  what would let a member satisfy both lists and still land somewhere else, or outside
  the archive entirely, when someone extracts it.
- `scripts/require_ci_success.py`, the release gate described above.
- A [release runbook](docs/releasing.md) and a
  [public release checklist](docs/public-release-checklist.md).
- The installed-wheel CI jobs now pin the version they expect and run the artifact
  verifier, so the release checks are exercised on every pull request rather than first at
  tag time.

### Changed

- **The distribution is now `agent-tracegraph`.** The plain `tracegraph` name on PyPI belongs
  to an unrelated project. The import package, the console script, the schema `kind`
  constants and the `TRACEGRAPH_*` environment variables are **unchanged** — only the name
  you install differs. Installing from source or from a checkout is unaffected.
- The build backend version is pinned (`hatchling==1.32.0`), so a release rehearsal and the
  production tag cannot run *different backend versions* against the same commit. This is
  drift control, not reproducibility: hatchling's own dependencies still float. The uv
  version used to build is pinned in the same way.
- `twine check` is a gate again, pinned to `twine@7.0.0`. It was disabled because twine 6
  rejected the `Metadata-Version: 2.5` this backend emits; twine 7 accepts it.
- **Artifact schema version 3**, stamped *by content*: an artifact carrying derived task steps
  declares 3 so an older reader refuses it by name instead of failing on an enum, while
  artifacts without them still serialize as version 2 byte for byte. The envelope is inside
  the digest `export-review-candidates` binds to, so a blanket bump would have invalidated
  digests already published for unchanged artifacts.
- The LangGraph capture disclosure in every report now names both the error channel and task
  pending writes. It remains unconditional: an artifact ingested by an older build, or one
  using an unrecognized checkpoint layout, carries no derived step and is indistinguishable
  from a genuinely clean run.
- `xxhash` is now a direct runtime dependency (LangGraph hashes task ids with it, but
  `langgraph` itself is only a development dependency here).
- `langgraph-checkpoint>=4.1` is now declared directly rather than left transitive, because
  ingestion calls its serializer API. `allowed_msgpack_modules` does not exist before 4.1
  (4.0.0 raises `TypeError`), so the floor is what makes the hardening above guaranteed
  rather than incidental.

### Known limitations

- Tasks that were *scheduled but never committed* — a run paused by `interrupt()`, stopped by
  the recursion limit, or killed — are not reported. Trace `status` still means "did a step
  error", so such a run reports `ok`.
- Only the latest persisted error survives per task, so repeated attempts are not
  reconstructed.
- `Send` packets can only be named where `langgraph.types` is importable; an ordinary install
  has only the `langgraph.checkpoint` half of that namespace, and the gap is disclosed.

## 0.1.0 - 2026-05-30

Tagged but never published. Initial read-path causal-graph analysis of LangGraph agent traces.
