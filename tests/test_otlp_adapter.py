"""OTLP/OpenInference adapter: span export -> raw causal graph -> normalized layers.

The headline case this source exercises that LangGraph cannot: a real multi-parent
fan-in (``synthesize`` caused by both its graph parent and a linked retriever span),
which must be flagged ``projection_lossy`` yet still fully recoverable via ``explain``.
"""

import json

import pytest
from otlp_agent_trace import sample_otlp_document
from typer.testing import CliRunner

from tracegraph.adapters import OTLPSpanAdapter
from tracegraph.adapters.otlp_spans import _as_count, _as_decimal, _first_readable
from tracegraph.analysis import explain
from tracegraph.cli import app
from tracegraph.model import EdgeOrigin, EdgeType, StepKind, StepStatus
from tracegraph.normalize import normalize
from tracegraph.store import InMemoryStore


def _adapter() -> OTLPSpanAdapter:
    return OTLPSpanAdapter(sample_otlp_document())


def _caused(nt_or_raw) -> set[tuple[str, str]]:
    edges = nt_or_raw.causal_edges if hasattr(nt_or_raw, "causal_edges") else nt_or_raw.edges_of(EdgeType.CAUSED_BY)
    return {(e.src, e.dst) for e in edges}


def test_discover_lists_distinct_traces():
    assert _adapter().discover() == ["agent-trace-1"]


def test_syncmill_run_id_is_preserved_when_consistent():
    def attr(value):
        return {"key": "syncmill.run_id", "value": {"stringValue": value}}

    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "a", "name": "a", "attributes": [attr("run-1")]},
        {"traceId": "t", "spanId": "b", "parentSpanId": "a", "name": "b",
         "attributes": [attr("run-1")]},
    ]}]}]}
    assert OTLPSpanAdapter(doc).ingest("t").trace.run_id == "run-1"


def test_conflicting_syncmill_run_ids_are_rejected():
    def attr(value):
        return {"key": "syncmill.run_id", "value": {"stringValue": value}}

    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "a", "name": "a", "attributes": [attr("run-1")]},
        {"traceId": "t", "spanId": "b", "parentSpanId": "a", "name": "b",
         "attributes": [attr("run-2")]},
    ]}]}]}
    with pytest.raises(ValueError, match="conflicting syncmill.run_id"):
        OTLPSpanAdapter(doc).ingest("t")


def test_whitespace_in_syncmill_run_id_is_rejected_at_ingest():
    attr = {"key": "syncmill.run_id", "value": {"stringValue": "run abc"}}
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "a", "name": "a", "attributes": [attr]},
    ]}]}]}
    with pytest.raises(ValueError, match="whitespace-containing"):
        OTLPSpanAdapter(doc).ingest("t")


def test_toolgraph_preflight_evidence_is_preserved_as_noncausal_metadata():
    attrs = [
        {
            "key": "toolgraph.preflight.artifact_digest",
            "value": {"stringValue": "sha256:" + "a" * 64},
        },
        {"key": "toolgraph.graph_generation", "value": {"intValue": "7"}},
        {"key": "toolgraph.preflight.verdict", "value": {"stringValue": "review"}},
    ]
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "a", "name": "run", "attributes": attrs},
    ]}]}]}
    raw = OTLPSpanAdapter(doc).ingest("t")
    assert raw.trace.decision_evidence[0].artifact_digest == "sha256:" + "a" * 64
    assert raw.trace.decision_evidence[0].graph_generation == 7
    assert raw.trace.decision_evidence[0].verdict == "review"
    assert raw.causal_edges == []


@pytest.mark.parametrize(
    "attrs, message",
    [
        ([{"key": "toolgraph.graph_generation", "value": {"intValue": "1"}}], "together"),
        ([
            {"key": "toolgraph.preflight.artifact_digest", "value": {"stringValue": "bad"}},
            {"key": "toolgraph.graph_generation", "value": {"intValue": "1"}},
            {"key": "toolgraph.preflight.verdict", "value": {"stringValue": "review"}},
        ], "invalid Toolgraph preflight digest"),
    ],
)
def test_partial_or_invalid_toolgraph_evidence_is_rejected(attrs, message):
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "a", "name": "run", "attributes": attrs},
    ]}]}]}
    with pytest.raises(ValueError, match=message):
        OTLPSpanAdapter(doc).ingest("t")


def test_invalid_syncmill_artifact_digest_is_rejected():
    attrs = [
        {"key": "syncmill.artifact_digest", "value": {"stringValue": "/tmp/result.patch"}}
    ]
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "a", "name": "attempt", "attributes": attrs},
    ]}]}]}
    with pytest.raises(ValueError, match="lowercase sha256"):
        OTLPSpanAdapter(doc).ingest("t")


def test_numeric_attribute_aliases_fall_through_invalid_primary_values():
    assert _first_readable(
        {"llm.token_count.prompt": "invalid", "llm.token_count.input": 7},
        _as_count,
        "llm.token_count.prompt",
        "llm.token_count.input",
    ) == 7
    assert _first_readable(
        {"llm.cost.prompt": "invalid", "llm.cost.input": "0.25"},
        _as_decimal,
        "llm.cost.prompt",
        "llm.cost.input",
    ) == "0.25"


def test_ingest_unknown_trace_raises():
    with pytest.raises(KeyError):
        _adapter().ingest("nope")


def test_openinference_span_kinds_mapped():
    kinds = {s.name: s.kind for s in _adapter().ingest("agent-trace-1").steps}
    assert kinds["agent"] is StepKind.AGENT
    assert kinds["retrieve_docs"] is StepKind.RETRIEVER
    assert kinds["web_search"] is StepKind.TOOL
    assert kinds["synthesize"] is StepKind.LLM


def test_graph_node_parent_overrides_span_nesting():
    # All four leaf spans are span-children of `agent` (s0), but graph.node.parent_id makes
    # their logical parent `plan` (s1). The adapter records the logical causal edge and treats
    # span-nesting as containment-only (NOT a second cause) — by design, so hierarchy doesn't
    # flag every span projection_lossy.
    caused = _caused(_adapter().ingest("agent-trace-1"))
    assert ("s1", "s0") in caused          # plan caused_by agent
    assert ("s2", "s1") in caused          # retrieve caused_by plan, NOT the span parent agent
    assert ("s2", "s0") not in caused      # span-nesting containment is not recorded as a cause


def test_link_creates_fan_in_flagged_lossy():
    nt = normalize(_adapter().ingest("agent-trace-1"))
    caused = _caused(nt)
    # synthesize has TWO real causes: its graph parent (plan) and the linked retriever
    assert ("s4", "s1") in caused and ("s4", "s2") in caused
    assert nt.steps_by_id()["s4"].projection_lossy
    # the derived tree keeps only the earliest cause (plan, seq 1) and drops the link
    tree = {(e.src, e.dst) for e in nt.edges_of(EdgeType.TREE_PARENT)}
    assert ("s4", "s1") in tree and ("s4", "s2") not in tree


def test_error_status_detected_with_message():
    errors = [s for s in _adapter().ingest("agent-trace-1").steps if s.status is StepStatus.ERROR]
    assert [s.name for s in errors] == ["web_search"]
    assert "timeout" in (errors[0].error_msg or "")


def test_explain_recovers_both_causes_and_flags_lossy():
    store = InMemoryStore.from_raw(_adapter().ingest("agent-trace-1"))
    result = explain(store, "s4")
    assert {"s1", "s2", "s0"} <= {s.step_id for s in result.chain}  # both causes + root
    assert result.is_lossy  # because s4 itself was a multi-cause fan-in


def test_explain_clean_chain_is_not_lossy():
    store = InMemoryStore.from_raw(_adapter().ingest("agent-trace-1"))
    # the failing tool has a single-cause chain back to the root: nothing collapsed
    assert not explain(store, "s3").is_lossy


def test_seq_is_monotonic_and_causes_precede_effects():
    raw = _adapter().ingest("agent-trace-1")
    seq = {s.step_id: s.seq for s in raw.steps}
    assert all(seq[e.dst] < seq[e.src] for e in raw.causal_edges)


def test_dangling_parent_span_refuses_to_fabricate_root():
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "a", "parentSpanId": "ghost", "name": "x",
         "startTimeUnixNano": "5", "attributes": []},
    ]}]}]}
    with pytest.raises(ValueError, match="fabricate"):
        OTLPSpanAdapter(doc).ingest("t")


def test_link_without_traceid_is_not_treated_as_local_cause():
    # A malformed link (no traceId) that happens to name an existing in-trace span must NOT
    # become a cause — silently localizing it would fabricate causality.
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "a", "name": "a", "startTimeUnixNano": "10", "attributes": []},
        {"traceId": "t", "spanId": "c", "parentSpanId": "a", "name": "c", "startTimeUnixNano": "15", "attributes": []},
        {"traceId": "t", "spanId": "b", "parentSpanId": "a", "name": "b", "startTimeUnixNano": "20",
         "attributes": [], "links": [{"spanId": "c"}]},
    ]}]}]}
    caused = _caused(OTLPSpanAdapter(doc).ingest("t"))
    assert ("b", "c") not in caused             # the trace-less link is ignored, not localized
    assert caused == {("c", "a"), ("b", "a")}   # only the structural parents remain


def test_unique_graph_parent_kept_even_when_it_starts_later():
    # The one span carrying graph.node.id='leaf' starts AFTER its declared child. A clock gate
    # would silently drop the declared graph parent; we keep it and let topo order fix seq.
    def attr(k, v):
        return {"key": k, "value": {"stringValue": v}}

    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "p", "name": "p", "startTimeUnixNano": "10", "attributes": [attr("graph.node.id", "root")]},
        {"traceId": "t", "spanId": "c", "parentSpanId": "p", "name": "c", "startTimeUnixNano": "20",
         "attributes": [attr("graph.node.id", "c"), attr("graph.node.parent_id", "leaf")]},
        {"traceId": "t", "spanId": "l", "parentSpanId": "p", "name": "l", "startTimeUnixNano": "30", "attributes": [attr("graph.node.id", "leaf")]},
    ]}]}]}
    raw = OTLPSpanAdapter(doc).ingest("t")
    assert ("c", "l") in _caused(raw)           # declared graph parent preserved, not dropped to a root
    seq = {s.step_id: s.seq for s in raw.steps}
    assert seq["l"] < seq["c"]                  # topo order puts the cause first despite the clock
    normalize(raw)


def _attr(k, v):
    return {"key": k, "value": {"stringValue": v}}


def test_unresolvable_graph_parent_without_span_parent_raises():
    # graph.node.parent_id declares a logical parent, but no span carries that graph.node.id
    # and there is no parentSpanId — honoring the contract means raising, not rooting it.
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "c", "name": "c", "startTimeUnixNano": "10",
         "attributes": [_attr("graph.node.parent_id", "missing")]},
    ]}]}]}
    with pytest.raises(ValueError, match="cannot honor"):
        OTLPSpanAdapter(doc).ingest("t")


def test_unresolvable_graph_parent_falls_back_to_span_parent():
    # same unresolvable logical parent, but a real parentSpanId exists: fall back to the
    # structural parent (best-effort) rather than raise or fabricate a root.
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "p", "name": "p", "startTimeUnixNano": "10", "attributes": []},
        {"traceId": "t", "spanId": "c", "parentSpanId": "p", "name": "c", "startTimeUnixNano": "20",
         "attributes": [_attr("graph.node.parent_id", "missing")]},
    ]}]}]}
    assert _caused(OTLPSpanAdapter(doc).ingest("t")) == {("c", "p")}


def test_ambiguous_graph_parent_without_span_parent_raises():
    # node 'leaf' executes twice (l1, l2), both AFTER child c, and c has no parentSpanId:
    # the logical parent is genuinely ambiguous and unrootable -> raise.
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "c", "name": "c", "startTimeUnixNano": "10",
         "attributes": [_attr("graph.node.parent_id", "leaf")]},
        {"traceId": "t", "spanId": "l1", "name": "l1", "startTimeUnixNano": "20", "attributes": [_attr("graph.node.id", "leaf")]},
        {"traceId": "t", "spanId": "l2", "name": "l2", "startTimeUnixNano": "30", "attributes": [_attr("graph.node.id", "leaf")]},
    ]}]}]}
    with pytest.raises(ValueError, match="cannot honor"):
        OTLPSpanAdapter(doc).ingest("t")


def test_link_to_later_span_still_recorded_as_cause():
    # An explicit link to a same-trace span stamped LATER is still a declared cause; dropping
    # it would erase real fan-in and the projection_lossy signal that depends on it.
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "r", "name": "r", "startTimeUnixNano": "10", "attributes": []},
        {"traceId": "t", "spanId": "x", "parentSpanId": "r", "name": "x", "startTimeUnixNano": "20",
         "attributes": [], "links": [{"traceId": "t", "spanId": "y"}]},
        {"traceId": "t", "spanId": "y", "parentSpanId": "r", "name": "y", "startTimeUnixNano": "30", "attributes": []},
    ]}]}]}
    nt = normalize(OTLPSpanAdapter(doc).ingest("t"))
    assert ("x", "y") in _caused(nt)                 # link kept despite y starting later
    assert nt.steps_by_id()["x"].projection_lossy    # x has two causes now (r and y) -> lossy


def test_clock_skew_keeps_declared_parent_not_fabricated_root():
    # child `b` is stamped EARLIER than its parent `a` (async span / coarse clock). The
    # declared parentSpanId edge must survive, and seq must still order cause before effect.
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "a", "name": "parent", "startTimeUnixNano": "100", "attributes": []},
        {"traceId": "t", "spanId": "b", "parentSpanId": "a", "name": "child",
         "startTimeUnixNano": "50", "attributes": []},
    ]}]}]}
    raw = OTLPSpanAdapter(doc).ingest("t")
    assert _caused(raw) == {("b", "a")}  # declared parent NOT dropped despite inverted clock
    seq = {s.step_id: s.seq for s in raw.steps}
    assert seq["a"] < seq["b"]
    normalize(raw)  # and validate_raw accepts it


def test_contradictory_causality_raises_cycle():
    # b is a's structural child (b caused_by a) AND a links back to the earlier-stamped b
    # (a caused_by b) -> a real causal cycle, which must raise rather than silently resolve.
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "a", "name": "a", "startTimeUnixNano": "100", "attributes": [],
         "links": [{"traceId": "t", "spanId": "b"}]},
        {"traceId": "t", "spanId": "b", "parentSpanId": "a", "name": "b",
         "startTimeUnixNano": "50", "attributes": []},
    ]}]}]}
    with pytest.raises(ValueError, match="cycle"):
        OTLPSpanAdapter(doc).ingest("t")


def test_cross_trace_and_missing_links_are_skipped():
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "a", "name": "root", "startTimeUnixNano": "1", "attributes": []},
        {"traceId": "t", "spanId": "b", "parentSpanId": "a", "name": "leaf",
         "startTimeUnixNano": "2", "attributes": [],
         "links": [{"traceId": "other", "spanId": "z"}, {"traceId": "t", "spanId": "ghost"}]},
    ]}]}]}
    # only the structural parent edge survives; the foreign and dangling links are dropped
    assert _caused(OTLPSpanAdapter(doc).ingest("t")) == {("b", "a")}


def test_links_disabled_yields_pure_tree():
    raw = OTLPSpanAdapter(sample_otlp_document(), links_as_causes=False).ingest("agent-trace-1")
    nt = normalize(raw)
    assert ("s4", "s2") not in _caused(raw)
    assert not any(s.projection_lossy for s in nt.steps)  # no fan-in -> nothing lossy


def test_snake_case_keys_are_accepted():
    doc = {"resource_spans": [{"scope_spans": [{"spans": [
        {"trace_id": "t", "span_id": "a", "name": "root", "start_time_unix_nano": "1", "attributes": []},
        {"trace_id": "t", "span_id": "b", "parent_span_id": "a", "name": "child",
         "start_time_unix_nano": "2", "attributes": []},
    ]}]}]}
    adapter = OTLPSpanAdapter(doc)
    assert adapter.discover() == ["t"]
    assert _caused(adapter.ingest("t")) == {("b", "a")}


def _one_span(tid):
    return [{"traceId": tid, "spanId": "1", "name": "n"}]


def _both_resource_spellings(first, second):
    return {
        "resourceSpans": first and [{"scopeSpans": [{"spans": _one_span(first)}]}],
        "resource_spans": second and [{"scopeSpans": [{"spans": _one_span(second)}]}],
    }


def _both_scope_spellings(first, second):
    return {"resourceSpans": [{
        "scopeSpans": first and [{"spans": _one_span(first)}],
        "scope_spans": second and [{"spans": _one_span(second)}],
    }]}


_BOTH_SPELLINGS = [
    (_both_resource_spellings, "both resourceSpans and resource_spans"),
    (_both_scope_spellings, "both scopeSpans and scope_spans"),
]


@pytest.mark.parametrize(("document", "message"), _BOTH_SPELLINGS)
@pytest.mark.parametrize("read", [
    OTLPSpanAdapter,
    lambda doc: OTLPSpanAdapter.from_documents([doc]),
    lambda doc: OTLPSpanAdapter.from_json(json.dumps(doc)),
])
@pytest.mark.parametrize("ids", [("a", "b"), ([], "b"), ("a", [])])
def test_an_object_with_both_container_spellings_is_refused(document, message, read, ids):
    # Only one spelling used to be read, and the spans under the other vanished silently.
    with pytest.raises(ValueError, match=message):
        read(document(*ids)).discover()


@pytest.mark.parametrize("document", [d for d, _ in _BOTH_SPELLINGS])
@pytest.mark.parametrize("ids", [("a", None), (None, "a")])
def test_a_null_spelling_does_not_count(document, ids):
    assert OTLPSpanAdapter.from_json(json.dumps(document(*ids))).discover() == ["a"]


def test_separate_objects_may_spell_their_containers_differently():
    documents = [_both_resource_spellings("a", None), _both_resource_spellings(None, "b")]
    assert OTLPSpanAdapter.from_documents(documents).discover() == ["a", "b"]


@pytest.mark.parametrize(("document", "message"), _BOTH_SPELLINGS)
@pytest.mark.parametrize("command", [
    ["ingest-otlp", "--trace", "a", "--out", "out", "--file"],
    ["ingest-otlp", "--out-dir", "out", "--file"],
    ["analyze", "--trace", "a", "--json-out", "out"],
])
def test_cli_refuses_both_container_spellings(tmp_path, monkeypatch, document, message, command):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "e.json").write_text(json.dumps(document("a", "b")), encoding="utf-8")
    res = CliRunner().invoke(app, [*command, "e.json"])
    assert res.exit_code == 2, res.output
    assert message in " ".join(res.output.replace("│", " ").split())
    assert not (tmp_path / "out").exists()


def test_collector_jsonl_documents_are_merged():
    first = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "a", "name": "root", "attributes": []}
    ]}]}]}
    second = {"resourceSpans": [{"scopeSpans": [{"spans": [
        {"traceId": "t", "spanId": "b", "parentSpanId": "a", "name": "child", "attributes": []}
    ]}]}]}
    adapter = OTLPSpanAdapter.from_json(json.dumps(first) + "\n" + json.dumps(second) + "\n")
    assert adapter.discover() == ["t"]
    assert _caused(adapter.ingest("t")) == {("b", "a")}


def test_span_without_trace_id_is_rejected_not_silently_dropped():
    """A traceId-less span used to vanish; its children then failed with a wrong message."""
    document = {
        "resourceSpans": [
            {
                "scopeSpans": [
                    {
                        "spans": [
                            {"traceId": "t1", "spanId": "root", "name": "agent"},
                            {"spanId": "orphan", "name": "tool"},
                        ]
                    }
                ]
            }
        ]
    }
    with pytest.raises(ValueError, match="no traceId"):
        OTLPSpanAdapter(document).discover()


# --- a span with no usable start time never wins "nearest preceding" ----------------------


def _loop_doc(p1_start):
    def span(sid, start, node=None, parent_node=None, parent=None):
        attrs = []
        if node:
            attrs.append({"key": "graph.node.id", "value": {"stringValue": node}})
        if parent_node:
            attrs.append({"key": "graph.node.parent_id", "value": {"stringValue": parent_node}})
        out = {"traceId": "t", "spanId": sid, "name": sid, "attributes": attrs}
        if start is not None:
            out["startTimeUnixNano"] = start
        if parent:
            out["parentSpanId"] = parent
        return out

    s = 1_000_000_000
    spans = [
        span("root", 0),
        span("p1", p1_start, node="P", parent="root"),
        span("p2", 4 * s, node="P", parent="root"),
        span("child", 2 * s, parent_node="P", parent="root"),
    ]
    return {"resourceSpans": [{"scopeSpans": [{"spans": spans}]}]}


@pytest.mark.parametrize("p1_start", ["1" + "0" * 30, "yesterday", None])
def test_untimed_candidate_cannot_become_the_nearest_preceding_parent(p1_start):
    # Several spans carry the declared logical parent id, so the adapter picks the nearest
    # one that started earlier. A start it cannot read is treated as time 0 for ordering,
    # which made `p1` look like it preceded `child` and become its cause. Without real
    # times there is no evidence of which execution came first: fall back to the declared
    # span parent instead.
    raw = OTLPSpanAdapter(_loop_doc(p1_start)).ingest("t")
    causes = {(e.src, e.dst): e.origin for e in raw.causal_edges if e.src == "child"}
    assert causes == {("child", "root"): EdgeOrigin.SPAN_PARENT_FALLBACK}


def test_timed_loop_still_resolves_to_the_nearest_preceding_execution():
    raw = OTLPSpanAdapter(_loop_doc(1_000_000_000)).ingest("t")
    causes = {(e.src, e.dst): e.origin for e in raw.causal_edges if e.src == "child"}
    assert causes == {("child", "p1"): EdgeOrigin.GRAPH_PARENT_HEURISTIC}


@pytest.mark.parametrize("char", ["\u2028", "\u2029", "\u0085"])
@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_jsonl_records_are_split_at_line_ends_only(tmp_path, char, newline):
    """JSON allows these characters unescaped in a string; ``str.splitlines()`` breaks there."""
    def line(tid, name):
        spans = [{"traceId": tid, "spanId": "1", "name": name}]
        return json.dumps(
            {"resourceSpans": [{"scopeSpans": [{"spans": spans}]}]}, ensure_ascii=False
        )

    text = newline.join([line("t1", f"a{char}b"), "", line("t2", "plain"), ""])
    adapter = OTLPSpanAdapter.from_json(text)
    assert adapter.discover() == ["t1", "t2"]
    assert [s.name for s in adapter.ingest("t1").steps] == [f"a{char}b"]

    export, out = tmp_path / "e.jsonl", tmp_path / "t1.json"
    export.write_bytes(text.encode("utf-8"))
    for args in (
        ["ingest-otlp", "-f", str(export), "-t", "t1", "-o", str(out)],
        ["analyze", str(export), "--trace", "t1"],
        ["check", str(export), "--trace", "t1", "--baseline", str(export),
         "--baseline-trace", "t1", "--rule", "failures-not-increased"],
    ):
        res = CliRunner().invoke(app, args)
        assert res.exit_code == 0, (args[0], res.output)
