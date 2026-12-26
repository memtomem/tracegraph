"""When `check` and `summarize` treat a match as possibly hidden (#243): only when resolving an
unknown field could add one, never because of an unknown that no path could use."""

from __future__ import annotations

from itertools import product
from math import prod
import random

from langgraph.checkpoint.sqlite import SqliteSaver
import pytest
from test_check import _one, _run, _trace, pattern
from tiny_agent import run
from typer.testing import CliRunner

from tracegraph import artifact
from tracegraph.analysis import PRESETS, check
from tracegraph.analysis.check import _constrained, _could_be_hidden, _known
from tracegraph.analysis.motifs import MotifAggregator
from tracegraph.analysis.patterns import find_matches
from tracegraph.cli import app
from tracegraph.model import STEP_OMITTING_GAP_CODES, StepKind, StepStatus

AGENT, CHAIN, TOOL = StepKind.AGENT, StepKind.CHAIN, StepKind.TOOL
OK, ERROR, UNSET = StepStatus.OK, StepStatus.ERROR, StepStatus.UNSET
TIMEOUT = "timeout"
NAMES = ("a", "b", "plan", "gate:x", "retry:a")
PLAN, FAILURE = ("s0", CHAIN, "plan", OK), ("s1", TOOL, "search", ERROR)
LOOP = ("s1", CHAIN, "loop", OK, ["kind", "name"])
EDGE = [("s1", "s0")]


def _values(step):
    """The (kind, name, status, message) values that stand for all the step could turn out to have.

    Presets only ask for a value, never against one, so what no preset names (an LLM step, another
    message) can match no more than the values here.
    """
    kinds = [step.kind] if _known(step, "kind") else [AGENT, CHAIN, TOOL]
    names = [step.name] if _known(step, "name") else [*NAMES, "other"]
    statuses = [step.status] if _known(step, "status") else [OK, ERROR]
    known = _known(step, "error_msg")
    return [
        (kind, name, status, step.error_msg if known else TIMEOUT if status is ERROR else None)
        for kind, name, status in product(kinds, names, statuses)
    ]


def _another_match_possible(nt, preset):
    steps = nt.steps_by_id()
    confirmed = {
        tuple(path) for path in find_matches(nt, preset)
        if all(_known(steps[sid], field)
               for sid, fields in zip(path, _constrained(preset), strict=True) for field in fields)
    }
    resolved = nt.model_copy(deep=True)
    for values in product(*(_values(step) for step in nt.steps)):
        for step, (step.kind, step.name, step.status, step.error_msg) in zip(
            resolved.steps, values, strict=True
        ):
            step.unknown_fields = []
        if any(tuple(path) not in confirmed for path in find_matches(resolved, preset)):
            return True
    return False


def _random_trace(rng, preset):
    """A short trace, each step leaning towards the preset's step at its place: drawn evenly, a
    strict preset of three steps would hardly ever have a path."""
    steps = []
    for i in range(rng.randint(1, 4)):
        kind, name, status = rng.choice([AGENT, CHAIN, TOOL]), rng.choice(NAMES), rng.choice([OK, ERROR, UNSET])
        wanted = preset.steps[i % len(preset.steps)]
        if rng.random() < 0.6:
            kind, status = wanted.kind or kind, wanted.status or status
            name = next((n for n in NAMES if wanted.name_prefix and n.startswith(wanted.name_prefix)), name)
        unknown = [field for field in ("kind", "name") if rng.random() < 0.25]
        message = rng.choice(["boom", TIMEOUT]) if status is ERROR else None
        if status is ERROR and rng.random() < 0.25:
            unknown = sorted([*unknown, "error_msg"])
        steps.append((f"s{i}", kind, rng.choice([name] * 9 + [None]), status, unknown, message))
    edges = [(f"s{j}", f"s{i}") for j in range(len(steps)) for i in range(j)
             if rng.random() < (0.8 if i == j - 1 else 0.3)]
    return _trace("t", steps, edges)


@pytest.mark.parametrize("name", PRESETS)
def test_the_rule_equals_trying_every_value_of_the_unknown_fields(name):
    rng, answers = random.Random(name), []
    while len(answers) < 200:
        nt = _random_trace(rng, PRESETS[name])
        if prod(len(_values(step)) for step in nt.steps) > 400:
            continue
        answers.append(_another_match_possible(nt, PRESETS[name]))
        assert _could_be_hidden(nt, PRESETS[name]) is answers[-1], nt
    assert min(answers.count(True), answers.count(False)) >= 5


# --- what the extra condition is for ---------------------------------------------------------


def test_a_confirmed_match_is_not_a_hidden_one():
    nt = _trace("t", [PLAN, FAILURE], EDGE)
    for name in ("error", "tool-failure", "plan-then-tool-failure"):
        assert find_matches(nt, PRESETS[name])
        assert not _could_be_hidden(nt, PRESETS[name])
        assert _one(_run(nt, nt, pattern(name))) == "PASS"


def test_an_unknown_step_off_the_path_of_a_confirmed_retry_is_not_counted():
    # The unset step fits a predicate and shares the name, but no causal edge reaches it.
    retry = [("s0", TOOL, "a", OK), ("s1", CHAIN, "retry:a", OK), ("s2", TOOL, "a", ERROR)]
    nt = _trace("t", [*retry, ("s3", TOOL, "a", UNSET)], [*EDGE, ("s2", "s1")])
    assert find_matches(nt, PRESETS["tool-retry-failure"])
    assert _one(_run(nt, nt, pattern("tool-retry-failure"))) == "PASS"


@pytest.mark.parametrize(("hops", "counted"), [(30, True), (31, False)])
def test_a_possible_match_keeps_the_presets_hop_limit(hops, counted):
    between = [(f"s{i}", CHAIN, "loop", OK) for i in range(1, hops)]
    steps = [("s0", TOOL, "a", OK), *between, (f"s{hops}", TOOL, None, ERROR)]
    nt = _trace("t", steps, [(f"s{i}", f"s{i - 1}") for i in range(1, hops + 1)])
    assert _could_be_hidden(nt, PRESETS["tool-retry-failure-near"]) is counted


def test_a_possible_match_beside_a_confirmed_one_is_counted():
    nt = _trace("t", [PLAN, FAILURE, ("s2", TOOL, "fetch", UNSET)], [*EDGE, ("s2", "s0")])
    assert _could_be_hidden(nt, PRESETS["plan-then-tool-failure"])
    assert _one(_run(nt, nt, pattern("plan-then-tool-failure"))) == "INSUFFICIENT_EVIDENCE"


@pytest.mark.parametrize("code", [*sorted(STEP_OMITTING_GAP_CODES), "langgraph.rewritten_error_channel",
                                  "future.unknown_gap"])
def test_a_gap_that_may_hide_a_step_or_a_failure_counts_for_every_preset(code):
    nt = _trace("t", [PLAN], gaps={code: 1})
    assert all(_could_be_hidden(nt, preset) for preset in PRESETS.values())


def test_a_fan_without_a_failure_is_settled_without_a_search(monkeypatch):
    # The search tries every pair across the marker, although no step can be the failure.
    n = 50
    steps = [(f"a{i}", CHAIN, f"a{i}", OK, ["kind"]) for i in range(n)]
    steps += [("r", CHAIN, "retry:x", OK), *((f"b{i}", TOOL, f"b{i}", OK) for i in range(n))]
    nt = _trace("t", steps, [*(("r", f"a{i}") for i in range(n)), *((f"b{i}", "r") for i in range(n))])

    def search(*_args, **_kwargs):
        raise AssertionError("searched")

    monkeypatch.setattr(check, "has_match", search)
    assert not _could_be_hidden(nt, PRESETS["tool-retry-failure"])


# --- the outcomes that change ----------------------------------------------------------------


def test_an_unknown_no_path_can_use_leaves_the_verdict_decided_both_ways():
    rule = pattern("plan-then-tool-failure")
    clean, failed = _trace("t", [PLAN, LOOP], EDGE), _trace("t", [PLAN, FAILURE], EDGE)
    assert _one(_run(clean, clean, rule)) == "PASS"
    assert _one(_run(failed, clean, rule)) == "FAIL"
    # The same step failed: now it could be the match, and neither answer is safe.
    open_ended = _trace("t", [PLAN, ("s1", CHAIN, "loop", ERROR, ["kind", "name"])], EDGE)
    assert _one(_run(open_ended, clean, rule)) == "INSUFFICIENT_EVIDENCE"
    assert _one(_run(failed, open_ended, rule)) == "INSUFFICIENT_EVIDENCE"


def test_check_on_real_langgraph_runs_is_open_only_where_a_kind_decides(tmp_path):
    db, traces = tmp_path / "t.db", {}
    with SqliteSaver.from_conn_string(str(db)) as saver:
        run(saver, "A", "boom")  # fails once, in call_tool
        run(saver, "B", "hello")
    for thread in "AB":
        out = tmp_path / f"{thread}.json"
        args = ["ingest", "--sqlite", str(db), "--thread", thread, "--out", str(out)]
        assert CliRunner().invoke(app, args).exit_code == 0
        traces[thread] = artifact.load(out)
    outcomes = {
        thread: {name: _one(_run(nt, nt, pattern(name))) for name in PRESETS}
        for thread, nt in traces.items()
    }
    assert outcomes["B"] == dict.fromkeys(PRESETS, "PASS")
    # The one failure of `A` is of unknown kind and name, so it could complete these. It cannot be
    # both failures of a repeat, and its message is known.
    open_for_one_failure = {"error", "tool-failure", "plan-then-tool-failure", "gate-failure-after-success"}
    assert outcomes["A"] == {
        name: "INSUFFICIENT_EVIDENCE" if name in open_for_one_failure else "PASS" for name in PRESETS
    }


@pytest.mark.parametrize(("edges", "may_hide"), [([], 0), (EDGE, 1)])
def test_summarize_reports_an_undecided_edge_as_a_gap_only(edges, may_hide):
    # The rule follows recorded edges, so a gap about an edge shows in the gap count alone.
    failed = ("s1", CHAIN, "search", ERROR, ["kind"])
    nt = _trace("t", [PLAN, failed], edges, gaps={"langgraph.ambiguous_subgraph_return": 1})
    builder = MotifAggregator(PRESETS["plan-then-tool-failure"])
    builder.add(nt, "sha256:" + "0" * 64)
    assert (builder._may_hide, builder._disclosed) == (may_hide, 1)
