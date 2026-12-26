"""`query` and `diff` say on stderr when what was not recorded could change their answer (#230)."""

from __future__ import annotations

from pathlib import Path

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver
from test_check import _trace
from tiny_agent import run
from typer.testing import CliRunner

from tracegraph import artifact, cli
from tracegraph.analysis import PRESETS, check
from tracegraph.cli import app
from tracegraph.model import STEP_OMITTING_GAP_CODES, StepKind, StepStatus

runner = CliRunner()
CHAIN, TOOL = StepKind.CHAIN, StepKind.TOOL
OK, ERROR, UNSET = StepStatus.OK, StepStatus.ERROR, StepStatus.UNSET
CLAUDE_CODE = Path(__file__).parent / "fixtures" / "claude_code"
MISSING = "otlp.missing_span_parent"
CLEAN = [("s0", CHAIN, "plan", OK), ("s1", TOOL, "search", OK)]
FAILED = [("s0", CHAIN, "plan", OK), ("s1", TOOL, "search", ERROR)]
REPEAT = "tool-repeat-failure-heuristic"
PLAN = ("s1", CHAIN, "plan", OK)
SCOPE = ". The verdict covers the recorded steps only.\n"


def _save(tmp_path, tid, steps=CLEAN, **kwargs):
    """A linear trace, each step caused by the one before."""
    path = tmp_path / f"{tid}.json"
    edges = [(steps[i][0], steps[i - 1][0]) for i in range(1, len(steps))]
    artifact.save(_trace(tid, steps, edges, **kwargs), path)
    return path


def _query(preset, *paths, code=1):
    res = runner.invoke(app, ["query", preset, *map(str, paths)])
    assert res.exit_code == code, res.output
    assert ("no matches" in res.stdout) is (code == 1)
    assert "warning" not in res.stdout
    return res.stderr


def _warning(hidden, searched):
    return (
        f"warning: {hidden} of {searched} trace(s) searched may hold a match that is not visible: "
        "a step or a failure may be missing, or a value this pattern reads is unknown.\n"
    )


# --- query -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "code", [*sorted(STEP_OMITTING_GAP_CODES), "langgraph.rewritten_error_channel", "future.unknown_gap"]
)
def test_query_counts_a_trace_whose_gap_may_hide_a_step_or_a_failure(tmp_path, code):
    gap, clean = _save(tmp_path, "gap", gaps={code: 1}), _save(tmp_path, "clean")
    assert _query("tool-failure", gap, clean) == _warning(1, 2)


@pytest.mark.parametrize("code", ["otlp.foreign_trace_link", "otlp.unreadable_token_count"])
def test_query_is_silent_for_a_gap_that_hides_no_match(tmp_path, code):
    assert _query("tool-failure", _save(tmp_path, "gap", gaps={code: 1})) == ""


@pytest.mark.parametrize("order", [("a-gap", "b-hit"), ("b-gap", "a-hit")])
def test_query_is_silent_once_anything_matched(tmp_path, order):
    gap, hit = order
    paths = sorted([_save(tmp_path, gap, gaps={MISSING: 1}), _save(tmp_path, hit, FAILED)])
    assert _query("tool-failure", *paths, code=0) == ""


def test_query_counts_a_trace_whose_error_text_is_unknown(tmp_path):
    redacted = [CLEAN[0], ("s1", TOOL, "search", ERROR, ["error_msg"], None)]
    path = _save(tmp_path, "redacted", redacted)
    assert _query("timeout", path) == _warning(1, 1)
    # The same step decides a pattern that does not read the text.
    assert _query("tool-failure", path, code=0) == ""


@pytest.mark.parametrize(
    ("preset", "steps"),
    [
        # Only the first of the two steps has an unknown field.
        ("plan-then-tool-failure", [("s0", CHAIN, None, OK, ["name"]), ("s1", TOOL, "search", ERROR)]),
        # A back-reference makes the name of the step it points to matter too.
        (REPEAT, [("s0", TOOL, None, OK, ["name"]), PLAN, ("s2", TOOL, "search", ERROR)]),
        (REPEAT, [("s0", TOOL, "search", OK), PLAN, ("s2", TOOL, None, ERROR, ["name"])]),
        (REPEAT, [("s0", CHAIN, "search", OK, ["kind"]), PLAN, ("s2", TOOL, "search", ERROR)]),
    ],
)
def test_query_counts_a_trace_in_which_one_step_of_several_is_unknown(tmp_path, preset, steps):
    assert _query(preset, _save(tmp_path, "t", steps)) == _warning(1, 1)


@pytest.mark.parametrize(
    ("preset", "steps"),
    [
        # One hop apart, where the pattern needs two.
        (REPEAT, [("s0", TOOL, None, OK, ["name"]), ("s1", TOOL, "search", ERROR)]),
        # Both names are known and differ.
        (REPEAT, [("s0", CHAIN, "fetch", OK, ["kind"]), PLAN, ("s2", TOOL, "search", ERROR)]),
        # One failure cannot be both of two failed steps.
        ("repeated-agent-failure", [("s0", CHAIN, None, OK), ("s1", CHAIN, None, ERROR, ["kind", "name"])]),
    ],
)
def test_query_is_silent_when_the_recorded_path_rules_a_match_out(tmp_path, preset, steps):
    assert _query(preset, _save(tmp_path, "t", steps)) == ""


def test_query_is_silent_when_the_possible_steps_are_not_connected(tmp_path):
    steps = [("s0", TOOL, None, OK, ["name"]), PLAN, ("s2", TOOL, "search", ERROR)]
    path = tmp_path / "t.json"
    artifact.save(_trace("t", steps, [("s1", "s0")]), path)
    assert _query(REPEAT, path) == ""


def test_the_rule_does_not_compare_every_pair_of_names(monkeypatch):
    # All failed, of unknown kind, every name different: no match, and no walk between them.
    n = 300
    steps = [(f"s{i}", CHAIN, f"n{i}", ERROR, ["kind"]) for i in range(n)]
    trace = _trace("t", steps, [(f"s{i}", f"s{i - 1}") for i in range(1, n)])
    calls = []
    real = check._satisfies_known
    monkeypatch.setattr(check, "_satisfies_known", lambda *a: calls.append(1) or real(*a))
    for preset in (REPEAT, "repeated-agent-failure"):
        calls.clear()
        assert not check._match_may_be_invisible(trace, PRESETS[preset])
        assert len(calls) <= 10 * n


# --- the same through the adapters -----------------------------------------------------------


def test_query_on_real_langgraph_runs_warns_only_where_a_kind_decides(tmp_path):
    # `A` fails once in call_tool, `B` succeeds; every loop step's kind and name are unknown.
    with SqliteSaver.from_conn_string(str(tmp_path / "t.db")) as saver:
        for thread, text in (("A", "boom"), ("B", "hello")):
            run(saver, thread, text)
    warned = {}
    for thread in "AB":
        out = tmp_path / f"{thread}.json"
        args = ["ingest", "--sqlite", str(tmp_path / "t.db"), "--thread", thread, "--out", str(out)]
        assert runner.invoke(app, args).exit_code == 0
        warned[thread] = {
            preset for preset in PRESETS
            if "not visible" in runner.invoke(app, ["query", preset, str(out)]).stderr
        }
    # The step before the failed one may have been an agent. Nothing else could have matched.
    assert warned == {"A": {"gate-failure-after-success"}, "B": set()}


@pytest.mark.parametrize(
    ("fixture", "flags", "preset"),
    [("fail-then-ok", ["--redact-errors"], "timeout"), ("no-root", ["--allow-missing-parents"], "tool-failure")],
)
def test_query_on_a_real_claude_code_export(tmp_path, fixture, flags, preset):
    source, out = CLAUDE_CODE / f"{fixture}.otlp.jsonl", tmp_path / "t.json"
    args = ["ingest-otlp", "--file", str(source), "--out", str(out), *flags]
    assert runner.invoke(app, args).exit_code == 0
    assert _query(preset, out) == _warning(1, 1)


@pytest.mark.parametrize("preset", sorted(PRESETS))
def test_query_is_silent_when_no_step_could_be_the_failure(tmp_path, preset):
    # As the LangGraph adapter records a run that succeeded: loop checkpoints of unknown kind.
    steps = [("s0", CHAIN, None, OK, ["kind", "name"]), ("s1", CHAIN, "plan", OK, ["kind"])]
    assert _query(preset, _save(tmp_path, "ok", steps, source="langgraph")) == ""


def test_query_does_not_warn_for_a_missing_capture_record_alone(tmp_path):
    assert _query("tool-failure", _save(tmp_path, "old", capture=False)) == ""
    unset = [CLEAN[0], ("s1", TOOL, "search", UNSET)]
    assert _query("tool-failure", _save(tmp_path, "unset", unset, capture=False)) == _warning(1, 1)


def test_query_counts_only_the_traces_it_searched(tmp_path):
    _save(tmp_path, "gap", gaps={MISSING: 1})
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    err = _query("tool-failure", tmp_path)
    assert "broken.json" in err and err.endswith(_warning(1, 1))


def test_query_errors_come_without_the_warning(tmp_path, monkeypatch):
    gap = _save(tmp_path, "gap", gaps={MISSING: 1})
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    twin = tmp_path / "twin.json"
    twin.write_bytes(gap.read_bytes())
    for args in ([gap, broken], [gap, twin], ["--strict", tmp_path]):
        res = runner.invoke(app, ["query", "tool-failure", *map(str, args)])
        assert res.exit_code == 2 and "not visible" not in res.output

    def fail(*_args, **_kwargs):
        raise RuntimeError("search broke")

    # A failure of the rule itself is deferred like one of the matcher: a load error comes first.
    monkeypatch.setattr(cli, "_match_may_be_invisible", fail)
    res = runner.invoke(app, ["query", "tool-failure", str(gap)])
    assert str(res.exception) == "search broke" and "not visible" not in res.output
    res = runner.invoke(app, ["query", "tool-failure", str(gap), str(broken)])
    assert res.exit_code == 2 and "broken.json" in res.output


def test_query_limit_does_not_change_the_warning(tmp_path):
    gap, hit = _save(tmp_path, "gap", gaps={MISSING: 1}), _save(tmp_path, "hit", FAILED)
    assert _query("tool-failure", gap, "--limit", "1") == _warning(1, 1)
    assert _query("tool-failure", gap, hit, "--limit", "1", code=0) == ""


@pytest.mark.cypher
@pytest.mark.parametrize("preset", ["tool-failure", "repeated-agent-failure"])
def test_query_warns_the_same_with_the_ladybug_backend(tmp_path, preset):
    pytest.importorskip("ladybug")
    path = _save(tmp_path, "gap", gaps={MISSING: 1})
    assert _query(preset, path, "--backend", "ladybug", "--limit", "1").endswith(_warning(1, 1))


# --- diff ------------------------------------------------------------------------------------


def _diff(a, b, *flags, code=0):
    res = runner.invoke(app, ["diff", str(a), str(b), *flags])
    assert res.exit_code == code, res.output
    assert "warning" not in res.stdout
    return res.stderr


@pytest.mark.parametrize("flags", [(), ("--structure",)])
def test_diff_names_the_run_that_may_be_missing_a_step(tmp_path, flags):
    clean = _save(tmp_path, "clean")
    gap = _save(tmp_path, "gap", gaps={MISSING: 1})
    other = _save(tmp_path, "other", gaps={"otlp.unscoped_span_link": 2, "future.unknown_gap": 1})
    a = f"run A may be missing a step ({MISSING})"
    b = "run B may be missing a step (future.unknown_gap, otlp.unscoped_span_link)"
    assert _diff(gap, clean, *flags) == f"warning: {a}{SCOPE}"
    assert _diff(clean, other, *flags) == f"warning: {b}{SCOPE}"
    assert _diff(gap, other, *flags) == f"warning: {a}; {b}{SCOPE}"
    assert _diff(clean, clean, *flags) == ""


def test_diff_warns_when_the_runs_differ_too(tmp_path):
    gap = _save(tmp_path, "gap", gaps={MISSING: 1})
    longer = _save(tmp_path, "longer", [*CLEAN, ("s2", CHAIN, "end", OK)])
    assert _diff(gap, longer, code=1) == f"warning: run A may be missing a step ({MISSING}){SCOPE}"


@pytest.mark.parametrize(
    "kwargs",
    [{"gaps": {"langgraph.rewritten_error_channel": 1}}, {"gaps": {"otlp.foreign_trace_link": 1}}, {"capture": False}],
)
def test_diff_is_silent_when_no_step_may_be_missing(tmp_path, kwargs):
    assert _diff(_save(tmp_path, "a", **kwargs), _save(tmp_path, "b")) == ""
