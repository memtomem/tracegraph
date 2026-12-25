"""Claude Code spans, as the OTLP adapter reads them.

The files under ``tests/fixtures/claude_code`` are real exports (see the README there): what
Claude Code 2.1.354 sent for three small tasks, and for two turns of real sessions in which a
span names a parent that was not exported, rebuilt from an enumerated list of keys. The
tests pin every step read from them. Shapes the real producer cannot be asked for on demand,
such as a span that carries two conventions at once, are built by hand further down.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from test_capture_provenance import gap_counts
from typer.testing import CliRunner

from tracegraph import artifact
from tracegraph.adapters import OTLPSpanAdapter, PhoenixExportAdapter
from tracegraph.adapters.otlp_spans import UNREADABLE_COST
from tracegraph.analysis import PRESETS
from tracegraph.analysis.diagnose import analyze, dumps
from tracegraph.analysis.patterns import find_matches
from tracegraph.cli import app
from tracegraph.model import EdgeOrigin, RawTrace, Step, StepKind
from tracegraph.normalize import normalize

runner = CliRunner()
FIXTURES = Path(__file__).parent / "fixtures" / "claude_code"
NAMES = ("ok", "fail-then-ok", "subagent-fail")
#: Read only with ``allow_missing_parents``: a span names a parent the export does not hold.
PARTIAL = ("no-root", "ended-turn")

#: Tokens and cost of one request: prompt, completion, total, cost, currency.
Telemetry = tuple[int | None, int | None, int | None, str | None, str | None]
#: One step: kind, name, status, telemetry (None when the step carries none), parent step.
Row = tuple[str, str | None, str, Telemetry | None, str | None]

# What each span of each fixture must read as, by span id. Written down from the captured
# runs, not taken from the adapter or recomputed from the files: the kind from the span name,
# a tool step's name from `tool_name`, a request's telemetry from its three attributes, and
# the parent each span was exported under. In `subagent-fail` the subagent's two requests and
# its tool calls hang under the execution span of the Agent call that launched it.
ROWS: dict[str, dict[str, Row]] = {
    "ok": {
        "0000000000000101": ("AGENT", "claude_code.interaction", "ok", None, None),
        "0000000000000102": ("LLM", "claude_code.llm_request", "ok", (25879, 84, 25963, "0.0034317", "USD"), "0000000000000101"),
        "0000000000000103": ("CHAIN", "claude_code.tool", "ok", None, "0000000000000101"),
        "0000000000000104": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "0000000000000103"),
        "0000000000000105": ("TOOL", "Bash", "ok", None, "0000000000000103"),
        "0000000000000106": ("LLM", "claude_code.llm_request", "ok", (25974, 3, 25977, "0.0026312", "USD"), "0000000000000101"),
    },
    "fail-then-ok": {
        "0000000000000201": ("AGENT", "claude_code.interaction", "ok", None, None),
        "0000000000000202": ("LLM", "claude_code.llm_request", "ok", (25952, 57, 26009, "0.057488199999999996", "USD"), "0000000000000201"),
        "0000000000000203": ("CHAIN", "claude_code.tool", "ok", None, "0000000000000201"),
        "0000000000000204": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "0000000000000203"),
        "0000000000000205": ("TOOL", "Bash", "error", None, "0000000000000203"),
        "0000000000000206": ("LLM", "claude_code.llm_request", "ok", (26026, 54, 26080, "0.003435", "USD"), "0000000000000201"),
        "0000000000000207": ("CHAIN", "claude_code.tool", "ok", None, "0000000000000201"),
        "0000000000000208": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "0000000000000207"),
        "0000000000000209": ("TOOL", "Bash", "ok", None, "0000000000000207"),
        "000000000000020a": ("LLM", "claude_code.llm_request", "ok", (29037, 3, 29040, "0.0146804", "USD"), "0000000000000201"),
    },
    "subagent-fail": {
        "0000000000000301": ("AGENT", "claude_code.interaction", "ok", None, None),
        "0000000000000302": ("LLM", "claude_code.llm_request", "ok", (25959, 183, 26142, "0.0587762", "USD"), "0000000000000301"),
        "0000000000000303": ("CHAIN", "claude_code.tool", "ok", None, "0000000000000301"),
        "0000000000000304": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "0000000000000303"),
        "0000000000000305": ("TOOL", "Agent", "ok", None, "0000000000000303"),
        "0000000000000306": ("LLM", "claude_code.llm_request", "ok", (18480, 57, 18537, "0.046769", "USD"), "0000000000000305"),
        "0000000000000307": ("CHAIN", "claude_code.tool", "ok", None, "0000000000000305"),
        "0000000000000308": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "0000000000000307"),
        "0000000000000309": ("TOOL", "Bash", "error", None, "0000000000000307"),
        "000000000000030a": ("LLM", "claude_code.llm_request", "ok", (22738, 76, 22814, "0.0132568", "USD"), "0000000000000305"),
        "000000000000030b": ("CHAIN", "claude_code.tool", "ok", None, "0000000000000305"),
        "000000000000030c": ("TOOL", "SubagentHandback", "ok", None, "000000000000030b"),
        "000000000000030d": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "000000000000030b"),
        "000000000000030e": ("LLM", "claude_code.llm_request", "ok", (29751, 3, 29754, "0.0177977", "USD"), "0000000000000301"),
    },
}
#: Each request links to a span of another trace, which the adapter discloses and does not record.
FOREIGN_LINKS = {"ok": 2, "fail-then-ok": 3, "subagent-fail": 4}
# `no-root` is a turn caught while it ran: the interaction span, `0000000000000409`, had not
# been exported, so the two requests and the two tool calls directly under it name a parent that
# is not there. `ended-turn` is a turn that had ended, root and all: its last call was accepted
# (`0000000000000523`, `blocked_on_user`), but the `claude_code.tool` span around it,
# `0000000000000525`, and an execution span were never exported. So nine calls ran, and whether
# the tenth did is not in the trace.
PARTIAL_ROWS: dict[str, dict[str, Row]] = {
    "no-root": {
        "0000000000000401": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "0000000000000404"),
        "0000000000000402": ("LLM", "claude_code.llm_request", "ok", (308970, 441, 309411, "0.0754966", "USD"), None),
        "0000000000000403": ("TOOL", "Bash", "ok", None, "0000000000000404"),
        "0000000000000404": ("CHAIN", "claude_code.tool", "ok", None, None),
        "0000000000000405": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "0000000000000408"),
        "0000000000000406": ("LLM", "claude_code.llm_request", "ok", (309884, 806, 310690, "0.0852336", "USD"), None),
        "0000000000000407": ("TOOL", "Bash", "ok", None, "0000000000000408"),
        "0000000000000408": ("CHAIN", "claude_code.tool", "ok", None, None),
    },
    "ended-turn": {
        "0000000000000501": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "0000000000000504"),
        "0000000000000502": ("LLM", "claude_code.llm_request", "ok", (704719, 478, 705197, "0.18031500000000003", "USD"), "0000000000000524"),
        "0000000000000503": ("TOOL", "Bash", "ok", None, "0000000000000504"),
        "0000000000000504": ("CHAIN", "claude_code.tool", "ok", None, "0000000000000524"),
        "0000000000000505": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "0000000000000507"),
        "0000000000000506": ("TOOL", "Bash", "ok", None, "0000000000000507"),
        "0000000000000507": ("CHAIN", "claude_code.tool", "ok", None, "0000000000000524"),
        "0000000000000508": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "000000000000050a"),
        "0000000000000509": ("TOOL", "mcp__plugin_memtomem_memtomem__mem_status", "ok", None, "000000000000050a"),
        "000000000000050a": ("CHAIN", "claude_code.tool", "ok", None, "0000000000000524"),
        "000000000000050b": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "000000000000050e"),
        "000000000000050c": ("LLM", "claude_code.llm_request", "ok", (706982, 1366, 708348, "0.186391", "USD"), "0000000000000524"),
        "000000000000050d": ("TOOL", "mcp__plugin_memtomem_memtomem__mem_add", "ok", None, "000000000000050e"),
        "000000000000050e": ("CHAIN", "claude_code.tool", "ok", None, "0000000000000524"),
        "000000000000050f": ("LLM", "claude_code.llm_request", "ok", (708541, 134, 708675, "0.15655600000000003", "USD"), "0000000000000524"),
        "0000000000000510": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "0000000000000512"),
        "0000000000000511": ("TOOL", "Bash", "ok", None, "0000000000000512"),
        "0000000000000512": ("CHAIN", "claude_code.tool", "ok", None, "0000000000000524"),
        "0000000000000513": ("LLM", "claude_code.llm_request", "ok", (708894, 189, 709083, "0.14831980000000003", "USD"), "0000000000000524"),
        "0000000000000514": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "0000000000000516"),
        "0000000000000515": ("TOOL", "Bash", "ok", None, "0000000000000516"),
        "0000000000000516": ("CHAIN", "claude_code.tool", "ok", None, "0000000000000524"),
        "0000000000000517": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "000000000000051a"),
        "0000000000000518": ("LLM", "claude_code.llm_request", "ok", (709681, 216, 709897, "0.1524024", "USD"), "0000000000000524"),
        "0000000000000519": ("TOOL", "Bash", "ok", None, "000000000000051a"),
        "000000000000051a": ("CHAIN", "claude_code.tool", "ok", None, "0000000000000524"),
        "000000000000051b": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "000000000000051d"),
        "000000000000051c": ("TOOL", "Bash", "ok", None, "000000000000051d"),
        "000000000000051d": ("CHAIN", "claude_code.tool", "ok", None, "0000000000000524"),
        "000000000000051e": ("LLM", "claude_code.llm_request", "ok", (711868, 158, 712026, "0.16259980000000002", "USD"), "0000000000000524"),
        "000000000000051f": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, "0000000000000521"),
        "0000000000000520": ("TOOL", "Bash", "ok", None, "0000000000000521"),
        "0000000000000521": ("CHAIN", "claude_code.tool", "ok", None, "0000000000000524"),
        "0000000000000522": ("LLM", "claude_code.llm_request", "ok", (712357, 93, 712450, "0.1481532", "USD"), "0000000000000524"),
        "0000000000000523": ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, None),
        "0000000000000524": ("AGENT", "claude_code.interaction", "ok", None, None),
    },
}
PARTIAL_TOTALS = {
    "no-root": (618854, 1247, 620101, "0.1607302"),
    "ended-turn": (4963042, 2634, 4965676, "1.13473720000000011"),
}
#: Spans whose parent is missing, and links to another trace, per partial fixture.
PARTIAL_GAPS = {
    "no-root": {"otlp.missing_span_parent": 4, "otlp.foreign_trace_link": 2},
    "ended-turn": {"otlp.missing_span_parent": 1, "otlp.foreign_trace_link": 7},
}
#: What `analyze` must add up: prompt, completion, total tokens, cost.
TOTALS = {
    "ok": (51853, 87, 51940, "0.0060629"),
    "fail-then-ok": (81015, 114, 81129, "0.075603599999999996"),
    "subagent-fail": (96928, 319, 97247, "0.1365997"),
}


def _strict_object(pairs: list[tuple[str, object]]) -> dict:
    """A JSON object as a dict, refusing what would hide a value from the checks below: a
    repeated key (``json`` keeps only the last) and a fraction where the producer sends a whole
    number (only a ``doubleValue`` is a fraction)."""
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError(f"repeated key among {keys!r}")
    for key, value in pairs:
        if isinstance(value, float) and key != "doubleValue":
            raise ValueError(f"a fraction under {key!r}")
    return dict(pairs)


def _not_json(constant: str) -> None:
    raise ValueError(f"{constant} is not JSON")


def _load(line: str) -> dict:
    return json.loads(line, object_pairs_hook=_strict_object, parse_constant=_not_json)


def _fixture(name: str) -> dict:
    (line,) = (FIXTURES / f"{name}.otlp.jsonl").read_text(encoding="utf-8").splitlines()
    return _load(line)


def _spans(doc: dict) -> list[dict]:
    return doc["resourceSpans"][0]["scopeSpans"][0]["spans"]


def _ingest(doc: dict, **kwargs) -> RawTrace:
    adapter = OTLPSpanAdapter(doc, **kwargs)
    (trace_id,) = adapter.discover()
    return adapter.ingest(trace_id)


def _telemetry(step: Step) -> Telemetry | None:
    e = step.evidence
    if e is None:
        return None
    read = (e.prompt_tokens, e.completion_tokens, e.total_tokens, e.total_cost, e.cost_currency)
    return None if read == (None,) * 5 else read


def _rows(raw: RawTrace) -> dict[str, Row]:
    parents = {edge.src: edge.dst for edge in raw.causal_edges}
    assert len(parents) == len(raw.causal_edges)  # one recorded cause per step
    return {
        step.step_id: (step.kind.value, step.name, step.status.value, _telemetry(step), parents.get(step.step_id))
        for step in raw.steps
    }


# --- the fixtures hold what their README says, and nothing else -------------------------------

_SPAN_TYPES = ["interaction", "llm_request", "tool", "tool.blocked_on_user", "tool.execution"]
_RESOURCE = [
    {"key": "service.name", "value": {"stringValue": "claude-code"}},
    {"key": "service.version", "value": {"stringValue": "2.1.354"}},
]
# Ids were replaced when the fixtures were made; these are the replacement shapes.
_SPAN_ID = {"type": "string", "pattern": "^0{13}[1-5][0-9a-f]{2}$"}
_NANOS = {"type": "string", "pattern": "^[0-9]{19}$"}


def _attribute(key: str, tag: str, content: dict) -> dict:
    value = {"type": "object", "additionalProperties": False, "required": [tag], "properties": {tag: content}}
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["key", "value"],
        "properties": {"key": {"const": key}, "value": value},
    }


_ATTRIBUTES = {
    "span.type": _attribute("span.type", "stringValue", {"enum": _SPAN_TYPES}),
    "gen_ai.operation.name": _attribute(
        "gen_ai.operation.name", "stringValue", {"enum": ["chat", "execute_tool", "invoke_agent"]}
    ),
    "tool_name": _attribute("tool_name", "stringValue", {
        "enum": [
            "Agent",
            "Bash",
            "SubagentHandback",
            "mcp__plugin_memtomem_memtomem__mem_add",
            "mcp__plugin_memtomem_memtomem__mem_status",
        ]
    }),
    "gen_ai.usage.input_tokens": _attribute(
        "gen_ai.usage.input_tokens", "intValue", {"type": "integer", "minimum": 0}
    ),
    "gen_ai.usage.output_tokens": _attribute(
        "gen_ai.usage.output_tokens", "intValue", {"type": "integer", "minimum": 0}
    ),
    "cost_usd": _attribute("cost_usd", "doubleValue", {"type": "number", "minimum": 0}),
}
_SPAN = {
    "type": "object",
    "additionalProperties": False,
    "required": ["traceId", "spanId", "name", "startTimeUnixNano", "endTimeUnixNano", "status", "attributes"],
    "properties": {
        "traceId": {"type": "string", "pattern": "^0{24}c0de000[1-5]$"},
        "spanId": _SPAN_ID,
        "parentSpanId": _SPAN_ID,
        "name": {"enum": [f"claude_code.{kind}" for kind in _SPAN_TYPES]},
        "startTimeUnixNano": _NANOS,
        "endTimeUnixNano": _NANOS,
        "status": {"enum": [{"code": 0}, {"code": 2, "message": "ShellError"}]},
        "attributes": {
            "type": "array",
            "items": {"oneOf": list(_ATTRIBUTES.values())},
            # At most one attribute of each key.
            "allOf": [
                {"contains": {"properties": {"key": {"const": key}}}, "minContains": 0, "maxContains": 1}
                for key in _ATTRIBUTES
            ],
        },
        "links": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["traceId", "spanId", "attributes"],
                "properties": {
                    "traceId": {"type": "string", "pattern": "^f0{28}[1-5]0[1-9]$"},
                    "spanId": {"type": "string", "pattern": "^f0{12}[1-5]0[1-9]$"},
                    "attributes": {"const": [{"key": "link.type", "value": {"stringValue": "parent_of"}}]},
                },
            },
        },
    },
}
#: Everything a fixture document may hold. A key or a value not written here fails the check.
FIXTURE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["resourceSpans"],
    "properties": {
        "resourceSpans": {
            "type": "array",
            "minItems": 1,
            "maxItems": 1,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["resource", "scopeSpans"],
                "properties": {
                    "resource": {"const": {"attributes": _RESOURCE}},
                    "scopeSpans": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 1,
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["spans"],
                            "properties": {"spans": {"type": "array", "items": _SPAN}},
                        },
                    },
                },
            },
        }
    },
}
Draft202012Validator.check_schema(FIXTURE_SCHEMA)


def _violations(doc: dict) -> list[str]:
    """Everything in a fixture document that the schema does not allow."""
    return [error.message for error in Draft202012Validator(FIXTURE_SCHEMA).iter_errors(doc)]


def test_the_fixture_directory_holds_exactly_the_checked_exports():
    assert sorted(path.name for path in FIXTURES.iterdir()) == sorted(
        ["README.md", *(f"{name}.otlp.jsonl" for name in (*NAMES, *PARTIAL))]
    )


@pytest.mark.parametrize("name", (*NAMES, *PARTIAL))
def test_a_fixture_holds_only_the_enumerated_keys_and_values(name):
    assert _violations(_fixture(name)) == []


@pytest.mark.parametrize("number, name", enumerate((*NAMES, *PARTIAL), start=1))
def test_a_fixture_uses_only_its_own_replacement_ids(number, name):
    # The schema allows the ids of every fixture; each file may use those of its number only.
    spans = _spans(_fixture(name))
    assert {s["traceId"] for s in spans} == {f"{'0' * 24}c0de000{number}"}
    own = {s["spanId"] for s in spans} | {s["parentSpanId"] for s in spans if "parentSpanId" in s}
    assert {sid[:14] for sid in own} == {f"{'0' * 13}{number}"}
    links = [link for s in spans for link in s.get("links", [])]
    assert {link["traceId"][:30] for link in links} == {f"f{'0' * 28}{number}"}
    assert {link["spanId"][:14] for link in links} == {f"f{'0' * 12}{number}"}


def _plant(change):
    doc = _fixture("fail-then-ok")
    change(doc, _spans(doc))
    return doc


@pytest.mark.parametrize(
    "change",
    [
        lambda doc, spans: doc.update(schemaUrl="https://example.invalid"),
        lambda doc, spans: doc["resourceSpans"][0].update(schemaUrl="x"),
        lambda doc, spans: doc["resourceSpans"][0]["resource"]["attributes"].append(
            {"key": "host.name", "value": {"stringValue": "workstation"}}),
        lambda doc, spans: doc["resourceSpans"][0]["resource"]["attributes"][0].update(extra="off-list"),
        lambda doc, spans: doc["resourceSpans"][0]["resource"]["attributes"].insert(
            0, {"key": "service.name", "value": {"stringValue": "someone's laptop"}}),
        lambda doc, spans: doc["resourceSpans"][0]["scopeSpans"][0].update(scope={"name": "x"}),
        lambda doc, spans: spans[0].update(events=[{"name": "note"}]),
        lambda doc, spans: spans[0].update(traceId="61c5e01df59935c92a2faf3bb0f41625"),
        lambda doc, spans: spans[0].update(name="claude_code.hook"),
        lambda doc, spans: spans[0].update(status={"code": False}),
        lambda doc, spans: spans[0]["attributes"].append(
            {"key": "user.email", "value": {"stringValue": "someone@example.invalid"}}),
        lambda doc, spans: spans[0]["attributes"].append(
            {"key": "tool_name", "value": {"stringValue": "mcp__private_server__lookup"}}),
        lambda doc, spans: spans[0]["attributes"].append(
            {"key": "cost_usd", "value": {"doubleValue": -1.0}}),
        lambda doc, spans: spans[4]["attributes"].append(
            {"key": "tool_name", "value": {"stringValue": "Agent"}}),
        lambda doc, spans: spans[4]["status"].update(message="command not found: secret-tool"),
        lambda doc, spans: spans[1]["links"][0]["attributes"].append(
            {"key": "request.id", "value": {"stringValue": "req_123"}}),
        lambda doc, spans: spans[1]["links"][0].update(traceId="61c5e01df59935c92a2faf3bb0f41625"),
    ],
)
def test_the_fixture_check_reports_anything_off_the_list(change):
    assert _violations(_plant(change)) != []


@pytest.mark.parametrize(
    ("text", "refusal"),
    [
        ('{"resourceSpans": [], "resourceSpans": []}', "repeated key"),
        ('{"attributes": [{"key": "a", "key": "b", "value": {}}]}', "repeated key"),
        ('{"status": {"code": 0.0}}', "a fraction under 'code'"),
        ('{"value": {"intValue": 3.0}}', "a fraction under 'intValue'"),
        ('{"value": {"doubleValue": Infinity}}', "Infinity is not JSON"),
        ('{"value": {"doubleValue": NaN}}', "NaN is not JSON"),
    ],
)
def test_a_fixture_file_cannot_hide_a_value_from_the_check(text, refusal):
    with pytest.raises(ValueError, match=refusal):
        _load(text)


# --- what the adapter reads from the real exports ----------------------------------------------


@pytest.mark.parametrize("name", NAMES)
def test_every_fixture_step_reads_as_its_span_says(name):
    raw = _ingest(_fixture(name))
    assert _rows(raw) == ROWS[name]
    assert [step.unknown_fields for step in raw.steps] == [[]] * len(raw.steps)


@pytest.mark.parametrize("name", PARTIAL)
def test_a_partial_fixture_is_refused_unless_asked_for_and_then_reads_span_by_span(name):
    doc = _fixture(name)
    with pytest.raises(ValueError, match="not in trace"):
        _ingest(doc)
    raw = _ingest(doc, allow_missing_parents=True)
    assert _rows(raw) == PARTIAL_ROWS[name]
    assert [step.unknown_fields for step in raw.steps] == [[]] * len(raw.steps)
    present = {s["spanId"] for s in _spans(doc)}
    parents = {(s["spanId"], s["parentSpanId"]) for s in _spans(doc) if s.get("parentSpanId") in present}
    assert {(e.src, e.dst) for e in raw.causal_edges} == parents
    assert gap_counts(raw) == PARTIAL_GAPS[name]
    assert sum("name a parent span that is not in the export" in w for w in raw.ingest_warnings) == 1


@pytest.mark.parametrize("name", PARTIAL)
def test_analyze_reads_a_partial_fixture_the_same_from_the_export_and_the_artifact(tmp_path, name):
    source = tmp_path / "export.otlp.jsonl"
    source.write_bytes((FIXTURES / f"{name}.otlp.jsonl").read_bytes())
    assert _cli("analyze", source).exit_code == 2
    direct, stored = tmp_path / "direct.json", tmp_path / "stored.json"
    assert _cli("analyze", source, "--allow-missing-parents", "--json-out", direct).exit_code == 0
    ingested = _artifact(tmp_path, _fixture(name), "ingested", "--allow-missing-parents")
    assert _cli("analyze", ingested, "--json-out", stored).exit_code == 0
    assert direct.read_bytes() == stored.read_bytes()
    report = json.loads(direct.read_text(encoding="utf-8"))
    assert sum("named a parent span that is not in the export" in w for w in report["warnings"]) == 1
    metrics = report["metrics"]
    read = tuple(metrics[key] for key in ("prompt_tokens", "completion_tokens", "total_tokens", "total_cost"))
    assert read == PARTIAL_TOTALS[name]


def test_the_ended_turn_keeps_its_root_and_the_accepted_call_but_no_tool_step_for_it():
    raw = _ingest(_fixture("ended-turn"), allow_missing_parents=True)
    rows = _rows(raw)
    assert rows["0000000000000524"] == ("AGENT", "claude_code.interaction", "ok", None, None)
    assert rows["0000000000000523"] == ("CHAIN", "claude_code.tool.blocked_on_user", "ok", None, None)
    # Ten calls were put to the user and nine tool steps exist.
    assert sum(row[1] == "claude_code.tool.blocked_on_user" for row in rows.values()) == 10
    assert sum(row[0] == "TOOL" for row in rows.values()) == 9


@pytest.mark.parametrize("name", NAMES)
def test_structure_and_disclosures_are_as_for_any_other_span(name):
    doc = _fixture(name)
    raw = _ingest(doc)
    assert [len(s.get("links", [])) for s in _spans(doc)] == [
        int(s["name"] == "claude_code.llm_request") for s in _spans(doc)
    ]
    parents = {(s["spanId"], s["parentSpanId"]) for s in _spans(doc) if "parentSpanId" in s}
    assert {(e.src, e.dst) for e in raw.causal_edges} == parents
    assert {e.origin for e in raw.causal_edges} == {EdgeOrigin.SPAN_PARENT_FALLBACK}
    assert gap_counts(raw) == {"otlp.foreign_trace_link": FOREIGN_LINKS[name]}
    assert raw.ingest_warnings == [
        f"{FOREIGN_LINKS[name]} span link(s) name another trace; cross-trace causes are not recorded."
    ]
    nt = normalize(raw)
    assert not any(step.projection_lossy for step in nt.steps)
    assert json.loads(artifact.dumps(nt))["schema_version"] == 7


# --- commands over the real exports -------------------------------------------------------------

RULES = (
    "failures-not-increased",
    "pattern-not-increased:tool-failure",
    "pattern-not-increased:error",
    "topology-unchanged",
    "topology-unchanged:shape",
)
PASS, FAIL, UNDECIDED = "PASS", "FAIL", "INSUFFICIENT_EVIDENCE"


def _cli(*args: object):
    return runner.invoke(app, [str(arg) for arg in args])


def _artifact(tmp_path: Path, doc: dict, name: str, *flags: str) -> Path:
    """The artifact `ingest-otlp` writes for a one-trace document."""
    source = tmp_path / f"{name}.otlp"  # not `*.json`, so a directory input never picks it up
    source.write_text(json.dumps(doc), encoding="utf-8")
    target = tmp_path / f"{name}.json"
    result = _cli("ingest-otlp", "--file", source, "--out", target, *flags)
    assert result.exit_code == 0, result.output
    return target


def _unrecognized(doc: dict) -> dict:
    """The same spans without ``span.type``, so that none is read by the convention: what a
    release that does not know the convention stores for them."""
    old = copy.deepcopy(doc)
    for span in _spans(old):
        span["attributes"] = [a for a in span["attributes"] if a["key"] != "span.type"]
    return old


def _check(
    tmp_path: Path, current: Path, baseline: Path, rules: tuple[str, ...] = RULES
) -> tuple[int, dict[str, str]]:
    """Exit code and each rule's outcome, keyed as the rule is written on the command line."""
    out = tmp_path / "check.json"
    args: list[object] = ["check", current, "--baseline", baseline, "--json-out", out]
    for rule in rules:
        args += ["--rule", rule]
    result = _cli(*args)

    def written(rule: dict) -> str:
        params = rule["params"]
        suffix = params.get("preset") or ("shape" if params.get("compare") == "shape" else None)
        return rule["rule_id"] + (f":{suffix}" if suffix else "")

    report = json.loads(out.read_text(encoding="utf-8"))
    return result.exit_code, {written(rule): rule["outcome"] for rule in report["rules"]}


def test_the_failed_execution_is_the_tool_failure_and_nothing_else_is(tmp_path):
    nt = normalize(_ingest(_fixture("fail-then-ok")))
    # Not the call span around it, and not the second, successful Bash.
    assert find_matches(nt, PRESETS["tool-failure"]) == [["0000000000000205"]]
    found = _cli("query", "tool-failure", _artifact(tmp_path, _fixture("fail-then-ok"), "failing"))
    assert found.exit_code == 0, found.output
    assert "1 match(es) across 1 trace(s)" in found.output
    none = _cli("query", "tool-failure", _artifact(tmp_path, _fixture("ok"), "clean"))
    assert none.exit_code == 1
    assert "no matches" in none.output


def test_a_failure_inside_a_subagent_is_the_nested_tool_step():
    nt = normalize(_ingest(_fixture("subagent-fail")))
    assert find_matches(nt, PRESETS["tool-failure"]) == [["0000000000000309"]]
    # The Agent call that contains it succeeded, and a different tool under it is no repeat.
    assert find_matches(nt, PRESETS["tool-repeat-failure-heuristic"]) == []


@pytest.mark.parametrize("name", NAMES)
def test_analyze_adds_up_the_requests_whether_it_reads_the_export_or_the_artifact(tmp_path, name):
    source = tmp_path / "export.otlp.jsonl"
    source.write_bytes((FIXTURES / f"{name}.otlp.jsonl").read_bytes())
    direct, stored = tmp_path / "direct.json", tmp_path / "stored.json"
    assert _cli("analyze", source, "--json-out", direct).exit_code == 0
    ingested = _artifact(tmp_path, _fixture(name), "ingested")
    assert _cli("analyze", ingested, "--json-out", stored).exit_code == 0
    assert direct.read_bytes() == stored.read_bytes()
    metrics = json.loads(direct.read_text(encoding="utf-8"))["metrics"]
    read = tuple(metrics[key] for key in ("prompt_tokens", "completion_tokens", "total_tokens", "total_cost"))
    assert read == TOTALS[name]
    assert metrics["cost_currency"] == "USD"


def test_check_decides_between_runs_read_the_same_way(tmp_path):
    doc = _fixture("fail-then-ok")
    run = _artifact(tmp_path, doc, "run")
    again = tmp_path / "again.json"
    again.write_bytes(run.read_bytes())
    assert _check(tmp_path, run, again) == (0, dict.fromkeys(RULES, PASS))

    # The same run, except that the second call used another tool: only the labels differ.
    other = copy.deepcopy(doc)
    (execution,) = [span for span in _spans(other) if span["spanId"] == "0000000000000209"]
    (tool_name,) = [a for a in execution["attributes"] if a["key"] == "tool_name"]
    tool_name["value"] = {"stringValue": "Read"}
    assert _check(tmp_path, _artifact(tmp_path, other, "other"), run) == (
        1,
        dict.fromkeys(RULES, PASS) | {"topology-unchanged": FAIL},
    )


def test_check_across_the_two_readings_of_a_failed_tool_never_fails(tmp_path):
    doc = _fixture("fail-then-ok")
    new, old = _artifact(tmp_path, doc, "new"), _artifact(tmp_path, _unrecognized(doc), "old")
    every_rule = (
        "failures-not-increased",
        *(f"pattern-not-increased:{preset}" for preset in PRESETS),
        "topology-unchanged",
        "topology-unchanged:shape",
    )
    # Read by the convention and taken as the current run, the trace holds nothing most presets
    # could match, so only the rules that count the failed step or compare labels stay open.
    open_for_the_new_reading = {
        "failures-not-increased",
        "pattern-not-increased:tool-failure",
        "pattern-not-increased:error",
        "topology-unchanged",
    }
    assert _check(tmp_path, new, old, every_rule) == (
        3,
        {rule: UNDECIDED if rule in open_for_the_new_reading else PASS for rule in every_rule},
    )
    # The other way round, a current run of unknown kinds could hide a match of almost anything.
    decided_for_the_old_reading = {"pattern-not-increased:timeout", "topology-unchanged:shape"}
    assert _check(tmp_path, old, new, every_rule) == (
        3,
        {rule: PASS if rule in decided_for_the_old_reading else UNDECIDED for rule in every_rule},
    )


def test_check_across_the_two_readings_of_a_failed_request(tmp_path):
    doc = _doc(
        _cc("i", None, "interaction"),
        _cc("r", "i", "llm_request", status={"code": 2, "message": "invalid_api_key"}),
    )
    new, old = _artifact(tmp_path, doc, "new"), _artifact(tmp_path, _unrecognized(doc), "old")
    undecided = dict.fromkeys(RULES, UNDECIDED) | {"topology-unchanged:shape": PASS}
    # Read the new way, the failure is known to be a request, so it cannot be a failed tool.
    assert _check(tmp_path, new, old) == (
        3,
        undecided | {"pattern-not-increased:tool-failure": PASS},
    )
    assert _check(tmp_path, old, new) == (3, undecided)


def test_diff_and_baseline_analysis_report_the_two_readings_as_a_change(tmp_path):
    doc = _fixture("fail-then-ok")
    new, old = _artifact(tmp_path, doc, "new"), _artifact(tmp_path, _unrecognized(doc), "old")
    # `diff` compares labels: the two execution steps' names are what changed.
    changed = _cli("diff", old, new)
    assert changed.exit_code == 1
    reported = " ".join(changed.output.split())
    under = "under claude_code.interaction > claude_code.tool: subtree"
    assert reported.count(f"only in A {under} claude_code.tool.execution") == 2
    assert reported.count(f"only in B {under} Bash") == 2
    assert _cli("diff", "--structure", old, new).exit_code == 0
    report = tmp_path / "report.json"
    assert _cli("analyze", new, "--baseline", old, "--json-out", report).exit_code == 0
    comparison = json.loads(report.read_text(encoding="utf-8"))["comparison"]
    assert comparison["pattern_count_deltas"]["tool-failure"] == 1
    assert comparison["topology_identical"] is False
    # Each of the ten steps is gone from one side and new on the other.
    changes = [(change["before"], change["after"]) for change in comparison["behavior_changes"]]
    assert len(changes) == 20
    assert sum(after is None for _, after in changes) == 10
    assert sum(before is None for before, _ in changes) == 10

    # Without a tool call no label changes, but `analyze` keys steps by kind as well.
    plain = _doc(_cc("i", None, "interaction"), _cc("r", "i", "llm_request"))
    new, old = _artifact(tmp_path, plain, "plain-new"), _artifact(tmp_path, _unrecognized(plain), "plain-old")
    assert _cli("diff", old, new).exit_code == 0
    assert _cli("analyze", new, "--baseline", old, "--json-out", report).exit_code == 0
    comparison = json.loads(report.read_text(encoding="utf-8"))["comparison"]
    assert comparison["topology_identical"] is True
    assert [(c["name"], c["before"], c["after"]) for c in comparison["behavior_changes"]] == [
        ("claude_code.interaction", "ok", None),
        ("claude_code.llm_request", "ok", None),
        ("claude_code.interaction", None, "ok"),
        ("claude_code.llm_request", None, "ok"),
    ]


def test_a_baseline_comparison_reports_request_totals_and_their_deltas(tmp_path):
    # Tokens and cost sit on the request steps, and every request of both runs carries them.
    current = _artifact(tmp_path, _fixture("ok"), "current")
    baseline = _artifact(tmp_path, _fixture("fail-then-ok"), "baseline")
    report = tmp_path / "report.json"
    assert _cli("analyze", current, "--baseline", baseline, "--json-out", report).exit_code == 0
    analysis = json.loads(report.read_text(encoding="utf-8"))
    assert (analysis["metrics"]["total_tokens"], analysis["metrics"]["total_cost"]) == TOTALS["ok"][2:]
    deltas = analysis["comparison"]["metric_deltas"]
    fields = ("prompt_tokens", "completion_tokens", "total_tokens", "total_cost")
    assert [deltas[field] for field in fields] == [-29162, -27, -29189, "-0.069540699999999996"]
    assert any("delta over model-call steps only" in w for w in analysis["warnings"])
    shown = _cli("analyze", current, "--baseline", baseline).output
    assert "tokens=-29189 · cost=-0.069540699999999996 USD" in " ".join(shown.split())


def test_check_counts_a_failed_tool_it_cannot_name_in_the_total_only(tmp_path):
    doc = _doc(_cc("w", None, "tool"), _cc("x", "w", "tool.execution", status=ERROR))
    run = _artifact(tmp_path, doc, "run")
    again = tmp_path / "again.json"
    again.write_bytes(run.read_bytes())
    # The same artifact on both sides: the failure is there, but not under a known signature.
    assert _check(tmp_path, run, again) == (
        3,
        dict.fromkeys(RULES, UNDECIDED) | {"topology-unchanged:shape": PASS},
    )

    def outcomes(baseline: dict, name: str) -> tuple[int, dict[str, str]]:
        return _check(tmp_path, run, _artifact(tmp_path, baseline, name), RULES[:3])

    clean = _doc(_cc("w", None, "tool"), _cc("x", "w", "tool.execution", BASH))
    assert outcomes(clean, "clean") == (1, dict.fromkeys(RULES[:3], FAIL))
    named = _doc(_cc("w", None, "tool"), _cc("x", "w", "tool.execution", BASH, status=ERROR))
    assert outcomes(named, "named") == (3, dict.fromkeys(RULES[:3], UNDECIDED))

    # As many failures, but a named tool fails more often than it did: that alone settles it.
    def failing(*tools: dict) -> dict:
        calls = [_cc(f"x{i}", "w", "tool.execution", t, status=ERROR) for i, t in enumerate(tools)]
        return _doc(_cc("w", None, "tool"), *calls)

    bash_twice = _artifact(tmp_path, failing(BASH, BASH), "bash-twice")
    for tool, expected in (("Bash", (3, UNDECIDED)), ("Read", (1, FAIL))):
        current = _artifact(tmp_path, failing({"tool_name": tool}, {}), f"{tool}-and-unnamed")
        code, by_rule = expected
        assert _check(tmp_path, current, bash_twice, RULES[:1]) == (code, {RULES[0]: by_rule})

    # One failure more than a baseline whose failure is known: the total alone settles it.
    twice = _doc(
        _cc("w", None, "tool"),
        _cc("x", "w", "tool.execution", status=ERROR),
        _cc("y", "w", "tool.execution", status=ERROR),
    )
    current = _artifact(tmp_path, twice, "twice")
    assert _check(tmp_path, current, tmp_path / "named.json", RULES[:3]) == (
        1, dict.fromkeys(RULES[:3], FAIL),
    )
    report = json.loads((tmp_path / "check.json").read_text(encoding="utf-8"))
    (rule,) = [r for r in report["rules"] if r["rule_id"] == "failures-not-increased"]
    unnamed = [e for e in rule["evidence"] if e["signature"] is None]
    assert [(e["current_errors"], e["current_step_ids"]) for e in unnamed] == [(2, ["x", "y"])]


def _unwrapped(output: str) -> str:
    """The text of an error panel, without its border and line wrapping."""
    return " ".join(output.replace("│", " ").split())


def _export(tmp_path: Path, source: Path):
    out = tmp_path / "candidates.json"
    return _cli("export-review-candidates", "tool-failure", source, "--out", out), out


def test_review_candidates_stay_fail_closed_for_claude_code_runs(tmp_path):
    result, out = _export(tmp_path, _artifact(tmp_path, _fixture("ok"), "clean"))
    assert result.exit_code == 0, result.output
    assert json.loads(out.read_text(encoding="utf-8"))["candidates"] == []

    out.write_text("keep-me\n", encoding="utf-8")
    result, out = _export(tmp_path, _artifact(tmp_path, _fixture("fail-then-ok"), "failing"))
    assert result.exit_code == 2
    assert "has no run_id" in _unwrapped(result.output)
    assert out.read_text(encoding="utf-8") == "keep-me\n"


def _attributed_failure(tool_name: str | None) -> dict:
    """A trace that carries a SyncMill run id and a failed Claude Code tool call."""
    tool = {} if tool_name is None else {"tool_name": tool_name}
    return _doc(
        _cc("i", None, "interaction", {"syncmill.run_id": "run-1"}),
        _cc("w", "i", "tool"),
        _cc("x", "w", "tool.execution", tool, status=ERROR),
    )


def test_a_review_candidate_takes_its_tool_key_from_the_tool_name(tmp_path):
    source = _artifact(tmp_path, _attributed_failure("server::tool"), "qualified")
    result, out = _export(tmp_path, source)
    assert result.exit_code == 0, result.output
    assert json.loads(out.read_text(encoding="utf-8"))["candidates"] == [
        {
            "run_id": "run-1",
            "pattern_id": "tool-failure",
            "pattern_version": 1,
            "tool_key": "server::tool",
            "artifact_digest": f"sha256:{hashlib.sha256(source.read_bytes()).hexdigest()}",
        }
    ]

    for tool_name, refusal in (
        ("Bash", "without a server-qualified tool_key"),
        (None, "an unnamed or non-TOOL endpoint"),
    ):
        out.write_text("keep-me\n", encoding="utf-8")
        result, out = _export(tmp_path, _artifact(tmp_path, _attributed_failure(tool_name), "refused"))
        assert result.exit_code == 2
        assert refusal in _unwrapped(result.output)
        assert out.read_text(encoding="utf-8") == "keep-me\n"


def _summary(tmp_path: Path, runs: Path) -> dict:
    out = tmp_path / "motifs.json"
    result = _cli("summarize", "tool-failure", runs, "--out", out)
    assert result.exit_code == 0, result.output
    return json.loads(out.read_text(encoding="utf-8"))


def test_summarize_groups_the_same_failed_tool_across_runs(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    for name in ("ok", "fail-then-ok", "subagent-fail"):
        _artifact(runs, _fixture(name), name)
    (group,) = _summary(tmp_path, runs)["groups"]
    assert (group["match_count"], group["trace_count"]) == (2, 2)
    assert group["signature"]["steps"] == [
        {"kind": "TOOL", "name": "Bash", "source": "loop", "status": "error", "unknown": []}
    ]


def test_summarize_groups_failed_tools_it_cannot_name_as_unnamed(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    for trace in ("t1", "t2"):
        doc = _doc(_cc("w", None, "tool", trace=trace), _cc("x", "w", "tool.execution", status=ERROR, trace=trace))
        _artifact(runs, doc, trace)
    (group,) = _summary(tmp_path, runs)["groups"]
    assert (group["match_count"], group["trace_count"]) == (2, 2)
    assert group["signature"]["steps"] == [
        {"kind": "TOOL", "name": None, "source": "loop", "status": "error", "unknown": ["name"]}
    ]


def test_the_incident_memo_names_no_tool_and_calls_the_edges_containment(tmp_path):
    memo = tmp_path / "memo.md"
    source = _artifact(tmp_path, _fixture("fail-then-ok"), "failing")
    assert _cli("export-incident-memo", source, "--out", memo).exit_code == 0
    text = memo.read_text(encoding="utf-8")
    assert "Bash" not in text
    assert "- Failure: `step_5_tool` (status: error)" in text
    assert "`step_3_chain` [origin: span_parent_fallback (containment only)]" in text


# --- shapes the real producer cannot be asked for -----------------------------------------------

ERROR = {"code": 2, "message": "ShellError"}


def _attr(key: str, value: object) -> dict:
    """One OTLP attribute; ``None`` makes an attribute sent without a value."""
    if value is None:
        return {"key": key}
    tag = {bool: "boolValue", int: "intValue", float: "doubleValue", str: "stringValue"}[type(value)]
    return {"key": key, "value": {tag: value}}


def _span(sid, parent=None, name="work", attrs=None, *, status=None, trace="t", start=1000) -> dict:
    span = {
        "traceId": trace,
        "spanId": sid,
        "name": name,
        "startTimeUnixNano": str(start),
        "endTimeUnixNano": str(start + 1000),
        "status": status or {"code": 0},
        "attributes": [_attr(key, value) for key, value in (attrs or {}).items()],
    }
    if parent is not None:
        span["parentSpanId"] = parent
    return span


def _cc(sid, parent, kind, attrs=None, **kwargs) -> dict:
    """A span that follows the Claude Code convention: a documented name and its ``span.type``."""
    return _span(sid, parent, f"claude_code.{kind}", {"span.type": kind, **(attrs or {})}, **kwargs)


def _doc(*spans: dict) -> dict:
    return {"resourceSpans": [{"scopeSpans": [{"spans": list(spans)}]}]}


def _only(span: dict, **kwargs) -> Step:
    (step,) = _ingest(_doc(span), **kwargs).steps
    return step


EXECUTION = "claude_code.tool.execution"
BASH = {"tool_name": "Bash"}
IN, OUT = "gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens"
USAGE = {IN: 10, OUT: 5, "cost_usd": 0.25}
UNREADABLE = {IN: -1, OUT: -1, "cost_usd": "free"}


@pytest.mark.parametrize(
    ("span", "kind", "unknown"),
    [
        # The name alone is not the convention: no `span.type`, another span's, or one that is not text.
        (_span("x", None, EXECUTION, BASH), StepKind.CHAIN, ["kind"]),
        (_span("x", None, EXECUTION, {"span.type": "llm_request", **BASH}), StepKind.CHAIN, ["kind"]),
        (_span("x", None, EXECUTION, {"span.type": 1, **BASH}), StepKind.CHAIN, ["kind"]),
        # A span that declares an OpenInference kind keeps that reading, whatever the value.
        (_cc("x", None, "tool.execution", {"openinference.span.kind": "TOOL", **BASH}), StepKind.TOOL, []),
        (_cc("x", None, "tool.execution", {"openinference.span.kind": "UNKNOWN", **BASH}), StepKind.UNKNOWN, []),
        (_cc("x", None, "tool.execution", {"openinference.span.kind": "llm", **BASH}), StepKind.LLM, []),
        (_cc("x", None, "tool.execution", {"openinference.span.kind": "FOO", **BASH}), StepKind.CHAIN, ["kind"]),
        (_cc("x", None, "tool.execution", {"openinference.span.kind": None, **BASH}), StepKind.CHAIN, ["kind"]),
    ],
)
def test_a_span_outside_the_convention_is_not_read_by_it(span, kind, unknown):
    step = _only(span)
    assert (step.kind, step.name, step.unknown_fields) == (kind, EXECUTION, unknown)


def test_an_openinference_kind_keeps_the_telemetry_reading_too():
    step = _only(_cc("r", None, "llm_request", {"openinference.span.kind": "LLM", **USAGE}))
    assert (step.kind, _telemetry(step)) == (StepKind.LLM, None)


@pytest.mark.parametrize("name", [[EXECUTION], {"name": EXECUTION}])
def test_a_span_name_that_is_not_text_is_refused(name):
    with pytest.raises(ValueError):
        _only(_span("x", None, name, {"span.type": "tool.execution"}))


def test_a_span_name_outside_the_table_keeps_its_status_and_an_unknown_kind():
    step = _only(_span("h", None, "claude_code.hook", {"span.type": "hook"}, status=ERROR))
    assert (step.kind, step.status.value, step.unknown_fields) == (StepKind.CHAIN, "error", ["kind"])


def test_the_success_attribute_does_not_decide_a_tool_step_status():
    step = _only(_cc("x", None, "tool.execution", {"success": False, **BASH}))
    assert step.status.value == "ok"


def test_an_exception_event_fails_a_tool_step_as_it_does_any_span():
    span = _cc("x", None, "tool.execution", BASH)
    span["events"] = [{"name": "exception", "attributes": [_attr("exception.type", "ShellError")]}]
    step = _only(span)
    assert (step.kind, step.name, step.status.value, step.error_msg) == (
        StepKind.TOOL, "Bash", "error", "ShellError",
    )


@pytest.mark.parametrize(
    "attrs",
    [{}, {"tool_name": ""}, {"tool_name": "   "}, {"tool_name": 7}, {"tool_name": True}, {"tool_name": None}],
)
def test_a_tool_step_without_a_usable_tool_name_has_no_name(attrs):
    step = _only(_cc("x", None, "tool.execution", attrs))
    assert (step.kind, step.name, step.unknown_fields) == (StepKind.TOOL, None, ["name"])


def test_a_span_type_that_was_not_sent_as_text_is_not_the_convention():
    span = _span("x", None, EXECUTION, BASH)
    span["attributes"].append({"key": "span.type", "value": {"intValue": "tool.execution"}})
    step = _only(span)
    assert (step.kind, step.name, step.unknown_fields) == (StepKind.CHAIN, EXECUTION, ["kind"])


@pytest.mark.parametrize(
    "value",
    [{"doubleValue": "NaN"}, {"boolValue": "server::tool"}, {"intValue": "Bash"}, {"stringValue": 7},
     {"stringValue": "Bash", "boolValue": True}, "Bash"],
)
def test_a_tool_name_that_was_not_sent_as_text_is_no_name(value):
    span = _cc("x", None, "tool.execution")
    span["attributes"].append({"key": "tool_name", "value": value})
    step = _only(span)
    assert (step.kind, step.name, step.unknown_fields) == (StepKind.TOOL, None, ["name"])


def test_the_last_attribute_of_a_key_decides():
    span = _cc("x", None, "tool.execution", BASH)
    span["attributes"].append({"key": "tool_name", "value": {"boolValue": "Read"}})
    assert _only(span).name is None
    span["attributes"].append(_attr("tool_name", "Read"))
    assert _only(span).name == "Read"


def test_attributes_given_as_a_plain_mapping_are_read_too():
    span = _span("x", None, EXECUTION)
    span["attributes"] = {"span.type": "tool.execution", "tool_name": "Bash"}
    step = _only(span)
    assert (step.kind, step.name, step.unknown_fields) == (StepKind.TOOL, "Bash", [])


@pytest.mark.parametrize(
    ("attrs", "telemetry", "gaps"),
    [
        (USAGE, (10, 5, 15, "0.25", "USD"), {}),
        ({"cost_usd": 1}, (None, None, None, "1", "USD"), {}),
        ({IN: "10", OUT: 5}, (None, 5, None, None, None), {"otlp.unreadable_token_count": 1}),
        ({IN: 10.0, OUT: 5}, (None, 5, None, None, None), {"otlp.unreadable_token_count": 1}),
        ({IN: 2**63, OUT: 5}, (None, 5, None, None, None), {"otlp.unreadable_token_count": 1}),
        ({"cost_usd": "0.25"}, (None, None, None, UNREADABLE_COST, None), {"otlp.unreadable_total_cost": 1}),
        ({"cost_usd": True}, (None, None, None, UNREADABLE_COST, None), {"otlp.unreadable_total_cost": 1}),
        # OpenInference values win here too, tokens and cost each on their own.
        ({**USAGE, "llm.token_count.prompt": 1}, (1, None, None, "0.25", "USD"), {}),
        ({**USAGE, "llm.cost.total": "2"}, (10, 5, 15, "2", None), {}),
    ],
)
def test_request_telemetry_given_as_a_plain_mapping(attrs, telemetry, gaps):
    span = _request({})
    span["attributes"] = {"span.type": "llm_request", **attrs}
    raw = _ingest(_doc(span))
    assert _telemetry(raw.steps[0]) == telemetry
    assert gap_counts(raw) == gaps


def test_a_tool_name_is_kept_as_it_was_spelled():
    spelled = " mcp__server__Look Up "
    assert _only(_cc("x", None, "tool.execution", {"tool_name": spelled})).name == spelled


def test_an_unnamed_tool_step_that_failed_without_a_message_lists_both():
    step = _only(_cc("x", None, "tool.execution", status={"code": 2}))
    assert step.unknown_fields == ["error_msg", "name"]


def _retried(first: dict, second: dict):
    """A tool call, an explicit retry marker under it, and the retried call failing."""
    return normalize(
        _ingest(
            _doc(
                _cc("a", None, "tool.execution", first),
                _span("r", "a", "retry:x", {"openinference.span.kind": "CHAIN"}),
                _cc("b", "r", "tool.execution", second, status=ERROR),
            )
        )
    )


SAME_TOOL = [(BASH, BASH, [["a", "r", "b"]]), ({}, BASH, []), (BASH, {}, []), ({}, {}, [])]


@pytest.mark.parametrize(("first", "second", "matches"), SAME_TOOL)
def test_only_named_tool_steps_can_be_the_same_tool(first, second, matches):
    assert find_matches(_retried(first, second), PRESETS["tool-retry-failure"]) == matches


@pytest.mark.cypher
@pytest.mark.parametrize(("first", "second", "matches"), SAME_TOOL)
def test_the_cypher_backend_agrees_on_unnamed_tool_steps(first, second, matches):
    pytest.importorskip("ladybug")
    from tracegraph.store.ladybug import LadybugStore

    with LadybugStore.from_trace(_retried(first, second)) as store:
        assert store.find_matches(PRESETS["tool-retry-failure"]) == matches
        assert store.fell_back_to_python is False


def test_nested_calls_of_one_tool_match_the_repeat_heuristic_through_containment():
    def nested(tool: dict):
        spans = (
            _cc("a", None, "tool.execution", tool),
            _cc("w", "a", "tool"),
            _cc("b", "w", "tool.execution", tool, status=ERROR),
        )
        return normalize(_ingest(_doc(*spans)))

    heuristic = PRESETS["tool-repeat-failure-heuristic"]
    assert find_matches(nested(BASH), heuristic) == [["a", "b"]]
    assert find_matches(nested({}), heuristic) == []


FAILED = {"code": 2}
LIMITED = {"code": 2, "message": "rate_limit"}
JOINED = "enclosing step is also marked failed"


def _turn(*inside: dict, status: dict = FAILED) -> dict:
    """An interaction ``i``, failed without a message unless told otherwise, and its spans."""
    return _doc(_cc("i", None, "interaction", status=status), *inside)


def _failed_request(sid: str, **kwargs) -> dict:
    return _cc(sid, "i", "llm_request", status=LIMITED, **kwargs)


def _listed(output: str) -> tuple[list[list[str]], list[str]]:
    """The step ids of each failure entry, and those ``explain`` is suggested for."""
    entries: list[list[str]] = []
    for line in output.split("Repeated behavior")[0].splitlines():
        if line.startswith("  ✗ "):
            entries.append([])
        elif line.startswith("    step_id: "):
            entries[-1].append(json.loads(line.removeprefix("    step_id: ")))
    commands = [line.split() for line in output.splitlines() if "tracegraph explain -- " in line]
    return entries, [command[-1] for command in commands]


def test_a_failed_request_and_its_interaction_are_one_entry(tmp_path):
    stored = _artifact(tmp_path, _turn(_failed_request("r")), "run")
    out = tmp_path / "report.json"
    for source in (tmp_path / "run.otlp", stored):
        result = _cli("analyze", source, "--json-out", out, "--limit", 1)
        assert result.exit_code == 0, result.output
        assert _listed(result.output) == ([["r", "i"]], ["r", "i"])
        assert result.output.count(JOINED) == 1
        assert "2 steps · 2 error" in result.output
        assert "not shown" not in result.output
        # The report does not join them: it is what `analyze` built, both findings primary.
        assert out.read_text(encoding="utf-8") == dumps(analyze(artifact.load(stored)))
        report = json.loads(out.read_text(encoding="utf-8"))
        assert [f["step"]["step_id"] for f in report["primary_failures"]] == ["r", "i"]
        assert report["propagated_failures"] == []
    # Everything is shown, so there is no hint that a saved report would hold more.
    assert "No JSON report saved" not in _cli("analyze", stored, "--limit", 1).output


def _reads_as_openinference(span: dict, kind: str) -> dict:
    span["attributes"] = [_attr("openinference.span.kind", kind)]
    return span


@pytest.mark.parametrize(
    ("doc", "entries"),
    [
        # A tool that failed elsewhere in the turn is a failure of its own.
        (_turn(_failed_request("r"), _cc("x", "i", "tool.execution", BASH, status=FAILED, start=2000)),
         [["r", "i"], ["x"]]),
        # Another request that worked does not matter.
        (_turn(_cc("q", "i", "llm_request"), _failed_request("r", start=2000)), [["r", "i"]]),
        # Two failed requests: which one ended the turn is not recorded.
        (_turn(_failed_request("q"), _failed_request("r", start=2000)), [["q"], ["r"], ["i"]]),
        # The interaction recorded a message, so it can be a failure of its own.
        (_turn(_failed_request("r"), status={"code": 2, "message": "transcript not written"}),
         [["r"], ["i"]]),
        # A step in between: the request is not directly inside.
        (_turn(_cc("w", "i", "tool"), _cc("r", "w", "llm_request", status=LIMITED)), [["r"], ["i"]]),
        # Not a request.
        (_turn(_cc("x", "i", "tool.execution", BASH, status=LIMITED)), [["x"], ["i"]]),
        # The same nesting under other names, or under these names with another kind.
        (_doc(_span("i", None, "agent", {"openinference.span.kind": "AGENT"}, status=FAILED),
              _span("r", "i", "llm", {"openinference.span.kind": "LLM"}, status=LIMITED)),
         [["r"], ["i"]]),
        (_doc(_reads_as_openinference(_cc("i", None, "interaction", status=FAILED), "CHAIN"),
              _failed_request("r")),
         [["r"], ["i"]]),
        (_doc(_span("i", None, "agent", {"openinference.span.kind": "AGENT"}, status=FAILED),
              _failed_request("r")),
         [["r"], ["i"]]),
        (_turn(_reads_as_openinference(_failed_request("r"), "CHAIN")), [["r"], ["i"]]),
        # The interaction did not fail.
        (_turn(_failed_request("r"), status={"code": 0}), [["r"]]),
    ],
)
def test_only_that_pair_is_joined(tmp_path, doc, entries):
    result = _cli("analyze", _artifact(tmp_path, doc, "run"), "--limit", 9)
    assert result.exit_code == 0, result.output
    listed, explained = _listed(result.output)
    assert sorted(listed) == sorted(entries)
    assert explained == [sid for entry in listed for sid in entry]
    assert result.output.count(JOINED) == sum(len(entry) == 2 for entry in entries)


def test_a_failed_request_with_another_cause_is_not_joined(tmp_path):
    # `r` also links to `q`, a request that worked: more than containment leads to it.
    linked = _failed_request("r", start=2000)
    linked["links"] = [{"traceId": "t", "spanId": "q"}]
    run = _artifact(tmp_path, _turn(_cc("q", "i", "llm_request"), linked), "run")
    assert sorted(_listed(_cli("analyze", run).output)[0]) == [["i"], ["r"]]


def test_a_link_from_a_failed_request_elsewhere_does_not_keep_the_pair_apart(tmp_path):
    # `q` failed inside `j` and links to `i`; it is not inside `i`.
    linked = _cc("q", "j", "llm_request", status=LIMITED, start=3000)
    linked["links"] = [{"traceId": "t", "spanId": "i"}]
    doc = _turn(_failed_request("r"), _cc("j", None, "interaction", start=2000), linked)
    result = _cli("analyze", _artifact(tmp_path, doc, "run"))
    assert _listed(result.output)[0] == [["r", "i"]]


def test_a_request_declared_to_follow_its_interaction_is_propagated_not_joined(tmp_path):
    doc = _turn(_failed_request("r"))
    interaction, request = _spans(doc)
    interaction["attributes"].append(_attr("graph.node.id", "turn"))
    request["attributes"].append(_attr("graph.node.parent_id", "turn"))
    result = _cli("analyze", _artifact(tmp_path, doc, "run"))
    assert "propagated/context errors: claude_code.llm_request" in result.output
    assert _listed(result.output) == ([["i"]], ["i"])


def test_a_second_failed_request_counts_even_when_it_is_propagated(tmp_path):
    # `r` links to the failed `q`, so only `q` is primary, yet both failed inside the turn.
    linked = _failed_request("r", start=2000)
    linked["links"] = [{"traceId": "t", "spanId": "q"}]
    result = _cli("analyze", _artifact(tmp_path, _turn(_failed_request("q"), linked), "run"))
    assert "propagated/context errors: claude_code.llm_request" in result.output
    assert sorted(_listed(result.output)[0]) == [["i"], ["q"]]


def test_an_interaction_that_is_itself_propagated_is_not_joined(tmp_path):
    # It links to an earlier failure outside it, so it is no candidate of its own.
    doc = _turn(_failed_request("r", start=3000), _span("x", None, "job", status=FAILED, start=0))
    _spans(doc)[0]["links"] = [{"traceId": "t", "spanId": "x"}]
    result = _cli("analyze", _artifact(tmp_path, doc, "run"))
    assert result.exit_code == 0, result.output
    assert "propagated/context errors: claude_code.interaction" in result.output
    assert sorted(_listed(result.output)[0]) == [["r"], ["x"]]


def test_a_second_failed_request_counts_even_when_its_parent_is_declared(tmp_path):
    doc = _turn(_failed_request("q"), _failed_request("r", start=2000))
    interaction, _, declared = _spans(doc)
    interaction["attributes"].append(_attr("graph.node.id", "turn"))
    declared["attributes"].append(_attr("graph.node.parent_id", "turn"))
    result = _cli("analyze", _artifact(tmp_path, doc, "run"))
    assert sorted(_listed(result.output)[0]) == [["i"], ["q"]]


def test_openinference_spans_with_the_same_names_and_kinds_are_joined_too(tmp_path):
    doc = _turn(_failed_request("r"))
    for span, kind in zip(_spans(doc), ("AGENT", "LLM"), strict=True):
        _reads_as_openinference(span, kind)
    result = _cli("analyze", _artifact(tmp_path, doc, "run"))
    assert _listed(result.output)[0] == [["r", "i"]]


@pytest.mark.parametrize("tool_inside", ["i", "w"])
def test_the_limit_counts_a_pair_as_one_entry(tmp_path, tool_inside):
    # A failed tool one level deeper is listed before the pair, one beside it after.
    tool = _cc("x", tool_inside, "tool.execution", BASH, status=FAILED, start=2000)
    run = _artifact(tmp_path, _turn(_failed_request("r"), _cc("w", "i", "tool"), tool), "run")
    order = [["r", "i"], ["x"]] if tool_inside == "i" else [["x"], ["r", "i"]]
    one = _cli("analyze", run, "--limit", 1).output
    assert _listed(one) == (order[:1], order[0])
    assert "1 more failure candidate(s) not shown; use --limit 2 to show all." in " ".join(one.split())
    assert "No JSON report saved" in one
    both = _cli("analyze", run, "--limit", 2).output
    assert _listed(both) == (order, [*order[0], *order[1]])
    assert "not shown" not in both


def test_a_redacted_message_does_not_keep_the_pair_apart(tmp_path):
    # Without messages, one the interaction recorded cannot be told from none.
    own = _turn(_failed_request("r"), status={"code": 2, "message": "transcript not written"})
    result = _cli("analyze", _artifact(tmp_path, own, "run", "--redact-errors"))
    assert _listed(result.output)[0] == [["r", "i"]]


def _request(attrs: dict) -> dict:
    return _cc("r", None, "llm_request", attrs)


@pytest.mark.parametrize(
    ("attrs", "tokens"),
    [
        ({IN: 10, OUT: 5}, (10, 5, 15)),
        ({IN: 0, OUT: 0}, (0, 0, 0)),
        ({IN: 10}, (10, None, None)),
        ({OUT: 5}, (None, 5, None)),
        # A name the adapter does not read, or one sent without a value, is no OpenInference count.
        ({IN: 10, OUT: 5, "llm.token_count.vendor": 1}, (10, 5, 15)),
        ({IN: 10, OUT: 5, "llm.token_count.total": None}, (10, 5, 15)),
        # One OpenInference count keeps that reading whole: nothing is filled in beside it.
        ({IN: 26811, OUT: 150, "llm.token_count.prompt": 2}, (2, None, None)),
        ({IN: 10, OUT: 5, "llm.token_count.total": 99}, (None, None, 99)),
    ],
)
def test_request_tokens(attrs, tokens):
    evidence = _only(_request(attrs)).evidence
    assert (evidence.prompt_tokens, evidence.completion_tokens, evidence.total_tokens) == tokens


def _request_with(key: str, value: dict, others: dict | None = None) -> dict:
    """A request span whose ``key`` attribute carries exactly this OTLP value."""
    span = _request(others or {})
    span["attributes"].append({"key": key, "value": value})
    return span


@pytest.mark.parametrize("value", [{"intValue": 123}, {"intValue": "123"}, {"int_value": 123}])
def test_a_token_count_is_read_from_an_otlp_integer(value):
    assert _telemetry(_only(_request_with(IN, value, {OUT: 1})))[:3] == (123, 1, 124)


@pytest.mark.parametrize(
    "value",
    [
        {"boolValue": "123"},
        {"stringValue": "123"},
        {"doubleValue": 123.0},
        {"intValue": 123.0},
        {"intValue": True},
        {"intValue": "1_2"},
        {"intValue": " 12"},
        {"intValue": 2**63},
        {"intValue": "9" * 4301},
        {"intValue": 1, "stringValue": "x"},
        123,
        {"arrayValue": {"values": []}},
        {},
    ],
)
def test_a_token_count_sent_as_anything_but_an_otlp_integer_is_unreadable(value):
    raw = _ingest(_doc(_request_with(IN, value, {OUT: 1})))
    assert _telemetry(raw.steps[0]) == (None, 1, None, None, None)
    assert gap_counts(raw) == {"otlp.unreadable_token_count": 1}


@pytest.mark.parametrize(
    ("value", "cost"),
    [({"doubleValue": 0.25}, "0.25"), ({"double_value": 0.25}, "0.25"), ({"intValue": 1}, "1"), ({"intValue": "1"}, "1"),
     # JSON may write a whole double without a fraction, at any size.
     ({"doubleValue": 0}, "0"), ({"doubleValue": 1}, "1"),
     ({"doubleValue": 10**20}, "1" + "0" * 20), ({"doubleValue": 1e20}, "1" + "0" * 20)],
)
def test_a_cost_is_read_from_an_otlp_number(value, cost):
    assert _telemetry(_only(_request_with("cost_usd", value)))[3:] == (cost, "USD")


@pytest.mark.parametrize(
    "value",
    [
        {"boolValue": "0.123"},
        {"stringValue": "0.25"},
        {"stringValue": "__1__2.3__4__"},
        {"doubleValue": "0.25"},
        {"doubleValue": "NaN"},
        {"doubleValue": True},
        # A whole number no double holds, the second past what the interpreter turns into text.
        {"doubleValue": 10**309},
        {"doubleValue": 10**4300},
        {"intValue": 2**63},
        {"intValue": 1.5},
        {"intValue": 1e20},
        {"doubleValue": 0.25, "boolValue": True},
        0.25,
    ],
)
def test_a_cost_sent_as_anything_but_an_otlp_number_is_unreadable(value):
    raw = _ingest(_doc(_request_with("cost_usd", value)))
    assert _telemetry(raw.steps[0])[3:] == (UNREADABLE_COST, None)
    assert gap_counts(raw) == {"otlp.unreadable_total_cost": 1}


def test_counts_at_and_past_the_edge_of_64_bits_break_no_command(tmp_path):
    largest = 2**63 - 1
    at_the_edge = _artifact(tmp_path, _doc(_request({IN: largest, OUT: largest})), "edge")
    (step,) = json.loads(at_the_edge.read_text(encoding="utf-8"))["trace"]["steps"]
    assert step["evidence"]["total_tokens"] == 2 * largest
    assert _cli("analyze", at_the_edge).exit_code == 0

    # More digits than the interpreter converts by default: not a count, so nothing is added up.
    past_it = _doc(_request_with(IN, {"intValue": "9" * 4301}, {OUT: 1}))
    stored = _artifact(tmp_path, past_it, "past")
    (step,) = json.loads(stored.read_text(encoding="utf-8"))["trace"]["steps"]
    assert (step["evidence"].get("prompt_tokens"), step["evidence"].get("total_tokens")) == (None, None)
    assert _cli("analyze", stored).exit_code == 0
    assert _cli("analyze", tmp_path / "past.otlp").exit_code == 0


@pytest.mark.parametrize("unreadable", [-1, True, 1.5, "many"])
def test_an_unreadable_token_count_is_disclosed_and_no_total_is_made(unreadable):
    raw = _ingest(_doc(_request({IN: unreadable, OUT: 5})))
    assert _telemetry(raw.steps[0]) == (None, 5, None, None, None)
    assert gap_counts(raw) == {"otlp.unreadable_token_count": 1}
    assert raw.ingest_warnings == [
        "1 span(s) carry a token count that cannot be read (gen_ai.usage.input_tokens); "
        "that count is reported as unavailable."
    ]


def test_two_unreadable_counts_on_one_span_count_as_one_span():
    raw = _ingest(_doc(_request({IN: -1, OUT: -1})))
    assert gap_counts(raw) == {"otlp.unreadable_token_count": 1}
    assert "(gen_ai.usage.input_tokens, gen_ai.usage.output_tokens)" in raw.ingest_warnings[0]


@pytest.mark.parametrize(
    ("attrs", "cost"),
    [
        ({"cost_usd": 0.25}, ("0.25", "USD")),
        ({"cost_usd": 0}, ("0", "USD")),
        ({"cost_usd": 0.25, "llm.cost.total": None}, ("0.25", "USD")),
        # One OpenInference cost attribute, the currency included, keeps that reading whole:
        # a dollar amount is never given the currency another attribute names.
        ({"cost_usd": 1.25, "llm.cost.currency": "EUR"}, (None, "EUR")),
        ({"cost_usd": 1.25, "llm.cost.total": "2", "llm.cost.currency": "EUR"}, ("2", "EUR")),
        ({"cost_usd": 1.25, "llm.cost.prompt": "0.5"}, (None, None)),
    ],
)
def test_request_cost(attrs, cost):
    evidence = _only(_request(attrs)).evidence
    assert (evidence.total_cost, evidence.cost_currency) == cost


def test_tokens_and_cost_are_selected_separately():
    openinference_tokens = {"llm.token_count.prompt": 1, IN: 10, OUT: 5, "cost_usd": 0.25}
    assert _telemetry(_only(_request(openinference_tokens))) == (1, None, None, "0.25", "USD")
    openinference_cost = {IN: 10, OUT: 5, "llm.cost.total": "2", "cost_usd": 0.25}
    assert _telemetry(_only(_request(openinference_cost))) == (10, 5, 15, "2", None)


def test_one_unreadable_cost_usd_withholds_the_total_of_the_run():
    nt = normalize(
        _ingest(
            _doc(
                _cc("i", None, "interaction"),
                _cc("r1", "i", "llm_request", {"cost_usd": 0.25}),
                _cc("r2", "i", "llm_request", {"cost_usd": "free"}),
            )
        )
    )
    metrics = analyze(nt).metrics
    assert (metrics.total_cost, metrics.cost_currency) == (None, None)


@pytest.mark.parametrize("unreadable", [float("nan"), -0.5, True, "1e1000000", "free"])
def test_an_unreadable_cost_usd_is_marked_and_disclosed(unreadable):
    raw = _ingest(_doc(_request({"cost_usd": unreadable})))
    assert _telemetry(raw.steps[0])[3:] == (UNREADABLE_COST, None)
    assert gap_counts(raw) == {"otlp.unreadable_total_cost": 1}
    assert raw.ingest_warnings == [
        "1 span(s) carry a total cost that cannot be read (cost_usd); "
        "the run's total cost is withheld rather than understated."
    ]


def test_an_unreadable_openinference_total_is_not_replaced_by_cost_usd():
    raw = _ingest(_doc(_request({"llm.cost.total": "bad", "cost_usd": 0.5})))
    assert _telemetry(raw.steps[0])[3:] == (UNREADABLE_COST, None)
    assert gap_counts(raw) == {"otlp.unreadable_total_cost": 1}
    assert "(llm.cost.total)" in raw.ingest_warnings[0]


def _not_requests(telemetry: dict) -> list[dict]:
    """Spans whose Claude Code telemetry attributes are not read: only a request's are."""
    return [
        _cc("i", None, "interaction", telemetry),
        _cc("w", None, "tool", telemetry),
        _cc("b", None, "tool.blocked_on_user", telemetry),
        _cc("x", None, "tool.execution", {**BASH, **telemetry}),
        _span("o", None, "other.request", {"openinference.span.kind": "LLM", **telemetry}),
        _span("o", None, "claude_code.llm_request", telemetry),
    ]


@pytest.mark.parametrize("span", _not_requests(USAGE))
def test_claude_code_telemetry_is_read_from_request_spans_only(span):
    assert _telemetry(_only(span)) is None


@pytest.mark.parametrize("span", _not_requests(UNREADABLE))
def test_a_value_that_is_not_read_is_not_disclosed_as_unreadable(span):
    raw = _ingest(_doc(span))
    assert (gap_counts(raw), raw.ingest_warnings) == ({}, [])


def test_claude_code_values_displaced_by_openinference_ones_are_not_looked_at():
    openinference = {"llm.token_count.prompt": 7, "llm.cost.total": "2"}
    raw = _ingest(_doc(_request({**openinference, **UNREADABLE})))
    assert _telemetry(raw.steps[0]) == (7, None, None, "2", None)
    assert (gap_counts(raw), raw.ingest_warnings) == ({}, [])


def test_unreadable_values_of_both_conventions_are_counted_span_by_span():
    raw = _ingest(
        _doc(
            _cc("i", None, "interaction"),
            _cc("r", "i", "llm_request", {IN: -1, "cost_usd": "free"}),
            _span("o", "i", "other.request", {"openinference.span.kind": "LLM", "llm.cost.total": "bad", "cost_usd": "free"}),
        )
    )
    assert gap_counts(raw) == {"otlp.unreadable_token_count": 1, "otlp.unreadable_total_cost": 2}
    assert raw.ingest_warnings == [
        "1 span(s) carry a token count that cannot be read (gen_ai.usage.input_tokens); "
        "that count is reported as unavailable.",
        "2 span(s) carry a total cost that cannot be read (cost_usd, llm.cost.total); "
        "the run's total cost is withheld rather than understated.",
    ]


def test_a_claude_code_span_does_not_change_the_schema_version_a_trace_needs():
    # Two runs of one graph node, and a request that names that node as its parent: the parent
    # is chosen by start time, which is what makes the artifact a version 8 one.
    node = {"graph.node.id": "n"}
    raw = _ingest(
        _doc(
            _span("a", None, "node", node, start=1000),
            _span("b", "a", "node", node, start=2000),
            _cc("r", "a", "llm_request", {"graph.node.parent_id": "n", IN: 10, OUT: 5}, start=3000),
        )
    )
    nt = normalize(raw)
    assert json.loads(artifact.dumps(nt))["schema_version"] == 8
    request = nt.steps_by_id()["r"]
    assert (request.kind, _telemetry(request)) == (StepKind.LLM, (10, 5, 15, None, None))


@pytest.mark.parametrize("runs_of_the_parent_node", [0, 1])
def test_a_claude_code_span_with_a_certain_parent_needs_no_newer_schema(runs_of_the_parent_node):
    node = {"graph.node.id": "n"}
    parent = {"graph.node.parent_id": "n"} if runs_of_the_parent_node else {}
    doc = _doc(
        _span("a", None, "node", node if runs_of_the_parent_node else {}),
        _cc("r", "a", "llm_request", {**parent, IN: 10, OUT: 5}, start=2000),
    )
    for read in (doc, _unrecognized(doc)):
        assert json.loads(artifact.dumps(normalize(_ingest(read))))["schema_version"] == 7


def test_a_phoenix_export_does_not_carry_the_convention():
    def span(sid, parent, kind, attrs):
        return {
            "context": {"trace_id": "p", "span_id": sid},
            "parent_id": parent,
            "name": f"claude_code.{kind}",
            "start_time": "2026-07-14T00:00:00Z",
            "end_time": "2026-07-14T00:00:01Z",
            "status_code": "OK",
            "attributes": {"span.type": kind, **attrs},
        }

    export = {
        "traceId": "p",
        "spans": [
            span("i", None, "interaction", {}),
            span("r", "i", "llm_request", USAGE),
            span("x", "i", "tool.execution", BASH),
        ],
    }
    raw = PhoenixExportAdapter(export).ingest("p")
    assert {s.step_id: (s.kind, s.name, s.unknown_fields, _telemetry(s)) for s in raw.steps} == {
        "i": (StepKind.CHAIN, "claude_code.interaction", ["kind"], None),
        "r": (StepKind.CHAIN, "claude_code.llm_request", ["kind"], None),
        "x": (StepKind.CHAIN, EXECUTION, ["kind"], None),
    }


@pytest.mark.parametrize(
    ("tool_name", "reported"),
    [
        ("mcp__private_server__lookup", "mcp__private_server__lookup"),
        (
            "look up the customer",
            "redacted:" + hashlib.sha256(b"look up the customer").hexdigest(),
        ),
        # Identifier-shaped, but one character past what a report keeps as it is.
        ("mcp__server__" + "x" * 188, "redacted:" + hashlib.sha256(b"mcp__server__" + b"x" * 188).hexdigest()),
    ],
)
def test_a_tool_name_is_stored_as_sent_and_reported_through_safe_v1(tmp_path, tool_name, reported):
    doc = _doc(
        _cc("w", None, "tool"),
        _cc("x", "w", "tool.execution", {"tool_name": tool_name}, status=ERROR),
    )
    # --redact-errors leaves the message out; the name is not a message.
    source = _artifact(tmp_path, doc, "run", "--redact-errors")
    stored = {s["step_id"]: s for s in json.loads(source.read_text(encoding="utf-8"))["trace"]["steps"]}
    assert (stored["x"]["name"], stored["x"]["error_msg"]) == (tool_name, None)
    assert (stored["x"]["status"], stored["x"]["unknown_fields"]) == ("error", ["error_msg"])

    report, memo = tmp_path / "report.json", tmp_path / "memo.md"
    assert _cli("analyze", source, "--json-out", report).exit_code == 0
    (failure,) = json.loads(report.read_text(encoding="utf-8"))["primary_failures"]
    assert failure["step"]["name"] == reported
    assert (tool_name in report.read_text(encoding="utf-8")) == (reported == tool_name)
    assert _cli("export-incident-memo", source, "--out", memo).exit_code == 0
    assert tool_name not in memo.read_text(encoding="utf-8")
