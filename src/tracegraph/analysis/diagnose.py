"""Deterministic, body-free diagnosis for one normalized trace."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, overload
from collections import deque
from datetime import datetime, timezone
from decimal import (
    Context,
    Decimal,
    DivisionByZero,
    Inexact,
    InvalidOperation,
    Overflow,
    localcontext,
)
from pathlib import Path

from pydantic import BaseModel, Field

from tracegraph import artifact
from tracegraph._atomic_write import write_text_atomic
from tracegraph.analysis.ahu import diff as tree_diff
from tracegraph.analysis.patterns import PRESETS, build_index, find_matches
from tracegraph.model import (
    CAPTURE_GAP_CODES,
    EXPLICIT_ORIGINS,
    MAX_COST_CHARS,
    CausalFidelity,
    HEURISTIC_EDGE_GAP_CODES,
    EdgeType,
    NormalizedTrace,
    STEP_OMITTING_GAP_CODES,
    Step,
    StepEvidence,
    StepKind,
    StepSource,
    StepStatus,
    _validated_copy,
    cost_is_bounded,
)
from tracegraph.normalize import ancestor_ids, incoming_edges_by_step, validate_structure

REPORT_SCHEMA_VERSION = 2
#: The step kinds whose own work is a model call, so a token count or a cost belongs on them.
_MODEL_CALL_KINDS = (StepKind.LLM, StepKind.EMBEDDING, StepKind.RERANKER)
_SUMMED_FIELDS = ("prompt_tokens", "completion_tokens", "total_tokens", "total_cost")
#: Token totals outside this are withheld. Python refuses to write out an integer past a digit
#: limit, so counts that each load can have a sum, or a delta, that the report cannot hold.
_INT64 = range(-(2**63), 2**63)
#: The keys of ``metric_deltas``, always all present: ``None`` is "unavailable".
_DELTA_FIELDS = ("wall_duration_ms", *_SUMMED_FIELDS)
_USAGE_FIELDS = (*_SUMMED_FIELDS, "prompt_cost", "completion_cost", "cost_currency")
#: Gaps under which a trace cannot be shown to carry usage on model-call steps only. For the
#: unreadable values the adapter drops the value and the gap does not say which step sent it.
#: ``otlp.unreadable_total_cost`` is not here: it leaves a marker on the step itself.
_HIDES_USAGE = STEP_OMITTING_GAP_CODES | {
    "otlp.unreadable_token_count",
    "otlp.unreadable_component_cost",
    "otlp.unreadable_cost_currency",
}
#: Fidelity disclosures shared by analysis reports and incident memos, so the two never drift.
INCIDENT_FIDELITY_WARNING = (
    "Failure candidates are investigation leads. Containment/unknown edges do not "
    "prove propagation; explicit causal ancestry is context, not proof of exception propagation."
)
PARENT_ONLY_FIDELITY_WARNING = (
    "Phoenix export preserves parent relationships only; additional fan-in causes may be missing."
)
LANGGRAPH_FIDELITY_WARNING = (
    "LangGraph failure capture covers the configured error channel and task pending writes "
    "for recognized checkpoint layouts; absence of an observed failure does not prove execution success."
)
#: Added next to the warning above when a LangGraph trace records no schedule graph, i.e. it was
#: ingested without ``--graph`` (or by a build that had no such option).
LANGGRAPH_NO_SCHEDULE_GRAPH_WARNING = (
    "LangGraph tasks scheduled at the newest root checkpoint that recorded nothing (as after the "
    "recursion limit, a killed process, or an interrupt_before/interrupt_after breakpoint) are "
    "listed only by `ingest --graph`, and this trace records no graph, so a run stopped that way "
    "can read like a finished one."
)
LINKS_PRESERVED_FIDELITY_WARNING = (
    "Link preservation covers valid in-trace links only; foreign or unresolved links are omitted."
)
HEURISTIC_PARENT_FIDELITY_WARNING = (
    "Some causal parents were chosen heuristically at ingest, by start order or by falling back "
    "to the span parent; a chain through them is inferred, not declared."
)
#: The gap is recorded per trace, so the sentence never says which steps it concerns.
MISSING_PARENT_FIDELITY_WARNING = (
    "Some spans named a parent span that is not in the export and were kept without it; at "
    "least one step is missing, and which steps lost a parent is not recorded."
)
#: Follows the task markers in reports and memos: the markers are records, and the trace status
#: is defined by failures alone, so neither says whether the run completed.
TRACE_STATUS_SCOPE = (
    "trace status reports whether a recorded step failed, not whether the run completed"
)


def has_heuristic_edges(nt: NormalizedTrace) -> bool:
    """Whether the trace's capture record discloses a causal parent chosen heuristically."""
    capture = nt.trace.capture
    return capture is not None and any(gap.code in HEURISTIC_EDGE_GAP_CODES for gap in capture.gaps)


def has_missing_parents(nt: NormalizedTrace) -> bool:
    """Whether the trace was read although a span's parent was missing from the export."""
    capture = nt.trace.capture
    return capture is not None and any(
        gap.code == "otlp.missing_span_parent" for gap in capture.gaps
    )


def _gap_codes(nt: NormalizedTrace) -> set[str]:
    return {gap.code for gap in nt.trace.capture.gaps} if nt.trace.capture else set()


def _step_omitting_codes(nt: NormalizedTrace) -> list[str]:
    """The trace's gaps that may omit a step, a code this build does not know included."""
    codes = _gap_codes(nt)
    return sorted((codes & STEP_OMITTING_GAP_CODES) | (codes - CAPTURE_GAP_CODES))


def omitted_step_warning(nt: NormalizedTrace, *, name_unknown: bool = True) -> str | None:
    """The sentence that says a step may be missing, or ``None`` when no gap says so.

    ``otlp.missing_span_parent`` is left out: ``MISSING_PARENT_FIDELITY_WARNING`` says more about
    it. ``name_unknown=False`` counts the codes this build does not know instead of naming them,
    for output that holds no text of the producer's choosing.
    """
    codes = [code for code in _step_omitting_codes(nt) if code != "otlp.missing_span_parent"]
    if not codes:
        return None
    if not name_unknown:
        known = [code for code in codes if code in CAPTURE_GAP_CODES]
        unknown = len(codes) - len(known)
        codes = known + ([f"{unknown} unrecognized gap code(s)"] if unknown else [])
    return (
        f"A step may be missing from this trace ({', '.join(codes)}); the steps, matches and "
        "causes shown are those recorded."
    )


def recorded_task_markers(nt: NormalizedTrace) -> str:
    """Interrupted, scheduled and undecided-interrupt task counts, in ``inspect``'s wording.

    Empty when there are none. Undecided tasks have no interrupt or scheduled step, only the
    ``langgraph.undecided_interrupt`` capture gap, so no task is counted twice.
    """
    interrupted = sum(step.source is StepSource.INTERRUPT for step in nt.steps)
    scheduled = sum(step.source is StepSource.SCHEDULED for step in nt.steps)
    capture = nt.trace.capture
    undecided = sum(
        gap.count
        for gap in (capture.gaps if capture is not None else ())
        if gap.code == "langgraph.undecided_interrupt"
    )
    parts = [
        f"{count} {label}"
        for count, label in (
            (interrupted, "interrupted"),
            (scheduled, "scheduled"),
            (undecided, "undecided interrupt"),
        )
        if count
    ]
    return " · ".join(parts)


def _clause(sentence: str) -> str:
    return sentence[:1].lower() + sentence[1:]


_AUTO_PRESETS = (
    "tool-retry-failure",
    "repeated-agent-failure",
    "gate-failure-after-success",
    "timeout",
    "plan-then-tool-failure",
    "tool-failure",
    "error",
)


class DiagnosticStep(BaseModel):
    step_id: str
    seq: int
    name: str | None
    kind: str
    status: str


class DiagnosticEdge(BaseModel):
    effect: str
    cause: str
    origin: str | None


class FailureFinding(BaseModel):
    step: DiagnosticStep
    causal_steps: list[DiagnosticStep] = Field(default_factory=list)
    causal_edges: list[DiagnosticEdge] = Field(default_factory=list)


class PatternFinding(BaseModel):
    pattern_id: str
    pattern_version: int
    step_ids: list[str]
    labels: list[str | None]


class EvaluationFinding(BaseModel):
    step_id: str
    name: str
    label: str | None = None
    score: float | None = None


class MetricSummary(BaseModel):
    wall_duration_ms: float | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    total_cost: str | None = None
    cost_currency: str | None = None
    evaluations: list[EvaluationFinding] = Field(default_factory=list)


class DecisionEvidenceFinding(BaseModel):
    source: str
    artifact_digest: str
    graph_generation: int
    verdict: str


class BehaviorChange(BaseModel):
    logical_step_key: str
    name: str | None
    before: str | None
    after: str | None


class ComparisonSummary(BaseModel):
    baseline_digest: str
    topology_identical: bool
    topology_changes: list[str]
    behavior_changes: list[BehaviorChange]
    #: Every automatic preset, zeros included; empty when a step may be missing from either side.
    pattern_count_deltas: dict[str, int]
    metric_deltas: dict[str, float | int | str | None]


class AnalysisReport(BaseModel):
    schema_version: int = REPORT_SCHEMA_VERSION
    kind: str = "tracegraph.analysis"
    artifact_digest: str
    trace_id: str
    source_kind: str
    status: str
    causal_fidelity: str
    links_preserved: bool | None
    step_count: int
    error_count: int
    primary_failures: list[FailureFinding]
    propagated_failures: list[DiagnosticStep]
    patterns: list[PatternFinding]
    metrics: MetricSummary
    decision_evidence: list[DecisionEvidenceFinding] = Field(default_factory=list)
    comparison: ComparisonSummary | None = None
    warnings: list[str] = Field(default_factory=list)
    privacy_profile: str = "safe-v1"


#: Costs are summed, and their baseline delta taken, in this context, so a total is exact or not
#: reported. Each cost is at most ``MAX_COST_CHARS`` written out, so the widest exact sum of two
#: needs 126 significant digits, and each tenfold more steps adds one: this covers about 10**32
#: steps. Past that the result would be rounded, which ``Inexact`` turns into a withheld value.
_COST_CONTEXT = Context(
    prec=2 * MAX_COST_CHARS + 32, traps=[InvalidOperation, DivisionByZero, Overflow, Inexact]
)


#: The exact shape ``_safe`` emits, used to detect aliases that reached the final report.
_ALIAS = re.compile(r"redacted:[0-9a-f]{64}")


@overload
def _safe(value: str) -> str: ...
@overload
def _safe(value: None) -> None: ...
@overload
def _safe(value: str | None) -> str | None: ...
def _safe(value: str | None) -> str | None:
    if value is None or re.fullmatch(r"[A-Za-z0-9_.:/#@-]{1,200}", value):
        return value
    # surrogatepass: JSON can carry a lone surrogate, which strict UTF-8 cannot encode. Every
    # other string encodes to the same bytes, so existing aliases are unchanged.
    return "redacted:" + hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()


def _display_name(step: Step) -> str:
    return _safe(step.name or step.kind.value)


def _shown(step: Step) -> DiagnosticStep:
    return DiagnosticStep(
        step_id=step.step_id,
        seq=step.seq,
        name=step.name,
        kind=step.kind.value,
        status=step.status.value,
    )


def _cause_adjacency(
    nt: NormalizedTrace,
    *,
    steps: dict[str, Step] | None = None,
    caused_by: list | None = None,
) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for edge in caused_by if caused_by is not None else nt.edges_of(EdgeType.CAUSED_BY):
        out.setdefault(edge.src, []).append(edge.dst)
    if steps is None:
        steps = nt.steps_by_id()
    for causes in out.values():
        causes.sort(key=lambda sid: (steps[sid].seq, sid))
    return out


def _failures(nt: NormalizedTrace) -> tuple[list[FailureFinding], list[DiagnosticStep]]:
    steps = nt.steps_by_id()
    caused_by = nt.edges_of(EdgeType.CAUSED_BY)
    errors = {step.step_id for step in nt.steps if step.status is StepStatus.ERROR}
    adjacency = _cause_adjacency(nt, steps=steps, caused_by=caused_by)
    explicit: dict[str, list[str]] = {}
    depth: dict[str, int] = {}
    for edge in caused_by:
        if edge.origin in EXPLICIT_ORIGINS:
            explicit.setdefault(edge.src, []).append(edge.dst)
    steps_sorted = sorted(nt.steps, key=lambda s: (s.seq, s.step_id))
    for step in steps_sorted:
        depth[step.step_id] = 1 + max((depth[c] for c in adjacency.get(step.step_id, [])), default=-1)
    # Candidate vs context in one pass: only explicit-origin paths establish
    # error ancestry. Containment or legacy/unknown paths cannot suppress candidates. cause.seq < effect.seq (validate_raw guarantees it), so
    # walking steps in ascending seq computes each node's flag after all its causes' —
    # O(V+E) total instead of a full ancestor BFS per error.
    has_error_ancestor: dict[str, bool] = {}
    for step in steps_sorted:
        has_error_ancestor[step.step_id] = any(
            cause in errors or has_error_ancestor[cause]
            for cause in explicit.get(step.step_id, [])
        )
    primary_ids = sorted(
        (sid for sid in errors if not has_error_ancestor[sid]),
        key=lambda sid: (-depth[sid], steps[sid].seq, sid),
    )
    propagated_ids = sorted(errors - set(primary_ids), key=lambda sid: (steps[sid].seq, sid))

    # Edges indexed by effect: each finding then touches only its own nodes' edges
    # (output-proportional) instead of re-scanning the whole edge list per finding.
    edges_by_effect = incoming_edges_by_step(caused_by)

    findings: list[FailureFinding] = []
    for step_id in primary_ids:
        # Full ancestor sets are materialized only for primary failures (the findings
        # need them); propagated errors never pay a BFS.
        ancestors = ancestor_ids([step_id], adjacency)
        ordered = sorted(ancestors, key=lambda sid: (steps[sid].seq, sid))
        relevant = ancestors | {step_id}
        selected = [
            edge
            for sid in relevant
            for edge in edges_by_effect.get(sid, [])
            if edge.dst in relevant
        ]
        selected.sort(
            key=lambda edge: (steps[edge.src].seq, steps[edge.dst].seq, (edge.src, edge.dst))
        )
        edges = [
            DiagnosticEdge(
                effect=edge.src,
                cause=edge.dst,
                origin=edge.origin.value if edge.origin else None,
            )
            for edge in selected
        ]
        findings.append(
            FailureFinding(
                step=_shown(steps[step_id]),
                causal_steps=[_shown(steps[sid]) for sid in ordered],
                causal_edges=edges,
            )
        )
    return findings, [_shown(steps[sid]) for sid in propagated_ids]


def pattern_findings(nt: NormalizedTrace) -> list[PatternFinding]:
    """Every auto preset's matches, de-duplicated *within* a preset only.

    The key is ``(pattern_id, match)``: two different presets legitimately describe the same
    steps from different angles (a failing tool step is both ``tool-failure`` and ``error``),
    and suppressing the later one would silently drop a finding *and* skew
    ``pattern_count_deltas`` — the delta for a preset would depend on whether an unrelated
    preset happened to match the same tuple first. A single preset yielding the same match
    twice is still collapsed.
    """
    index = build_index(nt)
    steps = index[0]
    seen: set[tuple[str, tuple[str, ...]]] = set()
    findings: list[PatternFinding] = []
    for name in _AUTO_PRESETS:
        pattern = PRESETS[name]
        for match in find_matches(nt, pattern, index=index):
            key = (name, tuple(match))
            if key in seen:
                continue
            seen.add(key)
            findings.append(
                PatternFinding(
                    pattern_id=name,
                    pattern_version=pattern.pattern_version or 1,
                    step_ids=list(match),
                    labels=[steps[sid].name for sid in match],
                )
            )
    return findings


def _iso(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _metrics_with_notes(nt: NormalizedTrace) -> tuple[MetricSummary, list[str], frozenset[str]]:
    """Summarize observed metrics and report what had to be withheld.

    Every degradation is disclosed rather than absorbed: a wall duration that cannot be
    trusted becomes ``None`` with a note, and a single unparseable cost withholds the whole
    total (the same posture the mixed-currency path already takes) instead of silently
    summing the remainder into an understated figure. "Unavailable", never a wrong number.

    The third element names the metrics that cover every step. A total that misses work is a
    lower bound, which is honest to publish on its own but cannot be subtracted: the
    unobserved work has unknown size, so a delta computed from it has unknown magnitude *and*
    unknown sign. For duration, covering every step is the only way to rule that out. Tokens
    and cost have a second one, :func:`_model_call_coverage`.
    """
    notes: list[str] = []
    duration_complete = False
    starts: list[datetime] = []
    ends: list[datetime] = []
    reversed_steps = 0
    for step in nt.steps:
        start = _iso(step.ts)
        end = _iso(step.evidence.end_ts) if step.evidence else None
        if start is not None:
            starts.append(start)
        if end is not None:
            ends.append(end)
        # A step that ends before it began is internally inconsistent, and the aggregate
        # envelope hides it: with steps [0s,2s] and [10s,1s] the envelope max(ends)-min(starts)
        # is a healthy-looking +2s, and the 10s start never appears in the answer at all. Check
        # each pair on its own, not just the outer bounds.
        if start is not None and end is not None and end < start:
            reversed_steps += 1
    wall: float | None = None
    if starts and ends:
        wall = round((max(ends) - min(starts)).total_seconds() * 1000, 6)
        if reversed_steps:
            wall = None
            notes.append(
                f"wall_duration_ms unavailable: {reversed_steps} step(s) report an end before "
                "their own start; span timestamps are inconsistent."
            )
        elif wall < 0:
            # An end that precedes every start means the timestamps disagree (clock skew,
            # a mis-scaled unit, a mislabeled span). A negative duration is not a fact.
            wall = None
            notes.append(
                "wall_duration_ms unavailable: the latest observed end precedes the earliest "
                "observed start; span timestamps are inconsistent."
            )
        else:
            # Both ends of the span matter. A missing *start* is as distorting as a missing
            # end: the earliest step may be the one without a usable timestamp, in which case
            # min(starts) is later than the real beginning and the duration comes out short.
            total = len(nt.steps)
            gaps = []
            if len(starts) < total:
                gaps.append(f"{len(starts)} of {total} reported a usable start")
            if len(ends) < total:
                gaps.append(f"{len(ends)} of {total} reported an end")
            if has_missing_parents(nt):
                gaps.append(
                    "a span missing from the export may have begun earlier or ended later"
                )
            if gaps:
                notes.append(
                    "wall_duration_ms is a lower bound: " + "; ".join(gaps) + "."
                )
            else:
                duration_complete = True

    evidence_items = [step.evidence for step in nt.steps if step.evidence]

    def total_int(field: str) -> int | None:
        values = [
            getattr(item, field)
            for item in evidence_items
            if getattr(item, field) is not None
        ]
        if not values:
            return None
        total = sum(values)
        if total not in _INT64:
            notes.append(
                f"{field} unavailable: the sum of the reported counts does not fit in a "
                "signed 64-bit integer."
            )
            return None
        return total

    tokens = {
        field: total_int(field) for field in ("prompt_tokens", "completion_tokens", "total_tokens")
    }

    costs: list[Decimal] = []
    cost_currencies: set[str] = set()
    has_currencyless_cost = False
    unusable_costs = 0
    unbounded_costs = 0
    for evidence in evidence_items:
        if evidence.total_cost is not None:
            try:
                parsed = Decimal(evidence.total_cost)
            except InvalidOperation:
                unusable_costs += 1
                continue
            if not (parsed.is_finite() and parsed >= 0):
                unusable_costs += 1
                continue
            if not cost_is_bounded(parsed):
                unbounded_costs += 1
                continue
            costs.append(parsed)
            if evidence.cost_currency:
                cost_currencies.add(evidence.cost_currency)
            else:
                has_currencyless_cost = True
    ambiguous_cost = len(cost_currencies) > 1 or (
        bool(cost_currencies) and has_currencyless_cost
    )
    if ambiguous_cost:
        notes.append(
            "total_cost unavailable: steps report "
            + ("different currencies" if len(cost_currencies) > 1 else "costs with and without a currency")
            + ", and costs are never converted or summed across currencies."
        )
    if unusable_costs:
        # Dropping the bad value and summing the rest would report a confident number that
        # is knowably too low. Withhold the total and say why.
        ambiguous_cost = True
        notes.append(
            f"total_cost unavailable: {unusable_costs} step(s) reported a cost that is not a "
            "finite non-negative decimal, so the remaining costs would understate the total."
        )
    if unbounded_costs:
        ambiguous_cost = True
        notes.append(
            f"total_cost unavailable: {unbounded_costs} step(s) reported a cost longer than "
            f"{MAX_COST_CHARS} characters written out in full, which is not summed, so the "
            "remaining costs would understate the total."
        )
    total_cost: Decimal | None = None
    if costs and not ambiguous_cost:
        try:
            with localcontext(_COST_CONTEXT):
                total_cost = sum(costs, Decimal(0))
        except Inexact:
            ambiguous_cost = True
            notes.append(
                "total_cost unavailable: the exact sum of the reported costs needs more than "
                f"{_COST_CONTEXT.prec} significant digits, and a rounded total is not reported."
            )
    complete = {
        field
        for field, total in tokens.items()
        if total is not None and all(s.evidence and getattr(s.evidence, field) is not None for s in nt.steps)
    }
    if duration_complete:
        complete.add("wall_duration_ms")
    if nt.steps and len(costs) == len(nt.steps) and not ambiguous_cost:
        complete.add("total_cost")
    evaluations = [
        EvaluationFinding(
            step_id=step.step_id,
            name=item.name,
            label=item.label,
            score=item.score,
        )
        for step in nt.steps
        if step.evidence
        for item in step.evidence.evaluations
    ]
    evaluations.sort(key=lambda item: (item.step_id, item.name, item.label or ""))
    return MetricSummary(
        wall_duration_ms=wall,
        **tokens,
        total_cost=None if total_cost is None else format(total_cost, "f"),
        cost_currency=(
            next(iter(cost_currencies))
            if len(cost_currencies) == 1 and not ambiguous_cost
            else None
        ),
        evaluations=evaluations,
    ), notes, frozenset(complete)


def _model_call_coverage(nt: NormalizedTrace) -> tuple[frozenset[str], int]:
    """The summed fields every model-call step carries, and the number of those steps.

    Empty unless the artifact shows that usage sits on model-call steps only. A step of another
    kind that carries any usage means the producer reports it there too, so one without it is
    unobserved work; an unread kind, a missing step or a dropped value may hide such a step, and
    an artifact without a capture record cannot say whether any of these happened.
    """
    nothing: tuple[frozenset[str], int] = frozenset(), 0
    if nt.trace.capture is None:
        return nothing
    codes = {gap.code for gap in nt.trace.capture.gaps}
    if codes & _HIDES_USAGE or codes - CAPTURE_GAP_CODES:
        return nothing
    model_calls: list[StepEvidence] = []
    for step in nt.steps:
        if step.kind is StepKind.UNKNOWN or "kind" in step.unknown_fields:
            return nothing
        evidence = step.evidence or StepEvidence()
        if step.kind in _MODEL_CALL_KINDS:
            model_calls.append(evidence)
        elif any(getattr(evidence, field) is not None for field in _USAGE_FIELDS):
            return nothing
    if not model_calls:
        return nothing
    return frozenset(
        field
        for field in _SUMMED_FIELDS
        if all(getattr(evidence, field) is not None for evidence in model_calls)
    ), len(model_calls)


def _logical_keys(nt: NormalizedTrace, table: dict | None = None) -> dict[int, Step]:
    steps = nt.steps_by_id()
    parent = {edge.src: edge.dst for edge in nt.edges_of(EdgeType.TREE_PARENT)}
    children: dict[str | None, list[str]] = {}
    for step in nt.steps:
        children.setdefault(parent.get(step.step_id), []).append(step.step_id)
    for ids in children.values():
        ids.sort(key=lambda sid: (steps[sid].seq, sid))

    # Occurrence index among same-(kind, name) siblings, in the sorted sibling order —
    # precomputed with running counters instead of a per-step sibling rescan.
    occurrence_of: dict[str, int] = {}
    for ids in children.values():
        counts: dict[tuple[object, object], int] = {}
        for sid in ids:
            key = (steps[sid].kind, steps[sid].name)
            occurrence_of[sid] = counts.get(key, 0)
            counts[key] = occurrence_of[sid] + 1

    if table is None:
        table = {}
    result: dict[int, Step] = {}
    queue: deque[tuple[str, int | None]] = deque()
    for root in children.get(None, []):
        queue.append((root, None))
    while queue:
        step_id, prefix = queue.popleft()
        step = steps[step_id]
        signature = (prefix, step.kind.value, step.name, occurrence_of[step_id])
        key = table.setdefault(signature, len(table))
        result[key] = step
        for child in children.get(step_id, []):
            queue.append((child, key))
    return result


def _delta(after: float | int | None, before: float | int | None) -> float | int | None:
    return after - before if after is not None and before is not None else None


def _comparison(
    current: NormalizedTrace,
    baseline: NormalizedTrace,
    *,
    current_patterns: list[PatternFinding],
    current_metrics: MetricSummary,
    current_complete: frozenset[str],
    notes: list[str] | None = None,
) -> ComparisonSummary:
    """Compare against a baseline. Appends the baseline's own metric disclosures to ``notes``.

    A delta is only as trustworthy as both sides of it, so a baseline whose duration is a
    lower bound (or whose cost had to be withheld) must say so too — otherwise the report
    presents a confident metric_delta computed from a number it would not have published
    on its own.
    """
    structural = tree_diff(baseline, current, display_label=_display_name)
    table: dict[Any, int] = {}
    before, after = _logical_keys(baseline, table), _logical_keys(current, table)
    signatures = {number: signature for signature, number in table.items()}

    def display_key(key):
        segments = []
        while key is not None:
            key, kind, name, occurrence = signatures[key]
            safe = _safe(name)
            tagged = ["redacted" if safe != name else "literal", safe]
            segments.append([kind, tagged, occurrence])
        return json.dumps(list(reversed(segments)), ensure_ascii=True, separators=(",", ":"))
    changes: list[BehaviorChange] = []
    for key in sorted(set(before) | set(after)):
        old, new = before.get(key), after.get(key)
        either = new or old
        old_status = old.status.value if old else None
        new_status = new.status.value if new else None
        if old_status != new_status:
            changes.append(
                BehaviorChange(
                    logical_step_key=display_key(key),
                    name=either.name if either else None,
                    before=old_status,
                    after=new_status,
                )
            )

    bm, baseline_notes, baseline_complete = _metrics_with_notes(baseline)
    cm = current_metrics
    if notes is None:
        notes = []
    notes.extend(f"baseline: {note}" for note in baseline_notes)
    current_cost, baseline_cost = cm.total_cost, bm.total_cost
    currencies_differ = current_cost is not None and baseline_cost is not None and (
        bm.cost_currency is None or bm.cost_currency != cm.cost_currency
    )
    if currencies_differ:
        notes.append(
            "total_cost delta unavailable: the two runs report different or unknown "
            "currencies, and costs are never converted."
        )
    incomplete = [
        label for label, side in (("current", current), ("baseline", baseline)) if _step_omitting_codes(side)
    ]
    if incomplete:
        # A missing step has unknown failures, usage and times, so no difference of counts or
        # totals holds. The other fields have no way to say "unknown"; the note qualifies them.
        notes.append(
            "pattern count and metric deltas unavailable: a step may be missing from the "
            f"{' and the '.join(incomplete)} trace, so a difference may only show what was not "
            "recorded. Topology and behavior changes compare the recorded steps; a step shown as "
            "missing or changed may be neither."
        )
        return ComparisonSummary(
            baseline_digest=_digest(baseline),
            topology_identical=structural.identical,
            topology_changes=structural.changes,
            behavior_changes=changes,
            pattern_count_deltas={},
            metric_deltas=dict.fromkeys(_DELTA_FIELDS),
        )

    before_patterns = pattern_findings(baseline)
    after_patterns = current_patterns
    pattern_ids = set(_AUTO_PRESETS)
    deltas = {
        name: sum(item.pattern_id == name for item in after_patterns)
        - sum(item.pattern_id == name for item in before_patterns)
        for name in sorted(pattern_ids)
    }
    # A delta between two lower bounds is not a lower bound on the delta. If either side
    # missed work, it could be larger than the difference, so the number would be wrong in
    # magnitude and possibly in sign. Withhold it and say why; disclosing the inputs'
    # incompleteness does not license publishing a confident subtraction of them.
    #
    # Both sides must be complete by the same rule. A total over every step may include an
    # agent or chain step's aggregate of its children; a total over model-call steps cannot.
    every_step = current_complete & baseline_complete
    current_calls, current_count = _model_call_coverage(current)
    baseline_calls, baseline_count = _model_call_coverage(baseline)
    comparable = every_step | (current_calls & baseline_calls)

    def covered(field: str) -> bool:
        if field in comparable:
            return True
        if getattr(cm, field) is not None and getattr(bm, field) is not None:
            what = "duration" if field == "wall_duration_ms" else "total"
            notes.append(
                f"{field} delta unavailable: at least one side's {what} covers only part of "
                "its trace, so the difference has unknown size and sign."
            )
        return False

    cost_delta: str | None = None
    if (
        not currencies_differ
        and covered("total_cost")
        and current_cost is not None
        and baseline_cost is not None
    ):
        try:
            with localcontext(_COST_CONTEXT):
                delta = Decimal(current_cost) - Decimal(baseline_cost)
        except Inexact:
            notes.append(
                "total_cost delta unavailable: the exact difference needs more than "
                f"{_COST_CONTEXT.prec} significant digits, and a rounded delta is not reported."
            )
        else:
            cost_delta = format(delta, "f")
    metric_deltas: dict[str, float | int | str | None] = {
        field: _delta(getattr(cm, field), getattr(bm, field)) if covered(field) else None
        for field in ("wall_duration_ms", "prompt_tokens", "completion_tokens", "total_tokens")
    }
    metric_deltas["total_cost"] = cost_delta
    over_calls = [
        field
        for field in _SUMMED_FIELDS
        if metric_deltas[field] is not None and field not in every_step
    ]
    if over_calls:
        notes.append(
            f"{', '.join(over_calls)} delta over model-call steps only "
            f"({', '.join(kind.value for kind in _MODEL_CALL_KINDS)}; {current_count} current, "
            f"{baseline_count} baseline): the difference of the summed values recorded "
            "on those steps. Usage that one step repeats from another is counted twice."
        )
    return ComparisonSummary(
        baseline_digest=_digest(baseline),
        topology_identical=structural.identical,
        topology_changes=structural.changes,
        behavior_changes=changes,
        pattern_count_deltas=deltas,
        metric_deltas=metric_deltas,
    )


def _digest(nt: NormalizedTrace) -> str:
    return "sha256:" + hashlib.sha256(artifact.dumps(nt).encode("utf-8")).hexdigest()


def analyze(nt: NormalizedTrace, *, baseline: NormalizedTrace | None = None) -> AnalysisReport:
    # Analyses index by step id and walk causes in seq order; on a malformed trace that
    # surfaces as a raw KeyError deep inside a helper. Reject it here as a ValueError so the
    # library entry point has the same failure contract as artifact.loads(). A trace changed
    # after it was built fails the model first, so analyze the validated copy.
    nt = _validated_copy(nt)
    validate_structure(nt)
    if baseline is not None:
        baseline = _validated_copy(baseline)
        validate_structure(baseline)
        for label, side in (("current", nt), ("baseline", baseline)):
            if has_missing_parents(side):
                # Here a step is known to be missing, not only possibly so. Topology and behavior
                # changes assume both sides hold all their steps and cannot say "unknown".
                raise ValueError(
                    f"the {label} trace was read with a parent span missing from the export "
                    "(otlp.missing_span_parent), so at least one of its steps is missing and "
                    "no part of a comparison would hold; `tracegraph check` compares such "
                    "traces and reports what the evidence cannot decide"
                )
    primary, propagated = _failures(nt)
    patterns = pattern_findings(nt)
    metrics, metric_notes, complete = _metrics_with_notes(nt)
    warnings: list[str] = []
    if nt.trace.causal_fidelity is CausalFidelity.PARENT_ONLY:
        warnings.append(
            PARENT_ONLY_FIDELITY_WARNING
        )
    for label, trace in (("current", nt), ("baseline", baseline)):
        if trace is None:
            continue
        if label == "baseline" and trace.trace.causal_fidelity is CausalFidelity.PARENT_ONLY:
            warnings.append(f"baseline: {PARENT_ONLY_FIDELITY_WARNING}")
        lossy = sum(step.projection_lossy for step in trace.steps)
        if lossy:
            warnings.append(f"{label}: derived tree drops causes at {lossy} step(s); topology comparison covers TREE_PARENT only.")
        if trace.trace.source_kind == "langgraph":
            # Unconditional on purpose. Capture now covers both the configured error channel
            # and native task failures, but an artifact ingested by an older build, or one
            # whose checkpoints use a layout this adapter does not recognize, carries no
            # derived failure step and looks identical to a clean run. Absence of a failure
            # is therefore still not evidence of success, and nothing in the artifact says
            # which case applies — so the disclosure cannot be made conditional.
            warnings.append(f"{label}: {LANGGRAPH_FIDELITY_WARNING}")
            if trace.trace.schedule_graph is None:
                # The scheduled-task check needs the compiled graph; without one, a stopped run
                # and a finished one produce the same trace, so say which case this is.
                warnings.append(f"{label}: {LANGGRAPH_NO_SCHEDULE_GRAPH_WARNING}")
        if trace.trace.links_preserved:
            # Mid-sentence after the label, so the shared sentence starts in lower case here.
            warnings.append(f"{label}: {_clause(LINKS_PRESERVED_FIDELITY_WARNING)}")
        if has_heuristic_edges(trace):
            warnings.append(f"{label}: {_clause(HEURISTIC_PARENT_FIDELITY_WARNING)}")
        if has_missing_parents(trace):
            warnings.append(f"{label}: {_clause(MISSING_PARENT_FIDELITY_WARNING)}")
        omitted = omitted_step_warning(trace)
        if omitted:
            warnings.append(f"{label}: {_clause(omitted)}")
        markers = recorded_task_markers(trace)
        if markers:
            warnings.append(f"{label}: recorded task markers: {markers}; {TRACE_STATUS_SCOPE}.")
    if primary or propagated:
        warnings.append(INCIDENT_FIDELITY_WARNING)
    if any(getattr(metrics, field) is not None for field in ("prompt_tokens", "completion_tokens", "total_tokens", "total_cost")):
        warnings.append("Metrics sum observed span values; coverage may be partial and producer aggregates may double count.")
    # Withheld or partially-covered metrics are disclosed, never silently absorbed. The
    # comparison is built first because it contributes the baseline's own disclosures: a
    # delta is only as trustworthy as both sides of it.
    comparison = (
        _comparison(
            nt,
            baseline,
            current_patterns=patterns,
            current_metrics=metrics,
            current_complete=complete,
            notes=metric_notes,
        )
        if baseline
        else None
    )
    warnings.extend(metric_notes)
    report = AnalysisReport(
        artifact_digest=_digest(nt),
        trace_id=nt.trace.trace_id,
        source_kind=nt.trace.source_kind,
        status=nt.trace.status.value,
        causal_fidelity=nt.trace.causal_fidelity.value,
        links_preserved=nt.trace.links_preserved,
        step_count=len(nt.steps),
        error_count=sum(step.status is StepStatus.ERROR for step in nt.steps),
        primary_failures=primary,
        propagated_failures=propagated,
        patterns=patterns,
        metrics=metrics,
        decision_evidence=[
            DecisionEvidenceFinding(**item.model_dump()) for item in nt.trace.decision_evidence
        ],
        comparison=comparison,
        warnings=warnings,
    )
    def clean(value):
        return _safe(value)

    report.source_kind = clean(report.source_kind)
    report.metrics.cost_currency = clean(report.metrics.cost_currency)
    for finding in report.primary_failures:
        for step in [finding.step, *finding.causal_steps]:
            step.name = clean(step.name)
    for step in report.propagated_failures:
        step.name = clean(step.name)
    for pattern in report.patterns:
        pattern.labels = [clean(name) for name in pattern.labels]
    for item in report.metrics.evaluations:
        item.name, item.label = clean(item.name), clean(item.label)
    if report.comparison:
        for change in report.comparison.behavior_changes:
            change.name = clean(change.name)
    # Disclose redaction if and only if an alias actually survives into the report. Deriving
    # the flag from the finished document (rather than from every clean() call) covers text
    # that only reaches the report indirectly — baseline topology descriptions and logical
    # step keys — without raising the warning on names that were never published at all. A
    # disclosure attached to a report containing zero aliases just teaches readers to skip it.
    if _ALIAS.search(dumps(report)):
        report.warnings.append("Display text was replaced with deterministic redacted aliases; safe-v1 retains structural identifiers and is not anonymization.")
    return report


def dumps(report: AnalysisReport) -> str:
    return json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"


def save_atomic(report: AnalysisReport, path: str | Path) -> None:
    target = Path(path)
    text = dumps(report)
    # Round-trip the public model before replacing an existing report (validated on the
    # parsed shape directly — no need to re-parse the JSON we just produced).
    AnalysisReport.model_validate(report.model_dump(mode="json"))
    write_text_atomic(target, text)
