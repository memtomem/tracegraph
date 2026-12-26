"""`analyze --baseline` gives no difference of counts or totals when a step may be missing (#256)."""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator
import pytest
from test_check import _trace
from test_langgraph_scheduled import CONFIG, NULL_TASK, _completed_linear, _ingest
from langgraph.checkpoint.memory import InMemorySaver
from typer.testing import CliRunner

from tracegraph import artifact
from tracegraph.analysis.diagnose import analyze, dumps
from tracegraph.cli import app
from tracegraph.model import CAPTURE_GAP_CODES, STEP_OMITTING_GAP_CODES, StepEvidence, StepKind, StepStatus
from tracegraph.normalize import normalize

SCHEMA = json.loads((Path(__file__).parents[1] / "contracts" / "analysis-report.schema.json").read_text())
CHAIN, LLM, TOOL = StepKind.CHAIN, StepKind.LLM, StepKind.TOOL
OK, ERROR = StepStatus.OK, StepStatus.ERROR
MISSING = "otlp.missing_span_parent"
GAP = "otlp.unresolved_span_link"
CODES = [*sorted(STEP_OMITTING_GAP_CODES - {MISSING}), "future.unknown_gap"]
METRICS = ("wall_duration_ms", "prompt_tokens", "completion_tokens", "total_tokens", "total_cost")
PLAN = ("p", CHAIN, "plan", OK)
FIRST, SECOND = ("a", TOOL, "search", ERROR), ("b", TOOL, "search", OK)


def _run(*steps, gaps=None, **kwargs):
    """A plan and its children; every step reports its times, tokens and cost."""
    nt = _trace("t", [PLAN, *steps], [(step[0], "p") for step in steps], gaps=gaps, **kwargs)
    for i, step in enumerate(nt.steps):
        step.ts = f"2026-01-01T00:00:0{i}Z"
        step.evidence = StepEvidence(
            prompt_tokens=10, completion_tokens=5, total_tokens=15, total_cost="0.1",
            cost_currency="USD", end_ts=f"2026-01-01T00:00:0{i + 1}Z",
        )
    return nt


def _compare(current, baseline):
    report = analyze(current, baseline=baseline)
    Draft202012Validator(SCHEMA).validate(json.loads(dumps(report)))
    notes = [w for w in report.warnings if "pattern count and metric deltas unavailable" in w]
    return report.comparison, notes, report.warnings


@pytest.mark.parametrize("code", CODES)
@pytest.mark.parametrize(
    ("sides", "named"),
    [(("current",), "the current trace"), (("baseline",), "the baseline trace"),
     (("current", "baseline"), "the current and the baseline trace")],
)
def test_no_count_or_total_is_compared_when_a_step_may_be_missing(code, sides, named):
    current = _run(SECOND, gaps={code: 1} if "current" in sides else None)
    baseline = _run(FIRST, SECOND, gaps={code: 1} if "baseline" in sides else None)
    comparison, notes, warnings = _compare(current, baseline)
    assert comparison.pattern_count_deltas == {}
    assert comparison.metric_deltas == dict.fromkeys(METRICS)
    assert len(notes) == 1 and f"may be missing from {named}, so" in notes[0]
    assert not any("currencies" in warning for warning in warnings)


def test_a_step_that_took_a_missing_siblings_place_is_listed_and_qualified():
    # `b` succeeded in both runs. Without its earlier sibling it is compared with `a`.
    comparison, [note], _ = _compare(_run(SECOND, gaps={GAP: 1}), _run(FIRST, SECOND))
    assert [(c.name, c.before, c.after) for c in comparison.behavior_changes] == [
        ("search", "error", "ok"), ("search", "ok", None)
    ]
    assert not comparison.topology_identical and comparison.topology_changes
    assert note.endswith("a step shown as missing or changed may be neither.")


@pytest.mark.parametrize(
    "gaps", [None, dict.fromkeys(CAPTURE_GAP_CODES - STEP_OMITTING_GAP_CODES, 1)]
)
def test_other_traces_are_compared_as_before(gaps):
    comparison, notes, _ = _compare(_run(SECOND, gaps=gaps), _run(FIRST, SECOND))
    assert comparison.pattern_count_deltas["tool-failure"] == -1
    assert comparison.metric_deltas == dict(zip(METRICS, (-1000.0, -10, -5, -15, "-0.1"), strict=True))
    assert notes == []


def test_a_trace_without_a_capture_record_is_compared_as_before():
    comparison, notes, _ = _compare(_run(SECOND, capture=False), _run(FIRST, SECOND, capture=False))
    assert comparison.metric_deltas["total_tokens"] == -15 and notes == []


def test_a_partial_duration_is_reported_once_and_not_again_as_a_delta():
    baseline = _run(FIRST, SECOND)
    baseline.steps[1].evidence.end_ts = None
    _, notes, warnings = _compare(_run(SECOND, gaps={GAP: 1}), baseline)
    assert len(notes) == 1
    assert sum(w.startswith("baseline: wall_duration_ms is a lower bound") for w in warnings) == 1
    assert not any("covers only part" in w for w in warnings)


@pytest.mark.parametrize("currency", ["EUR", None])
def test_costs_in_other_currencies_are_disclosed_as_well(currency):
    baseline = _run(FIRST, SECOND)
    for step in baseline.steps:
        step.evidence.cost_currency = currency
    for gaps in (None, {GAP: 1}):
        _, notes, warnings = _compare(_run(SECOND, gaps=gaps), baseline)
        assert len(notes) == (gaps is not None)
        assert sum("costs are never converted." in w for w in warnings) == 1


def test_the_baselines_own_notes_are_kept():
    baseline = _run(FIRST, SECOND)
    baseline.steps[1].evidence.total_cost = "unreadable"
    _, notes, warnings = _compare(_run(SECOND, gaps={GAP: 1}), baseline)
    assert len(notes) == 1
    assert any(w.startswith("baseline: total_cost unavailable") for w in warnings)


def test_a_real_langgraph_run_with_an_unapplied_goto_withholds_the_deltas():
    # Conservative: the task that never ran has no outcome, but `check` cannot tell it apart either.
    saver = InMemorySaver()
    graph = _completed_linear(saver)
    complete = normalize(_ingest(saver, graph))
    saver.put_writes(saver.get_tuple(CONFIG).config, [("branch:to:a", None)], NULL_TASK)
    waiting = normalize(_ingest(saver, graph))
    assert _compare(complete, complete)[0].pattern_count_deltas["error"] == 0
    comparison, notes, _ = _compare(waiting, complete)
    assert comparison.pattern_count_deltas == {} and len(notes) == 1


# --- the text output -------------------------------------------------------------------------


def _text(tmp_path, current, baseline):
    paths = tmp_path / "current.json", tmp_path / "baseline.json"
    for path, nt in zip(paths, (current, baseline), strict=True):
        artifact.save(nt, path)
    return CliRunner().invoke(app, ["analyze", str(paths[0]), "--baseline", str(paths[1])])


@pytest.mark.parametrize("code", CODES)
@pytest.mark.parametrize("side", ["current", "baseline"])
def test_the_command_still_compares(tmp_path, code, side):
    gaps = {side: {code: 1}}
    result = _text(tmp_path, _run(SECOND, gaps=gaps.get("current")),
                   _run(FIRST, SECOND, gaps=gaps.get("baseline")))
    assert result.exit_code == 0, result.output
    assert "Compared with baseline (recorded steps only)" in result.output


def test_the_text_output_says_unavailable_even_for_identical_runs(tmp_path):
    result = _text(tmp_path, _run(FIRST, gaps={GAP: 1}), _run(FIRST, gaps={GAP: 1}))
    assert result.exit_code == 0, result.output
    assert "Compared with baseline (recorded steps only)\n  topology: identical\n" in result.output
    assert "  pattern deltas: unavailable\n" in result.output
    assert "wall=unavailable · tokens=unavailable · cost=unavailable" in result.output


def test_the_text_output_of_complete_runs_does_not_change(tmp_path):
    result = _text(tmp_path, _run(FIRST), _run(FIRST))
    assert "Compared with baseline\n  topology: identical\n  telemetry delta: wall=+0 ms" in result.output
    assert "pattern deltas" not in result.output
    changed = _text(tmp_path, _run(SECOND), _run(FIRST, SECOND)).output
    assert "tool-failure=-1" in changed and "tokens=-15" in changed


def test_a_missing_parent_is_still_refused(tmp_path):
    result = _text(tmp_path, _run(SECOND, gaps={MISSING: 1, GAP: 1}), _run(FIRST, SECOND))
    assert result.exit_code == 2 and "cannot compare" in result.output
