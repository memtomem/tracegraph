"""Explicit regression check: PASS, FAIL or INSUFFICIENT_EVIDENCE for a current/baseline pair.

The check judges recorded evidence only. It never runs an agent, never picks a baseline and
never enforces a policy; the caller names both traces and every rule. Each rule decides on its
own, and an input that cannot support a decision makes that rule INSUFFICIENT_EVIDENCE rather
than PASS or FAIL.

Two facts shape the rules that compare the pair:

* **No source records which step of one run is which step of another.** Positional keys shift
  when a sibling is deleted or a wrapper inserted, so rules compare counts per step signature
  ``(kind, name)``. Two same-signature steps exchanging which one fails is not detected;
  ``analyze --baseline`` keeps the positional view.
* **Unknown is an interval, never a zero.** A step's ``unset`` status, a value the adapter
  substituted (``Step.unknown_fields``) and a capture gap that can hide a failure all leave the
  true count open. Every preset predicate is positive, so with substituted values excluded the
  observed counts are lower bounds: FAIL needs a baseline with nothing unknown that could
  matter, PASS needs such a current.

``run-complete`` is the exception to the pair: it judges the current run alone, by the number of
tasks LangGraph still listed when ``ingest --graph`` read the thread.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, replace
import json
from pathlib import Path
from typing import Final, Literal, assert_never

from pydantic import BaseModel, ConfigDict, Field, model_validator

from tracegraph._atomic_write import write_text_atomic
from tracegraph.analysis.ahu import default_label, diff as tree_diff, structure_only
from tracegraph.analysis.diagnose import (
    _ALIAS,
    _digest,
    _display_name,
    _gap_codes,
    _safe,
    _step_omitting_codes,
)
from tracegraph.analysis.patterns import (
    PRESETS,
    PathPattern,
    StepPredicate,
    TraceIndex,
    build_index,
    find_matches,
    has_match,
)
from tracegraph.model import (
    CAPTURE_GAP_CODES,
    HEURISTIC_EDGE_GAP_CODES,
    STEP_OMITTING_GAP_CODES,
    NormalizedTrace,
    Step,
    StepStatus,
    _validated_copy,
)
from tracegraph.normalize import ProjectionRule, validate_normalized

CHECK_SCHEMA_VERSION: Final = 1
CHECK_KIND: Final = "tracegraph.check"

Outcome = Literal["PASS", "FAIL", "INSUFFICIENT_EVIDENCE"]

#: What each capture gap can hide. A code this build does not know is assumed to hide all of it.
#: A missing step's status, kind and name are all unknown, so every rule that compares the pair
#: treats the step-omitting gaps alike. Where a link that names no trace names a present step, the
#: unrecorded edge can only hide matches, which the same one-sided rule covers.
_MAY_OMIT_STEPS = STEP_OMITTING_GAP_CODES
#: Gaps that may hide a failure on a step that is in the artifact: a LangGraph error channel
#: rewritten with the error it already held may be a repeated failure, not recorded. The tree
#: is unaffected, so only the count rules read this set.
_REWRITTEN_ERRORS = frozenset({"langgraph.rewritten_error_channel"})
_MAY_HIDE_FAILURES = _MAY_OMIT_STEPS | _REWRITTEN_ERRORS
_HEURISTIC_EDGES = HEURISTIC_EDGE_GAP_CODES
#: Causal edges the adapter could not decide and left out. Every step and status is recorded, so
#: only the rules that follow edges (paths and the derived tree) are affected.
_UNDECIDED_EDGES = frozenset({"langgraph.ambiguous_subgraph_return"})
#: Gaps with which LangGraph can list no task although one is left to run.
_MAY_HIDE_WORK = _MAY_OMIT_STEPS | {"langgraph.undecodable_send_packets"}

LANGGRAPH_LIMITATION = (
    "LangGraph checkpoint layouts this adapter does not recognize record no failure, so a "
    "failure there would be absent from both counts."
)
COMPLETION_LIMITATION = (
    "Nothing was left to run at the newest root checkpoint, for the graph given to ingest --graph. "
    "That does not say the last call returned normally or that no step failed."
)
REDACTION_WARNING = (
    "Display text was replaced with deterministic redacted aliases; safe-v1 retains structural "
    "identifiers and is not anonymization."
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


_DIGEST = r"^sha256:[0-9a-f]{64}$"


class CaptureGapSummary(_Strict):
    code: str
    count: int = Field(ge=1)


class TraceContext(_Strict):
    artifact_digest: str = Field(pattern=_DIGEST)
    trace_id: str
    source_kind: str
    causal_fidelity: Literal["declared_dag", "parent_only", "legacy_unknown"]
    links_preserved: bool | None
    projection_rule: Literal["origin_priority", "temporal"]
    schedule_graph_fingerprint: str | None = Field(pattern=_DIGEST)
    step_count: int = Field(ge=0)
    #: ``None`` when the artifact predates capture provenance.
    capture_gaps: list[CaptureGapSummary] | None


class StepSignature(_Strict):
    kind: str
    name: str | None


class FailureEvidence(_Strict):
    #: ``None`` for failures whose kind or name the adapter could not establish.
    signature: StepSignature | None
    baseline_errors: int = Field(ge=0)
    current_errors: int = Field(ge=0)
    current_step_ids: list[str]


class PatternEvidence(_Strict):
    #: ``None`` for matches that bind a step whose kind or name is unknown.
    signature: list[StepSignature] | None
    baseline_matches: int = Field(ge=0)
    current_matches: int = Field(ge=0)
    current_step_ids: list[list[str]]


class TopologyEvidence(_Strict):
    change: str


class CompletionEvidence(_Strict):
    pending_tasks: int = Field(ge=1, strict=True)


RuleId = Literal[
    "failures-not-increased", "pattern-not-increased", "run-complete", "topology-unchanged"
]

#: Each rule's parameter names and evidence type, enforced by the model and by the schema.
_RULE_SHAPES: dict[str, tuple[frozenset[str], type]] = {
    "failures-not-increased": (frozenset(), FailureEvidence),
    "pattern-not-increased": (frozenset({"preset", "pattern_version"}), PatternEvidence),
    "run-complete": (frozenset(), CompletionEvidence),
    "topology-unchanged": (frozenset({"compare"}), TopologyEvidence),
}


class RuleResult(_Strict):
    rule_id: RuleId
    rule_version: Literal[1] = 1
    params: dict[str, str | int]
    outcome: Outcome
    reasons: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    evidence: list[
        FailureEvidence | PatternEvidence | TopologyEvidence | CompletionEvidence
    ] = Field(default_factory=list)

    @model_validator(mode="after")
    def _shape_matches_rule(self) -> "RuleResult":
        names, evidence_type = _RULE_SHAPES[self.rule_id]
        if set(self.params) != names:
            raise ValueError(f"{self.rule_id} takes parameters {sorted(names)}")
        if self.rule_id == "pattern-not-increased" and not (
            isinstance(self.params["preset"], str)
            and isinstance(self.params["pattern_version"], int)
            and self.params["pattern_version"] >= 1
        ):
            raise ValueError("pattern-not-increased needs a preset name and a positive pattern_version")
        if self.rule_id == "topology-unchanged" and self.params["compare"] not in ("labels", "shape"):
            raise ValueError("topology-unchanged compares 'labels' or 'shape'")
        if any(not isinstance(item, evidence_type) for item in self.evidence):
            raise ValueError(f"{self.rule_id} evidence must be {evidence_type.__name__}")
        if self.rule_id == "run-complete" and len(self.evidence) != (self.outcome == "FAIL"):
            raise ValueError("run-complete has one evidence item on FAIL and none otherwise")
        return self


class CheckReport(_Strict):
    schema_version: Literal[1] = CHECK_SCHEMA_VERSION
    kind: Literal["tracegraph.check"] = CHECK_KIND
    verdict: Outcome
    current: TraceContext
    baseline: TraceContext
    rules: list[RuleResult] = Field(min_length=1)
    warnings: list[str] = Field(default_factory=list)
    privacy_profile: Literal["safe-v1"] = "safe-v1"


# --- rule selection --------------------------------------------------------------------------


@dataclass(frozen=True)
class RuleSpec:
    rule_id: RuleId
    params: tuple[tuple[str, str | int], ...]

    def key(self) -> tuple[str, str]:
        return self.rule_id, json.dumps(dict(self.params), sort_keys=True)


RULE_HELP = (
    "failures-not-increased, pattern-not-increased:<preset>, run-complete, "
    "topology-unchanged, topology-unchanged:shape"
)


def parse_rules(texts: list[str]) -> list[RuleSpec]:
    """Parse ``--rule`` values, de-duplicated and in canonical order. Raises ``ValueError``."""
    if not texts:
        raise ValueError(f"at least one --rule is required ({RULE_HELP})")
    specs: dict[tuple[str, str], RuleSpec] = {}
    for text in texts:
        rule_id, _, arg = text.partition(":")
        if rule_id == "failures-not-increased" and not arg:
            spec = RuleSpec("failures-not-increased", ())
        elif rule_id == "pattern-not-increased" and arg:
            pattern = PRESETS.get(arg)
            if pattern is None:
                raise ValueError(f"unknown preset {arg!r}; available: {', '.join(PRESETS)}")
            spec = RuleSpec(
                "pattern-not-increased", (("pattern_version", pattern.pattern_version or 1), ("preset", arg))
            )
        elif text == "run-complete":
            spec = RuleSpec("run-complete", ())
        elif rule_id == "topology-unchanged" and arg in ("", "shape"):
            spec = RuleSpec("topology-unchanged", (("compare", "shape" if arg else "labels"),))
        else:
            raise ValueError(f"unknown rule {text!r}; available: {RULE_HELP}")
        specs.setdefault(spec.key(), spec)
    return [specs[key] for key in sorted(specs)]


# --- what each side knows --------------------------------------------------------------------


def _gap_hides(nt: NormalizedTrace, effect: frozenset[str]) -> bool:
    codes = _gap_codes(nt)
    return bool(codes & effect) or bool(codes - CAPTURE_GAP_CODES)


def _signature_known(step: Step) -> bool:
    return _known(step, "kind") and _known(step, "name")


def _signature(step: Step) -> tuple[str, str | None]:
    return step.kind.value, step.name


def _shown(signature: tuple[str, str | None]) -> StepSignature:
    return StepSignature(kind=signature[0], name=_safe(signature[1]))


def _known(step: Step, field: str) -> bool:
    if field == "status":
        return step.status is not StepStatus.UNSET
    if field == "error_msg" and step.status is StepStatus.UNSET:
        # A step with no recorded outcome has no message either; should it have failed, the
        # message is as unknown as the failure.
        return False
    if field == "name" and step.name is None:
        # A missing name cannot be told apart from an unrecorded one here, and a comparison
        # that needs the name must not read either as "different".
        return False
    return field not in step.unknown_fields


def _constrained(pattern: PathPattern) -> list[set[str]]:
    """The fields each predicate constrains. A back-reference constrains the name of *both*
    steps it relates: the referenced predicate may itself say nothing about names."""
    fields: list[set[str]] = []
    for pred in pattern.steps:
        own = set()
        if pred.kind is not None:
            own.add("kind")
        if pred.name is not None or pred.name_prefix is not None or pred.same_name_as is not None:
            own.add("name")
        if pred.status is not None:
            own.add("status")
        if pred.error_contains is not None:
            own.add("error_msg")
        fields.append(own)
    for pred in pattern.steps:
        if pred.same_name_as is not None:
            fields[pred.same_name_as].add("name")
    return fields


def _satisfies_known(pred: StepPredicate, step: Step) -> bool:
    """Whether the step's *known* fields satisfy the predicate; unknown ones are assumed to."""
    if _known(step, "name"):
        if pred.name is not None and step.name != pred.name:
            return False
        if pred.name_prefix is not None and not (step.name or "").startswith(pred.name_prefix):
            return False
    if _known(step, "error_msg") and pred.error_contains is not None and pred.error_contains not in (step.error_msg or ""):
        return False
    if _known(step, "kind") and pred.kind is not None and step.kind is not pred.kind:
        return False
    if _known(step, "status") and pred.status is not None and step.status is not pred.status:
        return False
    return True


@dataclass(frozen=True)
class _Possible(StepPredicate):
    """A predicate that a step's unknown fields are assumed to satisfy."""

    #: When set, only a step on which one of these fields is unknown matches.
    unknown: frozenset[str] = frozenset()

    def matches(self, step: Step) -> bool:
        return _satisfies_known(self, step) and (
            not self.unknown or any(not _known(step, field) for field in self.unknown)
        )


def _possible_patterns(
    pattern: PathPattern, constrained: list[set[str]]
) -> Iterator[PathPattern]:
    """Patterns that together match every path that ``pattern`` could match, were unknown fields
    known, and that is not a confirmed match: on one step a constrained field is unknown.

    A back-reference holds either between the names as recorded, which the matcher compares, or
    because one of the two names is unknown. Those are separate patterns, so that a trace of many
    distinct names is not walked pair by pair. The latter drop every back-reference and do not
    ask whether one name could satisfy both predicates. With several back-references, or one to
    a predicate that also sets a name, neither of which a preset has, they could match too much
    but not too little.
    """
    preds = [_Possible(**vars(pred)) for pred in pattern.steps]

    def requiring(base: list[_Possible], at: int, fields: set[str]) -> PathPattern:
        return PathPattern(tuple(
            replace(pred, unknown=frozenset(fields)) if n == at else pred
            for n, pred in enumerate(base)
        ))

    for i, fields in enumerate(constrained):
        if fields:
            yield requiring(preds, i, fields)
    free = [replace(pred, same_name_as=None) for pred in preds]
    for i, pred in enumerate(pattern.steps):
        if pred.same_name_as is not None:
            for k in (i, pred.same_name_as):
                yield requiring(free, k, {"name"})


def _could_be_hidden(
    nt: NormalizedTrace,
    pattern: PathPattern,
    *,
    _index: TraceIndex | None = None,
    _constrained_fields: list[set[str]] | None = None,
) -> bool:
    """Whether this side could hold a match beyond its confirmed ones.

    Either a gap may hide a step or a failure, about which nothing is known, or the recorded
    causal paths hold a path that fits once unknown fields are given the benefit of the doubt,
    and that needs it: a confirmed match is not a hidden one. The second part runs the matcher,
    so hops, gaps and distinct steps count as they do in a query. It takes the causal edges as
    recorded; a gap about an edge is the caller's to judge.
    """
    if _gap_hides(nt, _MAY_HIDE_FAILURES):
        return True
    constrained = (
        _constrained_fields if _constrained_fields is not None else _constrained(pattern)
    )
    # One scan per predicate settles most traces without a search, which can be quadratic.
    undetermined = False
    for pred, fields in zip(pattern.steps, constrained, strict=True):
        fitting = [step for step in nt.steps if _satisfies_known(pred, step)]
        if not fitting:
            return False
        undetermined = undetermined or any(
            not _known(step, field) for step in fitting for field in fields
        )
    if not undetermined or len(pattern.steps) == 1:
        return undetermined
    index = _index if _index is not None else build_index(nt)
    return any(
        has_match(nt, possible, index=index)
        for possible in _possible_patterns(pattern, constrained)
    )


# --- context and preconditions ---------------------------------------------------------------


def _context(nt: NormalizedTrace) -> TraceContext:
    rule = validate_normalized(nt)
    return TraceContext(
        artifact_digest=_digest(nt),
        trace_id=nt.trace.trace_id,
        source_kind=_safe(nt.trace.source_kind),
        causal_fidelity=nt.trace.causal_fidelity.value,
        links_preserved=nt.trace.links_preserved,
        projection_rule="temporal" if rule is ProjectionRule.TEMPORAL else "origin_priority",
        schedule_graph_fingerprint=nt.trace.schedule_graph.fingerprint if nt.trace.schedule_graph else None,
        step_count=len(nt.steps),
        capture_gaps=(
            [CaptureGapSummary(code=gap.code, count=gap.count) for gap in nt.trace.capture.gaps]
            if nt.trace.capture is not None
            else None
        ),
    )


def _side_reasons(label: str, nt: NormalizedTrace) -> list[str]:
    reasons = []
    if nt.trace.capture is None:
        reasons.append(
            f"{label}: capture provenance unavailable (artifact written before schema "
            "version 7); re-ingest with this release"
        )
    if not nt.steps:
        reasons.append(f"{label}: the trace has no steps")
    return reasons


def _common_reasons(current: NormalizedTrace, baseline: NormalizedTrace) -> list[str]:
    reasons = _side_reasons("current", current) + _side_reasons("baseline", baseline)
    if current.trace.source_kind != baseline.trace.source_kind:
        reasons.append(
            "the traces come from different sources, whose step granularity and status "
            "semantics differ"
        )
    return reasons


def _causal_reasons(current: NormalizedTrace, baseline: NormalizedTrace) -> list[str]:
    reasons = []
    if (current.trace.causal_fidelity, current.trace.links_preserved) != (
        baseline.trace.causal_fidelity, baseline.trace.links_preserved
    ):
        reasons.append("the traces were read with different causal settings (fidelity or links)")
    for label, nt in (("current", current), ("baseline", baseline)):
        if _gap_hides(nt, _HEURISTIC_EDGES):
            reasons.append(f"{label}: some causal edges were chosen heuristically at ingest")
        if _gap_codes(nt) & _UNDECIDED_EDGES:
            reasons.append(f"{label}: some causal edges could not be decided at ingest and were "
                           "left out")
    return reasons


def _success_reasons(
    current: NormalizedTrace, baseline: NormalizedTrace, pattern: PathPattern
) -> list[str]:
    """A step recorded ok may have failed again where an error was rewritten, which can remove
    a match that needs it to succeed as well as add one, so neither side's count bounds it."""
    if not any(pred.status is StepStatus.OK for pred in pattern.steps):
        return []
    return [f"{label}: a step this preset needs to succeed may have failed again (an error "
            "channel was rewritten with the error it held)"
            for label, nt in (("current", current), ("baseline", baseline))
            if _gap_codes(nt) & _REWRITTEN_ERRORS]


# --- rules -----------------------------------------------------------------------------------


def _decide(increased: bool, baseline_unknown: bool, current_unknown: bool) -> Outcome:
    if increased and not baseline_unknown:
        return "FAIL"
    if not increased and not current_unknown:
        return "PASS"
    return "INSUFFICIENT_EVIDENCE"


def _failure_counts(nt: NormalizedTrace) -> tuple[Counter, dict, int, bool]:
    """Errors per known signature, their step ids, errors of unknown signature, and whether
    anything on this side could still be a failure nobody counted."""
    by_signature: Counter = Counter()
    ids: dict[tuple[str, str | None] | None, list[str]] = {}
    unknown_signature = 0
    for step in nt.steps:
        if step.status is not StepStatus.ERROR:
            continue
        key = _signature(step) if _signature_known(step) else None
        if key is None:
            unknown_signature += 1
        else:
            by_signature[key] += 1
        ids.setdefault(key, []).append(step.step_id)
    open_ended = (
        unknown_signature > 0
        or any(step.status is StepStatus.UNSET for step in nt.steps)
        or _gap_hides(nt, _MAY_HIDE_FAILURES)
    )
    return by_signature, ids, unknown_signature, open_ended


def _failures_rule(current: NormalizedTrace, baseline: NormalizedTrace) -> tuple[Outcome, list[str], list[FailureEvidence]]:
    cur, cur_ids, cur_unknown, cur_open = _failure_counts(current)
    base, _, base_unknown, base_open = _failure_counts(baseline)
    increased_signatures = sorted(
        (key for key in cur if cur[key] > base[key]), key=lambda key: (key[0], key[1] or "")
    )
    total_increased = sum(cur.values()) + cur_unknown > sum(base.values()) + base_unknown
    outcome = _decide(bool(increased_signatures) or total_increased, base_open, cur_open)
    reasons = []
    if outcome == "INSUFFICIENT_EVIDENCE":
        if base_open and (increased_signatures or total_increased):
            reasons.append("baseline: an unset step, a failure of unknown kind or name, or a "
                           "capture gap could account for the difference")
        if cur_open:
            reasons.append("current: an unset step, a failure of unknown kind or name, or a "
                           "capture gap could hide a failure")
    evidence = [
        FailureEvidence(
            signature=_shown(key),
            baseline_errors=base[key],
            current_errors=cur[key],
            current_step_ids=sorted(cur_ids[key]),
        )
        for key in increased_signatures
    ]
    if cur_unknown:
        evidence.append(
            FailureEvidence(
                signature=None,
                baseline_errors=base_unknown,
                current_errors=cur_unknown,
                current_step_ids=sorted(cur_ids[None]),
            )
        )
    return outcome, reasons, evidence


def _pattern_matches(
    nt: NormalizedTrace,
    pattern: PathPattern,
    *,
    _index: tuple[dict[str, Step], dict[str, list[str]]] | None = None,
    _constrained_fields: list[set[str]] | None = None,
) -> tuple[Counter, dict, int]:
    """Confirmed matches per signature, their step ids, and confirmed matches whose signature
    is unknown. A match is confirmed when no field a predicate constrains is unknown on the step
    it binds: a substituted value (a defaulted CHAIN) can satisfy a predicate it should not."""
    index = _index if _index is not None else build_index(nt)
    steps = index[0]
    constrained = (
        _constrained_fields if _constrained_fields is not None else _constrained(pattern)
    )
    by_signature: Counter = Counter()
    ids: dict[tuple | None, list[list[str]]] = {}
    unknown_signature = 0
    for match in find_matches(nt, pattern, index=index):
        bound = [steps[sid] for sid in match]
        if not all(
            _known(step, field)
            for fields, step in zip(constrained, bound, strict=True)
            for field in fields
        ):
            continue
        key = tuple(_signature(step) for step in bound) if all(map(_signature_known, bound)) else None
        if key is None:
            unknown_signature += 1
        else:
            by_signature[key] += 1
        ids.setdefault(key, []).append(list(match))
    return by_signature, ids, unknown_signature


def _pattern_rule(
    current: NormalizedTrace,
    baseline: NormalizedTrace,
    pattern: PathPattern,
    *,
    _cur_index: tuple[dict[str, Step], dict[str, list[str]]] | None = None,
    _base_index: tuple[dict[str, Step], dict[str, list[str]]] | None = None,
) -> tuple[Outcome, list[str], list[PatternEvidence]]:
    constrained = _constrained(pattern)
    cur, cur_ids, cur_unknown = _pattern_matches(
        current, pattern, _index=_cur_index, _constrained_fields=constrained
    )
    base, _, base_unknown = _pattern_matches(
        baseline, pattern, _index=_base_index, _constrained_fields=constrained
    )
    cur_open = cur_unknown > 0 or _could_be_hidden(
        current, pattern, _index=_cur_index, _constrained_fields=constrained
    )
    base_open = base_unknown > 0 or _could_be_hidden(
        baseline, pattern, _index=_base_index, _constrained_fields=constrained
    )
    increased = sorted((key for key in cur if cur[key] > base[key]), key=lambda key: json.dumps(key))
    total_increased = sum(cur.values()) + cur_unknown > sum(base.values()) + base_unknown
    outcome = _decide(bool(increased) or total_increased, base_open, cur_open)
    reasons = []
    if outcome == "INSUFFICIENT_EVIDENCE":
        if base_open and (increased or total_increased):
            reasons.append("baseline: a step this preset could match has an unknown status, "
                           "kind, name or message, or a capture gap could hide a match")
        if cur_open:
            reasons.append("current: a step this preset could match has an unknown status, "
                           "kind, name or message, or a capture gap could hide a match")
    evidence = [
        PatternEvidence(
            signature=[_shown(part) for part in key],
            baseline_matches=base[key],
            current_matches=cur[key],
            current_step_ids=sorted(cur_ids[key]),
        )
        for key in increased
    ]
    if cur_unknown:
        evidence.append(
            PatternEvidence(
                signature=None,
                baseline_matches=base_unknown,
                current_matches=cur_unknown,
                current_step_ids=sorted(cur_ids[None]),
            )
        )
    return outcome, reasons, evidence


def _topology_rule(
    current: NormalizedTrace, baseline: NormalizedTrace, compare: str, same_projection: bool
) -> tuple[Outcome, list[str], list[TopologyEvidence]]:
    reasons = _causal_reasons(current, baseline)
    if not same_projection:
        reasons.append("the traces' derived trees were projected under different rules")
    # The graphs, not the whole header: how many tasks were left is a fact about the run.
    cur_graph, base_graph = current.trace.schedule_graph, baseline.trace.schedule_graph
    if (cur_graph and cur_graph.fingerprint) != (base_graph and base_graph.fingerprint):
        reasons.append("the traces were read against different compiled graphs")
    for label, nt in (("current", current), ("baseline", baseline)):
        if _step_omitting_codes(nt):
            reasons.append(f"{label}: some steps may be missing from the artifact")
    if compare == "labels":
        for label, nt in (("current", current), ("baseline", baseline)):
            if any(not _signature_known(step) for step in nt.steps):
                reasons.append(f"{label}: some step labels (kind or name) are unknown; "
                               "use topology-unchanged:shape to compare shape only")
    if reasons:
        return "INSUFFICIENT_EVIDENCE", reasons, []
    labels = default_label if compare == "labels" else structure_only
    result = tree_diff(baseline, current, labels, display_label=_display_name)
    if result.identical:
        return "PASS", [], []
    return "FAIL", [], [TopologyEvidence(change=change) for change in result.changes]


def _completion_rule(
    current: NormalizedTrace,
) -> tuple[Outcome, list[str], list[CompletionEvidence]]:
    """Whether LangGraph had nothing left to run, by the number ``ingest --graph`` recorded.

    No step is read: a finished run can keep the steps of an earlier failure or pause, and a run
    that stopped while its last results were being applied leaves none.
    """
    if current.trace.source_kind != "langgraph":
        return "INSUFFICIENT_EVIDENCE", [
            "current: only a LangGraph checkpoint ingest records whether tasks were left to run"
        ], []
    reasons = _side_reasons("current", current)
    if reasons:
        return "INSUFFICIENT_EVIDENCE", reasons, []
    graph = current.trace.schedule_graph
    if graph is None:
        return "INSUFFICIENT_EVIDENCE", [
            "current: ingested without --graph, so tasks left to run were not looked for"
        ], []
    if graph.pending_tasks is None:
        return "INSUFFICIENT_EVIDENCE", [
            "current: the number of tasks left to run was not recorded: the artifact was written "
            "before schema version 10 (re-ingest with this release), the thread has no root "
            "checkpoint or lost it during ingest, LangGraph's task list is not reliable for this kind of "
            "graph or names a task a resume would not start, or it is empty although a task's result was never applied or the saver omitted "
            "`pending_writes`"
        ], []
    if graph.pending_tasks:
        return "FAIL", [], [CompletionEvidence(pending_tasks=graph.pending_tasks)]
    if _gap_hides(current, _MAY_HIDE_WORK):
        return "INSUFFICIENT_EVIDENCE", [
            "current: LangGraph listed no task, but a capture gap could hide one"
        ], []
    return "PASS", [], []


def evaluate(current: NormalizedTrace, baseline: NormalizedTrace, rules: list[RuleSpec]) -> CheckReport:
    """Evaluate ``rules`` over the pair. Raises ``ValueError`` for a malformed trace."""
    current, baseline = _validated_copy(current), _validated_copy(baseline)
    contexts = (_context(current), _context(baseline))
    common = _common_reasons(current, baseline)
    langgraph = "langgraph" in (current.trace.source_kind, baseline.trace.source_kind)
    cur_index: tuple[dict[str, Step], dict[str, list[str]]] | None = None
    base_index: tuple[dict[str, Step], dict[str, list[str]]] | None = None
    results: list[RuleResult] = []
    for spec in rules:
        params = dict(spec.params)
        evidence: list = []
        limitations: list[str] = []
        outcome: Outcome
        if spec.rule_id == "run-complete":
            # Judges the current run alone, so nothing about the baseline can block it.
            outcome, reasons, evidence = _completion_rule(current)
            if outcome == "PASS":
                limitations.append(COMPLETION_LIMITATION)
        elif common:
            outcome, reasons = "INSUFFICIENT_EVIDENCE", list(common)
        elif spec.rule_id == "failures-not-increased":
            outcome, reasons, evidence = _failures_rule(current, baseline)
        elif spec.rule_id == "pattern-not-increased":
            pattern = PRESETS[str(params["preset"])]
            reasons = _causal_reasons(current, baseline) if len(pattern.steps) > 1 else []
            reasons += _success_reasons(current, baseline, pattern)
            if reasons:
                outcome = "INSUFFICIENT_EVIDENCE"
            else:
                if cur_index is None:
                    cur_index = build_index(current)
                    base_index = build_index(baseline)
                outcome, reasons, evidence = _pattern_rule(
                    current,
                    baseline,
                    pattern,
                    _cur_index=cur_index,
                    _base_index=base_index,
                )
        elif spec.rule_id == "topology-unchanged":
            same_projection = contexts[0].projection_rule == contexts[1].projection_rule
            outcome, reasons, evidence = _topology_rule(
                current, baseline, str(params["compare"]), same_projection
            )
        else:
            assert_never(spec.rule_id)
        if outcome == "PASS" and langgraph and spec.rule_id in (
            "failures-not-increased", "pattern-not-increased"
        ):
            # What still stands behind a LangGraph PASS once no capture gap could hide a failure.
            limitations.append(LANGGRAPH_LIMITATION)
        results.append(
            RuleResult(
                rule_id=spec.rule_id,
                params=params,
                outcome=outcome,
                reasons=reasons,
                limitations=limitations,
                evidence=evidence,
            )
        )
    outcomes = {result.outcome for result in results}
    verdict: Outcome = (
        "FAIL" if "FAIL" in outcomes
        else "INSUFFICIENT_EVIDENCE" if "INSUFFICIENT_EVIDENCE" in outcomes
        else "PASS"
    )
    report = CheckReport(verdict=verdict, current=contexts[0], baseline=contexts[1], rules=results)
    if _ALIAS.search(dumps(report)):
        report.warnings.append(REDACTION_WARNING)
    return report


def dumps(report: CheckReport) -> str:
    return json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"


def save_atomic(report: CheckReport, path: str | Path) -> None:
    text = dumps(report)
    CheckReport.model_validate(report.model_dump(mode="json"))
    write_text_atomic(Path(path), text)
