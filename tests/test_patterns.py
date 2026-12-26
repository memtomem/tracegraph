"""Cross-trace pattern matching over the raw causal graph."""

import random
from collections import deque

import pytest

from tracegraph.analysis import (
    MAX_GAP,
    PRESETS,
    PathPattern,
    StepPredicate,
    find_matches,
    search,
)
from tracegraph.analysis.patterns import build_index, has_match
from tracegraph.model import (
    Edge,
    EdgeType,
    RawTrace,
    Step,
    StepKind,
    StepStatus,
    Trace,
)
from tracegraph.normalize import normalize


def _trace(trace_id: str, *specs):
    """Build a linear trace from (name, kind, status) specs: specs[0] is the root."""
    steps, edges = [], []
    for i, (name, kind, status) in enumerate(specs):
        steps.append(Step(step_id=f"{trace_id}{i}", trace_id=trace_id, seq=i,
                          name=name, kind=kind, status=status))
        if i:
            edges.append(Edge(type=EdgeType.CAUSED_BY, src=f"{trace_id}{i}", dst=f"{trace_id}{i-1}"))
    return normalize(RawTrace(trace=Trace(trace_id=trace_id, source_kind="x"),
                              steps=steps, causal_edges=edges))


OK = StepStatus.OK
ERR = StepStatus.ERROR


def _erroring_tool_trace(tid="A"):
    return _trace(tid,
                  ("input", StepKind.CHAIN, OK),
                  ("plan", StepKind.CHAIN, OK),
                  ("call_tool", StepKind.TOOL, ERR),
                  ("respond", StepKind.CHAIN, OK))


def _clean_trace(tid="B"):
    return _trace(tid,
                  ("input", StepKind.CHAIN, OK),
                  ("plan", StepKind.CHAIN, OK),
                  ("call_tool", StepKind.TOOL, OK),
                  ("respond", StepKind.CHAIN, OK))


def test_single_predicate_match():
    nt = _erroring_tool_trace()
    matches = find_matches(nt, PathPattern((StepPredicate(kind=StepKind.TOOL, status=ERR),)))
    assert len(matches) == 1
    assert nt.steps_by_id()[matches[0][0]].name == "call_tool"


def test_multi_step_causal_path_match():
    nt = _erroring_tool_trace()
    pattern = PathPattern((StepPredicate(name="plan"),
                           StepPredicate(kind=StepKind.TOOL, status=ERR)))
    matches = find_matches(nt, pattern)
    assert len(matches) == 1
    assert [nt.steps_by_id()[s].name for s in matches[0]] == ["plan", "call_tool"]


def test_no_false_match_when_status_differs():
    # clean trace has a TOOL step but it didn't error -> tool-failure must not match
    assert find_matches(_clean_trace(), PRESETS["tool-failure"]) == []


def test_non_contiguous_sequence_does_not_match():
    # plan and respond are not adjacent (call_tool is between) -> no match
    nt = _erroring_tool_trace()
    pattern = PathPattern((StepPredicate(name="plan"), StepPredicate(name="respond")))
    assert find_matches(nt, pattern) == []


def test_cross_trace_search_filters():
    traces = [_erroring_tool_trace("A"), _clean_trace("B")]
    matches = search(traces, PRESETS["tool-failure"])
    assert {m.trace_id for m in matches} == {"A"}  # only the erroring trace


def test_operational_failure_presets_match_timeout_retry_and_gate():
    timeout = _trace("T", ("attempt:codex", StepKind.AGENT, ERR))
    timeout.steps[0].error_msg = "timeout"
    assert find_matches(timeout, PRESETS["timeout"]) == [["T0"]]

    repeated = _trace(
        "R",
        ("attempt:codex", StepKind.AGENT, ERR),
        ("retry", StepKind.CHAIN, OK),
        ("attempt:codex", StepKind.AGENT, ERR),
    )
    assert find_matches(repeated, PRESETS["repeated-agent-failure"]) == [["R0", "R2"]]

    gate = _trace(
        "G",
        ("attempt:codex", StepKind.AGENT, OK),
        ("gate:pytest", StepKind.TOOL, ERR),
    )
    assert find_matches(gate, PRESETS["gate-failure-after-success"]) == [["G0", "G1"]]


def test_extended_predicate_validation():
    with pytest.raises(ValueError, match="mutually exclusive"):
        StepPredicate(name="gate", name_prefix="gate:")
    with pytest.raises(ValueError, match="non-empty"):
        StepPredicate(error_contains="")


def test_preset_labels_are_readable():
    matches = search([_erroring_tool_trace("A")], PRESETS["plan-then-tool-failure"])
    assert len(matches) == 1
    assert matches[0].labels == ["plan", "call_tool"]


# --- the marquee: "tool X → retry → tool X → failure" (back-references + variable-length gaps) ---


def _custom(tid, specs, edges):
    """Build a NormalizedTrace from explicit (id, name, kind, status) step specs + CAUSED_BY pairs."""
    steps = [
        Step(step_id=f"{tid}{sid}", trace_id=tid, seq=i, name=name, kind=kind, status=status)
        for i, (sid, name, kind, status) in enumerate(specs)
    ]
    es = [Edge(type=EdgeType.CAUSED_BY, src=f"{tid}{s}", dst=f"{tid}{d}") for s, d in edges]
    return normalize(RawTrace(trace=Trace(trace_id=tid, source_kind="x"), steps=steps, causal_edges=es))


def _retry_trace(tid="R", first_status=OK):
    """input → plan → search(first_status) → retry:search → search(ERR) → respond."""
    return _custom(
        tid,
        [
            (0, "input", StepKind.CHAIN, OK),
            (1, "plan", StepKind.CHAIN, OK),
            (2, "search", StepKind.TOOL, first_status),
            (3, "retry:search", StepKind.CHAIN, OK),
            (4, "search", StepKind.TOOL, ERR),
            (5, "respond", StepKind.CHAIN, OK),
        ],
        [(1, 0), (2, 1), (3, 2), (4, 3), (5, 4)],
    )


def test_marquee_matches_same_tool_retried_then_failing():
    nt = _retry_trace()
    matches = find_matches(nt, PRESETS["tool-retry-failure"])
    assert len(matches) == 1
    assert [nt.steps_by_id()[s].name for s in matches[0]] == [
        "search",
        "retry:search",
        "search",
    ]
    # the two distinct tool invocations, not the same step twice
    assert matches[0][0] != matches[0][2]
    assert matches[0] == ["R2", "R3", "R4"]


def test_marquee_status_agnostic_first_call_catches_both_ok_then_fail_and_fail_then_fail():
    # First call OK then failing retry — and first call already failing (doom loop) — both match.
    assert len(find_matches(_retry_trace(first_status=OK), PRESETS["tool-retry-failure"])) == 1
    assert len(find_matches(_retry_trace(first_status=ERR), PRESETS["tool-retry-failure"])) == 1


def test_marquee_does_not_match_when_second_tool_is_a_different_name():
    # The back-reference is the whole point: a DIFFERENT failing tool after 'search' is not a retry.
    nt = _custom(
        "D",
        [
            (0, "input", StepKind.CHAIN, OK),
            (1, "search", StepKind.TOOL, OK),
            (2, "retry:search", StepKind.CHAIN, OK),
            (3, "fetch", StepKind.TOOL, ERR),  # different tool name
        ],
        [(1, 0), (2, 1), (3, 2)],
    )
    assert find_matches(nt, PRESETS["tool-retry-failure"]) == []


def test_marquee_does_not_match_adjacent_same_tool_with_no_retry_gap():
    # Back-to-back same-tool calls without an explicit marker are not a retry.
    nt = _custom(
        "A",
        [
            (0, "search", StepKind.TOOL, OK),
            (1, "search", StepKind.TOOL, ERR),
        ],
        [(1, 0)],
    )
    assert find_matches(nt, PRESETS["tool-retry-failure"]) == []


def test_gap_endpoint_reachable_by_two_paths_yields_one_deduped_match():
    # Diamond: search(OK) → {a, b} → search(ERR). The failing retry is reachable via TWO gap
    # paths (both length 2); the matcher must emit the (s0,s1) pair ONCE (== RETURN DISTINCT).
    nt = _custom(
        "G",
        [
            (0, "search", StepKind.TOOL, OK),
            (1, "a", StepKind.CHAIN, OK),
            (2, "b", StepKind.CHAIN, OK),
            (3, "search", StepKind.TOOL, ERR),
        ],
        [(1, 0), (2, 0), (3, 1), (3, 2)],
    )
    matches = find_matches(nt, PRESETS["tool-repeat-failure-heuristic"])
    assert matches == [["G0", "G3"]]


def test_nameless_back_reference_never_matches():
    # Two nameless TOOL steps: Cypher NULL=NULL is NULL (no match); the matcher mirrors that,
    # so a back-reference on a None name can never be satisfied (no spurious None==None match).
    nt = _custom(
        "N",
        [
            (0, None, StepKind.TOOL, OK),
            (1, "mid", StepKind.CHAIN, OK),
            (2, None, StepKind.TOOL, ERR),
        ],
        [(1, 0), (2, 1)],
    )
    assert find_matches(nt, PRESETS["tool-repeat-failure-heuristic"]) == []


def test_bounded_near_preset_matches_close_retry_but_misses_far_one():
    near = PRESETS["tool-retry-failure-near"]
    unbounded = PRESETS["tool-repeat-failure-heuristic"]
    # close retry: both compatibility heuristics match
    close = _retry_trace("C")
    assert find_matches(close, near) == find_matches(close, unbounded) == [["C2", "C4"]]


def test_unbounded_gap_matches_far_retry_on_deep_linear_trace_without_recursionerror():
    # Deep-linear regression (memory: traces-are-deep-linear; recursion overflows ~498). A
    # 2400-step chain with the first tool near the start and the failing retry near the end:
    # the unbounded gap walks ~2390 hops ITERATIVELY (no stack growth) and matches; the bounded
    # 'near' preset (≤30 hops) correctly misses the far retry.
    n = 2400
    specs = [(i, f"n{i}", StepKind.CHAIN, OK) for i in range(n)]
    specs[5] = (5, "search", StepKind.TOOL, OK)
    specs[n - 5] = (n - 5, "search", StepKind.TOOL, ERR)
    edges = [(i, i - 1) for i in range(1, n)]
    nt = _custom("L", specs, edges)

    far = find_matches(nt, PRESETS["tool-repeat-failure-heuristic"])
    assert far == [[f"L{5}", f"L{n - 5}"]]
    assert find_matches(nt, PRESETS["tool-retry-failure-near"]) == []  # > 30 hops apart


# --- validation: malformed patterns fail loudly, never silently or with a KeyError ---


@pytest.mark.parametrize("bad_ref", [1, 2])  # self (==idx 1) and forward/out-of-range
def test_forward_or_self_back_reference_raises(bad_ref):
    # same_name_as must point to a STRICTLY earlier predicate; self and forward refs raise.
    pattern = PathPattern((StepPredicate(kind=StepKind.TOOL), StepPredicate(same_name_as=bad_ref)))
    with pytest.raises(ValueError, match="strictly earlier"):
        find_matches(_retry_trace(), pattern)


def test_valid_back_reference_to_earlier_predicate_is_accepted():
    # The mirror of the above: same_name_as=0 on predicate 1 is the legal, marquee case.
    pattern = PathPattern((StepPredicate(kind=StepKind.TOOL), StepPredicate(same_name_as=0)))
    find_matches(_retry_trace(), pattern)  # must not raise


def test_gap_lower_bound_below_one_rejected_at_construction():
    with pytest.raises(ValueError, match="lower bound"):
        StepPredicate(gap=(0, 5))


def test_gap_upper_below_lower_rejected_at_construction():
    with pytest.raises(ValueError, match="below lower bound"):
        StepPredicate(gap=(5, 2))


def test_negative_back_reference_rejected_at_construction():
    with pytest.raises(ValueError, match="non-negative"):
        StepPredicate(same_name_as=-1)


def test_unbounded_gap_is_constructible_even_though_it_will_not_compile():
    # The pure-Python matcher (system of record) accepts unbounded gaps; only the compiler refuses.
    p = StepPredicate(kind=StepKind.TOOL, gap=(2, None))
    assert p.gap == (2, None)


def test_unbounded_marquee_is_not_quadratic_on_tool_heavy_deep_linear_trace():
    # Perf regression for the confirmed O(n²) finding: an all-TOOL same-name deep-linear chain
    # (every step matches predicate 0, only the last errors) is the worst case for a forward
    # walk-from-every-start. The endpoint-anchored fast path must keep it ~linear. We assert a
    # generous wall-clock bound (not a micro-benchmark) so it fails loudly if the quadratic
    # behavior ever returns, without being flaky on a slow CI box.
    import time

    n = 6000
    specs = [(i, "search", StepKind.TOOL, OK) for i in range(n)]
    specs[-1] = (n - 1, "search", StepKind.TOOL, ERR)
    nt = _custom("Q", specs, [(i, i - 1) for i in range(1, n)])

    t0 = time.perf_counter()
    matches = find_matches(nt, PRESETS["tool-repeat-failure-heuristic"])
    elapsed = time.perf_counter() - t0
    # Every earlier 'search' tool ≥2 causal hops back pairs with the single failing one. The
    # immediate predecessor (distance 1) is excluded by the gap's lo=2 — so n-2, not n-1.
    assert len(matches) == n - 2
    assert matches[0] == ["Q0", f"Q{n - 1}"]
    assert [f"Q{n - 2}", f"Q{n - 1}"] not in matches  # the adjacent pair is NOT a retry
    assert elapsed < 2.0, f"unbounded marquee took {elapsed:.1f}s on n={n} — quadratic regression?"


def test_ignored_first_predicate_gap_still_uses_unbounded_fast_path(monkeypatch):
    # A first-predicate gap has no predecessor and is contractually ignored. It therefore must
    # not route an otherwise optimizable two-step unbounded pattern through the quadratic
    # general matcher.
    nt = _retry_trace()
    pattern = PathPattern(
        (
            StepPredicate(kind=StepKind.TOOL, gap=(1, None)),
            StepPredicate(
                kind=StepKind.TOOL,
                status=ERR,
                same_name_as=0,
                gap=(2, None),
            ),
        )
    )

    def fail_forward(*args, **kwargs):
        raise AssertionError("ignored first-predicate gap disabled the unbounded fast path")

    monkeypatch.setattr("tracegraph.analysis.patterns._iter_forward", fail_forward)
    assert find_matches(nt, pattern) == [["R2", "R4"]]


@pytest.mark.parametrize("seed", range(12))
def test_fast_path_equals_forward_reference_on_random_dags(seed):
    # The endpoint-anchored fast path must return EXACTLY what the general forward matcher
    # (the semantic reference) returns — same matches, same order — on arbitrary DAGs with
    # diamonds, multiple endpoints, varied names, and varied gap lower bounds. This is the
    # guard that the optimization never diverges from the definition.
    import random

    from tracegraph.analysis.patterns import _find_matches_forward, build_index

    rng = random.Random(seed)
    n = rng.randint(2, 14)
    names = ["x", "y", None]
    specs = []
    for i in range(n):
        kind = rng.choice([StepKind.TOOL, StepKind.CHAIN])
        status = ERR if rng.random() < 0.4 else OK
        specs.append((i, rng.choice(names), kind, status))
    # random DAG edges: each step caused by 0..2 strictly-earlier steps (cause.seq < effect.seq)
    edges = []
    for i in range(1, n):
        for cand in rng.sample(range(i), k=min(i, rng.randint(1, 2))):
            edges.append((i, cand))
    nt = _custom(f"RND{seed}", specs, edges)

    lo = rng.randint(1, 4)
    pattern = PathPattern(
        (
            StepPredicate(kind=StepKind.TOOL),
            StepPredicate(kind=StepKind.TOOL, status=ERR, same_name_as=0, gap=(lo, None)),
        )
    )
    # find_matches() dispatches to the fast path; compare against the forward reference directly.
    assert find_matches(nt, pattern) == _find_matches_forward(build_index(nt), pattern)


@pytest.mark.parametrize("seed", range(40))
def test_fast_path_name_eligibility_equals_forward_reference(seed):
    # The fast path skips endpoints with no eligible candidate and bounds each backward walk by
    # the earliest eligible candidate's seq. Pin that against the forward reference across
    # mostly-distinct names, repeated names, nameless steps, diamonds, varying gap lower bounds,
    # a status-agnostic or failing first predicate, and with or without the back-reference.
    import random

    from tracegraph.analysis.patterns import _find_matches_forward, build_index

    rng = random.Random(seed)
    n = rng.randint(2, 24)
    pool = rng.choice([
        [f"a{i}" for i in range(30)],  # almost always distinct
        ["x", "y"],  # heavily repeated
        ["x", "y", "z", None, None],  # repeated plus nameless
        [None],  # all nameless
    ])
    specs = [
        (i, rng.choice(pool), rng.choice([StepKind.AGENT, StepKind.TOOL]),
         ERR if rng.random() < 0.6 else OK)
        for i in range(n)
    ]
    # Each step caused by 0..3 strictly-earlier steps, so diamonds and parallel branches occur.
    edges = [
        (i, cand)
        for i in range(1, n)
        for cand in rng.sample(range(i), k=min(i, rng.randint(0, 3)))
    ]
    nt = _custom(f"ELG{seed}", specs, edges)

    lo = rng.randint(1, 5)
    first = StepPredicate(kind=StepKind.AGENT, status=rng.choice([ERR, None]))
    for same_name_as in (0, None):
        pattern = PathPattern(
            (first, StepPredicate(kind=StepKind.AGENT, status=ERR, same_name_as=same_name_as,
                                  gap=(lo, None)))
        )
        assert find_matches(nt, pattern) == _find_matches_forward(build_index(nt), pattern)


def test_repeated_agent_failure_pairs_only_same_named_ancestors():
    # agent "x" fails on one branch and again on a parallel one (not a causal descendant), and
    # "x" also fails twice on the same branch with distinct-named failures between. Only the
    # same-branch pair matches; the earliest "x" anchors the seq window but is not an ancestor.
    A, E = StepKind.AGENT, ERR
    nt = _custom(
        "W",
        [
            (0, "root", StepKind.CHAIN, OK),
            (1, "x", A, E),  # branch 1
            (2, "x", A, E),  # branch 2 starts here
            (3, "p", A, E),
            (4, None, A, E),
            (5, "x", A, E),
        ],
        [(1, 0), (2, 0), (3, 2), (4, 3), (5, 4)],
    )
    assert find_matches(nt, PRESETS["repeated-agent-failure"]) == [["W2", "W5"]]


@pytest.mark.parametrize("lo, expected", [(2, [["D1", "D6"]]), (4, [["D1", "D6"]]), (5, [])])
def test_unbounded_gap_uses_the_longest_path_through_an_unequal_diamond(lo, expected):
    # "x" causes a short branch (D2 -> e, one hop) with the LOWER seq and a long one
    # (D3 -> D4 -> D5 -> e) with the higher seq, so the longest x -> e path is 4 hops while the
    # last-relaxed branch gives 2. The gap lower bound must be checked against the longest one.
    A, E = StepKind.AGENT, ERR
    nt = _custom(
        "D",
        [
            (0, "root", StepKind.CHAIN, OK),
            (1, "x", A, E),
            (2, None, StepKind.CHAIN, OK),
            (3, None, StepKind.CHAIN, OK),
            (4, None, StepKind.CHAIN, OK),
            (5, None, StepKind.CHAIN, OK),
            (6, "x", A, E),
        ],
        [(1, 0), (2, 1), (3, 1), (4, 3), (5, 4), (6, 5), (6, 2)],
    )
    pattern = PathPattern(
        (
            StepPredicate(kind=A, status=E),
            StepPredicate(kind=A, status=E, same_name_as=0, gap=(lo, None)),
        )
    )
    from tracegraph.analysis.patterns import _find_matches_forward, build_index

    assert _find_matches_forward(build_index(nt), pattern) == expected
    assert find_matches(nt, pattern) == expected


def test_str_renders_gap_and_back_reference_readably():
    s = str(PRESETS["tool-retry-failure"])
    assert "{kind=TOOL}" in s
    assert "name^=retry:" in s
    assert "name=#0" in s  # the back-reference to predicate 0
    heuristic = str(PRESETS["tool-repeat-failure-heuristic"])
    assert "→[gap 2..]→" in heuristic
    near = str(PRESETS["tool-retry-failure-near"])
    assert f"→[gap 2..{MAX_GAP}]→" in near


def _oracle_matches(nt, pattern):
    """Brute-force reference: every tuple of steps, kept when each consecutive pair is joined by
    a causal path of an allowed length. Shares no traversal or dedup code with the matchers."""
    import itertools

    steps = nt.steps_by_id()
    ids = list(steps)
    effects: dict[str, set[str]] = {sid: set() for sid in ids}
    for e in nt.edges_of(EdgeType.CAUSED_BY):
        effects[e.dst].add(e.src)
    # lengths[u][v]: every length of a causal path u -> ... -> v (a DAG, so finite).
    lengths: dict[str, dict[str, set[int]]] = {}
    for u in sorted(ids, key=lambda sid: steps[sid].seq, reverse=True):
        out: dict[str, set[int]] = {}
        for v in effects[u]:
            out.setdefault(v, set()).add(1)
            for w, ls in lengths[v].items():
                out.setdefault(w, set()).update(n + 1 for n in ls)
        lengths[u] = out

    def joined(u, v, pred):
        ls = lengths[u].get(v, set())
        if pred.gap is None:
            return 1 in ls
        lo, hi = pred.gap
        return any(n >= lo and (hi is None or n <= hi) for n in ls)

    def names_ok(row):
        for i, pred in enumerate(pattern.steps):
            if pred.same_name_as is not None:
                ref, own = steps[row[pred.same_name_as]].name, steps[row[i]].name
                if ref is None or own is None or ref != own:
                    return False
        return True

    rows = [
        list(row)
        for row in itertools.product(ids, repeat=len(pattern.steps))
        if all(p.matches(steps[s]) for p, s in zip(pattern.steps, row, strict=True))
        and all(joined(row[i - 1], row[i], pattern.steps[i]) for i in range(1, len(row)))
        and names_ok(row)
    ]
    return sorted(rows, key=lambda row: tuple((steps[sid].seq, sid) for sid in row))


def _random_pattern(rng):
    preds = []
    for i in range(rng.randint(1, 4)):
        gap = None
        if i and rng.random() < 0.6:
            lo = rng.randint(1, 3)
            gap = (lo, rng.choice([None, lo, lo + 1, lo + 3]))
        preds.append(StepPredicate(
            kind=rng.choice([None, None, StepKind.TOOL, StepKind.CHAIN]),
            status=rng.choice([None, None, None, ERR]),
            same_name_as=rng.choice([None, *range(i)]) if i and rng.random() < 0.4 else None,
            gap=gap,
        ))
    return PathPattern(tuple(preds))


def _random_dag(rng, tid, n):
    specs = [
        (i, rng.choice(["x", "y", None]), rng.choice([StepKind.TOOL, StepKind.CHAIN]),
         ERR if rng.random() < 0.4 else OK)
        for i in range(n)
    ]
    # Each step caused by 1..3 strictly-earlier steps: diamonds, parallel branches, and
    # endpoints reachable at several distances.
    edges = [
        (i, cand) for i in range(1, n) for cand in rng.sample(range(i), k=min(i, rng.randint(1, 3)))
    ]
    return _custom(tid, specs, edges)


@pytest.mark.parametrize("seed", range(600))
def test_find_matches_equals_brute_force_oracle(seed):
    # Arbitrary 1-4 predicate patterns (strict steps, bounded and unbounded gaps, consecutive
    # gaps, gaps before strict steps, back-references to any earlier column) on random DAGs.
    import random

    rng = random.Random(seed)
    nt = _random_dag(rng, f"OR{seed}", rng.randint(2, 11))
    pattern = _random_pattern(rng)
    assert find_matches(nt, pattern) == _oracle_matches(nt, pattern), str(pattern)


def test_find_matches_dedups_a_duplicated_edge_on_an_unvalidated_trace():
    # find_matches does not validate its input, so a caller can hand it a doubled CAUSED_BY
    # edge (InMemoryStore.upsert_edges accepts one). The match is still reported once.
    nt = _custom("DUP", [(0, "a", StepKind.TOOL, OK), (1, "b", StepKind.TOOL, ERR)], [(1, 0)])
    doubled = nt.model_copy(update={"edges": [*nt.edges, *nt.edges_of(EdgeType.CAUSED_BY)]})
    strict = PathPattern((StepPredicate(), StepPredicate()))
    gap = PathPattern((StepPredicate(), StepPredicate(gap=(1, 2))))
    assert find_matches(doubled, strict) == [["DUP0", "DUP1"]]
    assert find_matches(doubled, gap) == [["DUP0", "DUP1"]]


_P = StepPredicate
_RECURSION_SHAPES = {
    "gap-then-strict": PathPattern((_P(), _P(gap=(2, 3)), _P(same_name_as=0))),
    "two-unbounded-gaps": PathPattern((_P(), _P(gap=(1, None)), _P(gap=(2, None), same_name_as=0))),
    "bounded-then-unbounded": PathPattern((_P(), _P(gap=(1, 2), same_name_as=0), _P(gap=(1, None)))),
    "strict-then-gap-backref-1": PathPattern((_P(), _P(), _P(gap=(1, 4), same_name_as=1))),
    "exact-distance": PathPattern((_P(kind=StepKind.TOOL), _P(gap=(3, 3)))),
    "four-mixed": PathPattern((_P(), _P(gap=(1, 2)), _P(), _P(gap=(1, None), same_name_as=1))),
}


@pytest.mark.parametrize("shape", sorted(_RECURSION_SHAPES))
@pytest.mark.parametrize("seed", range(15))
def test_recursion_shapes_equal_brute_force_oracle_on_dense_dags(shape, seed):
    # Shapes no preset has, on DAGs dense enough that endpoints are reachable at distances
    # below, inside and above each gap's bounds.
    import random

    nt = _random_dag(random.Random(seed), f"SH{seed}", 9)
    pattern = _RECURSION_SHAPES[shape]
    expected = _oracle_matches(nt, pattern)
    assert find_matches(nt, pattern) == expected


def _long_patterns(k):
    head, s = _P(name="h"), _P(name="s")
    return {
        "strict": PathPattern((head, *[s] * (k - 1))),
        "gap": PathPattern((head, *[_P(name="s", gap=(1, 1))] * (k - 1))),
        "back-reference": PathPattern((head, s, *[_P(same_name_as=1)] * (k - 2))),
    }


@pytest.mark.parametrize("shape", ["strict", "gap", "back-reference"])
def test_a_pattern_longer_than_the_recursion_limit_matches(shape):
    # One predicate per step of a chain longer than the interpreter's recursion limit: the walk
    # over predicates is iterative, so the whole chain is the one match.
    import sys

    from tracegraph.analysis.patterns import iter_matches

    k = max(2000, sys.getrecursionlimit() + 1)
    nt = _custom("K", [(0, "h", StepKind.CHAIN, OK), *[(i, "s", StepKind.CHAIN, OK) for i in range(1, k)]],
                 [(i, i - 1) for i in range(1, k)])
    pattern = _long_patterns(k)[shape]
    chain = [f"K{i}" for i in range(k)]
    assert find_matches(nt, pattern) == [chain]
    assert list(iter_matches(nt, pattern)) == [chain]


def _recursive_reference(steps, children, preds, node_id, idx, acc, bound):
    """The recursive matcher the iterative one replaced, kept to pin its yield order."""
    step = steps[node_id]
    pred = preds[idx]
    if not pred.matches(step):
        return
    if pred.same_name_as is not None:
        ref = bound[pred.same_name_as]
        if ref is None or step.name is None or step.name != ref:
            return
    acc2 = acc + [node_id]
    if idx + 1 == len(preds):
        yield acc2
        return
    bound2 = {**bound, idx: step.name}
    nxt = preds[idx + 1]
    if nxt.gap is None:
        for child in dict.fromkeys(children.get(node_id, [])):
            yield from _recursive_reference(steps, children, preds, child, idx + 1, acc2, bound2)
        return
    lo, hi = nxt.gap
    frontier = deque((c, 1) for c in children.get(node_id, []))
    visited, advanced = set(), set()
    while frontier:
        cur, dist = frontier.popleft()
        if (cur, dist) in visited:
            continue
        visited.add((cur, dist))
        if dist >= lo and (hi is None or dist <= hi) and cur not in advanced:
            advanced.add(cur)
            yield from _recursive_reference(steps, children, preds, cur, idx + 1, acc2, bound2)
        if hi is None or dist < hi:
            for c in children.get(cur, []):
                frontier.append((c, dist + 1))


@pytest.mark.parametrize("seed", range(300))
def test_forward_matcher_yields_in_the_recursive_matchers_order(seed):
    # The oracle tests compare sorted results; this pins the unsorted order iter_matches yields.
    import random

    from tracegraph.analysis.patterns import _iter_forward, build_index

    rng = random.Random(seed)
    nt = _random_dag(rng, f"ORD{seed}", rng.randint(2, 12))
    pattern = _random_pattern(rng)
    steps, children = index = build_index(nt)
    expected = [
        path
        for sid in steps
        for path in _recursive_reference(steps, children, pattern.steps, sid, 0, [], {})
    ]
    assert list(_iter_forward(index, pattern)) == expected, str(pattern)


def test_a_back_reference_compares_the_name_the_step_had_when_it_matched():
    # Steps are mutable. A caller renaming a matched step while consuming iter_matches does not
    # change the matches still to come, which compare against the name bound at match time.
    from tracegraph.analysis.patterns import build_index, iter_matches

    nt = _custom("SN", [(s, "x", StepKind.CHAIN, OK) for s in "rabc"], [("a", "r"), ("b", "a"), ("c", "a")])
    index = build_index(nt)
    pattern = PathPattern((_P(name="x"), _P(), _P(same_name_as=0)))
    matches = iter_matches(nt, pattern, index=index)
    assert next(matches) == ["SNr", "SNa", "SNb"]
    index[0]["SNr"].name = "y"
    assert list(matches) == [["SNr", "SNa", "SNc"]]


def test_iter_matches_reads_only_what_the_first_match_needs():
    # A gap's BFS is suspended while later predicates are tried, so the first match of a
    # three-predicate pattern on a long chain reads the children of two steps, not the chain.
    from tracegraph.analysis.patterns import build_index, iter_matches

    class Recorded(dict):
        def get(self, key, default=None):
            read.append(key)
            return super().get(key, default)

    read: list[str] = []
    nt = _custom("LZ", [(0, "h", StepKind.CHAIN, OK), *[(i, "s", StepKind.CHAIN, OK) for i in range(1, 200)]],
                 [(i, i - 1) for i in range(1, 200)])
    steps, children = build_index(nt)
    pattern = PathPattern((_P(name="h"), _P(gap=(1, None)), _P(gap=(1, None))))
    matches = iter_matches(nt, pattern, index=(steps, Recorded(children)))
    assert next(matches) == ["LZ0", "LZ1", "LZ2"]
    assert read == ["LZ0", "LZ1"]
    matches.close()


def _prefix_sizes(total):
    return sorted({0, 1, 2, max(total - 1, 0), total, total + 1}) + [None]


@pytest.mark.parametrize("seed", range(150))
def test_first_matches_is_a_prefix_of_find_matches_with_the_exact_total(seed):
    # first_matches keeps at most n paths but must return exactly find_matches()[:n] and the
    # full count, for every n including 0 (where nothing is kept but everything is counted).
    import random

    from tracegraph.analysis.patterns import build_index, first_matches, iter_matches

    rng = random.Random(seed)
    nt = _random_dag(rng, f"PF{seed}", rng.randint(2, 11))
    for pattern in [_random_pattern(rng), *PRESETS.values()]:
        expected = find_matches(nt, pattern)
        index = build_index(nt)
        for n in _prefix_sizes(len(expected)):
            got = first_matches(iter_matches(nt, pattern, index=index), index[0], n)
            assert got == (expected[:n], len(expected)), (str(pattern), n)


def test_first_matches_orders_equal_seq_steps_by_step_id():
    # Steps sharing a seq are ordered by step_id in every column, as find_matches sorts them.
    from tracegraph.analysis.patterns import build_index, first_matches, iter_matches

    steps = [
        Step(step_id=sid, trace_id="EQ", seq=seq, name="t", kind=StepKind.TOOL, status=ERR)
        for sid, seq in [("r", 0), ("b", 1), ("a", 1), ("d", 2), ("c", 2)]
    ]
    edges = [
        Edge(type=EdgeType.CAUSED_BY, src=src, dst=dst)
        for src, dst in [("b", "r"), ("a", "r"), ("d", "b"), ("c", "b"), ("d", "a"), ("c", "a")]
    ]
    nt = normalize(RawTrace(trace=Trace(trace_id="EQ", source_kind="x"), steps=steps,
                            causal_edges=edges))
    pattern = PathPattern((StepPredicate(), StepPredicate(gap=(1, None))))
    expected = [["r", "a"], ["r", "b"], ["r", "c"], ["r", "d"], ["a", "c"], ["a", "d"],
                ["b", "c"], ["b", "d"]]
    assert find_matches(nt, pattern) == expected
    index = build_index(nt)
    assert first_matches(iter_matches(nt, pattern, index=index), index[0], 3) == (expected[:3], 8)


def _all_failing_chain(n):
    return _custom("MEM", [(i, "x", StepKind.AGENT, ERR) for i in range(n)],
                   [(i, i - 1) for i in range(1, n)])


def _retry_fan(w):
    """w tools -> one retry:x step -> w failing tools: w² matches from 2w+1 steps."""
    return _custom(
        "FAN",
        [*[(f"a{i:04d}", "x", StepKind.TOOL, OK) for i in range(w)],
         ("r", "retry:x", StepKind.CHAIN, OK),
         *[(f"b{i:04d}", "x", StepKind.TOOL, ERR) for i in range(w)]],
        [*[("r", f"a{i:04d}") for i in range(w)], *[(f"b{i:04d}", "r") for i in range(w)]],
    )


@pytest.mark.perf
@pytest.mark.parametrize("nt, preset, first, total", [
    (_all_failing_chain(1000), "repeated-agent-failure", ["MEM0", "MEM1"], 1000 * 999 // 2),
    (_retry_fan(500), "tool-retry-failure", ["FANa0000", "FANr", "FANb0000"], 500 * 500),
    (_retry_fan(500), "tool-retry-failure-near", ["FANa0000", "FANb0000"], 500 * 500),
], ids=["two-step-unbounded", "forward-strict", "forward-bounded-gap"])
def test_first_matches_retains_only_the_kept_paths(nt, preset, first, total):
    # Every shape here has a quadratic number of matches. Keeping one must not hold the rest:
    # the list-then-slice path this replaced peaked at 61-125 MiB on these traces.
    import tracemalloc

    from tracegraph.analysis.patterns import build_index, first_matches, iter_matches

    index = build_index(nt)
    tracemalloc.start()
    try:
        kept, count = first_matches(iter_matches(nt, PRESETS[preset], index=index), index[0], 1)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert kept == [first] and count == total
    assert peak < 20 * 2**20, f"peak {peak / 2**20:.0f} MiB while keeping one match"


def test_has_match_agrees_with_the_paths_the_matcher_lists():
    rng = random.Random(230)
    kinds, statuses = list(StepKind)[:3], [StepStatus.OK, StepStatus.ERROR]
    seen = set()
    for _ in range(300):
        n = rng.randint(2, 9)
        nt = normalize(RawTrace(
            trace=Trace(trace_id="t", source_kind="x"),
            steps=[Step(step_id=f"s{i}", trace_id="t", seq=i, name=rng.choice("ab"), kind=rng.choice(kinds),
                        status=rng.choice(statuses)) for i in range(n)],
            causal_edges=[Edge(type=EdgeType.CAUSED_BY, src=f"s{j}", dst=f"s{i}")
                          for j in range(n) for i in range(j) if rng.random() < 0.25],
        ))
        for gap in (None, (1, 2), (1, None), (2, None), (3, None)):
            for back_reference in (None, 0):
                pattern = PathPattern((
                    StepPredicate(kind=kinds[0]),
                    StepPredicate(status=StepStatus.ERROR, gap=gap, same_name_as=back_reference),
                ))
                found = has_match(nt, pattern, index=build_index(nt))
                assert found == bool(find_matches(nt, pattern))
                seen.add(found)
    assert seen == {True, False}
