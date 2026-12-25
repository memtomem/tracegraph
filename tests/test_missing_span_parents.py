"""A trace in which a span names a parent the export lacks, read on request.

By default such a trace is refused whole. With ``allow_missing_parents`` the span is kept
without that parent, the trace records ``otlp.missing_span_parent``, and every reader that
would otherwise speak for the whole run says a step is missing.
"""

from __future__ import annotations

import json
import re
import shlex

import pytest
from test_capture_provenance import gap_counts
from typer.testing import CliRunner

from tracegraph import artifact
from tracegraph.adapters import OTLPSpanAdapter, PhoenixExportAdapter
from tracegraph.analysis.diagnose import MISSING_PARENT_FIDELITY_WARNING, analyze
from tracegraph.cli import app
from tracegraph.model import EdgeOrigin
from tracegraph.normalize import normalize, validate_normalized

runner = CliRunner()
T0 = 1_800_000_000_000_000_000
REFUSAL = "the export is partial/corrupt — tracegraph will not fabricate a root for it"
WARNING = (
    "{} span(s) name a parent span that is not in the export; they were kept without that "
    "parent, and at least one step is missing."
)


def span(sid, parent=None, *, at=0, kind="CHAIN", failed=False, links=(), trace="t1", **attrs):
    out = {
        "traceId": trace,
        "spanId": sid,
        "name": sid,
        "startTimeUnixNano": str(T0 + at * 1_000_000_000),
        "endTimeUnixNano": str(T0 + (at + 1) * 1_000_000_000),
        "status": {"code": 2, "message": "boom"} if failed else {"code": 1},
        "attributes": {"openinference.span.kind": kind, **attrs},
    }
    if parent is not None:
        out["parentSpanId"] = parent
    if links:
        out["links"] = [{"traceId": trace, "spanId": target} for target in links]
    return out


def doc(*spans):
    return {"resourceSpans": [{"scopeSpans": [{"spans": list(spans)}]}]}


def ingest(document, **kwargs):
    adapter = OTLPSpanAdapter(document, **kwargs)
    (trace_id,) = adapter.discover()
    return adapter.ingest(trace_id)


def read(document, **kwargs):
    return normalize(ingest(document, allow_missing_parents=True, **kwargs))


def edges(raw):
    return {(e.src, e.dst): e.origin for e in raw.causal_edges}


#: A root, a step under it, and a failed tool whose parent was not exported.
PARTIAL = doc(span("root"), span("child", "root", at=1), span("tool", "gone", at=2, kind="TOOL", failed=True))
#: The same run with nothing missing.
WHOLE = doc(
    span("root"),
    span("child", "root", at=1),
    span("gone", "root", at=2),
    span("tool", "gone", at=2, kind="TOOL", failed=True),
)


def cli(*args, **kwargs):
    return runner.invoke(app, [str(arg) for arg in args], **kwargs)


def flat(output):
    return " ".join(re.sub(r"[│╭╮╰╯─]", " ", output).split())


def write(tmp_path, name, document):
    path = tmp_path / f"{name}.otlp"  # not `*.json`, so a directory input never picks it up
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def stored(tmp_path, name, document, *flags):
    target = tmp_path / f"{name}.json"
    result = cli("ingest-otlp", "--file", write(tmp_path, name, document), "--out", target, *flags)
    assert result.exit_code == 0, result.output
    return target


# --- the adapter ------------------------------------------------------------------------------


def test_a_missing_parent_is_refused_unless_asked_for():
    with pytest.raises(ValueError) as refusal:
        ingest(PARTIAL)
    assert str(refusal.value) == f"span 'tool' has parentSpanId 'gone' not in trace 't1'; {REFUSAL}"
    with pytest.raises(ValueError):
        ingest(PARTIAL, allow_missing_parents=False)


def test_the_span_is_kept_without_that_parent_and_the_gap_is_recorded():
    raw = ingest(PARTIAL, allow_missing_parents=True)
    assert [step.step_id for step in raw.steps] == ["root", "child", "tool"]
    assert edges(raw) == {("child", "root"): EdgeOrigin.SPAN_PARENT_FALLBACK}
    assert gap_counts(raw) == {"otlp.missing_span_parent": 1}
    assert raw.ingest_warnings == [WARNING.format(1)]
    nt = normalize(raw)
    validate_normalized(nt)
    text = artifact.checked_dumps(nt)
    assert artifact.checked_dumps(artifact.loads(text)) == text


def test_every_span_that_names_a_missing_parent_is_counted():
    raw = ingest(
        doc(span("a", "gone"), span("b", "gone", at=1), span("c", "b", at=2), span("d", "other", at=3)),
        allow_missing_parents=True,
    )
    assert gap_counts(raw) == {"otlp.missing_span_parent": 3}
    assert raw.ingest_warnings == [WARNING.format(3)]
    assert edges(raw) == {("c", "b"): EdgeOrigin.SPAN_PARENT_FALLBACK}


def test_a_complete_trace_reads_the_same_with_the_option():
    plain, allowed = ingest(WHOLE), ingest(WHOLE, allow_missing_parents=True)
    assert artifact.checked_dumps(normalize(allowed)) == artifact.checked_dumps(normalize(plain))
    assert allowed.ingest_warnings == plain.ingest_warnings == []


@pytest.mark.parametrize("allowed", [False, True])
@pytest.mark.parametrize(
    "parent",
    [
        {},
        {"parentSpanId": None},
        {"parentSpanId": ""},
        {"parent_span_id": None},
        {"parent_span_id": ""},
        {"parentSpanId": "", "parent_span_id": ""},
    ],
)
def test_an_absent_null_or_empty_parent_is_no_parent(parent, allowed):
    raw = ingest(doc(span("root"), {**span("other", at=1), **parent}), allow_missing_parents=allowed)
    assert edges(raw) == {}
    assert gap_counts(raw) == {}


def test_the_other_spelling_of_the_key_is_read_the_same():
    orphan = {**span("tool", at=1), "parent_span_id": "gone"}
    with pytest.raises(ValueError, match="not in trace"):
        ingest(doc(span("root"), orphan))
    raw = ingest(doc(span("root"), orphan), allow_missing_parents=True)
    assert gap_counts(raw) == {"otlp.missing_span_parent": 1}


@pytest.mark.parametrize("second", [False, 0, "root", "gone", "elsewhere"])
def test_a_missing_parent_beside_a_second_spelling_is_refused_either_way(second):
    # Only the first spelling is read, so the second could be malformed or name another span.
    orphan = {**span("tool", "gone", at=1), "parent_span_id": second}
    with pytest.raises(ValueError, match="not in trace"):
        ingest(doc(span("root"), orphan))
    with pytest.raises(ValueError, match="has both parentSpanId and parent_span_id"):
        ingest(doc(span("root"), orphan), allow_missing_parents=True)


@pytest.mark.parametrize(
    "parents",
    [
        {"parentSpanId": "gone", "parent_span_id": None},
        {"parentSpanId": "gone", "parent_span_id": ""},
        {"parentSpanId": None, "parent_span_id": "gone"},
        {"parentSpanId": "", "parent_span_id": "gone"},
    ],
)
def test_a_null_or_empty_spelling_is_not_a_second_parent(parents):
    orphan = {**span("tool", at=1), **parents}
    with pytest.raises(ValueError) as refusal:
        ingest(doc(span("root"), orphan))
    assert str(refusal.value) == f"span 'tool' has parentSpanId 'gone' not in trace 't1'; {REFUSAL}"
    raw = ingest(doc(span("root"), orphan), allow_missing_parents=True)
    assert gap_counts(raw) == {"otlp.missing_span_parent": 1}


@pytest.mark.parametrize("allowed", [False, True])
@pytest.mark.parametrize("empty", [None, ""])
def test_an_empty_spelling_does_not_hide_the_parent_the_other_names(empty, allowed):
    child = {**span("tool", at=1), "parentSpanId": empty, "parent_span_id": "root"}
    raw = ingest(doc(span("root"), child), allow_missing_parents=allowed)
    assert edges(raw) == {("tool", "root"): EdgeOrigin.SPAN_PARENT_FALLBACK}
    assert gap_counts(raw) == {}
    for malformed in ({"parent_span_id": 0}, {"parentSpanId": 0}):
        with pytest.raises(ValueError, match="parentSpanId that is not a string"):
            ingest(doc(span("root"), {**child, **malformed}), allow_missing_parents=allowed)


@pytest.mark.parametrize("allowed", [False, True])
def test_two_spellings_with_the_first_in_the_trace_read_as_before(allowed):
    both = {**span("tool", "root", at=1), "parent_span_id": "elsewhere"}
    raw = ingest(doc(span("root"), both), allow_missing_parents=allowed)
    assert edges(raw) == {("tool", "root"): EdgeOrigin.SPAN_PARENT_FALLBACK}
    assert gap_counts(raw) == {}


@pytest.mark.parametrize("allowed", [False, True])
@pytest.mark.parametrize("parent", [0, 7, [], ["gone"], False, {"id": "gone"}])
def test_a_parent_that_is_not_text_is_refused_either_way(parent, allowed):
    with pytest.raises(ValueError, match="parentSpanId that is not a string"):
        ingest(doc(span("root"), {**span("tool", at=1), "parentSpanId": parent}), allow_missing_parents=allowed)


LOGICAL = {
    "the orphan declares one that a single span carries": doc(
        span("plan", **{"graph.node.id": "n"}),
        span("tool", "gone", at=2, **{"graph.node.parent_id": "n"}),
    ),
    "the orphan declares one no span carries": doc(
        span("plan"), span("tool", "gone", at=2, **{"graph.node.parent_id": "n"})
    ),
    "another span declares one": doc(
        span("plan", **{"graph.node.id": "n"}),
        span("step", "plan", at=1, **{"graph.node.parent_id": "n"}),
        span("tool", "gone", at=2),
    ),
}


@pytest.mark.parametrize("prefer", [True, False])
@pytest.mark.parametrize("case", LOGICAL)
def test_a_trace_that_declares_logical_parents_is_refused_even_then(case, prefer):
    # With a span missing, "one span carries this node id" is no longer known: the missing one
    # may carry it too, and a parent read as unambiguous would be a match the run never had.
    with pytest.raises(ValueError, match="cannot tell which span a node id names"):
        ingest(LOGICAL[case], allow_missing_parents=True, prefer_graph_parent=prefer)


def test_logical_parents_in_a_complete_trace_resolve_as_before():
    whole = doc(
        span("plan", **{"graph.node.id": "n"}),
        span("other", "plan", at=1),
        span("tool", "other", at=2, **{"graph.node.parent_id": "n"}),
    )
    assert edges(ingest(whole, allow_missing_parents=True)) == edges(ingest(whole)) == {
        ("other", "plan"): EdgeOrigin.SPAN_PARENT_FALLBACK,
        ("tool", "plan"): EdgeOrigin.GRAPH_PARENT,
    }


def test_a_link_on_the_span_is_still_its_cause():
    raw = ingest(
        doc(span("root"), span("tool", "gone", at=1, links=["root"])), allow_missing_parents=True
    )
    assert edges(raw) == {("tool", "root"): EdgeOrigin.SPAN_LINK}
    assert gap_counts(raw) == {"otlp.missing_span_parent": 1}


def test_a_link_to_the_missing_parent_itself_records_both_gaps_and_no_edge():
    raw = ingest(
        doc(span("root"), span("tool", "gone", at=1, links=["gone"])), allow_missing_parents=True
    )
    assert edges(raw) == {}
    assert gap_counts(raw) == {"otlp.missing_span_parent": 1, "otlp.unresolved_span_link": 1}
    assert len(raw.ingest_warnings) == 2 and raw.ingest_warnings[0] == WARNING.format(1)


def test_a_long_chain_under_the_span_is_read():
    chain = [span("s0", "gone")] + [span(f"s{i}", f"s{i - 1}", at=i) for i in range(1, 600)]
    nt = read(doc(*chain))
    assert len(nt.steps) == 600
    validate_normalized(nt)


# --- check ------------------------------------------------------------------------------------

RULES = ("--rule", "failures-not-increased", "--rule", "pattern-not-increased:tool-failure",
         "--rule", "topology-unchanged")


def _check(tmp_path, current, baseline, *flags):
    report = tmp_path / "check.json"
    report.unlink(missing_ok=True)
    result = cli("check", current, "--baseline", baseline, *RULES, "--json-out", report, *flags)
    return result, (json.loads(report.read_text(encoding="utf-8")) if report.exists() else None)


@pytest.mark.parametrize("partial_side", ["current", "baseline"])
def test_check_refuses_the_export_without_the_option(tmp_path, partial_side):
    sides = {"current": WHOLE, "baseline": WHOLE, partial_side: PARTIAL}
    exports = {side: write(tmp_path, side, document) for side, document in sides.items()}
    result, report = _check(tmp_path, exports["current"], exports["baseline"])
    assert result.exit_code == 2 and report is None
    assert "not in trace" in flat(result.output)


@pytest.mark.parametrize("partial_side", ["current", "baseline"])
def test_check_reads_the_export_as_it_reads_the_artifact(tmp_path, partial_side):
    sides = {"current": WHOLE, "baseline": WHOLE, partial_side: PARTIAL}
    exports = {side: write(tmp_path, side, document) for side, document in sides.items()}
    direct, report = _check(tmp_path, exports["current"], exports["baseline"], "--allow-missing-parents")
    artifacts = {
        side: stored(tmp_path, f"{side}-stored", document, "--allow-missing-parents")
        for side, document in sides.items()
    }
    again, from_artifacts = _check(tmp_path, artifacts["current"], artifacts["baseline"])
    assert direct.exit_code == again.exit_code == 3
    assert report == from_artifacts
    assert report["verdict"] == "INSUFFICIENT_EVIDENCE"
    # The count rules are one-sided: a step missing from the current run could be one more
    # failure, so nothing passes; one missing from the baseline could only lower an increase,
    # and there is none here. The tree cannot be compared with a step missing on either side.
    counts = "INSUFFICIENT_EVIDENCE" if partial_side == "current" else "PASS"
    assert {rule["rule_id"]: rule["outcome"] for rule in report["rules"]} == {
        "failures-not-increased": counts,
        "pattern-not-increased": counts,
        "topology-unchanged": "INSUFFICIENT_EVIDENCE",
    }
    gaps = report[partial_side]["capture_gaps"]
    assert {"code": "otlp.missing_span_parent", "count": 1} in gaps


# --- analyze ----------------------------------------------------------------------------------


def test_analyze_says_a_step_is_missing_and_the_duration_is_a_lower_bound():
    report = analyze(read(PARTIAL))
    assert [f"current: {MISSING_PARENT_FIDELITY_WARNING[:1].lower()}{MISSING_PARENT_FIDELITY_WARNING[1:]}"] == [
        w for w in report.warnings if "parent span" in w
    ]
    assert [w for w in report.warnings if w.startswith("wall_duration_ms")] == [
        "wall_duration_ms is a lower bound: a span missing from the export may have begun "
        "earlier or ended later."
    ]
    assert report.metrics.wall_duration_ms == 3000
    assert not any("parent span" in w or "wall_duration_ms" in w for w in analyze(normalize(ingest(WHOLE))).warnings)


def test_a_failed_span_without_its_parent_is_primary_unless_an_explicit_path_reaches_a_failure():
    assert [f.step.step_id for f in analyze(read(PARTIAL)).primary_failures] == ["tool"]
    linked = doc(
        span("first", failed=True),
        span("middle", at=1, links=["first"]),
        span("tool", "gone", at=2, kind="TOOL", failed=True, links=["middle"]),
    )
    report = analyze(read(linked))
    assert [f.step.step_id for f in report.primary_failures] == ["first"]
    assert [s.step_id for s in report.propagated_failures] == ["tool"]


@pytest.mark.parametrize("partial_side", ["current", "baseline"])
def test_a_comparison_with_a_missing_step_is_refused_by_the_library(partial_side):
    sides = {"current": normalize(ingest(WHOLE)), "baseline": normalize(ingest(WHOLE))}
    sides[partial_side] = read(PARTIAL)
    with pytest.raises(ValueError) as refusal:
        analyze(sides["current"], baseline=sides["baseline"])
    message = str(refusal.value)
    assert message.startswith(f"the {partial_side} trace was read with a parent span missing")
    assert "otlp.missing_span_parent" in message and "`tracegraph check`" in message


def test_other_gaps_that_may_omit_a_step_still_compare():
    dangling = normalize(ingest(doc(span("root"), {**span("tool", "root", at=1), "links": [{"traceId": "t1", "spanId": "gone"}]})))
    assert gap_counts(dangling) == {"otlp.unresolved_span_link": 1}
    assert analyze(dangling, baseline=normalize(ingest(WHOLE))).comparison is not None


@pytest.mark.parametrize("case", ["current export", "baseline export", "current artifact", "baseline artifact"])
def test_analyze_refuses_the_comparison_and_points_to_check(tmp_path, case):
    side, form = case.split()
    whole = write(tmp_path, "whole", WHOLE)
    partial = (
        write(tmp_path, "partial", PARTIAL)
        if form == "export"
        else stored(tmp_path, "partial", PARTIAL, "--allow-missing-parents")
    )
    current, baseline = (partial, whole) if side == "current" else (whole, partial)
    report = tmp_path / "report.json"
    report.write_text("kept", encoding="utf-8")
    flags = ["--allow-missing-parents"] if form == "export" else []
    result = cli("analyze", current, "--baseline", baseline, "--json-out", report, *flags)
    assert result.exit_code == 2, result.output
    message = flat(result.output)
    assert f"cannot compare these inputs: the {side} trace was read with a parent span missing" in message
    assert "`tracegraph check`" in message
    assert report.read_text(encoding="utf-8") == "kept"


def test_analyze_without_a_baseline_reads_the_export_as_it_reads_the_artifact(tmp_path):
    source = write(tmp_path, "partial", PARTIAL)
    assert cli("analyze", source).exit_code == 2
    direct, from_artifact = tmp_path / "direct.json", tmp_path / "from-artifact.json"
    assert cli("analyze", source, "--allow-missing-parents", "--json-out", direct).exit_code == 0
    art = stored(tmp_path, "partial-stored", PARTIAL, "--allow-missing-parents")
    assert cli("analyze", art, "--json-out", from_artifact).exit_code == 0
    assert direct.read_bytes() == from_artifact.read_bytes()
    # On an artifact the option changes nothing: the artifact records how it was read.
    again = tmp_path / "again.json"
    assert cli("analyze", art, "--allow-missing-parents", "--json-out", again).exit_code == 0
    assert again.read_bytes() == from_artifact.read_bytes()


def _commands(output):
    return [shlex.split(line.strip()) for line in output.splitlines() if line.strip().startswith("tracegraph ")]


@pytest.mark.parametrize("via_stdin", [False, True])
def test_the_ingest_command_analyze_prints_carries_the_option_when_it_was_needed(tmp_path, via_stdin):
    source = write(tmp_path, "partial", PARTIAL)
    text = source.read_text(encoding="utf-8")
    args = ["analyze", "-" if via_stdin else source, "--allow-missing-parents"]
    result = cli(*args, input=text if via_stdin else None)
    assert result.exit_code == 0, result.output
    command = _commands(result.output)[0]
    assert command[:2] == ["tracegraph", "ingest-otlp"] and command[-1] == "--allow-missing-parents"
    # Replaying the printed command on the same input works.
    target = tmp_path / "replayed.json"
    replay = [arg if not arg.startswith("--out=") else f"--out={target}" for arg in command[1:]]
    assert cli(*replay, input=text if via_stdin else None).exit_code == 0
    assert gap_counts(artifact.load(target)) == {"otlp.missing_span_parent": 1}


def test_the_ingest_command_does_not_carry_the_option_for_a_complete_trace(tmp_path):
    failing = doc(span("root"), span("tool", "root", at=1, kind="TOOL", failed=True))
    result = cli("analyze", write(tmp_path, "whole", failing), "--allow-missing-parents")
    assert result.exit_code == 0, result.output
    assert "--allow-missing-parents" not in _commands(result.output)[0]


def test_summarize_counts_the_trace_as_one_that_may_hide_matches(tmp_path):
    out = tmp_path / "summary.json"
    result = cli("summarize", "tool-failure", stored(tmp_path, "partial", PARTIAL, "--allow-missing-parents"),
                 stored(tmp_path, "whole", doc(span("root", trace="t2"))), "--out", out)
    assert result.exit_code == 0, result.output
    coverage = json.loads(out.read_text(encoding="utf-8"))["coverage"]
    assert (coverage["traces_may_hide_matches"], coverage["traces_with_disclosed_gaps"]) == (1, 1)


def test_an_empty_phoenix_spelling_does_not_hide_the_parent_the_other_names():
    def phoenix(sid, **parent):
        return {"id": sid, "context": {"trace_id": "p1", "span_id": sid}, "name": sid,
                "span_kind": "CHAIN", "status_code": "OK", **parent}

    def read_child(**parent):
        export = {"traceId": "p1", "spans": [phoenix("root"), phoenix("child", **parent)]}
        return edges(PhoenixExportAdapter(export).ingest("p1"))

    for empty in (None, ""):
        assert read_child(parent_id=empty, parentId="root") == {
            ("child", "root"): EdgeOrigin.SPAN_PARENT_FALLBACK
        }
    with pytest.raises(ValueError, match="not in trace"):
        read_child(parent_id="", parentId="gone")
    for parents in ({"parent_id": "", "parentId": 0}, {"parent_id": 0, "parentId": "root"}):
        with pytest.raises(ValueError, match="parentSpanId that is not a string"):
            read_child(**parents)
    # With a parent under each, the first is read, as before.
    assert read_child(parent_id="root", parentId="elsewhere") == {
        ("child", "root"): EdgeOrigin.SPAN_PARENT_FALLBACK
    }


def test_a_phoenix_export_is_refused_as_before(tmp_path):
    export = {
        "traceId": "p1",
        "status": "OK",
        "spans": [
            {
                "id": "tool",
                "context": {"trace_id": "p1", "span_id": "tool"},
                "parent_id": "gone",
                "name": "tool",
                "span_kind": "TOOL",
                "start_time": "2026-07-14T00:00:00Z",
                "end_time": "2026-07-14T00:00:01Z",
                "status_code": "OK",
                "attributes": {},
            }
        ],
    }
    source = tmp_path / "phoenix.export"
    source.write_text(json.dumps(export), encoding="utf-8")
    for flags in ([], ["--allow-missing-parents"]):
        result = cli("analyze", source, *flags)
        assert result.exit_code == 2 and "not in trace" in flat(result.output)


# --- ingest-otlp ------------------------------------------------------------------------------


def test_ingest_otlp_refuses_by_default_and_reads_with_the_option(tmp_path):
    source, target = write(tmp_path, "partial", PARTIAL), tmp_path / "out.json"
    refused = cli("ingest-otlp", "--file", source, "--out", target)
    assert refused.exit_code == 2 and "not in trace" in flat(refused.output) and not target.exists()
    result = cli("ingest-otlp", "--file", source, "--out", target, "--allow-missing-parents")
    assert result.exit_code == 0, result.output
    assert WARNING.format(1) in flat(result.output)
    assert gap_counts(artifact.load(target)) == {"otlp.missing_span_parent": 1}


def test_out_dir_leaves_such_a_trace_out_unless_asked(tmp_path):
    other = [span("root2", trace="t2"), span("tool2", "gone", at=1, trace="t2"),
             span("tool3", "gone", at=2, trace="t2")]
    both = doc(*PARTIAL["resourceSpans"][0]["scopeSpans"][0]["spans"], *other,
               span("root3", trace="t3"), span("child3", "root3", at=1, trace="t3"))
    source = write(tmp_path, "both", both)
    plain, allowed = tmp_path / "plain", tmp_path / "allowed"
    result = cli("ingest-otlp", "--file", source, "--out-dir", plain)
    assert result.exit_code == 0, result.output
    assert sorted(path.name for path in plain.iterdir()) == ["t3.json"]
    assert "2 of 3 trace(s) could not be read" in flat(result.output)
    assert cli("ingest-otlp", "--file", source, "--out-dir", tmp_path / "strict", "--strict").exit_code == 2

    result = cli("ingest-otlp", "--file", source, "--out-dir", allowed, "--allow-missing-parents", "--strict")
    assert result.exit_code == 0, result.output
    assert sorted(path.name for path in allowed.iterdir()) == ["t1.json", "t2.json", "t3.json"]
    output = flat(result.output)
    assert output.count("name a parent span that is not in the export") == 1
    # Spans, not traces: one in t1 and two in t2.
    assert f"in 2 trace(s): {WARNING.format(3)}" in output
    assert (allowed / "t3.json").read_bytes() == (plain / "t3.json").read_bytes()


# --- inspect, explain, query, the memo --------------------------------------------------------


def test_inspect_says_so_once_below_the_tree(tmp_path):
    result = cli("inspect", stored(tmp_path, "partial", PARTIAL, "--allow-missing-parents"))
    assert result.exit_code == 0, result.output
    assert flat(result.output).count(MISSING_PARENT_FIDELITY_WARNING) == 1
    result = cli("inspect", stored(tmp_path, "whole", WHOLE))
    assert "parent span" not in flat(result.output)


def test_explain_does_not_call_a_step_a_root_in_such_a_trace(tmp_path):
    linked = doc(*PARTIAL["resourceSpans"][0]["scopeSpans"][0]["spans"], span("late", "gone", at=3, links=["child"]))
    art = stored(tmp_path, "partial", linked, "--allow-missing-parents")
    for step, chain in (("root", False), ("tool", False), ("late", True)):
        output = flat(cli("explain", art, step).output)
        # The gap is recorded for the trace, so the genuine root gets the same line.
        assert output.count(MISSING_PARENT_FIDELITY_WARNING) == 1, step
        assert ("no recorded causes" in output) is not chain
        assert "root step" not in output
    whole = flat(cli("explain", stored(tmp_path, "whole", WHOLE), "root").output)
    assert "no causes (this is a root step)" in whole and "parent span" not in whole


def test_query_explain_says_the_same(tmp_path):
    # Two matches: a failed genuine root, and a failed span without its parent that a link
    # ties to `child`.
    document = doc(
        span("root", kind="TOOL", failed=True),
        span("child", "root", at=1),
        span("late", "gone", at=3, kind="TOOL", failed=True, links=["child"]),
    )
    result = cli("query", "tool-failure", stored(tmp_path, "partial", document, "--allow-missing-parents"), "--explain")
    assert result.exit_code == 0, result.output
    output = flat(result.output)
    assert "t1: root ← (no recorded causes) ⚠" in output and "root step" not in output
    assert "t1: late ← child (step 1) ← root (step 0) ⚠" in output
    assert output.count(MISSING_PARENT_FIDELITY_WARNING) == 2  # once per match shown

    complete = doc(span("root", kind="TOOL", failed=True), span("child", "root", at=1))
    result = cli("query", "tool-failure", stored(tmp_path, "whole", complete), "--explain")
    assert result.exit_code == 0, result.output
    assert "(no causes — matched effect is a root step)" in flat(result.output)
    assert "parent span" not in flat(result.output)


@pytest.mark.parametrize("failed", [True, False])
def test_the_incident_memo_discloses_the_missing_step(tmp_path, failed):
    document = doc(span("root"), span("tool", "gone", at=1, kind="TOOL", failed=failed))
    memo = tmp_path / "memo.md"
    art = stored(tmp_path, "partial", document, "--allow-missing-parents")
    assert cli("export-incident-memo", art, "--out", memo).exit_code == 0
    text = memo.read_text(encoding="utf-8")
    assert ("No step-level errors detected." in text) is not failed
    assert text.count(f"- {MISSING_PARENT_FIDELITY_WARNING}") == 1
