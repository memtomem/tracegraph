"""Ingest OpenInference / OTLP spans into a :class:`RawTrace`.

Parses an exported OTLP trace document (the protobuf-JSON shape with
``resourceSpans[].scopeSpans[].spans[]`` emitted by the OpenTelemetry Collector or another
OTLP source) and reconstructs one trace's *raw* causal graph. One span
becomes one :class:`Step`; causal edges (``CAUSED_BY``, effect → cause) come from two
**declared** signals only — never from inferred sibling order. Which run of a looped node a
declared parent names can still be chosen by start time or order (see below):

* **One parent per span — the logical causal edge.** We use the OpenInference
  ``graph.node.parent_id`` (the *agent-graph* parent): a single span carrying that
  ``graph.node.id`` is trusted outright, and a loop (several do) resolves to the nearest
  *preceding* execution. If ``graph.node.parent_id`` is declared but resolves to no single
  in-trace span, we fall back to the structural ``parentSpanId`` — and raise if there is none
  (see below). When no ``graph.node.parent_id`` is declared, ``parentSpanId`` is the parent.
  Span-tree nesting is treated as structural **containment, not an independent cause** — we
  deliberately do not record both, which would flag almost every span ``projection_lossy``
  for mere hierarchy rather than real data-flow fan-in.
* **Span links — zero or more additional causes.** Each OTLP ``link`` that explicitly names
  *this* trace and an in-trace span is a declared cause; a missing or foreign ``traceId`` is
  never silently treated as local. We trust declared links regardless of timestamp (seq is
  re-derived by topological order, and a genuine cycle raises). Links are where span traces
  become a true multi-parent DAG — a span with a parent *and* a link is flagged
  ``projection_lossy`` because the single-parent tree view must drop one of those causes.

Honesty guards, mirrored from the LangGraph adapter:

* **Never fabricate a root.** A ``parentSpanId`` pointing outside the ingested trace means
  a partial/corrupt export; we raise rather than silently reparent the span to a new root.
  Likewise, a declared ``graph.node.parent_id`` that cannot be resolved and has no
  ``parentSpanId`` fallback raises — we never root a span whose declared parent we can't honor.
  With ``allow_missing_parents`` the caller asks for such a trace to be read all the same: the
  span is kept without that parent, no edge is recorded in its place, and the trace carries the
  ``otlp.missing_span_parent`` capture gap, so the step the export lacks stays disclosed. A
  trace in which any span declares ``graph.node.parent_id`` is refused even then: with a span
  missing, which span a node id names is no longer known.
* **Never invent causality.** Sequentially-adjacent sibling spans are *not* linked — only
  the declared parent and explicit links become edges, because only those are asserted by
  the source data. Guessing "B ran after A so A caused B" is exactly the fabrication the
  raw/derived contract exists to prevent. Timing only ever selects among the spans a declared
  parent names; a choice no link corroborates is marked (``GRAPH_PARENT_HEURISTIC``, a capture
  gap).

What a step is called and counted as comes from one of two span conventions:

* **OpenInference.** ``openinference.span.kind`` gives the kind, ``llm.token_count.*`` and
  ``llm.cost.*`` the telemetry, and the span name the step name.
* **Claude Code.** A span with one of the five Claude Code span names in
  ``_CLAUDE_CODE_KINDS``, a ``span.type`` attribute that agrees with the name, and no
  ``openinference.span.kind`` is read by that convention instead. The interaction is an AGENT step and a request an LLM step with its
  token counts and US-dollar cost. Of the three spans of a tool call, the execution span, the
  one Claude Code marks as failed, is the TOOL step, named by its ``tool_name``. A request's
  tokens are read from OpenInference attributes when it carries any, and its cost likewise;
  the Claude Code attributes fill only the reading that has none. Edges, status and links
  are not read differently.

Documented MVP assumptions:

* ``traceId``/``spanId`` are opaque string ids (OTLP/JSON hex encoding) — not decoded.
* ``seq`` is a **topological order** of the reconstructed causal DAG (every cause precedes
  its effect), tie-broken by start time so it tracks real time wherever the DAG leaves the
  order free. This holds even under clock skew — a child stamped *before* its parent keeps
  its declared parent edge rather than being silently dropped into a fabricated root —
  because we trust declared structure over timestamps. A genuine cycle in the declared
  parent/link edges (contradictory causality) raises.
"""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter
import heapq
import json
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
import sys
from typing import Any, Iterator, NamedTuple

from tracegraph.adapters.base import Disclosures
from tracegraph.input_validation import (
    TRACE_UNREADABLE,
    json_lines,
    loads,
    object_field,
    refuses_deep_nesting,
)

from tracegraph.model import (
    CausalFidelity,
    DecisionEvidence,
    Edge,
    EdgeOrigin,
    EdgeType,
    EvaluationSummary,
    RawTrace,
    SHA256_DIGEST,
    Step,
    StepEvidence,
    StepKind,
    StepSource,
    StepStatus,
    Trace,
    cost_is_bounded,
    UnknownField,
)

_SPAN_KIND_ATTR = "openinference.span.kind"
_GRAPH_NODE_ID = "graph.node.id"
_GRAPH_NODE_PARENT_ID = "graph.node.parent_id"
_SYNCMILL_RUN_ID = "syncmill.run_id"
_TOOLGRAPH_PREFLIGHT_DIGEST = "toolgraph.preflight.artifact_digest"
_TOOLGRAPH_GRAPH_GENERATION = "toolgraph.graph_generation"
_TOOLGRAPH_PREFLIGHT_VERDICT = "toolgraph.preflight.verdict"

#: OpenInference span kinds, each mapped onto its :class:`StepKind`. A span that declares any
#: other value, or none, defaults to ``CHAIN`` with ``kind`` listed in its ``unknown_fields``
#: (unless it is read as a Claude Code span, below).
_KIND_MAP = {
    "AGENT": StepKind.AGENT,
    "CHAIN": StepKind.CHAIN,
    "TOOL": StepKind.TOOL,
    "LLM": StepKind.LLM,
    "RETRIEVER": StepKind.RETRIEVER,
    "EMBEDDING": StepKind.EMBEDDING,
    "RERANKER": StepKind.RERANKER,
    "GUARDRAIL": StepKind.GUARDRAIL,
    "EVALUATOR": StepKind.EVALUATOR,
    "PROMPT": StepKind.PROMPT,
    "UNKNOWN": StepKind.UNKNOWN,
}

_SPAN_TYPE_ATTR = "span.type"
_CLAUDE_CODE_PREFIX = "claude_code."
_CLAUDE_CODE_REQUEST = "claude_code.llm_request"
_CLAUDE_CODE_EXECUTION = "claude_code.tool.execution"
#: The Claude Code span names that are read, and what each one is (its hook span is not among
#: them). A tool call is three spans: the call (``claude_code.tool``), the wait for permission
#: and the execution.
#: Claude Code records a failed call on the execution span only and leaves the call span unset,
#: so the execution span is the TOOL step and the other two are plain CHAIN steps.
_CLAUDE_CODE_KINDS = {
    "claude_code.interaction": StepKind.AGENT,
    _CLAUDE_CODE_REQUEST: StepKind.LLM,
    "claude_code.tool": StepKind.CHAIN,
    "claude_code.tool.blocked_on_user": StepKind.CHAIN,
    _CLAUDE_CODE_EXECUTION: StepKind.TOOL,
}
_CLAUDE_CODE_TOOL_NAME = "tool_name"


def _first(d: dict, *names: str, default: Any = None) -> Any:
    """Return the first present, non-None key from ``names`` (camelCase/snake_case tolerant)."""
    for n in names:
        if d.get(n) is not None:
            return d[n]
    return default


def _attr_value(v: Any) -> Any:
    """Unwrap an OTLP ``AnyValue`` (``{"stringValue": ...}``) to a Python scalar."""
    if not isinstance(v, dict):
        return v
    for key in ("stringValue", "string_value"):
        if key in v:
            return v[key]
    for key in ("intValue", "int_value"):
        if key in v:  # protobuf-JSON encodes int64 as a string
            raw = v[key]
            if isinstance(raw, bool):
                return raw  # `int(True) == 1` would hide that the value was a boolean
            if isinstance(raw, float) and not raw.is_integer():
                return raw  # `int(1.5) == 1` would hand validation a plausible count
            try:
                return int(raw)
            except (TypeError, ValueError, OverflowError):
                return raw
    for key in ("boolValue", "bool_value", "doubleValue", "double_value"):
        if key in v:
            return v[key]
    return v  # array/kvlist values: hand back as-is (not needed by the causal model)


def _attributes(span: dict) -> dict[str, Any]:
    raw = span.get("attributes")
    if raw is None:
        raw = []
    if isinstance(raw, dict):
        return dict(raw)
    if not isinstance(raw, list):
        raise ValueError("attributes must be an object or array")
    out: dict[str, Any] = {}
    for a in raw:
        if not isinstance(a, dict):
            raise ValueError("attributes[] must be an object")
        key = a.get("key")
        if key is not None and not isinstance(key, str):
            raise ValueError("attributes[].key must be a string")
        if key is not None:
            out[key] = _attr_value(a.get("value"))
    return out


#: What :func:`_sent_as` returns for a value sent in another form. No reader accepts it, so a
#: numeric attribute is disclosed as unreadable.
_UNREADABLE_VALUE = object()
_INT64_MIN, _INT64_MAX = -(2**63), 2**63 - 1
_INT64_TEXT = re.compile(r"-?[0-9]{1,19}", re.ASCII)
_VALUE_TYPES = {
    "stringValue": str, "string_value": str,
    "intValue": int, "int_value": int,
    "doubleValue": float, "double_value": float,
}


def _sent_as(span: dict, key: str, *types: type) -> Any:
    """The attribute's value when it was sent as one of ``types`` (``str``, ``int``, ``float``),
    ``None`` when it was not sent, else ``_UNREADABLE_VALUE``.

    Stricter than :func:`_attr_value`, which hands back whatever a value holds. In an OTLP
    attribute list a value carries exactly one type tag and content of that type; in a plain
    mapping the value is its own type. The last attribute of a key decides, as in
    :func:`_attributes`.
    """
    raw = span.get("attributes") or []
    if isinstance(raw, dict):
        value = raw.get(key)
        sent: type | None = type(value)
    else:
        value = next((a.get("value") for a in reversed(raw) if a.get("key") == key), None)
        sent = None
    if value is None:
        return None
    if sent is None and isinstance(value, dict) and len(value) == 1:
        ((tag, value),) = value.items()
        sent = _VALUE_TYPES.get(tag)
        if sent is int and isinstance(value, str) and _INT64_TEXT.fullmatch(value):
            value = int(value)  # protobuf-JSON writes an int64 as decimal text
    # JSON may write 1.0 as 1; a whole number no double can hold was not sent as one.
    whole_double = sent is float and type(value) is int and abs(value) <= sys.float_info.max
    if sent not in types or not (type(value) is sent or whole_double):
        return _UNREADABLE_VALUE
    if sent is int and not _INT64_MIN <= value <= _INT64_MAX:
        return _UNREADABLE_VALUE
    return value


def _iter_spans(document: dict) -> Iterator[dict]:
    # Malformed nesting raises a clean ValueError rather than an AttributeError deep in
    # a caller — the CLI's load boundary only translates OSError/ValueError/KeyError.
    for rs in _span_array(document, "resourceSpans", "resource_spans"):
        if not isinstance(rs, dict):
            raise ValueError("OTLP resourceSpans entries must be objects")
        for ss in _span_array(rs, "scopeSpans", "scope_spans"):
            if not isinstance(ss, dict):
                raise ValueError("OTLP scopeSpans entries must be objects")
            for span in _span_array(ss, "spans"):
                if not isinstance(span, dict):
                    raise ValueError("OTLP spans entries must be objects")
                yield span


def _span_array(container: dict, *keys: str) -> list:
    """Fetch a spans-shaped array field, treating only missing/None as empty.

    Any other non-array value (including falsey ones like ``{}`` or ``0``) is malformed
    input and raises — an ``or []`` would silently swallow it as "no spans". So does a container
    with a value under more than one spelling, since reading one would drop the other's spans.
    """
    sent = [key for key in keys if container.get(key) is not None]
    if not sent:
        return []
    if len(sent) > 1:
        raise ValueError(f"an OTLP object has both {' and '.join(sent)}; only one may hold spans")
    value = container[sent[0]]
    if not isinstance(value, list):
        raise ValueError(f"OTLP {keys[0]} must be an array")
    return value


def _exception_message(span: dict) -> str | None:
    for ev in _span_array(span, "events"):
        if not isinstance(ev, dict):
            raise ValueError("events[] must be an object")
        attrs = _attributes(ev)
        if ev.get("name") == "exception":
            msg = attrs.get("exception.message") or attrs.get("exception.type")
            if msg:
                return str(msg)
    return None


def _status(span: dict) -> tuple[StepStatus, str | None, bool]:
    """Status, message, and whether the message is a stand-in for one the span did not send."""
    st = object_field(span.get("status"), "status")
    code = st.get("code")
    if isinstance(code, bool):
        # `True == 1` would otherwise read as OK.
        raise ValueError("status.code must be OK, ERROR, or UNSET")
    exception = _exception_message(span)
    if code in (1, "STATUS_CODE_OK", "OK"):
        return StepStatus.OK, None, False
    if code in (2, "STATUS_CODE_ERROR", "ERROR"):
        message = st.get("message") or exception
        return StepStatus.ERROR, message or "error", not message
    if code not in (0, "STATUS_CODE_UNSET", "UNSET", None):
        raise ValueError("status.code must be OK, ERROR, or UNSET")
    if exception is not None:
        return StepStatus.ERROR, exception, False
    return StepStatus.UNSET, None, False


def _parse_nanos(value: Any) -> int | None:
    """Nanoseconds since the epoch, or None when ``value`` is missing or cannot be a time.

    Garbage text and non-finite or out-of-range numbers are all "unavailable" rather than an
    error: timestamps order and time a trace and may pick a loop parent among declared
    candidates, but never create an edge. The caller discloses how many it could not read.
    """
    try:
        nanos = int(value)
        datetime.fromtimestamp(nanos / 1e9, tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    return nanos


def _iso_ts(start_nano: Any) -> str | None:
    nanos = _parse_nanos(start_nano)
    if nanos is None:
        return None
    return datetime.fromtimestamp(nanos / 1e9, tz=timezone.utc).isoformat()


def _as_count(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed < 0 or (isinstance(value, float) and not value.is_integer()):
        return None
    return parsed


def _as_decimal(value: Any) -> str | None:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        parsed = Decimal(str(value))
    except InvalidOperation:
        return None
    if not (parsed.is_finite() and parsed >= 0 and cost_is_bounded(parsed)):
        return None
    return format(parsed, "f")


def _as_currency(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.upper()
    return normalized if re.fullmatch(r"[A-Z]{3,8}", normalized) else None


def _first_readable(attrs: dict[str, Any], read: Any, *names: str) -> Any:
    for name in names:
        parsed = read(attrs.get(name))
        if parsed is not None:
            return parsed
    return None


def _unreadable(attrs: dict[str, Any], read: Any, *names: str) -> bool:
    """The producer sent a value under one of ``names`` and none of them can be read."""
    return _first_readable(attrs, read, *names) is None and any(
        attrs.get(name) is not None for name in names
    )


_TOKEN_ATTRS = (
    ("llm.token_count.prompt", "llm.token_count.input"),
    ("llm.token_count.completion", "llm.token_count.output"),
    ("llm.token_count.total",),
)
_COST_ATTRS = (
    ("llm.cost.prompt", "llm.cost.input"),
    ("llm.cost.completion", "llm.cost.output"),
    ("llm.cost.total",),
)
_CURRENCY_ATTR = "llm.cost.currency"
#: Stored in ``total_cost`` when the producer sent a total cost that cannot be read. It is not a
#: decimal, so analysis withholds the run's total instead of summing the rest into a figure that
#: is knowably too low. Fixed text: the producer's own value never reaches the artifact.
UNREADABLE_COST = "unreadable"


class _Telemetry(NamedTuple):
    """Which attributes one span's token and cost evidence is read from.

    The evidence and the disclosure of unreadable values both go by this one selection, so a
    value is never disclosed as unreadable on a span it would not have been read from.
    """

    #: Attribute names for prompt, completion and total tokens, in that order.
    tokens: tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]
    #: Attribute names for prompt, completion and total cost, in that order.
    costs: tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]
    #: Attribute names the cost currency is read from; none when the cost attribute implies it.
    currency: tuple[str, ...]
    #: The currency of a readable total cost whose attribute names the currency itself.
    implied_currency: str | None
    #: Total tokens are the prompt and completion counts added up, because no total is sent.
    sum_tokens: bool


_OPENINFERENCE_TELEMETRY = _Telemetry(_TOKEN_ATTRS, _COST_ATTRS, (_CURRENCY_ATTR,), None, False)
#: What Claude Code request spans were observed to send instead (the one failed request
#: captured sent none of them): an input count that includes cached tokens, an output count
#: and no total, and one cost in US dollars, which its documentation lists for the request
#: event rather than the span.
_CLAUDE_CODE_TOKEN_ATTRS = (("gen_ai.usage.input_tokens",), ("gen_ai.usage.output_tokens",), ())
_CLAUDE_CODE_COST_ATTRS = ((), (), ("cost_usd",))
#: The form each of them must be sent in; in any other,
#: a number written under ``stringValue`` included, it is unreadable.
_CLAUDE_CODE_NUMBERS: dict[str, tuple[type, ...]] = {
    "gen_ai.usage.input_tokens": (int,),
    "gen_ai.usage.output_tokens": (int,),
    "cost_usd": (int, float),
}


def _claude_code_span(span: dict, attrs: dict[str, Any]) -> str | None:
    """The span's name when the span follows Claude Code's span convention, else ``None``.

    The convention is one of the span names in ``_CLAUDE_CODE_KINDS`` together with a
    ``span.type`` attribute, sent as text, equal to that name without its ``claude_code.``
    prefix. It is read the way ``openinference.span.kind``
    is: as what the span declares itself to be, whichever program exported it. A span that
    carries ``openinference.span.kind``, whatever its value, is left to that reading entirely.
    """
    name = span.get("name")
    if not isinstance(name, str) or name not in _CLAUDE_CODE_KINDS or _SPAN_KIND_ATTR in attrs:
        return None
    if _sent_as(span, _SPAN_TYPE_ATTR, str) != name.removeprefix(_CLAUDE_CODE_PREFIX):
        return None
    return name


def _telemetry(claude_code: str | None, attrs: dict[str, Any]) -> _Telemetry:
    """The attributes this span's tokens and cost are read from.

    OpenInference names, unless the span is a Claude Code request that sends none of them.
    Tokens and cost are selected separately: a value under one of the OpenInference token
    names makes the tokens an OpenInference reading, and a value under one of its cost names
    or the currency does the same for the cost, so neither reading combines the two
    conventions. A cost in ``cost_usd`` is in US dollars by its name, never in a currency
    another attribute gives.
    """
    if claude_code != _CLAUDE_CODE_REQUEST:
        return _OPENINFERENCE_TELEMETRY
    tokens_sent = any(attrs.get(n) is not None for names in _TOKEN_ATTRS for n in names)
    costs_sent = attrs.get(_CURRENCY_ATTR) is not None or any(
        attrs.get(n) is not None for names in _COST_ATTRS for n in names
    )
    return _Telemetry(
        tokens=_TOKEN_ATTRS if tokens_sent else _CLAUDE_CODE_TOKEN_ATTRS,
        costs=_COST_ATTRS if costs_sent else _CLAUDE_CODE_COST_ATTRS,
        currency=(_CURRENCY_ATTR,) if costs_sent else (),
        implied_currency=None if costs_sent else "USD",
        sum_tokens=not tokens_sent,
    )


def _typed_attrs(span: dict, attrs: dict[str, Any], telemetry: _Telemetry) -> dict[str, Any]:
    """``attrs`` with the Claude Code numbers ``telemetry`` selected read in the form they were
    sent in. Without a selected one, ``attrs`` itself."""
    selected = {
        name: _sent_as(span, name, *_CLAUDE_CODE_NUMBERS[name])
        for names in (*telemetry.tokens, *telemetry.costs)
        for name in names
        if name in _CLAUDE_CODE_NUMBERS
    }
    return {**attrs, **selected} if selected else attrs


def _unreadable_telemetry(attrs: dict[str, Any], telemetry: _Telemetry) -> dict[str, set[str]]:
    """Which kinds of telemetry this span sent but tracegraph cannot read, and under which of
    our fixed attribute names (never the producer's value)."""
    groups = (
        [("token count", _as_count, names) for names in telemetry.tokens]
        + [("prompt or completion cost", _as_decimal, names) for names in telemetry.costs[:2]]
        + [("total cost", _as_decimal, telemetry.costs[2])]
        + [("cost currency", _as_currency, telemetry.currency)]
    )
    found: dict[str, set[str]] = {}
    for kind, read, names in groups:
        if _unreadable(attrs, read, *names):
            found.setdefault(kind, set()).update(n for n in names if attrs.get(n) is not None)
    return found


def _digest_attr(attrs: dict[str, Any], name: str) -> str | None:
    value = attrs.get(name)
    if value is None:
        return None
    if not isinstance(value, str) or not SHA256_DIGEST.fullmatch(value):
        raise ValueError(f"{name} must be a lowercase sha256 digest")
    return value


def _evidence(
    span: dict,
    attrs: dict[str, Any],
    evaluation_channel: str | None = None,
    telemetry: _Telemetry = _OPENINFERENCE_TELEMETRY,
) -> StepEvidence | None:
    start = _parse_nanos(_first(span, "startTimeUnixNano", "start_time_unix_nano"))
    end = _first(span, "endTimeUnixNano", "end_time_unix_nano")
    end_nanos = _parse_nanos(end)
    duration_ms: float | None = None
    if start is not None and end_nanos is not None:
        duration_ms = round((end_nanos - start) / 1_000_000, 6)

    evaluations = [
        EvaluationSummary.model_validate(item)
        for item in ((span.get(evaluation_channel) or []) if evaluation_channel else [])
        if isinstance(item, dict) and item.get("name")
    ]
    evaluations.sort(key=lambda item: (item.name, item.label or "", item.score or 0.0))
    prompt_tokens = _first_readable(attrs, _as_count, *telemetry.tokens[0])
    completion_tokens = _first_readable(attrs, _as_count, *telemetry.tokens[1])
    total_tokens = _first_readable(attrs, _as_count, *telemetry.tokens[2])
    if telemetry.sum_tokens and prompt_tokens is not None and completion_tokens is not None:
        total_tokens = prompt_tokens + completion_tokens
    total_cost = _first_readable(attrs, _as_decimal, *telemetry.costs[2])
    if telemetry.implied_currency is None:
        cost_currency = _first_readable(attrs, _as_currency, *telemetry.currency)
    else:
        # The amount and its currency are one reading: no amount, no currency.
        cost_currency = telemetry.implied_currency if total_cost is not None else None
    evidence = StepEvidence(
        end_ts=_iso_ts(end),
        duration_ms=duration_ms,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        prompt_cost=_first_readable(attrs, _as_decimal, *telemetry.costs[0]),
        completion_cost=_first_readable(attrs, _as_decimal, *telemetry.costs[1]),
        total_cost=(
            total_cost
            or (UNREADABLE_COST if _unreadable(attrs, _as_decimal, *telemetry.costs[2]) else None)
        ),
        cost_currency=cost_currency,
        artifact_digest=_digest_attr(attrs, "syncmill.artifact_digest"),
        evaluations=evaluations,
    )
    scalar_values = evidence.model_dump(exclude={"evaluations"}).values()
    return evidence if evaluations or any(value is not None for value in scalar_values) else None


class OTLPSpanAdapter:
    """Reconstruct one trace's raw causal graph from an OTLP/OpenInference span export."""

    def __init__(
        self,
        document: dict,
        *,
        source_kind: str = "otlp",
        prefer_graph_parent: bool = True,
        links_as_causes: bool = True,
        include_error_messages: bool = True,
        preserve_unset_status: bool = False,
        allow_missing_parents: bool = False,
        causal_fidelity: CausalFidelity | None = None,
        links_preserved: bool | None = None,
        evaluation_channel: str | None = None,
        start_order_channel: str | None = None,
    ) -> None:
        self._doc = document
        #: Span key carrying pre-sanitized evaluation summaries. Only an adapter that builds
        #: the span dicts itself (Phoenix) sets it; raw OTLP input never supplies evaluations.
        self._evaluation_channel = evaluation_channel
        #: Span key carrying a start time whose unit is unknown, as a plain number that orders
        #: spans within one export. Only Phoenix sets it, for a number below the epoch-nanosecond
        #: floor; the time itself stays unavailable.
        self._start_order_channel = start_order_channel
        self._source_kind = source_kind
        #: Prefer ``graph.node.parent_id`` (logical agent graph) over ``parentSpanId``.
        self._prefer_graph_parent = prefer_graph_parent
        #: Treat OTLP span links as additional causes (the multi-parent fan-in source).
        self._links_as_causes = links_as_causes
        self._include_error_messages = include_error_messages
        #: Keep UNSET (without exception evidence, see ``_status``) instead of reading it as OK.
        #: Off for OTLP: UNSET is OTel's default status and SyncMill leaves successful spans
        #: unset, which ``gate-failure-after-success`` needs as ``ok``. Phoenix turns it on.
        self._preserve_unset_status = preserve_unset_status
        self._causal_fidelity = causal_fidelity or (
            CausalFidelity.DECLARED_DAG if links_as_causes else CausalFidelity.PARENT_ONLY
        )
        self._links_preserved = links_as_causes if links_preserved is None else links_preserved
        #: Read a trace in which a span names a parent the export lacks, instead of refusing it.
        self._allow_missing_parents = allow_missing_parents
        self._spans_by_trace: dict[str, list[dict]] | None = None

    @classmethod
    def from_json(cls, text: str, **kwargs: Any) -> "OTLPSpanAdapter":
        try:
            payload = loads(text)
            documents = payload if isinstance(payload, list) else [payload]
        except json.JSONDecodeError:
            # The Collector file exporter writes one top-level TracesData object per line.
            documents = [loads(line) for line in json_lines(text)]
        return cls.from_documents(documents, **kwargs)

    @classmethod
    @refuses_deep_nesting(TRACE_UNREADABLE)
    def from_documents(cls, documents: list[Any], **kwargs: Any) -> "OTLPSpanAdapter":
        """Merge already-parsed TracesData objects (one per Collector JSONL line) into one adapter."""
        if not documents or not all(isinstance(item, dict) for item in documents):
            raise ValueError("OTLP input must contain one or more JSON trace objects")
        merged: dict[str, Any] = {"resourceSpans": []}
        for document in documents:
            # _span_array validates the container BEFORE merging, so e.g.
            # {"resourceSpans": 1} is a clean ValueError, not a TypeError from extend().
            merged["resourceSpans"].extend(
                _span_array(document, "resourceSpans", "resource_spans")
            )
        return cls(merged, **kwargs)

    @classmethod
    def from_file(cls, path: str | Path, **kwargs: Any) -> "OTLPSpanAdapter":
        """Reads the whole file: the CLI's ``TRACEGRAPH_MAX_ARTIFACT_BYTES`` cap does not apply here."""
        return cls.from_json(Path(path).read_text(encoding="utf-8"), **kwargs)

    # --- TraceAdapter ---

    @refuses_deep_nesting(TRACE_UNREADABLE)
    def discover(self) -> list[str]:
        """Distinct ``traceId``s present in the document, in first-seen order."""
        return list(self._grouped())

    @refuses_deep_nesting(TRACE_UNREADABLE)
    def ingest(self, trace_id: str) -> RawTrace:
        by_id = self._spans_of(trace_id)
        parent_span, missing_parents = self._structural_parents(
            trace_id, by_id, allow_missing=self._allow_missing_parents
        )
        depth = self._depths(parent_span)
        attrs = {sid: _attributes(by_id[sid]) for sid in by_id}
        if missing_parents and any(_GRAPH_NODE_PARENT_ID in found for found in attrs.values()):
            # One span carrying a node id is an unambiguous logical parent only while every
            # span is there; the missing one may carry the same id.
            raise ValueError(
                f"trace {trace_id!r} has {missing_parents} span(s) whose parentSpanId is not in "
                "the export and declares graph.node.parent_id; with a span missing, tracegraph "
                "cannot tell which span a node id names, and will not read the trace"
            )
        run_id = self._run_id(trace_id, attrs)

        start_nanos = {
            sid: _parse_nanos(_first(span, "startTimeUnixNano", "start_time_unix_nano"))
            for sid, span in by_id.items()
        }

        # prerank is a deterministic *temporal* pre-order (real start time, then span-tree
        # depth and spanId only as tiebreaks). It is used solely to decide which spans
        # count as "preceding" when resolving a logical parent or a link cause — NOT as the
        # final seq, because clock skew could otherwise order a real cause after its effect.
        prerank = {
            sid: i
            for i, sid in enumerate(
                sorted(
                    by_id,
                    key=lambda s: (
                        0 if start_nanos[s] is None else start_nanos[s],
                        depth[s],
                        s,
                    ),
                )
            )
        }

        # Reconstruct the raw causes (effect -> [causes]) from declared signals only, then
        # assign seq as a topological order of that DAG so a cause always precedes its
        # effect by construction (validate_raw can never reject our own ordering). A genuine
        # cycle in the declared parent/link edges raises rather than silently lying.
        # Spans whose start time is missing or unreadable sort as time 0 in prerank. That is
        # fine as a tiebreak for ordering, but it is not evidence of which execution came
        # first, so it must never pick a causal parent.
        untimed = {sid for sid, ns in start_nanos.items() if ns is None}
        # A unit-unknown start number orders spans that all carry one, with prerank's
        # tiebreaks; it says nothing about how they relate to a span with a readable time.
        channel = self._start_order_channel
        order_key = {
            sid: (value, depth[sid], sid)
            for sid, span in by_id.items()
            if channel is not None and (value := span.get(channel)) is not None
        }
        disclosures = Disclosures()
        if missing_parents:
            disclosures.add(
                "otlp.missing_span_parent",
                f"{missing_parents} span(s) name a parent span that is not in the export; they "
                "were kept without that parent, and at least one step is missing.",
                missing_parents,
            )
        causes, origins = self._causes(
            by_id, attrs, prerank, parent_span, untimed, order_key, disclosures
        )
        seq = self._topo_seq(by_id, causes, prerank)

        steps: list[Step] = []
        dropped: list[dict[str, set[str]]] = []  # per span: telemetry sent but unreadable
        for sid in by_id:
            span = by_id[sid]
            status, err, fallback = _status(span)
            if status is StepStatus.UNSET and not self._preserve_unset_status:
                status = StepStatus.OK
            claude_code = _claude_code_span(span, attrs[sid])
            telemetry = _telemetry(claude_code, attrs[sid])
            span_attrs = _typed_attrs(span, attrs[sid], telemetry)
            if found := _unreadable_telemetry(span_attrs, telemetry):
                dropped.append(found)
            name = span.get("name")
            unknown: list[UnknownField] = []
            if status is StepStatus.ERROR and (fallback or not self._include_error_messages):
                unknown.append("error_msg")
            if claude_code is not None:
                step_kind = _CLAUDE_CODE_KINDS[claude_code]
                if claude_code == _CLAUDE_CODE_EXECUTION:
                    # A tool step is named after its tool. Without a usable tool name it has
                    # none: under the span name every such step would read as the same tool.
                    tool = _sent_as(span, _CLAUDE_CODE_TOOL_NAME, str)
                    name = tool if isinstance(tool, str) and tool.strip() else None
            else:
                declared_kind = str(attrs[sid].get(_SPAN_KIND_ATTR, "")).upper()
                step_kind = _KIND_MAP.get(declared_kind, StepKind.CHAIN)
                if declared_kind not in _KIND_MAP:
                    unknown.append("kind")
            if not name:
                unknown.append("name")
            steps.append(
                Step(
                    step_id=sid,
                    trace_id=trace_id,
                    seq=seq[sid],
                    ts=_iso_ts(_first(span, "startTimeUnixNano", "start_time_unix_nano")),
                    kind=step_kind,
                    source=StepSource.LOOP,  # spans carry no LangGraph source semantics
                    name=name,
                    status=status,
                    error_msg=err if self._include_error_messages else None,
                    evidence=_evidence(span, span_attrs, self._evaluation_channel, telemetry),
                    unknown_fields=unknown,
                )
            )
        steps.sort(key=lambda s: s.seq)

        edges = [
            Edge(
                type=EdgeType.CAUSED_BY,
                src=effect,
                dst=cause,
                origin=origins[(effect, cause)],
            )
            for effect in sorted(causes, key=lambda s: prerank[s])
            for cause in sorted(causes[effect], key=lambda c: prerank[c])
        ]
        any_error = any(s.status is StepStatus.ERROR for s in steps)
        trace = Trace(
            trace_id=trace_id,
            source_kind=self._source_kind,
            run_id=run_id,
            thread_id=trace_id,
            status=StepStatus.ERROR if any_error else StepStatus.OK,
            causal_fidelity=self._causal_fidelity,
            links_preserved=self._links_preserved,
            decision_evidence=self._decision_evidence(trace_id, attrs),
        )
        unreadable = sum(
            1
            for sid, span in by_id.items()
            if (
                start_nanos[sid] is None
                and _first(span, "startTimeUnixNano", "start_time_unix_nano") is not None
            )
            or (
                (end_val := _first(span, "endTimeUnixNano", "end_time_unix_nano")) is not None
                and _parse_nanos(end_val) is None
            )
        )
        if unreadable:
            disclosures.add(
                "otlp.unreadable_timestamp",
                f"{unreadable} span(s) carry a start or end timestamp that cannot be read as a "
                "time; that timestamp, and any duration derived from it, is reported as "
                "unavailable.",
                unreadable,
            )
        for kind, code, consequence in (
            ("token count", "otlp.unreadable_token_count", "that count is reported as unavailable"),
            ("prompt or completion cost", "otlp.unreadable_component_cost",
             "that cost is reported as unavailable"),
            ("total cost", "otlp.unreadable_total_cost",
             "the run's total cost is withheld rather than understated"),
            ("cost currency", "otlp.unreadable_cost_currency",
             "that cost is reported without a currency"),
        ):
            count = sum(1 for found in dropped if kind in found)
            if count:
                names = ", ".join(sorted(set().union(*(found.get(kind, set()) for found in dropped))))
                disclosures.add(
                    code,
                    f"{count} span(s) carry a {kind} that cannot be read ({names}); {consequence}.",
                    count,
                )
        trace.capture = disclosures.capture()
        return RawTrace(
            trace=trace, steps=steps, causal_edges=edges, ingest_warnings=list(disclosures.texts)
        )

    # --- helpers ---

    @staticmethod
    def _run_id(trace_id: str, attrs: dict[str, dict[str, Any]]) -> str | None:
        """Return one consistent optional SyncMill run id for the trace.

        ``run_id`` is common correlation metadata, not a causal signal.  We retain only this
        allowlisted value and continue to discard all other vendor attributes.  A partially
        annotated trace is acceptable, but two different declared values are not.
        """
        values: set[str] = set()
        for span_attrs in attrs.values():
            if _SYNCMILL_RUN_ID not in span_attrs:
                continue
            value = span_attrs[_SYNCMILL_RUN_ID]
            if (
                not isinstance(value, str)
                or not value
                or any(ch.isspace() for ch in value)
            ):
                raise ValueError(
                    f"trace {trace_id!r} has an empty, whitespace-containing, or non-string "
                    "syncmill.run_id"
                )
            values.add(value)
        if len(values) > 1:
            raise ValueError(f"trace {trace_id!r} has conflicting syncmill.run_id values")
        return next(iter(values), None)

    @staticmethod
    def _decision_evidence(
        trace_id: str, attrs: dict[str, dict[str, Any]]
    ) -> list[DecisionEvidence]:
        """Read one consistent, body-free Toolgraph preflight reference."""
        records: set[tuple[str, int, str]] = set()
        partial = False
        for span_attrs in attrs.values():
            has_digest = _TOOLGRAPH_PREFLIGHT_DIGEST in span_attrs
            has_generation = _TOOLGRAPH_GRAPH_GENERATION in span_attrs
            has_verdict = _TOOLGRAPH_PREFLIGHT_VERDICT in span_attrs
            if not has_digest and not has_generation and not has_verdict:
                continue
            if not (has_digest and has_generation and has_verdict):
                partial = True
                continue
            digest = span_attrs[_TOOLGRAPH_PREFLIGHT_DIGEST]
            generation = span_attrs[_TOOLGRAPH_GRAPH_GENERATION]
            verdict = span_attrs[_TOOLGRAPH_PREFLIGHT_VERDICT]
            if not isinstance(digest, str) or not SHA256_DIGEST.fullmatch(digest):
                raise ValueError(f"trace {trace_id!r} has an invalid Toolgraph preflight digest")
            if isinstance(generation, bool) or not isinstance(generation, int) or generation < 0:
                raise ValueError(f"trace {trace_id!r} has an invalid Toolgraph graph generation")
            if not isinstance(verdict, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", verdict):
                raise ValueError(f"trace {trace_id!r} has an invalid Toolgraph preflight verdict")
            records.add((digest, generation, verdict))
        if partial:
            raise ValueError(
                f"trace {trace_id!r} must declare Toolgraph preflight digest, graph generation, and verdict together"
            )
        if len(records) > 1:
            raise ValueError(f"trace {trace_id!r} has conflicting Toolgraph preflight evidence")
        return [
            DecisionEvidence(
                artifact_digest=digest,
                graph_generation=generation,
                verdict=verdict,
            )
            for digest, generation, verdict in sorted(records)
        ]

    @staticmethod
    def _start_nano(span: dict) -> int:
        nanos = _parse_nanos(_first(span, "startTimeUnixNano", "start_time_unix_nano"))
        return 0 if nanos is None else nanos

    def _grouped(self) -> dict[str, list[dict]]:
        """Spans grouped by ``traceId`` in first-seen order, built once per adapter.

        Grouping only — per-trace validation (missing/duplicate spanId) stays in
        :meth:`_spans_of` so a malformed trace fails when *it* is ingested, not when a
        sibling trace in the same document is.
        """
        if self._spans_by_trace is None:
            grouped: dict[str, list[dict]] = {}
            for span in _iter_spans(self._doc):
                tid = _first(span, "traceId", "trace_id")
                if tid is None:
                    # Skipping it would drop the span from every trace with no error, and
                    # its children would then fail with a misleading "parent not in trace"
                    # message pointing at the wrong span. A missing spanId already raises;
                    # a missing traceId is the same class of corrupt export.
                    sid = _first(span, "spanId", "span_id")
                    raise ValueError(
                        f"span {sid!r} has no traceId; the export is partial or corrupt"
                        if sid is not None
                        else "a span has neither traceId nor spanId; the export is corrupt"
                    )
                if not isinstance(tid, str) or not tid:
                    raise ValueError(f"traceId must be a non-empty string, got {tid!r}")
                grouped.setdefault(tid, []).append(span)
            self._spans_by_trace = grouped
        return self._spans_by_trace

    def _spans_of(self, trace_id: str) -> dict[str, dict]:
        by_id: dict[str, dict] = {}
        for span in self._grouped().get(trace_id, []):
            sid = _first(span, "spanId", "span_id")
            if sid is None:
                raise ValueError(f"trace {trace_id!r} has a span with no spanId")
            if not isinstance(sid, str) or not sid:
                raise ValueError(f"trace {trace_id!r} has a spanId that is not a non-empty string")
            if sid in by_id:
                raise ValueError(f"duplicate spanId {sid!r} in trace {trace_id!r}")
            by_id[sid] = span
        if not by_id:
            raise KeyError(f"no spans for trace_id {trace_id!r}")
        return by_id

    @staticmethod
    def _structural_parents(
        trace_id: str, by_id: dict[str, dict], *, allow_missing: bool = False
    ) -> tuple[dict[str, str | None], int]:
        """``spanId -> parentSpanId`` and how many spans name a parent the trace lacks.

        Such a span is refused unless ``allow_missing``, in which case it is listed with no
        parent, like a root, and counted.
        """
        parents: dict[str, str | None] = {}
        missing = 0
        for sid, span in by_id.items():
            # protobuf-JSON writes an absent parent as the empty string, so an empty spelling
            # does not stand in for a parent the other one names.
            sent = [span.get(key) for key in ("parentSpanId", "parent_span_id")]
            sent = [value for value in sent if value is not None and value != ""]
            pid = sent[0] if sent else None
            if pid is not None and not isinstance(pid, str):
                # `0`, `[]` or `false` used to read as "no parent", fabricating a root for a
                # span whose declared parent is merely malformed.
                raise ValueError(f"span {sid!r} has a parentSpanId that is not a string")
            if pid is not None and pid not in by_id:
                if not allow_missing:
                    raise ValueError(
                        f"span {sid!r} has parentSpanId {pid!r} not in trace {trace_id!r}; the "
                        "export is partial/corrupt — tracegraph will not fabricate a root for it"
                    )
                if len(sent) > 1:
                    # Only the first spelling was read. The second may be malformed or name
                    # another span, and this span is about to be kept on the first one's word.
                    raise ValueError(
                        f"span {sid!r} has both parentSpanId and parent_span_id, and the one "
                        f"read, {pid!r}, is not in trace {trace_id!r}; tracegraph will not "
                        "keep the span without knowing which parent it names"
                    )
                missing += 1
                pid = None
            parents[sid] = pid
        return parents, missing

    @staticmethod
    def _depths(parent_span: dict[str, str | None]) -> dict[str, int]:
        # Walk each span's parent chain only until a span with a known depth, then unwind —
        # every span's depth is computed exactly once (O(n) overall, not O(n·depth)).
        depth: dict[str, int] = {}
        for sid in parent_span:
            chain: list[str] = []
            on_chain: set[str] = set()
            cur: str | None = sid
            while cur is not None and cur not in depth:
                if cur in on_chain:
                    raise ValueError(f"cycle in parentSpanId chain at span {cur!r}")
                chain.append(cur)
                on_chain.add(cur)
                cur = parent_span[cur]
            base = 0 if cur is None else depth[cur] + 1
            for offset, node in enumerate(reversed(chain)):
                depth[node] = base + offset
        return depth

    def _causes(
        self,
        by_id: dict[str, dict],
        attrs: dict[str, dict],
        prerank: dict[str, int],
        parent_span: dict[str, str | None],
        untimed: set[str],
        order_key: dict[str, tuple[Any, int, str]],
        disclosures: Disclosures,
    ) -> tuple[dict[str, list[str]], dict[tuple[str, str], EdgeOrigin]]:
        """Reconstruct ``effect -> [causes]`` from declared signals: one parent + links.

        A logical parent chosen by start time or start order among several candidates gets
        origin ``GRAPH_PARENT_HEURISTIC`` and is counted under ``otlp.graph_parent_by_timing``.
        A chosen parent that the span also links to is declared after all: it becomes
        ``GRAPH_PARENT`` and is not counted. A logical parent not honored at all falls back to
        ``parentSpanId`` as ``SPAN_PARENT_FALLBACK`` and is counted under
        ``otlp.graph_parent_fallback``; a link to that parent changes neither.
        """
        node_index: dict[str, list[str]] = {}
        node_lookup: dict[
            str,
            tuple[list[str], list[int], int, list[str], list[tuple[Any, int, str]]],
        ] = {}
        if self._prefer_graph_parent:
            for sid in sorted(by_id, key=lambda s: prerank[s]):  # prerank order
                nid = attrs[sid].get(_GRAPH_NODE_ID)
                if nid is not None:
                    node_index.setdefault(str(nid), []).append(sid)
            for key, group in node_index.items():
                ranks = [prerank[c] for c in group]
                untimed_count = sum(1 for c in group if c in untimed) if untimed else 0
                if order_key:
                    order_group = sorted(
                        (c for c in group if c in order_key), key=order_key.__getitem__
                    )
                    order_keys = [order_key[c] for c in order_group]
                else:
                    order_group = []
                    order_keys = []
                node_lookup[key] = (
                    group,
                    ranks,
                    untimed_count,
                    order_group,
                    order_keys,
                )

        causes: dict[str, list[str]] = {sid: [] for sid in by_id}
        seen: set[tuple[str, str]] = set()
        origins: dict[tuple[str, str], EdgeOrigin] = {}
        dropped: Counter[str] = Counter()  # links not recorded as causes, by capture gap code

        heuristic = EdgeOrigin.GRAPH_PARENT_HEURISTIC

        def add(effect: str, cause: str, origin: EdgeOrigin) -> None:
            if cause == effect:
                return  # a self-edge would break validate_raw
            if (effect, cause) in seen:
                # A duplicate would break validate_raw too, but a declared link to the parent
                # chosen by start order corroborates that choice. GRAPH_PARENT keeps the rank
                # (a SPAN_LINK origin would rank below other causes and move the tree parent).
                if origin is EdgeOrigin.SPAN_LINK and origins[(effect, cause)] is heuristic:
                    origins[(effect, cause)] = EdgeOrigin.GRAPH_PARENT
                return
            seen.add((effect, cause))
            causes[effect].append(cause)
            origins[(effect, cause)] = origin

        resolutions: dict[str, str] = {}
        for sid in by_id:
            parent, parent_origin, resolution = self._resolve_parent(
                sid,
                attrs,
                node_index,
                prerank,
                parent_span,
                untimed,
                order_key,
                _node_lookup=node_lookup,
            )
            if resolution is not None:
                resolutions[sid] = resolution
            if parent is not None:
                add(sid, parent, parent_origin)
            if self._links_as_causes:
                own_trace = _first(by_id[sid], "traceId", "trace_id")
                for link in _span_array(by_id[sid], "links"):
                    # A link is a declared cause only if it explicitly names THIS trace and an
                    # in-trace span. A missing/foreign traceId is NOT silently treated as local
                    # (that would fabricate causality). Declared links are trusted regardless of
                    # timestamp — topo ordering sequences them and a real cycle raises.
                    if not isinstance(link, dict):
                        raise ValueError("OTLP links entries must be objects")
                    link_trace = _first(link, "traceId", "trace_id")
                    lsid = _first(link, "spanId", "span_id")
                    if any(value is not None and not isinstance(value, str) for value in (link_trace, lsid)):
                        raise ValueError("links[].traceId and spanId must be strings")
                    if not link_trace:
                        dropped["otlp.unscoped_span_link"] += 1
                    elif link_trace != own_trace:
                        dropped["otlp.foreign_trace_link"] += 1
                    elif lsid and lsid in by_id:
                        add(sid, lsid, EdgeOrigin.SPAN_LINK)
                    else:
                        dropped["otlp.unresolved_span_link"] += 1
        # Counted after the links, which may have corroborated a choice made by start order.
        still_heuristic = {effect for (effect, _), origin in origins.items() if origin is heuristic}
        by_timing = sum(r == "by_timing" and s in still_heuristic for s, r in resolutions.items())
        by_order = sum(r == "by_order" and s in still_heuristic for s, r in resolutions.items())
        fallback = sum(r == "fallback" for r in resolutions.values())
        if by_timing:
            disclosures.add(
                "otlp.graph_parent_by_timing",
                f"{by_timing} span(s) declare a graph.node.parent_id that several spans carry; "
                "the nearest preceding one by start time was taken as the parent.",
                by_timing,
            )
        if by_order:
            # Same code as by_timing: a heuristic choice among candidates, which readers since
            # 0.6 already treat as one.
            disclosures.add(
                "otlp.graph_parent_by_timing",
                f"{by_order} span(s) declare a graph.node.parent_id that several spans carry; "
                "the nearest preceding one was taken by start-time numbers whose unit is "
                "unknown, assuming the export gives every time in one unit.",
                by_order,
            )
        if fallback:
            disclosures.add(
                "otlp.graph_parent_fallback",
                f"{fallback} span(s) declare a graph.node.parent_id that resolves to no single "
                "preceding span; their parentSpanId was used instead.",
                fallback,
            )
        if n := dropped["otlp.unresolved_span_link"]:
            disclosures.add(
                "otlp.unresolved_span_link",
                f"{n} span link(s) name this trace but no span in the export; no cause was "
                "recorded for them (the export may be partial).",
                n,
            )
        if n := dropped["otlp.unscoped_span_link"]:
            disclosures.add(
                "otlp.unscoped_span_link",
                f"{n} span link(s) name no trace; they were not recorded as causes, though they "
                "may refer to a span of this trace, which may be missing from the export.",
                n,
            )
        if n := dropped["otlp.foreign_trace_link"]:
            disclosures.add(
                "otlp.foreign_trace_link",
                f"{n} span link(s) name another trace; cross-trace causes are not recorded.",
                n,
            )
        return causes, origins

    def _resolve_parent(
        self,
        sid: str,
        attrs: dict[str, dict],
        node_index: dict[str, list[str]],
        prerank: dict[str, int],
        parent_span: dict[str, str | None],
        untimed: set[str],
        order_key: dict[str, tuple[Any, int, str]],
        *,
        _node_lookup: dict[
            str,
            tuple[list[str], list[int], int, list[str], list[tuple[Any, int, str]]],
        ]
        | None = None,
    ) -> tuple[str | None, EdgeOrigin, str | None]:
        """The single chosen parent cause: the logical graph parent if resolvable, else the
        declared span parent.

        Resolving ``graph.node.parent_id`` to a span never gates on the clock (which would
        silently drop a real parent under skew or a timestamp tie):

        * a single span carries that ``graph.node.id`` → trust it outright (unambiguous);
        * several do (a loop) → pick the nearest *preceding* execution, but only when this
          span and every candidate have a readable start time, or else all carry a
          unit-unknown start number (``order_key``) to compare; otherwise there is no
          evidence of order and the parent is ambiguous.

        If ``graph.node.parent_id`` is declared but resolves to no in-trace span, or is
        ambiguous (several candidates, none preceding), we fall back to the structural
        ``parentSpanId`` — and if there is no ``parentSpanId`` either, we **raise** rather than
        fabricate a root for a declared parent we cannot honor (mirroring the dangling-parent
        guard). When no ``graph.node.parent_id`` is declared, ``parentSpanId`` is the parent;
        ``None`` when the span has no declared parent of either kind, or when its
        ``parentSpanId`` names a span the export lacks and ``allow_missing_parents`` kept it.

        The third value says how a declared logical parent was resolved when that was not
        unambiguous: ``"by_timing"``, ``"by_order"`` or ``"fallback"``; otherwise ``None``.
        """
        pid = parent_span.get(sid)
        heuristic = EdgeOrigin.GRAPH_PARENT_HEURISTIC
        if self._prefer_graph_parent:
            pnode = attrs[sid].get(_GRAPH_NODE_PARENT_ID)
            if pnode is not None:
                key = str(pnode)
                if _node_lookup is not None:
                    entry = _node_lookup.get(key)
                    if entry is not None:
                        group, ranks, untimed_count, order_group, order_keys = entry
                        idx = bisect_left(ranks, prerank[sid])
                        sid_in_group = idx < len(group) and group[idx] == sid
                        n_candidates = len(group) - (1 if sid_in_group else 0)
                        if n_candidates == 1:
                            single = group[0] if not sid_in_group else group[1 - idx]
                            return single, EdgeOrigin.GRAPH_PARENT, None
                        if n_candidates > 1:
                            untimed_cands = untimed_count - (
                                1 if sid_in_group and sid in untimed else 0
                            )
                            timed = sid not in untimed and untimed_cands == 0
                            if timed and idx > 0:
                                return group[idx - 1], heuristic, "by_timing"
                            ordered_cands = len(order_group) - (
                                1 if sid_in_group and sid in order_key else 0
                            )
                            if (
                                not timed
                                and sid in order_key
                                and ordered_cands == n_candidates
                            ):
                                oidx = bisect_left(order_keys, order_key[sid])
                                if oidx > 0:
                                    return order_group[oidx - 1], heuristic, "by_order"
                    else:
                        n_candidates = 0
                    if pid is None:
                        detail = (
                            "no in-trace span"
                            if not n_candidates
                            else "multiple ambiguous spans"
                        )
                        raise ValueError(
                            f"span {sid!r} declares graph.node.parent_id={pnode!r} that resolves to "
                            f"{detail} and has no parentSpanId fallback; tracegraph will not "
                            "fabricate a root for a declared logical parent it cannot honor"
                        )
                    return pid, EdgeOrigin.SPAN_PARENT_FALLBACK, "fallback"
                candidates = [c for c in node_index.get(key, []) if c != sid]
                if len(candidates) == 1:
                    return candidates[0], EdgeOrigin.GRAPH_PARENT, None
                timed = sid not in untimed and not any(c in untimed for c in candidates)
                preceding = [c for c in candidates if timed and prerank[c] < prerank[sid]]
                if preceding:
                    return max(preceding, key=lambda c: prerank[c]), heuristic, "by_timing"
                ordered = not timed and all(s in order_key for s in (sid, *candidates))
                preceding = [c for c in candidates if ordered and order_key[c] < order_key[sid]]
                if preceding:
                    return max(preceding, key=lambda c: order_key[c]), heuristic, "by_order"
                if pid is None:
                    detail = "no in-trace span" if not candidates else "multiple ambiguous spans"
                    raise ValueError(
                        f"span {sid!r} declares graph.node.parent_id={pnode!r} that resolves to "
                        f"{detail} and has no parentSpanId fallback; tracegraph will not "
                        "fabricate a root for a declared logical parent it cannot honor"
                    )
                return pid, EdgeOrigin.SPAN_PARENT_FALLBACK, "fallback"
        return pid, EdgeOrigin.SPAN_PARENT_FALLBACK, None

    @staticmethod
    def _topo_seq(
        by_id: dict[str, dict],
        causes: dict[str, list[str]],
        prerank: dict[str, int],
    ) -> dict[str, int]:
        """seq as a topological order of the causal DAG: every cause is numbered before its
        effects. Ties break by ``prerank`` so the order tracks real time where the DAG
        leaves it free. A node that never reaches in-degree 0 means the declared parent/link
        edges form a causal cycle (contradictory causality) — so we raise instead of lying.
        """
        effects_of: dict[str, list[str]] = {sid: [] for sid in by_id}
        indegree: dict[str, int] = dict.fromkeys(by_id, 0)
        for effect, cs in causes.items():
            for cause in cs:
                effects_of[cause].append(effect)
                indegree[effect] += 1

        ready = [(prerank[sid], sid) for sid in by_id if indegree[sid] == 0]
        heapq.heapify(ready)
        order: list[str] = []
        while ready:
            _, sid = heapq.heappop(ready)
            order.append(sid)
            for effect in effects_of[sid]:
                indegree[effect] -= 1
                if indegree[effect] == 0:
                    heapq.heappush(ready, (prerank[effect], effect))

        if len(order) != len(by_id):
            stuck = sorted(s for s in by_id if indegree[s] > 0)
            raise ValueError(
                f"causal cycle among spans {stuck[:5]} in trace; the declared parent/link "
                "edges are not acyclic (a cause cannot also be a descendant of its effect)"
            )
        return {sid: i for i, sid in enumerate(order)}
