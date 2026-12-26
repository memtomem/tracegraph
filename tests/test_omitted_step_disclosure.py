"""Every command that shows a trace says so when a capture gap may omit a step (#242)."""

from __future__ import annotations

import json

import pytest
from test_check import _trace
from typer.testing import CliRunner

from tracegraph import artifact
from tracegraph.analysis.diagnose import MISSING_PARENT_FIDELITY_WARNING
from tracegraph.cli import app
from tracegraph.model import CAPTURE_GAP_CODES, STEP_OMITTING_GAP_CODES, StepKind, StepStatus

MISSING = "otlp.missing_span_parent"
UNKNOWN = "customer.private_project_123"
NAMED = [*sorted(STEP_OMITTING_GAP_CODES - {MISSING}), UNKNOWN]
STEPS = [("s0", StepKind.TOOL, "fetch", StepStatus.ERROR), ("s1", StepKind.TOOL, "search", StepStatus.ERROR)]
VIEWS = ("inspect", "explain", "explain-chain", "query", "analyze", "json", "memo")


def _show(tmp_path, view, gaps, **kwargs):
    """What ``view`` says about a two-step trace with ``gaps``, unwrapped."""
    path, out = tmp_path / "t.json", tmp_path / "out"
    artifact.save(_trace("t", STEPS, [("s1", "s0")], gaps=gaps, **kwargs), path)
    args = {
        "inspect": ["inspect", path],
        "explain": ["explain", path, "s0"],
        "explain-chain": ["explain", path, "s1"],
        "query": ["query", "tool-failure", path, "--explain", "--limit", "1"],
        "analyze": ["analyze", path],
        "json": ["analyze", path, "--json-out", out],
        "memo": ["export-incident-memo", path, "--out", out],
    }[view]
    result = CliRunner().invoke(app, [str(arg) for arg in args])
    assert result.exit_code == 0, result.output
    if view == "json":
        return "\n".join(json.loads(out.read_text())["warnings"])
    return " ".join((out.read_text() if view == "memo" else result.output).split())


def _sentence(*codes):
    return (
        f"step may be missing from this trace ({', '.join(codes)}); the steps, matches and causes "
        "shown are those recorded."
    )


@pytest.mark.parametrize("view", VIEWS)
@pytest.mark.parametrize("code", NAMED)
def test_each_view_names_the_gap_once(tmp_path, view, code):
    shown = "1 unrecognized gap code(s)" if view == "memo" and code == UNKNOWN else code
    output = _show(tmp_path, view, {code: 2})
    assert output.count(_sentence(shown)) == 1
    assert MISSING_PARENT_FIDELITY_WARNING[1:] not in output


@pytest.mark.parametrize("view", VIEWS)
def test_several_gaps_share_one_line_and_a_missing_parent_keeps_its_own(tmp_path, view):
    codes = ["langgraph.unknown_send_target", "otlp.unresolved_span_link"]
    output = _show(tmp_path, view, dict.fromkeys([MISSING, *codes], 1))
    assert output.count(_sentence(*codes)) == 1
    assert output.count(MISSING_PARENT_FIDELITY_WARNING[1:]) == 1
    assert "may be missing from this trace" not in _show(tmp_path, view, {MISSING: 1})


def test_query_explain_says_so_under_every_match(tmp_path):
    # One match without causes and one with a recorded cause.
    code, path = "otlp.unresolved_span_link", tmp_path / "t.json"
    artifact.save(_trace("t", STEPS, [("s1", "s0")], gaps={code: 1}), path)
    result = CliRunner().invoke(app, ["query", "tool-failure", str(path), "--explain"])
    first, second = " ".join(result.output.split()).split("t: ")[1:]
    assert "no recorded causes" in first and "← fetch" in second
    assert (first.count(_sentence(code)), second.count(_sentence(code))) == (1, 1)


def test_the_memo_never_holds_a_code_it_does_not_know(tmp_path):
    known = "otlp.unresolved_span_link"
    memo = _show(tmp_path, "memo", {UNKNOWN: 1, "future.other": 1, known: 1})
    assert _sentence(known, "2 unrecognized gap code(s)") in memo
    assert "private_project" not in memo and "future.other" not in memo


@pytest.mark.parametrize("view", VIEWS)
def test_a_trace_without_such_a_gap_reads_as_before(tmp_path, view):
    clean = _show(tmp_path, view, {})
    assert "may be missing from this trace" not in clean
    others = CAPTURE_GAP_CODES - STEP_OMITTING_GAP_CODES
    assert "may be missing from this trace" not in _show(tmp_path, view, dict.fromkeys(others, 1))
    # An artifact from before the capture record existed says nothing either way.
    assert "may be missing from this trace" not in _show(tmp_path, view, None, capture=False)


@pytest.mark.parametrize("code", [MISSING, *NAMED])
def test_a_step_without_causes_is_not_called_a_root_when_one_may_be_missing(tmp_path, code):
    others = dict.fromkeys(CAPTURE_GAP_CODES - STEP_OMITTING_GAP_CODES, 1)
    for view in ("explain", "query"):
        for clean in (_show(tmp_path, view, {}), _show(tmp_path, view, others),
                      _show(tmp_path, view, None, capture=False)):
            assert "root step" in clean and "no recorded causes" not in clean
        output = _show(tmp_path, view, {code: 1})
        assert "no recorded causes" in output and "root step" not in output


def test_both_sides_of_a_comparison_are_named(tmp_path):
    current, baseline, out = (tmp_path / name for name in ("a.json", "b.json", "out.json"))
    artifact.save(_trace("a", STEPS, [("s1", "s0")], gaps={"otlp.unresolved_span_link": 1}), current)
    artifact.save(_trace("b", STEPS, [("s1", "s0")], gaps={"otlp.unscoped_span_link": 1}), baseline)
    args = ["analyze", str(current), "--baseline", str(baseline), "--json-out", str(out)]
    assert CliRunner().invoke(app, args).exit_code == 0
    warnings = json.loads(out.read_text())["warnings"]
    assert "current: a " + _sentence("otlp.unresolved_span_link") in warnings
    assert "baseline: a " + _sentence("otlp.unscoped_span_link") in warnings
