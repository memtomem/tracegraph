"""A key given twice in one JSON object is refused: ``json`` keeps the last value silently, so a
failed step under the first one would be gone before any reader saw it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tracegraph import artifact, cli
from tracegraph.adapters import OTLPSpanAdapter, PhoenixExportAdapter
from tracegraph.input_validation import MAX_JSON_DEPTH, loads
from tracegraph.normalize import normalize


def _otlp(*codes):
    spans = [
        {"traceId": "t", "spanId": str(i), "name": "x", "status": {"code": code}}
        for i, code in enumerate(codes)
    ]
    return {"resourceSpans": [{"scopeSpans": [{"spans": spans}]}]}


def _phoenix(*codes):
    return {"spans": [
        {"id": str(i), "name": "x", "context": {"trace_id": "t", "span_id": str(i)},
         "span_kind": "CHAIN", "status_code": code,
         "start_time": "2026-01-01T00:00:00Z", "end_time": "2026-01-01T00:00:01Z"}
        for i, code in enumerate(codes)
    ]}


def _artifact(*codes):
    return json.loads(artifact.dumps(normalize(OTLPSpanAdapter(_otlp(*codes)).ingest("t"))))


def _twice(first: dict, second: dict) -> str:
    """One JSON object with the members of both, so every key of ``second`` hides ``first``'s."""
    return json.dumps(first)[:-1] + ", " + json.dumps(second)[1:]


OTLP = _twice(_otlp(2, 1), _otlp(1, 1))
PHOENIX = _twice(_phoenix("ERROR", "OK"), _phoenix("OK", "OK"))
ARTIFACT = _twice(_artifact(2, 1), _artifact(1, 1))
SOURCES = {
    "otlp": (OTLP, _otlp(1, 1), "resourceSpans"),
    "otlp-jsonl": (json.dumps(_otlp(1)).replace('"t"', '"u"') + "\n" + OTLP, _otlp(1, 1),
                   "resourceSpans"),
    "phoenix": (PHOENIX, _phoenix("OK", "OK"), "spans"),
    "artifact": (ARTIFACT, _artifact(1, 1), "schema_version"),
}


def _run(*args):
    result = CliRunner().invoke(cli.app, [str(arg) for arg in args])
    return result.exit_code, " ".join(result.output.replace("│", " ").split())


@pytest.mark.parametrize("name", SOURCES)
def test_check_does_not_pass_on_a_failure_a_repeated_key_hides(tmp_path: Path, name):
    text, baseline, key = SOURCES[name]
    (tmp_path / "current.json").write_text(text, encoding="utf-8")
    (tmp_path / "baseline.json").write_text(json.dumps(baseline), encoding="utf-8")
    selector = ["--trace", "t"] if name == "otlp-jsonl" else []
    code, output = _run("check", tmp_path / "current.json", "--baseline",
                        tmp_path / "baseline.json", "--rule", "failures-not-increased", *selector)
    assert code == 2 and f"repeats the key '{key}'" in output, output


@pytest.mark.parametrize(("parse", "text"), [
    (OTLPSpanAdapter.from_json, OTLP),
    (PhoenixExportAdapter.from_json, PHOENIX),
    (artifact.loads, ARTIFACT),
])
def test_the_library_readers_refuse_it(parse, text):
    with pytest.raises(ValueError, match="repeats the key"):
        parse(text)


@pytest.mark.parametrize(("command", "text"), [
    (["ingest-otlp", "--file"], OTLP),
    (["ingest-phoenix", "--file"], PHOENIX),
    (["analyze"], OTLP),
    (["inspect"], ARTIFACT),
])
def test_the_commands_exit_2_and_write_nothing(tmp_path, monkeypatch, command, text):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "in.json").write_text(text, encoding="utf-8")
    code, output = _run(*command, "in.json")
    assert code == 2 and "repeats the key" in output, output
    assert [path.name for path in tmp_path.iterdir()] == ["in.json"]


@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize("text", [
    '{"a": 1, "a": 1}', '[{"b": {"a": null, "a": 2}}]', '{"a": 1, "\\u0061": 2}',
])
def test_any_repeat_is_refused_at_any_level(text, strict):
    with pytest.raises(ValueError, match="^a JSON object repeats the key 'a'$"):
        loads(text, strict=strict)


@pytest.mark.parametrize("strict", [False, True])
def test_the_same_key_in_different_objects_is_fine(strict):
    text = '[{"a": {"a": 1}, "A": 2}, {"a": 3}, {}]'
    assert loads(text, strict=strict) == [{"a": {"a": 1}, "A": 2}, {"a": 3}, {}]


def test_a_long_or_multi_line_key_is_shown_short_and_on_one_line():
    key = json.dumps("a\n" + "b" * 500)
    with pytest.raises(ValueError) as caught:
        loads(f"{{{key}: 1, {key}: 2}}")
    assert "\n" not in str(caught.value) and len(str(caught.value)) < 120


@pytest.mark.parametrize("strict", [False, True])
def test_objects_nested_to_the_cap_are_still_read(strict):
    value = loads('{"a":' * MAX_JSON_DEPTH + "1" + "}" * MAX_JSON_DEPTH, strict=strict)
    for _ in range(MAX_JSON_DEPTH):
        value = value["a"]
    assert value == 1


def test_a_directory_skips_such_a_file_and_strict_fails(tmp_path):
    (tmp_path / "good.json").write_text(json.dumps(_artifact(2)), encoding="utf-8")
    (tmp_path / "bad.json").write_text(ARTIFACT, encoding="utf-8")
    code, output = _run("query", "error", tmp_path)
    assert code == 0 and "skipped 1" in output and "repeats the key" in output, output
    code, output = _run("query", "error", tmp_path, "--strict")
    assert code == 2 and "repeats the key" in output, output
