# Claude Code trace fixtures

Real OpenTelemetry trace exports from Claude Code 2.1.354, captured on 2026-12-24 and
2026-12-25 and reduced to an enumerated list of keys. `tests/test_claude_code_spans.py` pins what the OTLP adapter
reads from every span in them, and checks that the files hold nothing outside the list below.

## How they were made

One `claude -p` run per file, each exporting to a loopback OTLP/HTTP receiver that appended
the request body as one line:

```bash
env -u TRACEPARENT -u TRACESTATE \
    -u OTEL_LOG_USER_PROMPTS -u OTEL_LOG_TOOL_DETAILS -u OTEL_LOG_TOOL_CONTENT \
    CLAUDE_CODE_ENABLE_TELEMETRY=1 CLAUDE_CODE_ENHANCED_TELEMETRY_BETA=1 \
    OTEL_TRACES_EXPORTER=otlp OTEL_METRICS_EXPORTER=none OTEL_LOGS_EXPORTER=none \
    OTEL_EXPORTER_OTLP_TRACES_PROTOCOL=http/json \
    OTEL_EXPORTER_OTLP_TRACES_ENDPOINT="http://127.0.0.1:$PORT/v1/traces" \
    claude -p "$TASK" --model sonnet --no-session-persistence --allowedTools "$TOOLS" \
      --settings "{\"env\":{\"OTEL_EXPORTER_OTLP_TRACES_ENDPOINT\":\"http://127.0.0.1:$PORT/v1/traces\"}}"
```

`TRACEPARENT` and `TRACESTATE` are unset because under `-p` Claude Code otherwise parents the
turn to a span of the calling process's trace. The endpoint is given twice because, where user
settings already set it in their `env`, the per-process variable did not override it and
`--settings` did.

| file | task given | spans | what it holds |
|---|---|---|---|
| `ok.otlp.jsonl` | run `echo fixture-ok` once | 6 | one Bash call, nothing failed |
| `fail-then-ok.otlp.jsonl` | run `sh -c 'exit 3'`, then `echo fixture-ok` | 10 | the first Bash execution span has status ERROR, message `ShellError`; the second succeeded |
| `subagent-fail.otlp.jsonl` | launch one subagent that runs `sh -c 'exit 3'` | 14 | the subagent's requests and its failed Bash call nest under the `Agent` execution span, which succeeded |

Two files were not made that way. Each is one trace of an interactive session of the same
version, taken from a receiver's file and rebuilt from the same keys; what was asked in those
turns is not recorded here. In both a span names a parent the file does not hold, so both are
refused unless `allow_missing_parents` is given.

| file | captured | spans | what it holds |
|---|---|---|---|
| `no-root.otlp.jsonl` | 2026-12-25, while the turn was running | 8 | two requests and two Bash calls; the `claude_code.interaction` span above them, `0000000000000409`, had not been exported, so four spans name a missing parent |
| `ended-turn.otlp.jsonl` | 2026-12-24, after the turn had ended | 36 | the interaction, seven requests and ten tool calls, two of them to MCP tools; the last call has only its `claude_code.tool.blocked_on_user` span, whose parent `0000000000000525` was never exported, and no execution span |

## What was kept

Each span was rebuilt from the keys below and nothing else. Left out: account, organization
and session identifiers, request ids, model and cache attributes, span events, the span kind,
the instrumentation scope and every other resource attribute.

- span: `traceId`, `spanId`, `parentSpanId`, `name`, `startTimeUnixNano`, `endTimeUnixNano`,
  `status.code`, `status.message`
- span attributes: `span.type`, `gen_ai.operation.name`, `tool_name`,
  `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `cost_usd`
- span links: the linked `traceId` and `spanId`, and the `link.type` attribute
- resource attributes: `service.name`, `service.version`

Trace and span ids were replaced by counters, the same id by the same counter, so parents and
links still point where they did. Times, names, statuses and attribute values, with their OTLP
value types, are as sent.

## What they read as

| file | `TOOL` steps | failed step | prompt / completion / total tokens | cost (USD) | links to another trace |
|---|---|---|---|---|---|
| `ok` | Bash | none | 51853 / 87 / 51940 | 0.0060629 | 2 |
| `fail-then-ok` | Bash, Bash | `0000000000000205` (Bash) | 81015 / 114 / 81129 | 0.075603599999999996 | 3 |
| `subagent-fail` | Agent, Bash, SubagentHandback | `0000000000000309` (Bash) | 96928 / 319 / 97247 | 0.1365997 | 4 |
| `no-root` (with `allow_missing_parents`) | Bash, Bash | none | 618854 / 1247 / 620101 | 0.1607302 | 2 |
| `ended-turn` (with `allow_missing_parents`) | Bash seven times, `mcp__plugin_memtomem_memtomem__mem_status`, `mcp__plugin_memtomem_memtomem__mem_add` | none | 4963042 / 2634 / 4965676 | 1.13473720000000011 | 7 |

The row-by-row expectation is `ROWS` in the test module, and `PARTIAL_ROWS` for the last two,
which also record `otlp.missing_span_parent`: four of the eight spans of `no-root`, one of
`ended-turn`.

## Refreshing them

Capture again with the Claude Code version of the day, rebuild the spans from the same keys,
and update `ROWS` and the totals. A key or a string value the test does not list fails
`test_a_fixture_holds_only_the_enumerated_keys_and_values`, so widening what is kept is a
deliberate edit of that list.
