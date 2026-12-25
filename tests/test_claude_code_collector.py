"""The Collector configuration the Claude Code quick start tells readers to run.

No Collector runs here. The test applies the configuration's own attribute lists to the
committed exports, so an attribute the adapter starts to need, or one lost from the file, shows
up as a changed artifact.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest
import yaml

from tracegraph import artifact
from tracegraph.adapters import OTLPSpanAdapter
from tracegraph.model import StepStatus
from tracegraph.normalize import normalize

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "claude_code"
CONFIG = yaml.safe_load((ROOT / "examples" / "otel-collector-claude-code.yaml").read_text(encoding="utf-8"))
_KEEP = re.compile(r'keep_keys\((resource\.attributes|attributes), \[((?:\s*"[^"]+",?)*)\s*\]\)')


def _kept() -> dict[tuple[str, str], set[str]]:
    """What each statement keeps, by context and target. Any other kind of statement fails."""
    ((name, transform),) = CONFIG["processors"].items()
    assert name.split("/")[0] == "transform"
    # A condition, or an error mode that carries on, would let a span through unfiltered.
    assert transform.keys() == {"error_mode", "trace_statements"}
    assert transform["error_mode"] == "propagate"
    kept = {}
    for block in transform["trace_statements"]:
        assert block.keys() == {"context", "statements"}
        for statement in block["statements"]:
            match = _KEEP.fullmatch(statement.strip())
            assert match, f"this test cannot apply {statement!r}"
            target = (block["context"], match[1])
            assert target not in kept
            kept[target] = set(re.findall(r'"([^"]+)"', match[2]))
    return kept


def _filtered(doc: dict, without: str | None = None) -> dict:
    """``doc`` as the configuration writes it; ``without`` is one more key to drop."""
    kept = {target: keys - {without} for target, keys in _kept().items()}
    assert kept.keys() == {("span", "resource.attributes"), ("span", "attributes"), ("spanevent", "attributes")}

    def reduce(holder: dict, keys: set[str]) -> None:
        holder["attributes"] = [a for a in holder.get("attributes", []) if a["key"] in keys]

    doc = copy.deepcopy(doc)
    for resource_spans in doc["resourceSpans"]:
        reduce(resource_spans.setdefault("resource", {}), kept["span", "resource.attributes"])
        for scope_spans in resource_spans["scopeSpans"]:
            for span in scope_spans["spans"]:
                reduce(span, kept["span", "attributes"])
                for event in span.get("events", []):
                    reduce(event, kept["spanevent", "attributes"])
    return doc


def _ingest(doc: dict):
    adapter = OTLPSpanAdapter(doc, allow_missing_parents=True)
    (trace_id,) = adapter.discover()
    return adapter.ingest(trace_id)


def test_every_span_passes_the_filter_before_it_is_written():
    (pipeline,) = CONFIG["service"]["pipelines"].values()
    assert pipeline == {
        "receivers": list(CONFIG["receivers"]),
        "processors": list(CONFIG["processors"]),
        "exporters": list(CONFIG["exporters"]),
    }
    assert len(CONFIG["processors"]) == 1
    assert _kept()["span", "resource.attributes"] == set()


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.otlp.jsonl")), ids=lambda path: path.name)
def test_the_filter_changes_no_artifact(path):
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert _filtered(doc) != doc
    assert artifact.dumps(normalize(_ingest(_filtered(doc)))) == artifact.dumps(normalize(_ingest(doc)))


def _failure_event(text: str) -> dict:
    """A span whose only record of failing is an exception event."""
    value = {"stringValue": text}
    span = {
        "traceId": "t",
        "spanId": "s",
        "name": "claude_code.tool.execution",
        "startTimeUnixNano": "1000",
        "endTimeUnixNano": "2000",
        "status": {},
        "attributes": [
            {"key": "span.type", "value": {"stringValue": "tool.execution"}},
            {"key": "tool_name", "value": {"stringValue": "Bash"}},
            {"key": "user.email", "value": value},
        ],
        "events": [
            {
                "name": "exception",
                "attributes": [
                    {"key": "exception.type", "value": {"stringValue": "SomeError"}},
                    {"key": "exception.message", "value": value},
                ],
            }
        ],
    }
    return {"resourceSpans": [{"scopeSpans": [{"spans": [span]}]}]}


def test_a_failure_recorded_only_by_an_exception_event_survives_without_its_message():
    doc = _filtered(_failure_event("private text"))
    assert "private text" not in json.dumps(doc)
    (step,) = _ingest(doc).steps
    assert (step.name, step.status, step.error_msg) == ("Bash", StepStatus.ERROR, "SomeError")


def test_the_filter_keeps_nothing_an_artifact_does_not_need():
    docs = [json.loads(path.read_text(encoding="utf-8")) for path in FIXTURES.glob("*.otlp.jsonl")]
    docs.append(_failure_event("private text"))

    def artifacts(without: str | None = None) -> list[str]:
        return [artifact.dumps(normalize(_ingest(_filtered(doc, without)))) for doc in docs]

    needed = artifacts()
    unused = [key for keys in _kept().values() for key in keys if artifacts(key) == needed]
    assert unused == []
