"""When ``analyze --baseline`` gives a token or cost delta for usage reported on model calls only."""

import pytest
from typer.testing import CliRunner

from tracegraph import artifact
from tracegraph.adapters.otlp_spans import OTLPSpanAdapter
from tracegraph.adapters.phoenix_export import PhoenixExportAdapter
from tracegraph.analysis.diagnose import _model_call_coverage, analyze
from tracegraph.cli import app
from tracegraph.model import CaptureGap, StepEvidence, StepKind
from tracegraph.normalize import normalize

TRACE = "ab" * 16
FIELDS = ("prompt_tokens", "completion_tokens", "total_tokens", "total_cost")
ATTRS = {
    "prompt": "llm.token_count.prompt",
    "completion": "llm.token_count.completion",
    "total": "llm.token_count.total",
    "cost": "llm.cost.total",
    "currency": "llm.cost.currency",
}


def _use(n, **changes):
    """Usage scaled by ``n``; a keyword replaces one value, and ``None`` leaves it out."""
    use = {"prompt": 2 * n, "completion": n, "total": 3 * n, "cost": f"{n}.5", "currency": "USD"}
    return {key: value for key, value in (use | changes).items() if value is not None}


def _span(sid, parent, kind, use=None, *, links=()):
    attrs = {ATTRS.get(key, key): value for key, value in (use or {}).items()}
    if kind is not None:
        attrs["openinference.span.kind"] = kind
    return {
        "traceId": TRACE,
        "spanId": sid,
        "parentSpanId": parent,
        "name": sid,
        "startTimeUnixNano": "1000",
        "endTimeUnixNano": "2000",
        "status": {"code": 1},
        "attributes": [
            {"key": key, "value": {"intValue" if isinstance(value, int) else "stringValue": str(value)}}
            for key, value in attrs.items()
        ],
        "links": [{"traceId": TRACE, "spanId": target} for target in links],
    }


def _trace(*spans):
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": list(spans)}]}]}
    return normalize(OTLPSpanAdapter(doc).ingest(TRACE))


def _calls(*uses, kind="LLM", tool=None):
    """An agent with one tool step and one model call per ``uses``."""
    return _trace(
        _span("agent", None, "AGENT"),
        _span("tool", "agent", "TOOL", tool),
        *(_span(f"call{i}", "agent", kind, use) for i, use in enumerate(uses)),
    )


def _deltas(current, baseline):
    report = analyze(current, baseline=baseline)
    return tuple(report.comparison.metric_deltas[field] for field in FIELDS), report.warnings


def _note(warnings):
    return [w for w in warnings if "delta over model-call steps only" in w]


def _both_ways(a, b):
    """The deltas of ``a`` over ``b``, after checking the other direction is its negation."""
    forward, warnings = _deltas(a, b)
    backward, back_warnings = _deltas(b, a)
    assert [value is None for value in forward] == [value is None for value in backward]
    for one, other in zip(forward, backward, strict=True):
        if one is not None:
            assert float(one) == -float(other)
    assert len(_note(warnings)) == len(_note(back_warnings))
    return forward, warnings


WITHHELD = (None,) * 4


def _with_gap(code):
    nt = _calls(_use(5))
    nt.trace.capture.gaps.append(CaptureGap(code=code, count=1))
    return nt


def _without_capture():
    nt = _calls(_use(5))
    nt.trace.capture = None
    return nt


def _unknown_kind():
    nt = _calls(_use(5))
    nt.steps_by_id()["tool"].kind = StepKind.UNKNOWN
    return nt


def _evidence_on_tool(field, value):
    nt = _calls(_use(5))
    nt.steps_by_id()["tool"].evidence = StepEvidence(**{field: value})
    return nt


def test_usage_on_model_calls_only_gives_deltas_and_says_what_they_cover():
    deltas, warnings = _both_ways(_calls(_use(5), _use(4)), _calls(_use(7)))
    assert deltas == (4, 2, 6, "2.5")
    assert _note(warnings) == [
        "prompt_tokens, completion_tokens, total_tokens, total_cost delta over model-call steps "
        "only (LLM, EMBEDDING, RERANKER; 2 current, 1 baseline): the difference of the summed "
        "values recorded on those steps. Usage that one step repeats from another is counted twice."
    ]
    assert not any("delta unavailable" in w for w in warnings)


def test_a_lone_request_compares_with_a_run_that_called_a_tool():
    assert _both_ways(_calls(_use(5)), _trace(_span("only", None, "LLM", _use(3))))[0] == (4, 2, 6, "2.0")


def test_usage_on_every_step_of_both_runs_is_compared_as_before():
    def run(n):
        return _trace(_span("agent", None, "AGENT", _use(n)), _span("call", "agent", "LLM", _use(n)))

    deltas, warnings = _both_ways(run(5), run(3))
    assert deltas == (8, 4, 12, "4.0")
    assert _note(warnings) == []


def test_two_lone_requests_are_compared_as_before():
    # Both rules hold here; the note belongs only to a delta that needs the second one.
    deltas, warnings = _both_ways(
        _trace(_span("only", None, "LLM", _use(5))), _trace(_span("only", None, "LLM", _use(3)))
    )
    assert deltas == (4, 2, 6, "2.0")
    assert _note(warnings) == []


def test_a_total_with_a_parent_aggregate_is_not_compared_with_one_without():
    # The request grew by 2, but the baseline's total holds it twice.
    aggregate = _trace(_span("agent", None, "AGENT", _use(3)), _span("call", "agent", "LLM", _use(3)))
    assert _both_ways(_calls(_use(5)), aggregate)[0] == WITHHELD


def test_a_model_call_repeating_a_nested_one_is_counted_twice_and_disclosed():
    # Decided for #235: nothing in the artifact says the outer call repeats the inner one.
    nested = _trace(
        _span("agent", None, "AGENT"),
        _span("outer", "agent", "LLM", _use(3)),
        _span("inner", "outer", "LLM", _use(3)),
    )
    deltas, warnings = _both_ways(_calls(_use(5)), nested)
    assert deltas == (-2, -1, -3, "-1.5")
    assert "counted twice" in _note(warnings)[0]


@pytest.mark.parametrize(
    "make",
    [
        pytest.param(_without_capture, id="no capture record"),
        pytest.param(lambda: _with_gap("future.unheard_of"), id="unknown gap code"),
        pytest.param(lambda: _with_gap("otlp.unscoped_span_link"), id="step may be missing"),
        pytest.param(lambda: _with_gap("otlp.unreadable_component_cost"), id="component cost"),
        pytest.param(lambda: _with_gap("otlp.unreadable_cost_currency"), id="currency"),
        pytest.param(
            lambda: _trace(
                _span("agent", None, "AGENT", {"total": "many"}), _span("call", "agent", "LLM", _use(5))
            ),
            id="unreadable count",
        ),
        pytest.param(
            lambda: _trace(_span("only", None, "LLM", _use(5), links=("absent",))),
            id="lone request linked to an absent span",
        ),
        pytest.param(
            lambda: _trace(_span("odd", None, None), _span("call", "odd", "LLM", _use(5))), id="unread kind"
        ),
        pytest.param(_unknown_kind, id="UNKNOWN kind"),
        pytest.param(lambda: _calls({}, _use(5)), id="a request without usage"),
        pytest.param(lambda: _trace(_span("agent", None, "AGENT")), id="no model call"),
        *(
            pytest.param(lambda f=field, v=value: _evidence_on_tool(f, v), id=f"{field} on a tool")
            for field, value in {
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "prompt_cost": "0",
                "completion_cost": "0",
                "total_cost": "0",
                "cost_currency": "USD",
            }.items()
        ),
    ],
)
def test_no_delta_when_one_run_cannot_show_that_model_calls_hold_all_usage(make):
    deltas, warnings = _both_ways(_calls(_use(4)), make())
    assert deltas == WITHHELD
    assert _note(warnings) == []


def test_each_field_is_judged_on_its_own():
    partial = _calls(_use(5), _use(1, completion=None, total=None))
    deltas, warnings = _both_ways(partial, _calls(_use(4)))
    assert deltas == (4, None, None, "2.5")
    assert _note(warnings)[0].startswith("prompt_tokens, total_cost delta over")
    assert sum("delta unavailable" in w for w in warnings) == 2

    costless = _calls(_use(5), _use(1, cost=None, currency=None))
    assert _both_ways(costless, _calls(_use(4)))[0] == (4, 2, 6, None)


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        (("prompt",), (2, None, None, None)),
        (("completion",), (None, 1, None, None)),
        (("total",), (None, None, 3, None)),
        (("cost", "currency"), (None, None, None, "1.0")),
    ],
)
def test_one_field_alone_is_enough_for_its_own_delta(keys, expected):
    def run(n):
        return _calls({key: _use(n)[key] for key in keys})

    deltas, warnings = _both_ways(run(5), run(4))
    assert deltas == expected
    field = FIELDS[[value is not None for value in expected].index(True)]
    assert _note(warnings)[0].startswith(f"{field} delta over")


def test_an_unreadable_cost_on_a_model_call_leaves_the_token_deltas():
    assert _both_ways(_calls(_use(5, cost="lots")), _calls(_use(4)))[0] == (2, 1, 3, None)


def test_a_currency_mismatch_still_withholds_the_cost():
    deltas, warnings = _both_ways(_calls(_use(5, currency="EUR")), _calls(_use(4)))
    assert deltas == (2, 1, 3, None)
    assert "total_cost" not in _note(warnings)[0]


@pytest.mark.parametrize("kind", ["EMBEDDING", "RERANKER"])
def test_embedding_and_reranker_steps_have_to_carry_usage_too(kind):
    def run(use):
        return _trace(
            _span("agent", None, "AGENT"),
            _span("call", "agent", "LLM", _use(5)),
            _span("other", "agent", kind, use),
        )

    assert _both_ways(run(_use(1)), _calls(_use(4)))[0] == (4, 2, 6, "2.5")
    assert _both_ways(run(None), _calls(_use(4)))[0] == WITHHELD


def test_a_phoenix_export_follows_the_same_rule():
    def span(sid, parent, kind, use):
        return {
            "id": sid,
            "context": {"trace_id": TRACE, "span_id": sid},
            "parent_id": parent,
            "name": sid,
            "span_kind": kind,
            "status_code": "OK",
            "attributes": {ATTRS[key]: value for key, value in use.items()},
        }

    export = {"traceId": TRACE, "spans": [span("a", None, "AGENT", {}), span("b", "a", "LLM", _use(5))]}
    phoenix = normalize(PhoenixExportAdapter(export).ingest(TRACE))
    assert _both_ways(phoenix, _calls(_use(4)))[0] == (2, 1, 3, "1.0")


def test_a_trace_without_a_model_call_is_not_covered():
    assert _model_call_coverage(_trace(_span("agent", None, "AGENT"))) == (frozenset(), 0)


def test_a_missing_parent_span_may_hide_usage():
    # ``analyze`` refuses to compare such a trace at all; the coverage rule does not rely on it.
    call = _span("call", "absent", "LLM", _use(5))
    doc = {"resourceSpans": [{"scopeSpans": [{"spans": [call]}]}]}
    nt = normalize(OTLPSpanAdapter(doc, allow_missing_parents=True).ingest(TRACE))
    assert [gap.code for gap in nt.trace.capture.gaps] == ["otlp.missing_span_parent"]
    assert _model_call_coverage(nt) == (frozenset(), 0)


def test_the_note_names_a_field_the_terminal_line_does_not_show(tmp_path):
    paths = []
    for name, n in (("current", 5), ("baseline", 4)):
        paths.append(str(tmp_path / f"{name}.json"))
        artifact.save(_calls({"prompt": n}), paths[-1])
    result = CliRunner().invoke(app, ["analyze", paths[0], "--baseline", paths[1]])
    assert result.exit_code == 0, result.output
    assert "tokens=unavailable · cost=unavailable" in result.output
    assert "prompt_tokens delta over model-call steps only" in " ".join(result.output.split())
