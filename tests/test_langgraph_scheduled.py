"""LangGraph tasks a supplied compiled graph schedules at the head, with no write recorded.

The recursion limit, a killed process and a static breakpoint all leave the tasks they had
scheduled without a single pending write, so the checkpoint alone reads like finished work.
With ``schedule_graph`` the adapter asks LangGraph's ``get_state`` which tasks the graph
schedules at the newest root checkpoint and reports each one that has no write there. The
acceptance rule these tests pin: for the graph that wrote the thread, a run that finished, was
resumed, or was forked past to completion reports nothing, and without a graph nothing changes.

Whether a task finished, failed or paused is read from the head's own writes, never from the
snapshot, so ``get_state``'s known quirks (LangGraph 1.2.2 reports a node at its second
``interrupt()`` as finished) cannot produce a step. The drift workflow runs this file against
the newest LangGraph too.
"""

from collections import Counter
from itertools import pairwise
import copy
import hashlib
import json
import operator
import os
import random
from pathlib import Path
import subprocess
import sys
import textwrap
from typing import Annotated, TypedDict

from langgraph.channels import BinaryOperatorAggregate, LastValue, UntrackedValue
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.config import get_config
from langgraph.errors import GraphRecursionError, InvalidUpdateError
from langgraph.func import entrypoint
from langgraph.graph import END, START, StateGraph
from langgraph.pregel import NodeBuilder, Pregel
from langgraph.store.memory import InMemoryStore
from langgraph.types import CachePolicy, Command, Send, interrupt
from pydantic import BaseModel, field_validator
import pytest
from test_capture_provenance import gap_counts, without_provenance
from typer.testing import CliRunner

from tracegraph import artifact
from tracegraph import cli as cli_mod
from tracegraph import graph_ref
from tracegraph.adapters import LangGraphCheckpointAdapter
from tracegraph.analysis import check
from tracegraph.cli import app as cli_app
from tracegraph.graph_ref import fingerprint, load_graph
from tracegraph.model import EdgeOrigin, EdgeType, Step, StepKind, StepSource, StepStatus
from tracegraph.normalize import normalize, validate_normalized

CONFIG = {"configurable": {"thread_id": "t"}}
NULL_TASK = "00000000-0000-0000-0000-000000000000"
runner = CliRunner()


@pytest.fixture(params=["memory", "sqlite"])
def saver(request):
    if request.param == "memory":
        yield InMemorySaver()
    else:
        with SqliteSaver.from_conn_string(":memory:") as s:
            yield s


class _State(TypedDict, total=False):
    log: Annotated[list, operator.add]
    n: int


def _append(name):
    def body(state):
        return {"log": [name]}

    return body


def _linear(*names):
    graph = StateGraph(_State)
    for name in names:
        graph.add_node(name, _append(name))
    graph.add_edge(START, names[0])
    for src, dst in pairwise(names):
        graph.add_edge(src, dst)
    graph.add_edge(names[-1], END)
    return graph


def _sends(count):
    graph = StateGraph(_State)
    graph.add_node("w", _append("w"))
    graph.add_conditional_edges(START, lambda state: [Send("w", {"n": i}) for i in range(count)])
    graph.add_edge("w", END)
    return graph


def _ingest(saver, graph):
    return LangGraphCheckpointAdapter(saver, schedule_graph=graph).ingest("t")


def _scheduled(raw):
    return sorted(s.name for s in raw.steps if s.source is StepSource.SCHEDULED)


def _verdict(raw, baseline=None):
    nt = normalize(raw)
    base = nt if baseline is None else baseline
    return check.evaluate(nt, base, check.parse_rules(["run-complete"])).verdict


def _head(raw):
    root = [s for s in raw.steps if "#" not in s.step_id and ":" not in s.step_id]
    return max(root, key=lambda s: s.step_id)


# --- the acceptance rows: finished, resumed or forked-to-completion runs report nothing ---


def _completed_linear(saver):
    app = _linear("a", "b").compile(checkpointer=saver)
    app.invoke({"log": []}, CONFIG)
    return app


def _completed_fan_in(saver, defer=False):
    graph = StateGraph(_State)
    for name in "xyj":
        graph.add_node(name, _append(name), **({"defer": True} if defer and name == "j" else {}))
    graph.add_edge(START, "x")
    graph.add_edge(START, "y")
    graph.add_edge(["x", "y"], "j")
    graph.add_edge("j", END)
    app = graph.compile(checkpointer=saver)
    app.invoke({"log": []}, CONFIG)
    return app


def _completed_reserved_keys(saver):
    """User state keys spelled exactly like LangGraph's trigger channels."""
    reserved = TypedDict(
        "reserved",
        {"log": Annotated[list, operator.add], "branch:to:b": int, "join:p+q:b": object},
        total=False,
    )
    graph = StateGraph(reserved)
    graph.add_node("a", lambda state: {"log": ["a"], "branch:to:b": 1, "join:p+q:b": None})
    graph.add_node("b", _append("b"))
    graph.add_edge(START, "a")
    graph.add_edge("a", "b")
    graph.add_edge("b", END)
    app = graph.compile(checkpointer=saver)
    app.invoke({"log": []}, CONFIG)
    return app


def _completed_repeated_subgraph(saver):
    class Inner(TypedDict, total=False):
        log: Annotated[list, operator.add]

    inner = StateGraph(Inner)
    inner.add_node("i1", _append("i1"))
    inner.add_node("i2", _append("i2"))
    inner.add_edge(START, "i1")
    inner.add_edge("i1", "i2")
    inner.add_edge("i2", END)
    outer = StateGraph(_State)
    outer.add_node("w", inner.compile())
    outer.add_conditional_edges(START, lambda s: [Send("w", {"log": [1]}), Send("w", {"log": [2]})])
    outer.add_edge("w", END)
    app = outer.compile(checkpointer=saver)
    app.invoke({"log": []}, CONFIG)
    return app


def _completed_after_revision(saver):
    _linear("a", "b").compile(checkpointer=saver).invoke({"log": []}, CONFIG)
    revised = _linear("a", "b", "c").compile(checkpointer=saver)
    revised.invoke({"log": []}, CONFIG)
    return revised


def _completed_then_updated(saver):
    app = _completed_linear(saver)
    app.update_state(CONFIG, {"n": 5})
    return app


def _completed_then_copied(saver):
    app = _completed_linear(saver)
    app.update_state(CONFIG, None, as_node="__copy__")
    return app


def _breakpoint_cleared_with_end(saver):
    app = _linear("a", "b").compile(checkpointer=saver, interrupt_before=["b"])
    app.invoke({"log": []}, CONFIG)
    app.update_state(CONFIG, None, as_node=END)
    return app


def _fork_run_to_completion(saver):
    app = _completed_linear(saver)
    middle = next(h for h in app.get_state_history(CONFIG) if h.next == ("b",))
    app.invoke(None, app.update_state(middle.config, {"n": 9}))
    return app


def _interrupt_resumed(saver):
    graph = StateGraph(_State)
    graph.add_node("ask", lambda state: {"log": [interrupt("q")]})
    graph.add_edge(START, "ask")
    graph.add_edge("ask", END)
    app = graph.compile(checkpointer=saver)
    app.invoke({"log": []}, CONFIG)
    app.invoke(Command(resume="yes"), CONFIG)
    return app


@pytest.mark.parametrize(
    "run",
    [
        _completed_linear,
        _completed_fan_in,
        lambda saver: _completed_fan_in(saver, defer=True),
        _completed_reserved_keys,
        _completed_repeated_subgraph,
        _completed_after_revision,
        _completed_then_updated,
        _completed_then_copied,
        _breakpoint_cleared_with_end,
        _fork_run_to_completion,
        _interrupt_resumed,
    ],
    ids=[
        "linear",
        "fan-in",
        "deferred-barrier",
        "reserved-looking-keys",
        "repeated-subgraph",
        "same-thread-revision",
        "update-state",
        "copy",
        "as-node-end",
        "fork-completed",
        "interrupt-resumed",
    ],
)
def test_finished_runs_report_nothing_but_record_the_graph(saver, run):
    app = run(saver)
    assert app.get_state(CONFIG).next == ()
    raw = _ingest(saver, app)
    assert _scheduled(raw) == []
    assert raw.trace.schedule_graph is not None
    assert raw.trace.schedule_graph.fingerprint == fingerprint(app)
    assert raw.ingest_warnings == []
    assert raw.trace.schedule_graph.pending_tasks == 0
    assert _verdict(raw) == "PASS"


# --- incomplete runs: one step per scheduled task ---


def _looping():
    graph = StateGraph(_State)
    graph.add_node("a", lambda state: {"n": state.get("n", 0) + 1})
    graph.add_edge(START, "a")
    graph.add_conditional_edges("a", lambda state: "a" if state["n"] < 100 else END)
    return graph


def test_recursion_limit_reports_the_task_it_stopped_before(saver):
    app = _looping().compile(checkpointer=saver)
    with pytest.raises(GraphRecursionError):
        app.invoke({"n": 0}, {**CONFIG, "recursion_limit": 4})
    raw = _ingest(saver, app)
    assert _scheduled(raw) == ["a"]
    assert raw.trace.status is StepStatus.OK  # trace status still means "did a step error"


@pytest.mark.parametrize(
    "compile_kw, invoke_kw",
    [
        ({"interrupt_before": ["b"]}, {}),
        ({"interrupt_after": ["a"]}, {}),
        ({}, {"interrupt_before": ["b"]}),
    ],
    ids=["compiled-before", "compiled-after", "per-invoke-before"],
)
def test_static_breakpoints_report_the_held_task(saver, compile_kw, invoke_kw):
    _linear("a", "b").compile(checkpointer=saver, **compile_kw).invoke(
        {"log": []}, CONFIG, **invoke_kw
    )
    # The graph handed to tracegraph need not carry the breakpoint: the schedule is the same.
    raw = _ingest(saver, _linear("a", "b").compile())
    assert _scheduled(raw) == ["b"]


def test_send_packets_are_reported_one_step_each(saver):
    _sends(3).compile(checkpointer=saver, interrupt_before=["w"]).invoke({"log": []}, CONFIG)
    raw = _ingest(saver, _sends(3).compile())
    steps = [s for s in raw.steps if s.source is StepSource.SCHEDULED]
    assert [s.name for s in steps] == ["w", "w", "w"]
    assert len({s.step_id for s in steps}) == 3


class _LegacySendsSaver(InMemorySaver):
    """Hands back the head in the v<4 layout, where pending Sends sat in ``pending_sends``."""

    def _legacy(self, tup):
        if tup is None:
            return None
        cp = copy.deepcopy(tup.checkpoint)
        packets = cp["channel_values"].pop("__pregel_tasks", None)
        cp["channel_versions"].pop("__pregel_tasks", None)
        if packets:
            cp["pending_sends"] = packets
            cp["v"] = 3
        return tup._replace(checkpoint=cp)

    def get_tuple(self, config):
        return self._legacy(super().get_tuple(config))

    def list(self, config, **kwargs):
        return (self._legacy(t) for t in super().list(config, **kwargs))


def test_legacy_pending_sends_are_reported_one_step_each():
    saver = _LegacySendsSaver()
    _sends(3).compile(checkpointer=saver, interrupt_before=["w"]).invoke({"log": []}, CONFIG)
    assert "pending_sends" in saver.get_tuple(CONFIG).checkpoint
    assert _scheduled(_ingest(saver, _sends(3).compile())) == ["w", "w", "w"]


class _TupleTopicSaver(InMemorySaver):
    """Hands back the tasks channel in the older ``(flag, packets)`` Topic encoding."""

    def _tupled(self, tup):
        if tup is None:
            return None
        cp = copy.deepcopy(tup.checkpoint)
        packets = cp["channel_values"].get("__pregel_tasks")
        if packets:
            cp["channel_values"]["__pregel_tasks"] = (False, packets)
        return tup._replace(checkpoint=cp)

    def get_tuple(self, config):
        return self._tupled(super().get_tuple(config))

    def list(self, config, **kwargs):
        return (self._tupled(t) for t in super().list(config, **kwargs))


def test_tuple_encoded_sends_are_reported_and_disclosed():
    saver = _TupleTopicSaver()
    _sends(3).compile(checkpointer=saver, interrupt_before=["w"]).invoke({"log": []}, CONFIG)
    assert isinstance(saver.get_tuple(CONFIG).checkpoint["channel_values"]["__pregel_tasks"], tuple)
    assert _scheduled(_ingest(saver, _sends(3).compile())) == ["w", "w", "w"]
    raw = _ingest(saver, _linear("q").compile())
    # Only this disclosure is asserted: the native-failure path reads the same channel as a
    # flat list and adds its own, separate warning for this encoding.
    [warning] = [w for w in raw.ingest_warnings if "supplied graph does not have" in w]
    assert "3 Send packet(s) address node(s) the supplied graph does not have (w)" in warning


def test_legacy_pending_sends_to_an_unknown_node_are_disclosed():
    saver = _LegacySendsSaver()
    _sends(2).compile(checkpointer=saver, interrupt_before=["w"]).invoke({"log": []}, CONFIG)
    raw = _ingest(saver, _linear("q").compile())
    assert _scheduled(raw) == []
    [warning] = raw.ingest_warnings
    assert "2 Send packet(s) address node(s) the supplied graph does not have (w)" in warning


def test_a_head_between_delta_snapshots_is_read_through_the_saver(saver):
    delta = pytest.importorskip("langgraph.channels.delta", reason="DeltaChannel is beta")

    def merge(state, batches):
        return (state or []) + [item for batch in batches for item in batch]

    class Delta(TypedDict, total=False):
        log: Annotated[list, delta.DeltaChannel(merge, snapshot_frequency=1000)]

    received = []

    def key(state):
        # Called while LangGraph prepares b's input during the adapter's read.
        received.append(list(state["log"]))
        return "b"

    def build(cache_key=None):
        graph = StateGraph(Delta)
        graph.add_node("a", lambda state: {"log": ["a"]})
        graph.add_node(
            "b",
            lambda state: {"log": ["b"]},
            **({"cache_policy": CachePolicy(key_func=cache_key)} if cache_key else {}),
        )
        graph.add_edge(START, "a")
        graph.add_edge("a", "b")
        graph.add_edge("b", END)
        return graph

    build().compile(checkpointer=saver, interrupt_before=["b"]).invoke({"log": ["in"]}, CONFIG)
    assert "log" not in saver.get_tuple(CONFIG).checkpoint["channel_values"]
    assert _scheduled(_ingest(saver, build(key).compile())) == ["b"]
    # The head stores no value for the channel; the adapter's read rebuilt it from history.
    assert received == [["in", "a"]]


def test_scheduled_step_hangs_under_the_head(saver):
    graph = StateGraph(_State)
    graph.add_node("plan", _append("plan"))
    graph.add_node("tools", _append("tools"))
    graph.add_edge(START, "plan")
    graph.add_edge("plan", "tools")
    graph.add_edge("tools", END)
    graph.compile(checkpointer=saver, interrupt_before=["tools"]).invoke({"log": []}, CONFIG)
    raw = _ingest(saver, graph.compile())
    head = _head(raw)
    [step] = [s for s in raw.steps if s.source is StepSource.SCHEDULED]
    assert step.step_id.startswith(f"{head.step_id}#scheduled:")
    assert (step.name, step.kind, step.seq, step.ts, step.status, step.error_msg) == (
        "tools",
        StepKind.TOOL,
        head.seq + 1,
        head.ts,
        StepStatus.UNSET,
        None,
    )
    [edge] = [e for e in raw.causal_edges if e.src == step.step_id]
    assert (edge.type, edge.dst, edge.origin) == (
        EdgeType.CAUSED_BY,
        head.step_id,
        EdgeOrigin.CHECKPOINT_PARENT,
    )


def test_a_fork_whose_next_task_never_ran_reports_it(saver):
    app = _completed_linear(saver)
    app.update_state(CONFIG, {"n": 6}, as_node="a")
    assert _scheduled(_ingest(saver, app)) == ["b"]


def test_forking_from_the_middle_reports_the_forks_next_task(saver):
    app = _completed_linear(saver)
    middle = next(h for h in app.get_state_history(CONFIG) if h.next == ("b",))
    app.update_state(middle.config, {"n": 9})
    assert _scheduled(_ingest(saver, app)) == ["b"]


# --- disjoint from the paths that read writes ---


def test_paused_tasks_stay_interrupt_steps_only(saver):
    graph = StateGraph(_State)
    graph.add_node("x", lambda state: {"log": [interrupt("q")]})
    graph.add_node("y", _append("y"))
    graph.add_node("z", _append("z"))
    graph.add_edge(START, "x")
    graph.add_edge(START, "y")
    graph.add_edge(["x", "y"], "z")
    graph.add_edge("z", END)
    app = graph.compile(checkpointer=saver)
    app.invoke({"log": []}, CONFIG)
    raw = _ingest(saver, app)
    assert _scheduled(raw) == []
    assert [s.name for s in raw.steps if s.source is StepSource.INTERRUPT] == ["x"]


def test_a_node_at_its_second_interrupt_is_not_scheduled(saver):
    """LangGraph 1.2.2's snapshot calls this task finished and 1.2.15's calls it paused; its
    head writes say it ran, so it is never a scheduled step on either."""

    def twice(state):
        return {"log": [interrupt("1"), interrupt("2")]}

    graph = StateGraph(_State)
    graph.add_node("t", twice)
    graph.add_edge(START, "t")
    graph.add_edge("t", END)
    app = graph.compile(checkpointer=saver)
    app.invoke({"log": []}, CONFIG)
    app.invoke(Command(resume="r1"), CONFIG)
    assert _scheduled(_ingest(saver, app)) == []


def test_without_a_graph_nothing_changes(saver):
    _linear("a", "b").compile(checkpointer=saver, interrupt_before=["b"]).invoke({"log": []}, CONFIG)
    raw = LangGraphCheckpointAdapter(saver).ingest("t")
    assert _scheduled(raw) == []
    assert raw.trace.schedule_graph is None
    header = json.loads(artifact.dumps(normalize(raw)))["trace"]["trace"]
    assert "schedule_graph" not in header and header["trace_id"] == "t"


# --- what LangGraph's own view drops is disclosed, not reported ---


def test_an_unapplied_goto_input_is_disclosed(saver):
    app = _completed_linear(saver)
    head = saver.get_tuple(CONFIG)
    saver.put_writes(head.config, [("branch:to:a", None)], NULL_TASK)
    raw = _ingest(saver, app)
    assert _scheduled(raw) == []
    [warning] = raw.ingest_warnings
    assert "1 input write(s) (from a Command) wait to be applied" in warning
    assert gap_counts(raw) == {"langgraph.unapplied_command_goto": 1}


def test_an_unapplied_goto_send_is_disclosed(saver):
    app = _completed_linear(saver)
    head = saver.get_tuple(CONFIG)
    saver.put_writes(
        head.config, [("__pregel_tasks", Send("a", {})), ("__pregel_tasks", Send("b", {}))], NULL_TASK
    )
    raw = _ingest(saver, app)
    assert _scheduled(raw) == []
    [warning] = raw.ingest_warnings
    assert "2 input write(s) (from a Command)" in warning


def test_send_packets_to_a_node_the_graph_lacks_are_disclosed(saver):
    _sends(3).compile(checkpointer=saver, interrupt_before=["w"]).invoke({"log": []}, CONFIG)
    raw = _ingest(saver, _linear("q").compile())
    assert _scheduled(raw) == []
    [warning] = raw.ingest_warnings
    assert "3 Send packet(s) address node(s) the supplied graph does not have (w)" in warning
    assert gap_counts(raw) == {"langgraph.unknown_send_target": 3}


# --- binding: tracegraph's saver, the head, and nothing of the graph's own ---


def test_a_graph_configured_for_an_old_checkpoint_still_reads_the_head(saver):
    app = _linear("a", "b").compile(checkpointer=saver, interrupt_before=["b"])
    app.invoke({"log": []}, CONFIG)
    held = app.get_state(CONFIG).config
    app.invoke(None, CONFIG)
    user_graph = _linear("a", "b").compile(store=InMemoryStore()).with_config(held)
    assert user_graph.copy(update={"checkpointer": saver}).get_state(CONFIG).next == ("b",)
    assert _scheduled(_ingest(saver, user_graph)) == []


def test_no_node_body_runs_while_reading(saver):
    calls = []

    def b(state):
        calls.append("b")
        return {"log": ["b"]}

    graph = StateGraph(_State)
    graph.add_node("a", _append("a"))
    graph.add_node("b", b)
    graph.add_edge(START, "a")
    graph.add_edge("a", "b")
    graph.add_edge("b", END)
    graph.compile(checkpointer=saver, interrupt_before=["b"]).invoke({"log": []}, CONFIG)
    assert _scheduled(_ingest(saver, graph.compile())) == ["b"]
    assert calls == []


class _Strict(BaseModel):
    n: int = 0

    @field_validator("n")
    @classmethod
    def refuse(cls, value):
        if value > 0:
            raise ValueError("state rejected")
        return value


def test_a_graph_callback_that_raises_refuses_the_ingest(saver):
    graph = StateGraph(_Strict)
    graph.add_node("a", lambda state: {"n": state.n + 1})
    graph.add_node("b", lambda state: {})
    graph.add_edge(START, "a")
    graph.add_edge("a", "b")
    graph.add_edge("b", END)
    # The thread was written by a graph without the validator; reading it through one that
    # rejects the recorded state makes LangGraph raise while preparing the task.
    writer = StateGraph(_State)
    writer.add_node("a", lambda state: {"n": 1})
    writer.add_node("b", _append("b"))
    writer.add_edge(START, "a")
    writer.add_edge("a", "b")
    writer.add_edge("b", END)
    writer.compile(checkpointer=saver, interrupt_before=["b"]).invoke({"n": 0}, CONFIG)
    with pytest.raises(ValueError, match="(?s)could not read checkpoint .*state rejected"):
        _ingest(saver, graph.compile())


def test_a_callback_calling_sys_exit_refuses_the_ingest(saver):
    def key(state):
        raise SystemExit(3)

    graph = StateGraph(_State)
    graph.add_node("a", _append("a"))
    graph.add_node("b", _append("b"), cache_policy=CachePolicy(key_func=key))
    graph.add_edge(START, "a")
    graph.add_edge("a", "b")
    graph.add_edge("b", END)
    _linear("a", "b").compile(checkpointer=saver, interrupt_before=["b"]).invoke({"log": []}, CONFIG)
    with pytest.raises(ValueError, match="(?s)could not read checkpoint .*SystemExit: 3"):
        _ingest(saver, graph.compile())


# --- how many tasks are left to run, and the run-complete rule that reads it ---


class _Fail:
    """A node body that raises until told not to."""

    def __init__(self):
        self.on = True

    def __call__(self, state):
        if self.on:
            raise ValueError("boom")
        return {"log": ["fixed"]}


def _nodes(**bodies):
    graph = StateGraph(_State)
    names = list(bodies)
    for name, body in bodies.items():
        graph.add_node(name, body)
    for src, dst in pairwise([START, *names, END]):
        graph.add_edge(src, dst)
    return graph


def _raises(saver, graph, error, **config):
    app = graph.compile(checkpointer=saver)
    with pytest.raises(error):
        app.invoke({"log": []}, {**CONFIG, **config})
    return app


def _ask(state):
    return {"log": [interrupt("q")]}


def _paused(saver):
    app = _nodes(a=_append("a"), b=_ask).compile(checkpointer=saver)
    app.invoke({"log": []}, CONFIG)
    return app


def _held(saver):
    app = _linear("a", "b").compile(checkpointer=saver, interrupt_before=["b"])
    app.invoke({"log": []}, CONFIG)
    return app


def _raised(saver):
    return _raises(saver, _nodes(a=_append("a"), b=_Fail()), ValueError)


def _subgraph_raised(saver):
    return _raises(saver, _nodes(a=_append("a"), w=_nodes(i=_Fail()).compile()), ValueError)


def _raised_after_its_subgraph_finished(saver):
    inner = _linear("i").compile()

    def wrapper(state):
        inner.invoke({"log": []})
        raise ValueError("after")

    return _raises(saver, _nodes(a=_append("a"), w=wrapper), ValueError)


def _write_conflict(saver):
    graph = StateGraph(_State)
    for name, value in (("x", 1), ("y", 2)):
        graph.add_node(name, lambda state, value=value: {"n": value})
        graph.add_edge(START, name)
    return _raises(saver, graph, InvalidUpdateError)


def _died_before_the_last_checkpoint(saver):
    class Killed(BaseException):
        pass

    put = saver.put

    def dying_put(config, checkpoint, metadata, new_versions):
        if metadata.get("step") == 2:
            raise Killed
        return put(config, checkpoint, metadata, new_versions)

    saver.put = dying_put
    try:
        return _raises(saver, _linear("a", "b"), Killed)
    finally:
        saver.put = put


def _stopped_by_the_recursion_limit(saver):
    app = _looping().compile(checkpointer=saver)
    with pytest.raises(GraphRecursionError):
        app.invoke({"n": 0}, {**CONFIG, "recursion_limit": 4})
    return app


@pytest.mark.parametrize(
    "run, left",
    [
        (_stopped_by_the_recursion_limit, 1),
        (_held, 1),
        (_paused, 1),
        (_raised, 1),
        (_subgraph_raised, 1),
        (_raised_after_its_subgraph_finished, 1),
        (_write_conflict, 2),
        (_died_before_the_last_checkpoint, 1),
    ],
)
def test_a_stopped_run_has_tasks_left_and_is_not_complete(saver, run, left):
    raw = _ingest(saver, run(saver))
    assert raw.trace.schedule_graph.pending_tasks == left
    assert _verdict(raw) == "FAIL"


def test_a_write_conflict_leaves_no_step_that_shows_it(saver):
    # Why the rule reads a number and not the steps: nothing else in this artifact is unfinished.
    raw = _ingest(saver, _write_conflict(saver))
    assert {step.status for step in raw.steps} == {StepStatus.OK}
    assert not [step for step in raw.steps if "#" in step.step_id]
    assert gap_counts(raw) == {}


@pytest.mark.parametrize("durability, verdict", [("async", "FAIL"), ("exit", "INSUFFICIENT_EVIDENCE")])
@pytest.mark.parametrize("router", ["b", "c"])
def test_a_write_conflict_that_lists_nothing_is_not_complete(saver, router, durability, verdict):
    # With durability="exit" LangGraph keeps the results of the failed step on the head and lists
    # no task, although z, where the router sent the run, never ran.
    ran = []

    def body(name, value):
        update = {"n": value}
        return lambda state: Command(goto="z", update=update) if name == router else update

    graph = StateGraph(_State)
    graph.add_node("a", lambda state: {})
    graph.add_node("b", body("b", 1), destinations=("z",))
    graph.add_node("c", body("c", 2), destinations=("z",))
    graph.add_node("z", lambda state: ran.append("z"))
    for name in "abc":
        graph.add_edge(START, name)
    app = graph.compile(checkpointer=saver)
    with pytest.raises(InvalidUpdateError):
        app.invoke({"log": []}, CONFIG, durability=durability)
    raw = _ingest(saver, app)
    assert ran == []
    assert raw.trace.schedule_graph.pending_tasks == (3 if durability == "async" else None)
    assert _verdict(raw) == verdict


@pytest.mark.parametrize("durability", ["sync", "async", "exit"])
def test_a_finished_run_is_complete_under_every_durability(saver, durability):
    app = _linear("a", "b").compile(checkpointer=saver)
    app.invoke({"log": []}, CONFIG, durability=durability)
    assert _verdict(_ingest(saver, app)) == "PASS"


def _raised_then_resumed(saver):
    body = _Fail()
    app = _raises(saver, _nodes(a=_append("a"), b=body), ValueError)
    body.on = False
    app.invoke(None, CONFIG)
    return app


def _recovered_by_an_error_handler(saver):
    graph = StateGraph(_State)
    graph.add_node("a", _Fail(), error_handler=lambda state: {"log": ["handled"]})
    graph.add_edge(START, "a")
    graph.add_edge("a", END)
    app = graph.compile(checkpointer=saver)
    app.invoke({"log": []}, CONFIG)
    return app


def _crashed_branch_then_fork(saver):
    body = _Fail()
    app = _raises(saver, _nodes(a=_append("a"), b=body), ValueError)
    before_a = next(h for h in app.get_state_history(CONFIG) if h.next == ("a",))
    body.on = False
    app.invoke(None, app.update_state(before_a.config, {"n": 1}))
    return app


def _finished_by_a_revised_graph(first):
    def run(saver):
        first(saver)
        head = saver.get_tuple(CONFIG).checkpoint["id"]
        revised = _linear("a").compile(checkpointer=saver)
        revised.invoke(None, CONFIG)
        assert saver.get_tuple(CONFIG).checkpoint["id"] == head  # it wrote no checkpoint
        return revised

    return run


@pytest.mark.parametrize(
    "run, source",
    [
        (_raised_then_resumed, StepSource.TASK),
        (_recovered_by_an_error_handler, StepSource.TASK),
        (_crashed_branch_then_fork, StepSource.TASK),
        (_finished_by_a_revised_graph(_raised), StepSource.TASK),
        (_finished_by_a_revised_graph(_paused), StepSource.INTERRUPT),
    ],
    ids=["resumed", "error-handler", "fork", "revised-after-raise", "revised-after-interrupt"],
)
def test_an_old_failure_or_pause_does_not_make_a_finished_run_incomplete(saver, run, source):
    raw = _ingest(saver, run(saver))
    assert source in {step.source for step in raw.steps}
    assert raw.trace.schedule_graph.pending_tasks == 0
    assert _verdict(raw) == "PASS"


def test_complete_means_nothing_left_to_run_not_that_the_call_returned(saver):
    # The only node finished and its checkpoint was written; LangGraph raised all the same.
    app = _raises(saver, _linear("a"), GraphRecursionError, recursion_limit=1)
    raw = _ingest(saver, app)
    assert raw.trace.schedule_graph.pending_tasks == 0
    assert _verdict(raw) == "PASS"


def test_a_breakpoint_after_the_last_node_leaves_nothing_to_run(saver):
    app = _linear("a").compile(checkpointer=saver, interrupt_after=["a"])
    app.invoke({"log": []}, CONFIG)
    assert _verdict(_ingest(saver, app)) == "PASS"


@pytest.mark.parametrize("run", [_completed_linear, _paused], ids=["finished", "paused"])
def test_without_a_graph_completion_is_not_decided(saver, run):
    run(saver)
    raw = LangGraphCheckpointAdapter(saver).ingest("t")
    assert raw.trace.schedule_graph is None
    assert _verdict(raw) == "INSUFFICIENT_EVIDENCE"


def test_a_thread_without_a_root_checkpoint_has_no_count(saver):
    inner = _linear("i", "j").compile(checkpointer=True)
    app = _nodes(w=inner).compile(checkpointer=saver)
    app.update_state(
        {"configurable": {"thread_id": "t", "checkpoint_ns": "w"}}, {"log": ["m"]}, as_node="i"
    )
    raw = _ingest(saver, app)
    assert raw.steps and raw.trace.schedule_graph.pending_tasks is None
    assert _verdict(raw) == "INSUFFICIENT_EVIDENCE"
    assert json.loads(artifact.dumps(normalize(raw)))["schema_version"] == 7


@pytest.mark.parametrize("run", [_held, _completed_linear], ids=["held", "finished"])
def test_a_checkpoint_that_is_gone_when_the_graph_is_asked_has_no_count(saver, run):
    # LangGraph answers for a checkpoint it cannot find with an empty snapshot that repeats the
    # requested id, which reads like a run with nothing left.
    app = run(saver)
    read = saver.list

    def list_then_lose(*args, **kwargs):
        found = list(read(*args, **kwargs))
        saver.delete_thread("t")
        return iter(found)

    saver.list = list_then_lose
    raw = _ingest(saver, app)
    assert raw.steps and raw.trace.schedule_graph.pending_tasks is None
    assert _verdict(raw) == "INSUFFICIENT_EVIDENCE"


def _without_pending_writes(saver):
    """The saver, leaving out the optional ``pending_writes`` when it lists a history."""
    read = saver.list
    saver.list = lambda *args, **kwargs: (
        item._replace(pending_writes=None) for item in read(*args, **kwargs)
    )
    return saver


def test_an_empty_task_list_without_pending_writes_has_no_count(saver):
    # b waits at its interrupt, and only the writes left out here would show that.
    app = _nodes(a=_append("a"), b=_ask).compile(checkpointer=saver)
    app.invoke({"log": []}, CONFIG)
    app.invoke(Command(resume="yes"), CONFIG)
    app.invoke(Command(goto="b"), CONFIG)
    raw = _ingest(_without_pending_writes(saver), app)
    assert raw.trace.schedule_graph.pending_tasks is None
    assert _verdict(raw) == "INSUFFICIENT_EVIDENCE"


def test_a_listed_task_is_counted_without_pending_writes(saver):
    raw = _ingest(_without_pending_writes(saver), _held(saver))
    assert raw.trace.schedule_graph.pending_tasks == 1
    assert _verdict(raw) == "FAIL"


@pytest.mark.parametrize("held", [True, False], ids=["breakpoint", "interrupt"])
def test_a_graph_whose_whole_state_is_untracked_has_no_count(saver, held):
    # The checkpoint lacks the input the waiting node needs, so LangGraph lists no task for it.
    graph = StateGraph(Annotated[int, UntrackedValue])
    graph.add_node("ask", (lambda state: state) if held else (lambda state: interrupt("q")))
    graph.add_edge(START, "ask")
    graph.add_edge("ask", END)
    app = graph.compile(checkpointer=saver, interrupt_before=["ask"] if held else None)
    app.invoke(1, CONFIG)
    head = {"configurable": {**CONFIG["configurable"], "checkpoint_ns": "",
                             "checkpoint_id": saver.get_tuple(CONFIG).checkpoint["id"]}}
    assert app.get_state(head).tasks == ()  # when this fails, LangGraph lists it: count it
    raw = _ingest(saver, app)
    assert raw.trace.schedule_graph.pending_tasks is None
    assert _verdict(raw) == "INSUFFICIENT_EVIDENCE"


def test_a_single_value_state_has_no_count(saver):
    # A value sent with Command(update=...) waits on the checkpoint. It is the input b needs, and
    # LangGraph lists tasks before applying it, so the paused b goes unlisted.
    graph = StateGraph(int)
    graph.add_node("a", lambda state: 1)
    graph.add_node("b", lambda state: interrupt("q"))
    graph.add_edge(START, "a")
    graph.add_edge("b", END)
    app = graph.compile(checkpointer=saver)
    app.update_state(CONFIG, Command(goto="b"), as_node="a")
    app.invoke(Command(update=3), CONFIG)
    raw = _ingest(saver, app)
    assert raw.trace.schedule_graph.pending_tasks is None
    assert _verdict(raw) == "INSUFFICIENT_EVIDENCE"
    assert app.invoke(Command(resume=5), CONFIG) == 5  # b was left to run


def test_the_same_pause_with_named_keys_is_counted(saver):
    graph = _nodes(a=_append("a"), b=_ask)
    app = graph.compile(checkpointer=saver)
    app.update_state(CONFIG, Command(goto="b"), as_node="a")
    app.invoke(Command(update={"n": 3}), CONFIG)
    assert _verdict(_ingest(saver, app)) == "FAIL"


@pytest.mark.parametrize("held", [True, False])
def test_a_graph_that_only_returns_a_single_value_is_counted(saver, held):
    # The one-value channel exists, but no node reads it.
    graph = StateGraph(_State, output_schema=int)
    graph.add_node("a", lambda state: {"__root__": 2})
    graph.add_edge(START, "a")
    graph.add_edge("a", END)
    app = graph.compile(checkpointer=saver, interrupt_before=["a"] if held else None)
    returned = app.invoke({"n": 1}, CONFIG)
    assert held or returned == 2
    raw = _ingest(saver, app)
    assert raw.trace.schedule_graph.pending_tasks == held
    assert _verdict(raw) == ("FAIL" if held else "PASS")


def test_a_node_that_reads_a_single_value_leaves_the_graph_uncounted(saver):
    # Named keys everywhere except the input of the Send worker.
    graph = StateGraph(_State)
    graph.add_node("w", lambda value: {"n": value}, input_schema=int)
    graph.add_conditional_edges(START, lambda state: [Send("w", 1)], ["w"])
    graph.add_edge("w", END)
    app = graph.compile(checkpointer=saver)
    app.invoke({"log": []}, CONFIG)
    raw = _ingest(saver, app)
    assert raw.trace.schedule_graph.pending_tasks is None
    assert _verdict(raw) == "INSUFFICIENT_EVIDENCE"


def test_a_graph_with_a_join_over_no_nodes_has_no_count(saver):
    # The empty join counts as complete from the start, so LangGraph lists b and never runs it.
    graph = StateGraph(_State)
    graph.add_node("a", lambda state: {"n": 1})
    graph.add_node("b", _append("b"))
    graph.add_edge(START, "a")
    graph.add_edge([], "b")
    app = graph.compile(checkpointer=saver)
    assert app.invoke({"log": []}, CONFIG) == {"log": [], "n": 1}
    raw = _ingest(saver, app)
    assert raw.trace.schedule_graph.pending_tasks is None
    assert _verdict(raw) == "INSUFFICIENT_EVIDENCE"


def test_an_untracked_key_in_an_ordinary_state_is_counted(saver):
    state = TypedDict("state", {"n": int, "tmp": Annotated[int, UntrackedValue]}, total=False)
    graph = StateGraph(state)
    graph.add_node("a", lambda state: {"n": 2})
    graph.add_edge(START, "a")
    graph.add_edge("a", END)
    app = graph.compile(checkpointer=saver, interrupt_before=["a"])
    app.invoke({"tmp": 1}, CONFIG)
    raw = _ingest(saver, app)
    assert raw.trace.schedule_graph.pending_tasks == 1
    assert _verdict(raw) == "FAIL"


def test_a_pregel_built_without_stategraph_has_no_count(saver):
    # LangGraph lists b, whose trigger has a default value, although nothing wrote to it.
    app = Pregel(
        nodes={
            "a": NodeBuilder().subscribe_only("in").do(lambda x: x + 1).write_to("out"),
            "b": NodeBuilder().subscribe_only("total").do(lambda x: x).write_to("out"),
        },
        channels={
            "in": LastValue(int),
            "out": LastValue(int),
            "total": BinaryOperatorAggregate(int, operator.add),
        },
        input_channels="in",
        output_channels="out",
        checkpointer=saver,
    )
    assert app.invoke(1, CONFIG) == 2
    raw = _ingest(saver, app)
    assert raw.trace.schedule_graph.pending_tasks is None
    assert _verdict(raw) == "INSUFFICIENT_EVIDENCE"


def test_the_functional_api_has_no_count(saver):
    # Also a Pregel built without StateGraph. None of its triggers is set from the start; it is
    # left out because its task list has not been checked against what it runs.
    @entrypoint(checkpointer=saver)
    def app(value):
        return value + 1

    assert app.invoke(1, CONFIG) == 2
    raw = _ingest(saver, app)
    assert raw.trace.schedule_graph.pending_tasks is None
    assert _verdict(raw) == "INSUFFICIENT_EVIDENCE"


def test_an_unapplied_goto_leaves_completion_undecided(saver):
    app = _completed_linear(saver)
    saver.put_writes(saver.get_tuple(CONFIG).config, [("branch:to:a", None)], NULL_TASK)
    raw = _ingest(saver, app)
    assert raw.trace.schedule_graph.pending_tasks == 0
    assert _verdict(raw) == "INSUFFICIENT_EVIDENCE"


# --- the artifact contract ---


def _without_count(nt):
    """``nt`` as a build that did not record how many tasks were left would have produced it."""
    graph = nt.trace.schedule_graph.model_copy(update={"pending_tasks": None})
    return nt.model_copy(update={"trace": nt.trace.model_copy(update={"schedule_graph": graph})})


def _held_artifact_text():
    saver = InMemorySaver()
    _linear("a", "b").compile(checkpointer=saver, interrupt_before=["b"]).invoke({"log": []}, CONFIG)
    # As a build without capture provenance writes it; v7 and v10 outrank every rule tested here.
    nt = normalize(_ingest(saver, _linear("a", "b").compile()))
    return artifact.dumps(without_provenance(_without_count(nt)))


def _checked_artifact_text():
    saver = InMemorySaver()
    app = _completed_linear(saver)
    return artifact.dumps(without_provenance(_without_count(normalize(_ingest(saver, app)))))


def _v7_graph_artifact_text():
    # As 0.12.0 writes it: capture provenance and a graph header without the number.
    return artifact.dumps(_without_count(_counted_artifact()))


def _v9_graph_artifact_text():
    saver = InMemorySaver()
    nt = normalize(_ingest(saver, _completed_repeated_subgraph(saver)))
    return artifact.dumps(_without_count(nt))


def _counted_artifact(left=0):
    saver = InMemorySaver()
    return normalize(_ingest(saver, (_held if left else _completed_linear)(saver)))


def _counted_artifact_text():
    return artifact.dumps(_counted_artifact())


@pytest.mark.parametrize("text", [_held_artifact_text, _checked_artifact_text], ids=["scheduled", "header-only"])
def test_a_graph_read_stamps_version_6_and_round_trips(text):
    text = text()
    payload = json.loads(text)
    assert payload["schema_version"] == 6
    assert payload["trace"]["trace"]["schedule_graph"]["fingerprint"].startswith("sha256:")
    assert artifact.dumps(artifact.loads(text)) == text


def test_a_scheduled_step_alone_requires_version_6():
    payload = json.loads(_held_artifact_text())
    del payload["trace"]["trace"]["schedule_graph"]
    payload["schema_version"] = 5
    with pytest.raises(ValueError, match="declares schema_version 5 but its content requires 6"):
        artifact.from_obj(payload)
    payload["schema_version"] = 6
    assert json.loads(artifact.dumps(artifact.from_obj(payload)))["schema_version"] == 6


def test_the_header_alone_requires_version_6():
    payload = json.loads(_checked_artifact_text())
    payload["schema_version"] = 5
    with pytest.raises(ValueError, match="declares schema_version 5 but its content requires 6"):
        artifact.from_obj(payload)


def test_older_reader_refuses_version_6_by_name(monkeypatch):
    text = _checked_artifact_text()
    monkeypatch.setattr(artifact, "_READABLE_VERSIONS", (1, 2, 3, 4, 5))
    with pytest.raises(ValueError, match="unsupported artifact schema_version 6"):
        artifact.loads(text)


@pytest.mark.parametrize("left", [0, 1])
def test_the_number_of_tasks_left_requires_version_10(left):
    text = artifact.dumps(_counted_artifact(left))
    payload = json.loads(text)
    assert payload["schema_version"] == 10
    assert payload["trace"]["trace"]["schedule_graph"]["pending_tasks"] == left
    assert artifact.dumps(artifact.loads(text)) == text
    payload["schema_version"] = 9
    with pytest.raises(ValueError, match="declares schema_version 9 but its content requires 10"):
        artifact.from_obj(payload)


def test_the_number_outranks_the_subgraph_return_origin():
    saver = InMemorySaver()
    nt = normalize(_ingest(saver, _completed_repeated_subgraph(saver)))
    assert EdgeOrigin.CHECKPOINT_SUBGRAPH_RETURN in {edge.origin for edge in nt.edges}
    assert json.loads(artifact.dumps(nt))["schema_version"] == 10
    # Without the number: what 0.12.0 wrote, still readable and unchanged by a re-save.
    older = artifact.dumps(_without_count(nt))
    payload = json.loads(older)
    assert payload["schema_version"] == 9
    assert list(payload["trace"]["trace"]["schedule_graph"]) == ["fingerprint"]
    assert artifact.dumps(artifact.loads(older)) == older


@pytest.mark.parametrize("value", [-1, True, False, "0", 1.0, 1.5])
def test_a_number_of_tasks_that_is_not_a_count_is_refused(value):
    payload = json.loads(_counted_artifact_text())
    payload["trace"]["trace"]["schedule_graph"]["pending_tasks"] = value
    with pytest.raises(ValueError):
        artifact.from_obj(payload)


@pytest.mark.parametrize("header", [
    {"pending_tasks": False}, {"pending_tasks": 1.5}, {"pending_tasks": "0"}, {"fingerprint": "x"}, None,
], ids=["boolean", "float", "string", "fingerprint", "not a header"])
def test_a_header_changed_after_construction_is_checked(header):
    nt = _counted_artifact()
    if header is None:
        nt.trace.schedule_graph = {"fingerprint": "sha256:" + "a" * 64, "pending_tasks": 0}
    else:
        for name, value in header.items():
            setattr(nt.trace.schedule_graph, name, value)
    with pytest.raises(ValueError):
        validate_normalized(nt)


def test_a_number_below_the_scheduled_steps_is_refused():
    # Each scheduled step is one of the tasks LangGraph listed, so the number cannot be smaller.
    nt = _counted_artifact(left=1)
    payload = json.loads(artifact.dumps(nt))
    header = payload["trace"]["trace"]["schedule_graph"]
    header["pending_tasks"] = 0
    with pytest.raises(ValueError, match="0 pending task.* but 1 scheduled step"):
        artifact.from_obj(payload)
    header["pending_tasks"] = 2  # the other task recorded something, so it has no scheduled step
    assert artifact.from_obj(payload).trace.schedule_graph.pending_tasks == 2
    nt.trace.schedule_graph.pending_tasks = 0  # changed after construction
    with pytest.raises(ValueError, match="0 pending task.* but 1 scheduled step"):
        artifact.checked_dumps(nt)


def test_a_malformed_fingerprint_is_rejected():
    payload = json.loads(_checked_artifact_text())
    payload["trace"]["trace"]["schedule_graph"]["fingerprint"] = "md5:abc"
    with pytest.raises(ValueError):
        artifact.from_obj(payload)


@pytest.mark.parametrize(
    "text",
    [_held_artifact_text, _checked_artifact_text, _v7_graph_artifact_text, _v9_graph_artifact_text,
     _counted_artifact_text],
    ids=["scheduled", "header-only", "v7", "v9", "counted"],
)
def test_ladybug_round_trip_is_byte_stable_and_stores_the_header(tmp_path, text):
    pytest.importorskip("ladybug", reason="requires the [cypher] extra")
    from tracegraph.store.ladybug import LadybugStore

    src = tmp_path / "graph-read.json"
    src.write_text(text(), encoding="utf-8")
    out = tmp_path / "out.json"
    store = LadybugStore.load_artifact(src)
    try:
        store.export_artifact(out)
        # Export rebuilds the header from memory, so read the stored column itself too.
        rows = store._conn.execute("MATCH (t:Trace) RETURN t.schedule_graph_json")
        stored = rows.get_next()[0]
    finally:
        store.close()
    assert out.read_bytes() == src.read_bytes()
    assert json.loads(stored) == json.loads(src.read_text())["trace"]["trace"]["schedule_graph"]


# --- listed tasks a resume would not start (#261) ---


UNTRIGGERED = "langgraph.untriggered_task"
PREGEL_DIGEST = "sha256:3631555f1dc160e0edd4c0f311e54eb7989278bf6a93346b20ae62ba7e98bfa4"


def _untriggered(raw):
    return gap_counts(raw).get(UNTRIGGERED, 0)


def _pregel(saver, ran=None, fail=(), **kwargs):
    """``a`` runs on input; ``b`` subscribes to an aggregate that is available from the start."""
    ran = [] if ran is None else ran

    def body(name):
        def run(value):
            ran.append(name)
            if name in fail:
                fail.remove(name)
                raise KeyboardInterrupt
            return value

        return run

    return Pregel(
        nodes={
            "a": NodeBuilder().subscribe_only("in").do(body("a")).write_to("out"),
            "b": NodeBuilder().subscribe_only("total").do(body("b")).write_to("other"),
        },
        channels={
            "in": LastValue(int),
            "out": LastValue(int),
            "other": LastValue(int),
            "total": BinaryOperatorAggregate(int, operator.add),
        },
        input_channels="in",
        output_channels="out",
        checkpointer=saver,
        **kwargs,
    )


def _empty_join(saver, ran=None, fail=(), a_writes=True, after_a=False, **kwargs):
    """``START -> a`` (``-> c``), and ``b`` behind a join over no nodes."""
    ran = [] if ran is None else ran

    def body(name, update):
        def run(state):
            ran.append(name)
            if name in fail:
                fail.remove(name)
                raise KeyboardInterrupt
            return update

        return run

    graph = StateGraph(_State)
    graph.add_node("a", body("a", {"n": 1} if a_writes else None))
    graph.add_node("b", body("b", {"n": 2}))
    graph.add_node("c", body("c", {"n": 3}))
    graph.add_edge(START, "a")
    if after_a:
        graph.add_edge("a", "c")
    graph.add_edge([], "b")
    return graph.compile(checkpointer=saver, **kwargs)


@pytest.mark.parametrize("build, value", [(_pregel, 1), (_empty_join, {"log": []})],
                         ids=["aggregate", "empty join"])
def test_a_finished_run_reports_no_untriggered_task(saver, build, value):
    ran = []
    app = build(saver, ran)
    app.invoke(value, CONFIG)
    raw = _ingest(saver, app)
    assert (_scheduled(raw), _untriggered(raw)) == ([], 1)
    app.invoke(None, CONFIG)
    assert ran == ["a"]
    nt = normalize(raw)
    assert check.evaluate(nt, nt, check.parse_rules(["failures-not-increased"])).verdict == "PASS"


def test_only_the_task_a_resume_starts_is_reported(saver):
    ran = []
    app = _empty_join(saver, ran, after_a=True, interrupt_before=["c"])
    app.invoke({"log": []}, CONFIG)
    raw = _ingest(saver, app)
    assert (_scheduled(raw), _untriggered(raw)) == (["c"], 1)
    app.invoke(None, CONFIG)
    assert ran == ["a", "c"]


def test_a_pregel_task_held_at_a_breakpoint_is_reported(saver):
    ran = []
    app = _pregel(saver, ran, interrupt_before_nodes=["a"])
    app.invoke(1, CONFIG)
    raw = _ingest(saver, app)
    assert (_scheduled(raw), _untriggered(raw)) == (["a"], 1)
    app.invoke(None, CONFIG)
    assert ran == ["a"]


def test_a_node_that_already_ran_through_an_empty_join_is_not_reported(saver):
    # a updates nothing, so LangGraph looks at every node and starts b. Its trigger has a version now.
    ran = []
    app = _empty_join(saver, ran, a_writes=False)
    app.invoke({"log": []}, CONFIG)
    assert ran == ["a", "b"]
    raw = _ingest(saver, app)
    assert (_scheduled(raw), _untriggered(raw)) == ([], 1)
    app.invoke(None, CONFIG)
    assert ran == ["a", "b"]


def test_after_update_state_the_node_does_run_and_is_reported(saver):
    ran = []
    app = _empty_join(saver, ran)
    app.invoke({"log": []}, CONFIG)
    app.update_state(CONFIG, None, as_node="a")
    raw = _ingest(saver, app)
    assert (_scheduled(raw), _untriggered(raw)) == (["b"], 0)
    ran.clear()
    app.invoke(None, CONFIG)
    assert ran == ["b"]


@pytest.mark.parametrize("build, value, command", [
    (_empty_join, {"log": []}, Command(goto="b")),
    (_pregel, 1, Command(update={"total": 3})),
], ids=["goto", "update"])
def test_a_node_a_waiting_command_starts_is_reported(saver, build, value, command):
    ran, fail = [], ["b"]
    app = build(saver, ran, fail)
    app.invoke(value, CONFIG)
    with pytest.raises(KeyboardInterrupt):
        app.invoke(command, CONFIG)
    raw = _ingest(saver, app)
    assert (_scheduled(raw), _untriggered(raw)) == (["b"], 0)
    assert "a task they would start may not be reported" in " ".join(raw.ingest_warnings)
    ran.clear()
    app.invoke(None, CONFIG)
    assert ran == ["b"]


@pytest.mark.parametrize("hide", ["withheld", "malformed"])
def test_an_unreadable_head_write_may_be_that_command(saver, hide):
    app = _empty_join(saver, fail=["b"])
    app.invoke({"log": []}, CONFIG)
    with pytest.raises(KeyboardInterrupt):
        app.invoke(Command(goto="b"), CONFIG)
    if hide == "withheld":
        _without_pending_writes(saver)
    else:
        read = saver.list
        saver.list = lambda *args, **kwargs: (
            item._replace(pending_writes=[(None, *write[1:]) for write in item.pending_writes])
            for item in read(*args, **kwargs)
        )
    raw = _ingest(saver, app)
    assert (_scheduled(raw), _untriggered(raw)) == (["b"], 0)


def test_a_graph_that_does_not_filter_by_trigger_reports_every_listed_task(saver):
    ran = []
    app = _pregel(saver, ran, interrupt_before_nodes=["a"], auto_validate=False)
    app.invoke(1, CONFIG)
    raw = _ingest(saver, app)
    assert (_scheduled(raw), _untriggered(raw)) == (["a", "b"], 0)
    app.invoke(None, CONFIG)
    assert sorted(ran) == ["a", "b"]


def test_an_unvalidated_graph_given_its_trigger_map_filters(saver):
    ran = []
    given = {"in": ["a"], "total": ["b"], "out": []}
    app = _pregel(saver, ran, auto_validate=False, trigger_to_nodes=given)
    app.invoke(1, CONFIG)
    raw = _ingest(saver, app)
    assert (_scheduled(raw), _untriggered(raw)) == ([], 1)
    app.invoke(None, CONFIG)
    assert ran == ["a"]


def test_a_send_is_reported_whatever_was_updated(saver):
    graph = StateGraph(_State)
    graph.add_node("a", lambda state: Command(goto=[Send("b", {"n": 1})]))
    graph.add_node("b", _append("b"))
    graph.add_edge(START, "a")
    graph.add_edge([], "b")
    app = graph.compile(checkpointer=saver)
    with pytest.raises(GraphRecursionError):
        app.invoke({"log": []}, {**CONFIG, "recursion_limit": 1})
    raw = _ingest(saver, app)
    assert (_scheduled(raw), _untriggered(raw)) == (["b"], 1)
    push = next(task.id for task in app.get_state(CONFIG).tasks if task.path[0] == "__pregel_push")
    step = next(step for step in raw.steps if step.source is StepSource.SCHEDULED)
    assert step.step_id.endswith(f"#scheduled:{push}")  # the Send, not the join


def test_a_task_left_out_of_a_counted_graph_leaves_no_count(saver):
    # Another graph wrote the thread and kept ``branch:to:b`` set, so LangGraph lists b.
    writer = Pregel(
        nodes={
            "a": NodeBuilder().subscribe_only("in").do(lambda x: x).write_to("branch:to:b"),
            "c": NodeBuilder().subscribe_only("branch:to:b").do(lambda x: x).write_to("n"),
        },
        channels={"in": LastValue(int), "n": LastValue(int), "branch:to:b": LastValue(int)},
        input_channels="in",
        output_channels="n",
        checkpointer=saver,
    )
    writer.invoke(1, CONFIG)
    ran = []
    graph = StateGraph(_State)
    graph.add_node("b", lambda state: ran.append("b"))
    graph.add_edge(START, "b")
    app = graph.compile(checkpointer=saver)
    raw = _ingest(saver, app)
    assert (_scheduled(raw), _untriggered(raw)) == ([], 1)
    assert raw.trace.schedule_graph.pending_tasks is None
    assert _verdict(raw) == "INSUFFICIENT_EVIDENCE"
    app.invoke(None, CONFIG)
    assert ran == []


def _random_graph(rng, ran):
    names = "abcd"
    graph = StateGraph(_State)
    for name in names:
        kind, target = rng.choice(["n", "n", "none", "send", "goto", "ask"]), rng.choice(names)

        def body(state, name=name, kind=kind, target=target):
            ran.append((name, get_config()["metadata"]["langgraph_step"]))
            if kind == "ask":
                interrupt("q")
            return {
                "none": None,
                "send": Command(goto=[Send(target, {"log": []})]),
                "goto": Command(goto=target),
            }.get(kind, {"log": [name]})

        graph.add_node(name, body, defer=rng.random() < 0.2)
    graph.add_edge(START, rng.choice(names))
    for _ in range(rng.randint(0, 3)):
        graph.add_edge(rng.choice(names), rng.choice(names))
    graph.add_edge([], rng.choice(names))
    if rng.random() < 0.5:
        graph.add_edge(rng.sample(names, 2), rng.choice(names))
    return graph.compile(checkpointer=InMemorySaver(), interrupt_before=rng.sample(names, rng.randint(0, 2)))


def test_scheduled_steps_are_what_a_resume_starts():
    left_out = 0
    for seed in range(150):
        rng, ran = random.Random(seed), []
        app = _random_graph(rng, ran)
        try:
            app.invoke({"log": []}, {**CONFIG, "recursion_limit": rng.randint(1, 4)})
        except GraphRecursionError:
            pass
        if rng.random() < 0.2:
            app.update_state(CONFIG, {"log": []}, as_node=rng.choice("abcd"))
        head = app.checkpointer.get_tuple(CONFIG)
        recorded = {write[0] for write in head.pending_writes}
        paused = Counter(t.name for t in app.get_state(CONFIG).tasks if t.id in recorded)
        raw = _ingest(app.checkpointer, app)
        left_out += _untriggered(raw)
        ran.clear()
        app.interrupt_before_nodes = []
        try:
            app.invoke(None, {**CONFIG, "recursion_limit": 1})
        except GraphRecursionError:
            pass
        started = Counter(name for name, step in ran if step == head.metadata["step"] + 1)
        # A paused task has its own step; a resume starts it again, one that finished it does not.
        assert not Counter(_scheduled(raw)) - started, seed
        assert not started - Counter(_scheduled(raw)) - paused, seed
    assert left_out > 30


# --- the fingerprint ---


_FINGERPRINT_SCRIPT = textwrap.dedent(
    """
    import operator, sys
    from typing import Annotated, TypedDict
    from langgraph.graph import END, START, StateGraph
    from tracegraph.graph_ref import fingerprint

    class S(TypedDict, total=False):
        log: Annotated[list, operator.add]

    g = StateGraph(S)
    for n in "abc":
        g.add_node(n, lambda s: {})
    g.add_edge(START, "a"); g.add_edge("a", "b"); g.add_edge("a", "c"); g.add_edge(["b", "c"], END)
    sys.stdout.write(fingerprint(g.compile()))
    """
)


def test_fingerprint_is_stable_across_hash_seeds():
    digests = {
        subprocess.run(
            [sys.executable, "-c", _FINGERPRINT_SCRIPT],
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for seed in ("1", "2", "3")
    }
    assert len(digests) == 1
    assert next(iter(digests)).startswith("sha256:")


def test_fingerprint_tracks_the_schedule_and_nothing_else():
    base = fingerprint(_linear("a", "b").compile())
    assert fingerprint(_linear("a", "b").compile(interrupt_before=["b"])) == base
    assert fingerprint(_linear("a", "b", "c").compile()) != base
    rewired = _linear("a", "b").compile()
    rewired.nodes["b"].triggers = ["n"]
    assert fingerprint(rewired) != base


def test_fingerprint_names_a_graph_that_does_not_filter_by_trigger():
    # The digest this graph had at e49cce1: a graph that filters keeps it.
    filtering, plain = _pregel(None), _pregel(None, auto_validate=False)
    assert fingerprint(filtering) == PREGEL_DIGEST
    assert fingerprint(plain) != PREGEL_DIGEST
    given = {"in": ("a",), "total": ("b",), "out": ()}
    assert fingerprint(_pregel(None, auto_validate=False, trigger_to_nodes=given)) == PREGEL_DIGEST


# --- loading the graph reference ---


_GRAPH_MODULE = textwrap.dedent(
    """
    from __future__ import annotations

    import dataclasses
    import operator
    from typing import Annotated, TypedDict

    from langgraph.graph import END, START, StateGraph


    class S(TypedDict, total=False):
        log: Annotated[list, operator.add]


    @dataclasses.dataclass
    class D:
        n: int = 0


    def build():
        g = StateGraph(S)
        g.add_node("x", lambda s: {"log": ["x"]})
        g.add_node("y", lambda s: {"log": ["y"]})
        g.add_edge(START, "x"); g.add_edge("x", "y"); g.add_edge("y", END)
        return g


    graph = build().compile()
    dataclass_graph = StateGraph(D)
    dataclass_graph.add_node("d", lambda s: {"n": s.n + 1})
    dataclass_graph.add_edge(START, "d"); dataclass_graph.add_edge("d", END)
    dataclass_graph = dataclass_graph.compile()
    uncompiled = build()
    factory = build
    """
)


@pytest.fixture
def graph_file(tmp_path):
    path = tmp_path / "my_graph.py"
    path.write_text(_GRAPH_MODULE, encoding="utf-8")
    return path


def test_a_file_reference_with_postponed_annotations_loads(graph_file):
    before = list(sys.path)
    graph = load_graph(f"{graph_file}:graph")
    assert set(graph.nodes) == {"__start__", "x", "y"}
    assert set(load_graph(f"{graph_file}:dataclass_graph").nodes) == {"__start__", "d"}
    assert sys.path == before


def test_a_dotted_reference_loads_from_the_current_directory(tmp_path, monkeypatch):
    package = tmp_path / "pkg_scheduled_ref"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "agent.py").write_text(_GRAPH_MODULE, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delitem(sys.modules, "pkg_scheduled_ref", raising=False)
    monkeypatch.delitem(sys.modules, "pkg_scheduled_ref.agent", raising=False)
    assert set(load_graph("pkg_scheduled_ref.agent:graph").nodes) == {"__start__", "x", "y"}


@pytest.mark.parametrize(
    "suffix, match",
    [
        (":nope", "has no attribute 'nope'"),
        (":uncompiled", "uncompiled StateGraph"),
        (":factory", "is a function, not a compiled LangGraph graph"),
        (":S", "not a compiled LangGraph graph"),
        ("", "must be 'path/to/file.py:attr' or 'pkg.module:attr'"),
        (":not an identifier", "must be"),
    ],
)
def test_a_reference_that_names_no_compiled_graph_is_refused(graph_file, suffix, match):
    with pytest.raises(ValueError, match=match):
        load_graph(f"{graph_file}{suffix}")


@pytest.mark.parametrize(
    "body, match",
    [
        ("raise RuntimeError('boom')", "RuntimeError: boom"),
        ("import sys\nsys.exit(4)", "SystemExit: 4"),
        ("import no_such_module_for_tracegraph", "ModuleNotFoundError"),
        ("def broken(:\n    pass", "SyntaxError"),
    ],
)
def test_a_module_that_fails_to_import_is_refused(tmp_path, body, match):
    path = tmp_path / "bad_graph.py"
    path.write_text(body, encoding="utf-8")
    before = (list(sys.path), set(sys.modules))
    with pytest.raises(ValueError, match=f"cannot load graph .*{match}"):
        load_graph(f"{path}:graph")
    assert (list(sys.path), {m for m in sys.modules if m.startswith("_tracegraph_graph_")}) == (
        before[0],
        {m for m in before[1] if m.startswith("_tracegraph_graph_")},
    )


def test_a_module_getattr_that_exits_is_refused(tmp_path):
    path = tmp_path / "lazy_graph.py"
    path.write_text("def __getattr__(name):\n    raise SystemExit(7)\n", encoding="utf-8")
    with pytest.raises(ValueError, match="cannot load graph .*SystemExit: 7"):
        load_graph(f"{path}:graph")


@pytest.mark.parametrize("name", ["my_graph.py", "\N{LATIN SMALL LETTER E WITH ACUTE}.py"])
def test_a_utf8_path_keeps_its_module_name(tmp_path, name):
    path = tmp_path / name
    expected = "_tracegraph_graph_" + hashlib.sha256(str(path).encode()).hexdigest()[:16]
    assert graph_ref._module_name(path) == expected


def test_a_path_without_utf8_bytes_never_shares_a_utf8_paths_module_name(monkeypatch):
    r"""Under Shift-JIS the bytes of "\u7e3a\udc82" (a surrogate-escaped name) are the UTF-8
    bytes of "\u3042", so hashing both bare would register two files as one module."""
    monkeypatch.setattr(
        graph_ref.os, "fsencode", lambda p: os.fspath(p).encode("shift_jis", "surrogateescape")
    )
    utf8 = graph_ref._module_name(Path("/tmp/\u3042.py"))
    fallback = graph_ref._module_name(Path("/tmp/\u7e3a\udc82.py"))
    assert utf8.startswith("_tracegraph_graph_") and fallback.startswith("_tracegraph_graph_fs_")
    assert utf8 != fallback


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux accepts a file name that is not UTF-8")
def test_a_graph_file_whose_name_is_not_utf8_loads(tmp_path):
    path = os.path.join(os.fsencode(tmp_path), b"g\xff.py")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(_GRAPH_MODULE)
    graph = load_graph(f"{os.fsdecode(path)}:graph")
    assert set(graph.nodes) == {"__start__", "x", "y"}


def test_a_failed_reload_keeps_the_module_an_earlier_load_registered(graph_file):
    graph = load_graph(f"{graph_file}:graph")
    # vars(), not getattr: other loaded graph modules may define a module __getattr__.
    [name] = [m for m, mod in list(sys.modules.items()) if vars(mod).get("graph") is graph]
    graph_file.write_text("raise RuntimeError('bad reload')\n", encoding="utf-8")
    with pytest.raises(ValueError, match="bad reload"):
        load_graph(f"{graph_file}:graph")
    assert sys.modules[name].graph is graph


def test_a_missing_file_is_refused(tmp_path):
    with pytest.raises(ValueError, match="no such file"):
        load_graph(f"{tmp_path / 'absent.py'}:graph")


# --- the CLI: kill, render, refuse ---


_KILLED_CHILD = textwrap.dedent(
    """
    import operator, os, sqlite3, sys, time
    from contextlib import closing
    from typing import Annotated, TypedDict
    from langgraph.checkpoint.sqlite import SqliteSaver
    from langgraph.graph import END, START, StateGraph


    class S(TypedDict, total=False):
        log: Annotated[list, operator.add]


    # x's result, persisted under the super-step checkpoint (the input step's writes sit under
    # the first checkpoint, which has no parent).
    _X_WROTE = (
        "SELECT 1 FROM writes w JOIN checkpoints c ON c.thread_id = w.thread_id"
        " AND c.checkpoint_ns = w.checkpoint_ns AND c.checkpoint_id = w.checkpoint_id"
        " WHERE w.channel = 'log' AND c.parent_checkpoint_id IS NOT NULL LIMIT 1"
    )


    def wait_for_x_write(db, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as conn:
                    if conn.execute(_X_WROTE).fetchone():
                        return True
            except sqlite3.OperationalError:
                pass  # the saver has not created its tables yet
            time.sleep(0.01)
        return False


    def y(state):
        if os.environ.get("TRACEGRAPH_TEST_KILL"):
            # Die only once x's write is durable; a fixed sleep raced the checkpointer.
            timeout = float(os.environ.get("TRACEGRAPH_TEST_KILL_TIMEOUT", "30"))
            if not wait_for_x_write(sys.argv[1], timeout):
                print(f"x's write did not appear within {timeout}s", file=sys.stderr, flush=True)
                os._exit(3)
            os._exit(9)
        return {"log": ["y"]}


    def build():
        g = StateGraph(S)
        g.add_node("x", lambda s: {"log": ["x"]})
        g.add_node("y", y)
        g.add_node("z", lambda s: {"log": ["z"]})
        g.add_edge(START, "x"); g.add_edge(START, "y"); g.add_edge(["x", "y"], "z")
        g.add_edge("z", END)
        return g


    graph = build().compile()

    if __name__ == "__main__":
        with SqliteSaver.from_conn_string(sys.argv[1]) as saver:
            build().compile(checkpointer=saver).invoke(
                {"log": []}, {"configurable": {"thread_id": "k"}}
            )
    """
)


@pytest.fixture
def killed_run(tmp_path):
    """A super-step where x wrote its result and y's process died before writing anything."""
    module = tmp_path / "killed_graph.py"
    module.write_text(_KILLED_CHILD, encoding="utf-8")
    db = tmp_path / "killed.sqlite"
    proc = subprocess.run(
        [sys.executable, str(module), str(db)],
        env={**os.environ, "TRACEGRAPH_TEST_KILL": "1"},
        capture_output=True,
    )
    assert proc.returncode == 9, proc.stderr
    return module, db


def test_killed_run_fails_loudly_when_x_write_never_appears(tmp_path):
    module = tmp_path / "killed_graph.py"
    module.write_text(_KILLED_CHILD, encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(module), str(tmp_path / "killed.sqlite")],
        env={**os.environ, "TRACEGRAPH_TEST_KILL": "1", "TRACEGRAPH_TEST_KILL_TIMEOUT": "0"},
        capture_output=True, text=True,
    )
    assert proc.returncode == 3
    assert "x's write did not appear within 0.0s" in proc.stderr


def test_killed_run_waits_for_x_write_in_the_database(killed_run, tmp_path):
    import importlib.util

    module, db = killed_run
    spec = importlib.util.spec_from_file_location("killed_graph_probe", module)
    child = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(child)
    assert child.wait_for_x_write(db, timeout=1) is True
    assert child.wait_for_x_write(tmp_path / "absent.sqlite", timeout=0.2) is False


def _inspect(monkeypatch, path):
    from rich.console import Console

    monkeypatch.setattr(cli_mod, "console", Console(width=200))
    res = runner.invoke(cli_app, ["inspect", str(path)])
    assert res.exit_code == 0, res.output
    return res.output


def test_cli_ingest_reports_the_task_a_kill_left_unwritten(killed_run, tmp_path, monkeypatch):
    module, db = killed_run
    out = tmp_path / "k.json"
    res = runner.invoke(
        cli_app, ["ingest", "--sqlite", str(db), "-t", "k", "-o", str(out), "--graph", f"{module}:graph"]
    )
    assert res.exit_code == 0, res.output
    nt = artifact.load(out)
    assert [s.name for s in nt.steps if s.source is StepSource.SCHEDULED] == ["y"]
    assert json.loads(out.read_text())["schema_version"] == 10
    assert json.loads(artifact.dumps(_without_count(nt)))["schema_version"] == 7
    assert json.loads(artifact.dumps(without_provenance(_without_count(nt))))["schema_version"] == 6

    text = _inspect(monkeypatch, out)
    assert "y  ◌ scheduled\n" in text
    assert text.rstrip().endswith("0 lossy-projection · 1 scheduled")


#: sha256 of the artifact and the width-200 ``inspect`` output for the committed LangGraph
#: fixture, produced by `eaf3ba9` (the release before ``--graph``). An ingest without a graph
#: must keep producing these bytes.
_FIXTURE_ARTIFACT_SHA256 = "000d30f2acd313b3f73cfec9053583feccad4f8f31a0ffea55407748a0c694f8"
_FIXTURE_INSPECT_SHA256 = "a8f15a00669fd02f33a4ceb27697e3b37e9f3676058f7f50204ec70d83e54960"


def test_cli_ingest_without_graph_keeps_the_fixture_bytes(tmp_path, monkeypatch):
    fixture = Path(__file__).parent / "fixtures" / "langgraph" / "native-failure.sqlite"
    out = tmp_path / "t.json"
    res = runner.invoke(cli_app, ["ingest", "--sqlite", str(fixture), "-t", "t", "-o", str(out)])
    assert res.exit_code == 0, res.output
    nt = artifact.load(out)
    assert gap_counts(nt) == {}
    stripped = artifact.dumps(without_provenance(nt)).encode()
    assert hashlib.sha256(stripped).hexdigest() == _FIXTURE_ARTIFACT_SHA256
    text = _inspect(monkeypatch, out)
    assert hashlib.sha256(text.encode()).hexdigest() == _FIXTURE_INSPECT_SHA256


def test_cli_check_decides_completion_by_exit_code(killed_run, tmp_path):
    module, db = killed_run
    finished = tmp_path / "finished.sqlite"
    env = {key: value for key, value in os.environ.items() if key != "TRACEGRAPH_TEST_KILL"}
    subprocess.run([sys.executable, str(module), str(finished)], env=env, check=True)
    held, plain, done = (tmp_path / f"{name}.json" for name in ("held", "plain", "done"))
    graph = ["--graph", f"{module}:graph"]
    for source, out, extra in ((db, held, graph), (db, plain, []), (finished, done, graph)):
        args = ["ingest", "--sqlite", str(source), "-t", "k", "-o", str(out), *extra]
        assert runner.invoke(cli_app, args).exit_code == 0

    def run(path):
        report = tmp_path / "report.json"
        res = runner.invoke(cli_app, ["check", str(path), "--baseline", str(plain),
                                      "--rule", "run-complete", "--json-out", str(report)])
        return res, json.loads(report.read_text())["rules"][0]

    res, rule = run(done)
    assert res.exit_code == 0 and "limitation: Nothing was left to run" in " ".join(res.output.split())
    assert rule["evidence"] == [] and rule["limitations"] == [check.COMPLETION_LIMITATION]
    res, rule = run(held)
    assert res.exit_code == 1 and '{"pending_tasks": 2}' in res.output
    assert rule["evidence"] == [{"pending_tasks": 2}]
    res, rule = run(plain)
    assert res.exit_code == 3
    assert "ingested without --graph" in rule["reasons"][0]


def test_cli_ingest_without_graph_is_unchanged(killed_run, tmp_path):
    _, db = killed_run
    out = tmp_path / "k.json"
    res = runner.invoke(cli_app, ["ingest", "--sqlite", str(db), "-t", "k", "-o", str(out)])
    assert res.exit_code == 0, res.output
    payload = json.loads(out.read_text())
    assert payload["schema_version"] == 7
    assert payload["trace"]["trace"]["capture"] == {"gaps": []}
    assert "schedule_graph" not in payload["trace"]["trace"]
    assert payload["trace"]["trace"]["trace_id"] == "k"


def test_without_a_graph_ingest_and_analyze_say_a_stopped_run_is_not_detected(killed_run, tmp_path):
    # Without --graph, a run killed mid-step and a finished one produce the same kind of trace,
    # so ingest prints a note and analyze adds a warning naming --graph. Neither appears once
    # the graph is given, and the artifact bytes do not change either way.
    from tracegraph.analysis.diagnose import (
        LANGGRAPH_FIDELITY_WARNING,
        LANGGRAPH_NO_SCHEDULE_GRAPH_WARNING,
        analyze,
    )

    module, db = killed_run
    plain, graphed = tmp_path / "plain.json", tmp_path / "graphed.json"
    res = runner.invoke(cli_app, ["ingest", "--sqlite", str(db), "-t", "k", "-o", str(plain)])
    assert res.exit_code == 0, res.output
    assert "note: no --graph given" in " ".join(res.stderr.split())
    assert "--graph path/to/file.py:attr" in " ".join(res.stderr.split())
    res = runner.invoke(
        cli_app,
        ["ingest", "--sqlite", str(db), "-t", "k", "-o", str(graphed), "--graph", f"{module}:graph"],
    )
    assert res.exit_code == 0, res.output
    assert "no --graph" not in res.stderr

    no_graph = f"{LANGGRAPH_NO_SCHEDULE_GRAPH_WARNING}"
    for path, expected in ((plain, True), (graphed, False)):
        report = tmp_path / f"{path.stem}.report.json"
        res = runner.invoke(
            cli_app, ["analyze", str(path), "--baseline", str(plain), "--json-out", str(report)]
        )
        assert report.exists(), res.output
        warnings = json.loads(report.read_text())["warnings"]
        assert f"current: {LANGGRAPH_FIDELITY_WARNING}" in warnings
        assert (f"current: {no_graph}" in warnings) is expected
        assert f"baseline: {no_graph}" in warnings  # the baseline is the graphless ingest

    # Only LangGraph traces carry it.
    otlp = Path(__file__).parent / "fixtures" / "syncmill" / "route-success.otlp.json"
    from tracegraph.adapters import OTLPSpanAdapter

    adapter = OTLPSpanAdapter.from_file(otlp)
    other = normalize(adapter.ingest(adapter.discover()[0]))
    assert not any(no_graph in w for w in analyze(other).warnings)


def test_scheduled_label_escapes_the_name_and_keeps_the_lossy_suffix():
    step = Step(
        step_id="s",
        trace_id="t",
        seq=3,
        name="[bold]tools",
        source=StepSource.SCHEDULED,
        status=StepStatus.UNSET,
        projection_lossy=True,
    )
    # "[bold]" is a real Rich tag, so an unescaped name would be restyled and lose its text.
    assert cli_mod._label(step) == r"[dim]3: \[bold]tools  ◌ scheduled[/]  ⚠ lossy-projection"


@pytest.mark.parametrize(
    "ref, match",
    [
        ("{module}:nope", "has no attribute 'nope'"),
        ("{tmp}/absent.py:graph", "no such file"),
    ],
)
def test_cli_refuses_a_bad_graph_without_writing(killed_run, tmp_path, ref, match):
    module, db = killed_run
    out = tmp_path / "k.json"
    res = runner.invoke(
        cli_app,
        ["ingest", "--sqlite", str(db), "-t", "k", "-o", str(out),
         "--graph", ref.format(module=module, tmp=tmp_path)],
    )
    assert res.exit_code == 2
    assert match in " ".join(res.output.split()).replace("│ ", "").replace(" │", "")
    assert not out.exists()


def test_cli_refuses_when_the_graph_cannot_read_the_head(killed_run, tmp_path):
    _, db = killed_run
    module = tmp_path / "exits.py"
    module.write_text(
        textwrap.dedent(
            """
            import operator
            from typing import Annotated, TypedDict
            from langgraph.graph import END, START, StateGraph
            from langgraph.types import CachePolicy

            class S(TypedDict, total=False):
                log: Annotated[list, operator.add]

            def key(state):
                raise SystemExit(5)

            g = StateGraph(S)
            g.add_node("x", lambda s: {}); g.add_node("y", lambda s: {}, cache_policy=CachePolicy(key_func=key))
            g.add_node("z", lambda s: {})
            g.add_edge(START, "x"); g.add_edge(START, "y"); g.add_edge(["x", "y"], "z"); g.add_edge("z", END)
            graph = g.compile()
            """
        ),
        encoding="utf-8",
    )
    out = tmp_path / "k.json"
    res = runner.invoke(
        cli_app, ["ingest", "--sqlite", str(db), "-t", "k", "-o", str(out), "--graph", f"{module}:graph"]
    )
    assert res.exit_code == 2
    assert "SystemExit: 5" in " ".join(res.output.split())
    assert not out.exists()


_WITHOUT_LANGGRAPH = textwrap.dedent(
    """
    import sys

    class _Hide:
        def find_spec(self, name, path=None, target=None):
            if name.startswith(("langgraph.graph", "langgraph.pregel", "langgraph.types")):
                raise ModuleNotFoundError(f"No module named {name!r}")
            return None

    sys.meta_path.insert(0, _Hide())
    from tracegraph.cli import app
    app(prog_name="tracegraph")
    """
)


def test_graph_free_paths_work_without_langgraph_installed(tmp_path):
    fixture = Path(__file__).parent / "fixtures" / "langgraph" / "native-failure.sqlite"

    def run(*args):
        return subprocess.run(
            [sys.executable, "-c", _WITHOUT_LANGGRAPH, *args],
            capture_output=True,
            text=True,
            cwd=tmp_path,
            env={**os.environ, "COLUMNS": "200"},
        )

    assert run("--help").returncode == 0
    ok = run("ingest", "--sqlite", str(fixture), "-t", "t", "-o", "plain.json")
    assert ok.returncode == 0, ok.stderr
    refused = run("ingest", "--sqlite", str(fixture), "-t", "t", "-o", "g.json", "--graph", "g.py:graph")
    assert refused.returncode == 2
    assert "--graph requires langgraph to be installed" in " ".join(refused.stderr.split())
    assert not (tmp_path / "g.json").exists()
