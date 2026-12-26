# Claude Code quick start

Collect traces from Claude Code on your own machine and find the tool calls that failed. This
page is the steps. How each span is read, and what an analysis can and cannot say about it, is in
[Claude Code traces](../README.md#claude-code-traces).

The steps were run on macOS with Docker Desktop, Claude Code 2.1.354 and Collector 0.167.0.
Claude Code calls its trace export beta
([monitoring guide](https://code.claude.com/docs/en/monitoring-usage)), so a later version may
send something else.

You need Docker, a checkout of this repository for the Collector configuration, and tracegraph
newer than 0.11.0. Until PyPI has one, run `uv run tracegraph` from the checkout wherever this
page says `tracegraph`.

## 1. Start a Collector

Every span Claude Code exports carries your e-mail address and account, organization and session
ids. [`otel-collector-claude-code.yaml`](../examples/otel-collector-claude-code.yaml) drops
them before anything reaches the disk and keeps the attributes tracegraph reads.

From the root of the checkout:

```bash
export TRACES="$HOME/claude-code-traces/first"
mkdir -p -m 700 "$HOME/claude-code-traces" && mkdir -m 700 "$TRACES"
docker run -d --rm --name claude-code-traces \
  --user "$(id -u):$(id -g)" \
  -p 127.0.0.1:4318:4318 \
  -v "$PWD/examples/otel-collector-claude-code.yaml:/etc/otelcol-contrib/config.yaml:ro" \
  -v "$TRACES:/out" \
  otel/opentelemetry-collector-contrib:0.167.0
```

Create the directory first. The Collector writes a file other users can read, and the mode of
the directory is what keeps them out, so do not move the file elsewhere. Keep `127.0.0.1` in the
port: the endpoint asks for no password.

## 2. Send it one prompt

Write the telemetry settings to a file:

```bash
cat > "$TRACES/telemetry.json" <<'JSON'
{
  "env": {
    "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
    "CLAUDE_CODE_ENHANCED_TELEMETRY_BETA": "1",
    "OTEL_TRACES_EXPORTER": "otlp",
    "OTEL_METRICS_EXPORTER": "none",
    "OTEL_LOGS_EXPORTER": "none",
    "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL": "http/json",
    "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": "http://127.0.0.1:4318/v1/traces"
  }
}
JSON
```

Then run a prompt with one harmless failure in it:

```bash
env -u TRACEPARENT -u TRACESTATE \
  claude -p "Run exactly these two Bash commands, one after the other, each once: sh -c 'exit 3' and then echo done. Then stop." \
  --allowedTools Bash --settings "$TRACES/telemetry.json" < /dev/null
```

`--settings` is used because an `env` block in your own settings was observed to win over a
variable set in the shell. The two unset variables matter when the command is started from inside
another Claude Code session, whose trace it would otherwise join.

## 3. Read it

```bash
tracegraph ingest-otlp --file "$TRACES/claude-code.otlp.jsonl" --out-dir "$TRACES/runs"
tracegraph query tool-failure "$TRACES/runs"
```

Each prompt is one trace and becomes one artifact. The warning about span links naming another
trace is expected. The query names the failed tool:

```text
tool-failure@v1: {kind=TOOL, status=error}  (over 1 trace(s))

000000000000000000000000c0de0001: Bash

1 match(es) across 1 trace(s)
```

`no matches` with exit code 1 means that no failed tool call was found, not that the command broke.
If a warning follows, it counts the traces in which one could be missing from the record.

Look at that trace, using the id printed for yours:

```bash
tracegraph analyze "$TRACES/runs/000000000000000000000000c0de0001.json"
```

The parts to read first:

```text
000000000000000000000000c0de0001  10 steps · 1 error

What failed — candidates to investigate
  ✗ Bash (TOOL, step 4)
    step_id: "0000000000000105"
    claude_code.interaction → claude_code.tool [span_parent_fallback]
    claude_code.tool → Bash [span_parent_fallback]

Telemetry
  wall=3726.11 ms · tokens=80787 · cost=0.0680411999999999954 USD
```

`span_parent_fallback` means that the arrow is containment: the call ran inside that step. It does
not say that the step caused the failure. The last line of the report is an `explain` command to
copy. It walks from the failed step outwards:

```text
Bash (step 4) [error] ShellError
  ← claude_code.tool (step 2)
  ← claude_code.interaction (step 0)
```

`ShellError` is all the trace says about the failure. The command and its output are not in it.

## 4. Collect every session

Merge the keys of `telemetry.json` into the `env` block of `~/.claude/settings.json`. This turns
the export on for every session that reads those settings, not only the terminal you are in.
Sessions already open have to be restarted.

Run the `ingest-otlp` command again whenever you want to look: it adds what is new and replaces
what is there. Some traces may be reported as unreadable:

- A prompt still running has no root span yet. Ingest again later.
- An ended prompt can lack a span for good. `--allow-missing-parents` reads it and records that a
  step is missing.

One day of heavy use on one machine (885 prompts) made a file of 12 MB, and `ingest-otlp` refuses a file over
256 MiB. To begin a new file, stop the Collector and repeat step 1 with **a new directory** in
`TRACES`. Do not rename the file and start again in the same directory: with Docker Desktop the
Collector was observed to go on writing into the renamed file.

The Collector does not come back by itself after a reboot. While it is down, spans are lost, and
another program that opens the port receives them unfiltered. If you no longer want to collect, follow
[Stop](#6-stop).

## 5. What is on your disk

- The Collector's file holds span names, ids, times, status and error text, tool names, token
  counts and cost. No prompt, command or tool output was in the files checked.
- Error text is an error class for a tool call and an API error sentence for a request.
  `--redact-errors` keeps it out of the artifacts, not out of the Collector's file. The
  configuration has a line that drops it there, with what that costs.
- The tool name of an MCP call holds the server's name and is printed as it is. Check it before
  you share a report. See [SECURITY.md](../SECURITY.md).

## 6. Stop

In this order. If the Collector goes first, sessions keep sending unfiltered spans to that port,
and whatever listens there next receives them.

1. Remove the keys you added to `env` in `~/.claude/settings.json`.
2. Restart the sessions that are open.
3. `docker stop claude-code-traces`
4. Delete the directories you created under `~/claude-code-traces` once you no longer need them.
   They hold the artifacts too.
