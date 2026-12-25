"""``ingest-otlp --out-dir``: every trace of an export, one artifact each."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tracegraph import _atomic_write, artifact, cli
from tracegraph.adapters import OTLPSpanAdapter

runner = CliRunner()


def _span(tid, sid, parent=None, *, start=1, error=None, links=0):
    span = {"traceId": tid, "spanId": sid, "name": f"step-{sid}", "startTimeUnixNano": str(start)}
    if parent is not None:
        span["parentSpanId"] = parent
    if error is not None:
        span["status"] = {"code": 2, "message": error}
    if links:
        span["links"] = [{"traceId": "elsewhere", "spanId": str(i)} for i in range(links)]
    return span


def _line(*spans):
    return json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": list(spans)}]}]})


def _good(tid, **kw):
    return [_span(tid, "1"), _span(tid, "2", "1", start=2, **kw)]


def _rootless(tid):
    return [_span(tid, "9", "missing")]


def _write(path: Path, *traces) -> Path:
    path.write_text("\n".join(_line(*spans) for spans in traces), encoding="utf-8")
    return path


def _run(*args, **kw):
    return runner.invoke(cli.app, ["ingest-otlp", *map(str, args)], **kw)


def _flat(text: str) -> str:
    return " ".join(text.replace("│", " ").split())


def _files(directory: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in directory.iterdir()}


@pytest.mark.parametrize("extra", [[], ["--redact-errors"]])
@pytest.mark.parametrize("shape", ["jsonl", "json", "stdin"])
def test_each_file_is_what_the_single_trace_command_writes(tmp_path, extra, shape):
    traces = [_good("a", error="secret text"), _good("b"), _good("c", links=2)]
    export = tmp_path / "export"
    if shape == "json":
        export.write_text(_line(*(s for t in traces for s in t)), encoding="utf-8")
    else:
        _write(export, *traces)
    out = tmp_path / "runs"
    if shape == "stdin":
        res = _run("-f", "-", "--out-dir", out, *extra, input=export.read_text())
    else:
        res = _run("-f", export, "--out-dir", out, *extra)
    assert res.exit_code == 0, res.output
    assert "ingested 3 of 3 traces (3 new, 0 replaced)" in _flat(res.stdout)
    singles = {}
    for tid in "abc":
        one = tmp_path / f"single-{tid}.json"
        assert _run("-f", export, "-t", tid, "-o", one, *extra).exit_code == 0
        singles[f"{tid}.json"] = one.read_bytes()
    assert _files(out) == singles
    assert (b"secret text" in singles["a.json"]) is not bool(extra)


def test_an_unreadable_trace_is_reported_and_the_others_are_written(tmp_path):
    export = _write(tmp_path / "e", _good("a"), _rootless("bad"), _good("c"))
    out = tmp_path / "runs"
    res = _run("-f", export, "--out-dir", out)
    assert res.exit_code == 0, res.output
    assert set(_files(out)) == {"a.json", "c.json"}
    assert "ingested 2 of 3 traces (2 new, 0 replaced)" in _flat(res.stdout)
    assert "1 of 3 trace(s) could not be read:" in res.stderr
    [line] = [x for x in res.stderr.splitlines() if x.startswith('  "bad": ')]
    assert "parentSpanId 'missing' not in trace 'bad'" in line and "before this run" not in line


def test_strict_writes_nothing_when_a_trace_is_unreadable(tmp_path):
    export = _write(tmp_path / "e", _good("a"), _rootless("bad"))
    res = _run("-f", export, "--out-dir", tmp_path / "runs", "--strict")
    assert res.exit_code == 2
    assert '  "bad": ' in res.stderr and "--strict: 1 trace(s)" in _flat(res.stderr)
    assert not (tmp_path / "runs").exists()


def test_strict_with_every_trace_readable_writes_them(tmp_path):
    export = _write(tmp_path / "e", _good("a"), _good("b"))
    assert _run("-f", export, "--out-dir", tmp_path / "runs", "--strict").exit_code == 0
    assert set(_files(tmp_path / "runs")) == {"a.json", "b.json"}


@pytest.mark.parametrize(
    ("traces", "message"),
    [
        ([_rootless("x"), _rootless("y")], "no trace in the export could be read"),
        ([[]], "holds no traces"),
        ([_good("a"), [{"spanId": "1", "name": "n"}]], "has no traceId"),
    ],
)
def test_nothing_is_written_when_the_export_has_nothing_to_give(tmp_path, traces, message):
    export = _write(tmp_path / "e", *traces)
    res = _run("-f", export, "--out-dir", tmp_path / "runs")
    assert res.exit_code == 2 and message in _flat(res.stderr), res.output
    assert not (tmp_path / "runs").exists()


def test_a_rerun_on_a_grown_export_replaces_what_changed(tmp_path):
    out = tmp_path / "runs"
    export = _write(tmp_path / "e", [_span("a", "1")], _good("b"))
    assert _run("-f", export, "--out-dir", out).exit_code == 0
    (out / "unrelated.json").write_text("{}")
    first = _files(out)
    res = _run("-f", export, "--out-dir", out)
    assert "(0 new, 2 replaced)" in _flat(res.stdout) and _files(out) == first
    late = [_span("a", "1")], _good("b"), [_span("a", "2", "1", start=2)], _good("c")
    res = _run("-f", _write(export, *late), "--out-dir", out)
    assert res.exit_code == 0 and "(1 new, 2 replaced)" in _flat(res.stdout), res.output
    second = _files(out)
    assert set(second) == {"a.json", "b.json", "c.json", "unrelated.json"}
    assert second["b.json"] == first["b.json"] and second["unrelated.json"] == b"{}"
    assert len(artifact.load(out / "a.json").steps) == 2


def test_a_trace_that_became_unreadable_keeps_its_earlier_file_and_says_so(tmp_path):
    out = tmp_path / "runs"
    export = _write(tmp_path / "e", _good("a"), _good("b"))
    assert _run("-f", export, "--out-dir", out).exit_code == 0
    before = _files(out)
    res = _run("-f", _write(export, _good("a") + _rootless("a"), _good("b")), "--out-dir", out)
    assert res.exit_code == 0 and _files(out) == before
    assert "(a.json is there from before this run)" in res.stderr


@pytest.mark.parametrize("alias", ["path", "hardlink", "symlink"])
@pytest.mark.parametrize("stdin", [False, True])
def test_an_output_that_is_the_input_is_refused_before_any_write(tmp_path, alias, stdin):
    out = tmp_path / "runs"
    out.mkdir()
    # The blocked name belongs to the last trace: the first must not have been written either.
    export = _write((out if alias == "path" else tmp_path) / "z.json", _good("a"), _good("z"))
    if alias == "hardlink":
        os.link(export, out / "z.json")
    elif alias == "symlink":
        (out / "z.json").symlink_to(export)
    before = export.read_bytes()
    code = "from tracegraph.cli import main; main()"
    with export.open("rb") as handle:
        res = subprocess.run(
            [sys.executable, "-c", code, "ingest-otlp", "-f", "-" if stdin else str(export),
             "--out-dir", str(out)],
            stdin=handle if stdin else subprocess.DEVNULL, capture_output=True, text=True,
        )
    assert res.returncode == 2, res.stderr
    assert "output must not overwrite an input" in _flat(res.stderr)
    assert export.read_bytes() == before and [p.name for p in out.iterdir()] == ["z.json"]


@pytest.mark.parametrize(
    "ids", [("AB", "ab"), ("../x", "trace-" + hashlib.sha256(b"../x").hexdigest())]
)
@pytest.mark.parametrize("first", [_good, _rootless])
def test_two_traces_that_share_a_file_name_are_refused(tmp_path, ids, first):
    export = _write(tmp_path / "e", _good("ok"), first(ids[0]), _good(ids[1]))
    res = _run("-f", export, "--out-dir", tmp_path / "runs")
    assert res.exit_code == 2 and "would share one file name" in _flat(res.stderr), res.output
    said = "".join(_flat(res.stderr).split())  # the error panel wraps long ids
    assert all(f'"{tid}"' in said for tid in ids)
    assert not (tmp_path / "runs").exists()


def test_ids_that_are_not_file_names_stay_inside_the_directory(tmp_path):
    export = _write(tmp_path / "e", _good("../x"), _good("\ud800"))
    out = tmp_path / "runs"
    assert _run("-f", export, "--out-dir", out).exit_code == 0
    assert {artifact.load(p).trace.trace_id for p in out.iterdir()} == {"../x", "\ud800"}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["e", "runs"]


def test_a_refusal_is_one_literal_line_whatever_the_ids_hold(tmp_path, monkeypatch):
    monkeypatch.setenv("COLUMNS", "40")
    export = _write(tmp_path / "e", _good("a"), [_span("x\n[red]y", "[bold]9", "[/]gone")])
    res = _run("-f", export, "--out-dir", tmp_path / "runs")
    assert res.exit_code == 0, res.output
    [line] = [x for x in res.stderr.splitlines() if "gone" in x]
    assert line.startswith('  "x\\n[red]y": span \'[bold]9\' has parentSpanId \'[/]gone\'')
    assert line.endswith("will not fabricate a root for it")


def test_warnings_that_differ_only_in_count_are_summed(tmp_path):
    export = _write(
        tmp_path / "e", _good("a", links=1), _good("b", links=1), _good("c", links=2)
    )
    res = _run("-f", export, "--out-dir", tmp_path / "runs")
    assert res.stderr.splitlines() == [
        "warning: in 3 trace(s): 4 span link(s) name another trace; cross-trace causes are not "
        "recorded.",
    ]


def test_a_warning_without_a_count_is_printed_whole(tmp_path, monkeypatch):
    real = OTLPSpanAdapter.ingest

    def ingest(self, trace_id):
        raw = real(self, trace_id)
        raw.ingest_warnings.append("no count here")
        return raw

    monkeypatch.setattr(OTLPSpanAdapter, "ingest", ingest)
    res = _run("-f", _write(tmp_path / "e", _good("a"), _good("b")), "--out-dir", tmp_path / "r")
    assert res.stderr.splitlines() == ["warning: in 2 trace(s): no count here"]


def test_warnings_that_name_different_attributes_stay_apart(tmp_path):
    def unreadable(tid, *names):
        spans = _good(tid)
        spans[1]["attributes"] = [
            {"key": f"llm.token_count.{name}", "value": {"stringValue": "x"}} for name in names
        ]
        return spans

    export = _write(
        tmp_path / "e", unreadable("a", "prompt"), unreadable("b", "completion"),
        unreadable("c", "prompt"), _rootless("d"),
    )
    res = _run("-f", export, "--out-dir", tmp_path / "runs")
    warned = [line for line in res.stderr.splitlines() if "token count" in line]
    text = "span(s) carry a token count that cannot be read (llm.token_count.{}); that count is " \
        "reported as unavailable."
    assert warned == [
        f"warning: in 2 trace(s): 2 {text.format('prompt')}",
        f"warning: in 1 trace(s): 1 {text.format('completion')}",
    ]


def test_a_failed_write_reports_the_count_and_a_rerun_completes(tmp_path, monkeypatch):
    export = _write(tmp_path / "e", _good("a"), _good("b"), _good("c"))
    out = tmp_path / "runs"
    out.mkdir()
    (out / "b.json").write_bytes(b"earlier")
    real, calls = os.fsync, []

    def fsync(fd):
        calls.append(fd)
        if len(calls) == 2:
            raise OSError(28, "No space left on device")
        real(fd)

    monkeypatch.setattr(_atomic_write.os, "fsync", fsync)
    res = _run("-f", export, "--out-dir", out)
    assert res.exit_code == 2 and "at least 1 of 3 were written" in _flat(res.stderr), res.output
    assert set(_files(out)) == {"a.json", "b.json"}  # no temporary file either
    assert (out / "b.json").read_bytes() == b"earlier"
    artifact.load(out / "a.json")
    res = _run("-f", export, "--out-dir", out)
    assert res.exit_code == 0 and "(1 new, 2 replaced)" in _flat(res.stdout)
    assert {n: artifact.load(out / n).trace.trace_id for n in _files(out)} == {
        "a.json": "a", "b.json": "b", "c.json": "c",
    }


def test_a_directory_spelled_through_a_missing_one_is_counted_as_it_is(tmp_path):
    out = tmp_path / "runs"
    export = _write(tmp_path / "e", _good("a"))
    assert _run("-f", export, "--out-dir", out).exit_code == 0
    res = _run("-f", export, "--out-dir", f"{out}/new/..")
    assert res.exit_code == 0 and "(0 new, 1 replaced)" in _flat(res.stdout), res.output


def test_a_directory_spelled_through_a_file_is_refused(tmp_path):
    (tmp_path / "a.json").write_text("mine")
    export = _write(tmp_path / "e", _good("a"))
    res = _run("-f", export, "--out-dir", f"{tmp_path}/a.json/..")
    assert res.exit_code == 2 and "cannot create --out-dir" in _flat(res.stderr), res.output
    assert (tmp_path / "a.json").read_text() == "mine"


@pytest.mark.parametrize("stage", ["normalize", "checked_dumps"])
def test_a_trace_refused_after_the_adapter_does_not_stop_the_others(tmp_path, monkeypatch, stage):
    owner = cli if stage == "normalize" else artifact
    real = getattr(owner, stage)

    def refuse_b(value):
        if value.trace.trace_id == "b":
            raise ValueError("not representable")
        return real(value)

    monkeypatch.setattr(owner, stage, refuse_b)
    export = _write(tmp_path / "e", _good("a", links=1), _good("b", links=2), _good("c"))
    res = _run("-f", export, "--out-dir", tmp_path / "runs", "--strict")
    assert res.exit_code == 2 and not (tmp_path / "runs").exists()
    res = _run("-f", export, "--out-dir", tmp_path / "runs")
    assert res.exit_code == 0 and '  "b": not representable' in res.stderr, res.output
    linked = [line for line in res.stderr.splitlines() if "span link(s)" in line]
    assert len(linked) == 1  # the refused trace adds nothing
    assert linked[0].startswith("warning: in 1 trace(s): 1 span link(s)")
    assert set(_files(tmp_path / "runs")) == {"a.json", "c.json"}


@pytest.mark.parametrize("bug", [KeyError("bug"), TypeError("bug")])
def test_a_bug_in_the_adapter_is_not_counted_as_an_unreadable_trace(tmp_path, monkeypatch, bug):
    real = OTLPSpanAdapter.ingest

    def ingest(self, tid):
        if tid == "b":
            raise bug
        return real(self, tid)

    monkeypatch.setattr(OTLPSpanAdapter, "ingest", ingest)
    export = _write(tmp_path / "e", _good("a"), _good("b"))
    res = _run("-f", export, "--out-dir", tmp_path / "runs")
    assert res.exception is bug and not (tmp_path / "runs").exists()


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--out-dir", "runs", "--trace", "a"], "neither --trace nor --out"),
        (["--out-dir", "runs", "--out", "a.json"], "neither --trace nor --out"),
        (["--strict"], "--strict needs --out-dir"),
        (["--out-dir", "e"], "cannot create --out-dir"),
        (["--out-dir", ""], "--out-dir is empty"),
        ([], "pass --trace, or --out-dir to ingest every trace"),
    ],
)
def test_usage_errors(tmp_path, monkeypatch, args, message):
    monkeypatch.chdir(tmp_path)
    _write(tmp_path / "e", _good("a"), _good("b"))
    res = _run("-f", "e", *args)
    assert res.exit_code == 2 and message in _flat(res.stderr), res.output
    assert [p.name for p in tmp_path.iterdir()] == ["e"]


def test_the_directory_is_read_by_the_commands_that_take_one(tmp_path):
    spans = _good("a", error="boom")
    spans[1]["attributes"] = [
        {"key": "openinference.span.kind", "value": {"stringValue": "TOOL"}}
    ]
    export = _write(tmp_path / "e", spans, _good("b"))
    out = tmp_path / "runs"
    assert _run("-f", export, "--out-dir", out).exit_code == 0
    for command in (["validate"], ["query", "tool-failure"], ["summarize", "tool-failure"]):
        res = runner.invoke(cli.app, [*command, str(out)])
        assert res.exit_code == 0 and "skipped" not in res.stderr, (command, res.output)
        # Both files were read, not only the one that matches.
        (out / "b.json").rename(tmp_path / "b.json")
        assert runner.invoke(cli.app, [*command, str(out)]).stdout != res.stdout, command
        (tmp_path / "b.json").rename(out / "b.json")
