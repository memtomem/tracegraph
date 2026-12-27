"""``tracegraph`` command line for checkpoint, Phoenix, and OTLP causal analysis.

LangGraph checkpoint ingestion is a super-step view; Phoenix/OTLP ingestion is span-level.
Every source is normalized into the same raw causal DAG plus derived structural tree.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time
import traceback
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any

import typer
from pydantic import ValidationError
from rich.console import Console
from rich.markup import escape
from rich.tree import Tree

from tracegraph import artifact
from tracegraph._atomic_write import write_text_atomic
from tracegraph.input_validation import json_lines, loads as load_json
from tracegraph.analysis import PRESETS
from tracegraph.analysis import check as regression_check
from tracegraph.analysis.check import _could_be_hidden
from tracegraph.analysis.diagnose import (
    HEURISTIC_PARENT_FIDELITY_WARNING,
    MISSING_PARENT_FIDELITY_WARNING,
    AnalysisReport,
    FailureFinding,
)
from tracegraph.analysis.diagnose import (
    _step_omitting_codes,
    has_heuristic_edges,
    has_missing_parents,
    omitted_step_warning,
)
from tracegraph.analysis.diagnose import analyze as build_analysis
from tracegraph.analysis.diagnose import save_atomic as save_analysis_report
from tracegraph.analysis import motifs
from tracegraph.analysis import Match
from tracegraph.analysis.patterns import build_index, first_matches, iter_matches, match_for
from tracegraph.analysis import diff as tree_diff
from tracegraph.analysis import explain as explain_chain
from tracegraph import __version__
from tracegraph.analysis import default_label, structure_only
from tracegraph.model import (
    EdgeOrigin,
    EdgeType,
    NormalizedTrace,
    RawTrace,
    StepKind,
    StepSource,
    StepStatus,
)
from tracegraph.normalize import incoming_edges_by_step, normalize, validate_normalized
from tracegraph.review_candidates import build_report as build_candidate_report
from tracegraph.review_candidates import is_review_exportable
from tracegraph.review_candidates import save_atomic as save_candidate_report
from tracegraph.store import InMemoryStore

app = typer.Typer(
    help="Causal-graph analysis of LangGraph, Phoenix, and OpenInference traces.",
    no_args_is_help=True,
    add_completion=False,
)
phoenix_app = typer.Typer(
    help="Read-only Phoenix CLI integration for body-free diagnosis.",
    no_args_is_help=True,
)
app.add_typer(phoenix_app, name="phoenix")


def _version_callback(value: bool) -> None:
    if value:
        # Printed bare: this is the one output a release script parses, and a prefix would
        # make every consumer strip it.
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def _root(
    version: bool = typer.Option(
        None,
        "--version",
        "-V",
        help="Print the installed version and exit.",
        callback=_version_callback,
        is_eager=True,
    ),
) -> None:
    """Causal-graph analysis of LangGraph, Phoenix, and OpenInference traces."""


# Producer strings (names, errors, ids) are printed throughout; escape() keeps Rich markup out
# of them and emoji=False keeps a literal ":ok:" from printing as an emoji the artifact and the
# JSON reports do not hold. No text the CLI itself prints relies on emoji codes.
console = Console(emoji=False)
err_console = Console(stderr=True, emoji=False)  # diagnostics (warnings) — keep them off result stdout

#: Per-file ceiling for artifact loads. An artifact is a body-free trace (hundreds of
#: steps, a few MB at most); anything this large is not one, and parsing it would pin
#: multiples of its size in memory. Override with TRACEGRAPH_MAX_ARTIFACT_BYTES
#: (0 disables the check) if real artifacts ever approach it.
_DEFAULT_MAX_ARTIFACT_BYTES = 256 * 1024 * 1024


def _max_artifact_bytes() -> int:
    raw = os.environ.get("TRACEGRAPH_MAX_ARTIFACT_BYTES")
    if raw is None:
        return _DEFAULT_MAX_ARTIFACT_BYTES
    try:
        value = int(raw)
    except ValueError:
        raise typer.BadParameter(
            f"TRACEGRAPH_MAX_ARTIFACT_BYTES must be an integer, got {raw!r}"
        ) from None
    if value < 0:
        raise typer.BadParameter("TRACEGRAPH_MAX_ARTIFACT_BYTES must be >= 0")
    if value > 2**63 - 2:
        # Sanity bound: nothing on disk approaches this, and byte counts beyond it stop
        # being meaningful sizes. The chunked reader never passes the limit to read().
        raise typer.BadParameter(
            f"TRACEGRAPH_MAX_ARTIFACT_BYTES is too large (maximum {2**63 - 2})"
        )
    return value

_PX_MIN_VERSION = (1, 0, 4)
_PX_SCAN_LIMIT = 20
_PX_TIMEOUT_SECONDS = 60
_PX_POLL_SECONDS = 0.05
_PX_VERSION_RE = re.compile(r"(?<!\d)(\d+)\.(\d+)\.(\d+)(?!\d)")


class QueryBackend(str, Enum):
    MEMORY = "memory"
    LADYBUG = "ladybug"


class _PxError(RuntimeError):
    """An actionable, body-free failure at the external Phoenix CLI boundary."""


# Exceptions that mean "this file isn't a usable tracegraph artifact" (bad path, non-JSON,
# wrong schema_version, or a structurally-invalid trace) — as opposed to a bug inside
# tracegraph. We translate these into clean CLI errors instead of dumping a raw traceback.
# ``json.JSONDecodeError``, ``UnicodeDecodeError`` and pydantic's ``ValidationError`` are all
# ``ValueError`` subclasses, as are the schema_version and canonical-form checks; ``OSError``
# covers missing / unreadable / is-a-directory paths. Anything else (e.g. a ``TypeError``)
# is a real bug and propagates unchanged.
#
# Trade-off: validate_normalized()'s canonical re-derivation also raises a bare ``ValueError``,
# so a non-canonical artifact is treated as bad input. That is correct for the common case (a
# corrupt or hand-edited file) and — in the rare case it surfaces a normalize() regression —
# the original message is preserved verbatim (see _load_reason) rather than masked.
_LOAD_ERRORS = (OSError, ValueError)


def _load_error(path: Path | str, exc: Exception) -> typer.BadParameter:
    return typer.BadParameter(f"cannot load artifact {path}: {_load_reason(exc)}")


def _load_reason(exc: Exception) -> str:
    """A short, single-line reason for a load failure — no traceback, no stack."""
    if isinstance(exc, FileNotFoundError):
        return "file not found"
    if isinstance(exc, IsADirectoryError):
        return "is a directory, not a file"
    if isinstance(exc, PermissionError):
        return "permission denied"
    if isinstance(exc, UnicodeDecodeError):
        return "not UTF-8 text (is this a binary file?)"
    if isinstance(exc, json.JSONDecodeError):
        return "not valid JSON"
    if isinstance(exc, ValidationError):
        return "does not match the artifact schema"
    # schema_version mismatch and validate_normalized failures carry a useful message.
    msg = str(exc).strip()
    return msg.splitlines()[0] if msg else exc.__class__.__name__


#: Chunk size for bounded artifact reads. Fixed-size chunks with a cumulative cap —
#: never ``read(limit + 1)``, which pre-allocates the whole buffer and fails outright
#: (MemoryError/OverflowError) for a large configured limit even on a tiny file.
_READ_CHUNK_BYTES = 8 * 1024 * 1024


def _read_artifact_bytes(path: Path) -> bytearray:
    """Read a whole artifact file, enforcing the byte ceiling on the actual reads.

    Bounded chunked reads from one open descriptor — not a ``stat()`` pre-check — so a
    file that grows (or lies about its size, e.g. a FIFO) between check and read can
    never pull more than ``limit + 1`` bytes into memory: each read requests at most
    the remaining allowance, and one byte past the limit is enough to reject. The
    result accumulates into a single ``bytearray`` (no final full-size join copy).
    This is the single file-load boundary every CLI path goes through.
    """
    with open(path, "rb") as handle:
        return _read_bounded(handle)


def _read_bounded(handle: Any) -> bytearray:
    """Bounded chunked reads from an open binary handle (a file or stdin)."""
    limit = _max_artifact_bytes()
    buf = bytearray()
    while True:
        want = (
            min(_READ_CHUNK_BYTES, limit + 1 - len(buf))
            if limit
            else _READ_CHUNK_BYTES
        )
        chunk = handle.read(want)
        if not chunk:
            break
        buf += chunk
        if limit and len(buf) > limit:
            raise ValueError(
                f"artifact exceeds the {limit}-byte limit "
                "(set TRACEGRAPH_MAX_ARTIFACT_BYTES to raise it, 0 to disable)"
            )
    return buf


def _load_validated(path: Path) -> NormalizedTrace:
    """Load an artifact and validate both edge layers. Propagates the underlying load error."""
    nt = artifact.loads(_read_artifact_bytes(path).decode("utf-8"))
    validate_normalized(nt)
    return nt


def _read_source(source: str) -> str:
    """Read a file or stdin (``-``) through the same byte ceiling."""
    if source == "-":
        return _read_bounded(typer.get_binary_stream("stdin")).decode("utf-8")
    return _read_artifact_bytes(Path(source)).decode("utf-8")


@dataclass(frozen=True)
class _AnalysisInput:
    trace: NormalizedTrace
    #: "artifact", "otlp" or "phoenix": which reader produced ``trace``.
    source: str


_OTLP_KEYS = ("resourceSpans", "resource_spans")
_PHOENIX_ROOT_KEYS = ("traces", "data")
_SHAPES_HELP = (
    "expected a tracegraph artifact (schema_version), an OTLP span export (resourceSpans), "
    "or a Phoenix CLI trace export (spans/traces/data)"
)


def _families(record: Any, *, root: bool) -> set[str]:
    """Which readers' top-level keys one JSON value carries: "otlp", "phoenix", "artifact".

    Only routing is decided here; whether a record is *valid* for its reader is the adapter's
    call, so the direct path accepts and rejects exactly what the explicit ingest commands do.
    Phoenix's ``traces``/``data`` envelopes count only at a document root, where the adapter
    accepts them.
    """
    if not isinstance(record, dict):
        return set()
    found = set()
    if "schema_version" in record:
        found.add("artifact")
    if any(key in record for key in _OTLP_KEYS):
        found.add("otlp")
    phoenix_keys = ("spans", *_PHOENIX_ROOT_KEYS) if root else ("spans",)
    if any(isinstance(record.get(key), list) for key in phoenix_keys):
        found.add("phoenix")
        for key in _PHOENIX_ROOT_KEYS if root else ():
            if isinstance(record.get(key), list):
                nested = set().union(*(_families(item, root=False) for item in record[key]))
                found |= {"nested-artifact" if k == "artifact" else k for k in nested} - {"phoenix"}
    return found


def _route(records: list[Any], *, root: bool, container: str | None) -> str:
    """The one reader for these records, or a ValueError whose advice is always executable."""
    found = set().union(*(_families(item, root=root) for item in records)) if records else set()
    if "nested-artifact" in found or ("artifact" in found and container is not None):
        raise ValueError(
            "unsupported shape; a tracegraph artifact (schema_version) must be the whole "
            "document, not a record inside a list, JSON Lines, or a Phoenix envelope"
        )
    if {"otlp", "phoenix"} <= found:
        how = (
            "extract the records of one format into their own file and read it with "
            "ingest-otlp (OTLP) or ingest-phoenix (Phoenix)"
            if container is not None or any(
                isinstance(records[0].get(k), list) for k in _PHOENIX_ROOT_KEYS)
            else "ingest-otlp reads it as OTLP and ingest-phoenix reads it as Phoenix"
        )
        raise ValueError(
            "ambiguous input: carries both OTLP (resourceSpans) and Phoenix (spans/traces/data) "
            f"records; {how}"
        )
    for kind in ("otlp", "phoenix"):
        if kind in found:
            return kind
    raise ValueError(f"unsupported shape; {_SHAPES_HELP}")


def _parse_analysis_text(text: str, *, strict: bool = False) -> tuple[str, Any]:
    """Identify an artifact, OTLP export (JSON or Collector JSONL) or Phoenix export by shape.

    Routing is decided before any adapter runs, so no payload is ever tried as one format
    and then guessed as another. Returns the kind and the parsed payload (a list of line
    documents for JSONL).
    """
    try:
        payload = load_json(text, strict=strict)
    except json.JSONDecodeError:
        # The Collector file exporter writes one TracesData object per line; nothing else
        # has a line format. A line that is not JSON re-raises as "not valid JSON".
        documents = [load_json(line, strict=strict) for line in json_lines(text)]
        if _route(documents, root=True, container="JSON Lines") != "otlp":
            raise ValueError(
                "unsupported shape; JSON Lines input is read as an OTLP span export only; "
                + _SHAPES_HELP
            ) from None
        return "otlp", documents
    if isinstance(payload, dict) and "schema_version" in payload:
        return "artifact", payload
    if isinstance(payload, list):
        return _route(payload, root=False, container="list"), payload
    return _route([payload], root=True, container=None), payload


def _discover_traces(adapter: Any, *, what: str) -> list[str]:
    ids = adapter.discover()
    if not ids:
        raise ValueError(f"{what} holds no traces: it contains no spans with a trace id")
    return ids


def _select_trace(
    adapter: Any, trace_id: str | None, *, what: str, advice: str = "pass --trace"
) -> str:
    if trace_id is not None:
        return trace_id
    ids = _discover_traces(adapter, what=what)
    if len(ids) != 1:
        raise ValueError(f"{what} holds {len(ids)} traces; {advice}. Found: {', '.join(ids)}")
    return ids[0]


def _require_selected_trace(
    nt: NormalizedTrace, source: str, trace_id: str | None, option: str
) -> None:
    """An artifact holds exactly one trace, so a selector on it must name that trace."""
    if trace_id is not None and trace_id != nt.trace.trace_id:
        raise typer.BadParameter(
            f"{source} holds trace {nt.trace.trace_id!r}, not {trace_id!r}", param_hint=option
        )


def _load_analysis_source(
    source: str,
    trace_id: str | None = None,
    *,
    option: str = "--trace",
    allow_missing_parents: bool = False,
) -> NormalizedTrace:
    return _load_analysis_input(
        source, trace_id, option=option, allow_missing_parents=allow_missing_parents
    ).trace


def _load_analysis_input(
    source: str,
    trace_id: str | None = None,
    *,
    strict_json: bool = False,
    option: str = "--trace",
    allow_missing_parents: bool = False,
) -> _AnalysisInput:
    """Strictly identify a tracegraph artifact, OTLP span export or Phoenix CLI trace export.

    ``trace_id`` picks one trace out of an export. An artifact holds exactly one trace, so a
    selector there must name it; ``option`` is the flag blamed when it does not.
    ``allow_missing_parents`` reaches an OTLP export only: an artifact already records how it
    was read, and a Phoenix export is refused as before.
    """
    try:
        kind, payload = _parse_analysis_text(_read_source(source), strict=strict_json)
        if kind == "artifact":
            nt = artifact.from_obj(payload)
        elif kind == "otlp":
            from tracegraph.adapters import OTLPSpanAdapter

            # Defaults identical to ingest-otlp: links are causes, error text is kept in the
            # normalized trace, UNSET reads as ok. Reports still apply safe-v1.
            adapter = OTLPSpanAdapter.from_documents(
                payload if isinstance(payload, list) else [payload],
                allow_missing_parents=allow_missing_parents,
            )
            nt = _normalize_read(adapter.ingest(_select_trace(adapter, trace_id, what="OTLP export")))
        else:
            from tracegraph.adapters import PhoenixExportAdapter

            phoenix = PhoenixExportAdapter(payload)
            nt = _normalize_read(
                phoenix.ingest(_select_trace(phoenix, trace_id, what="Phoenix export"))
            )
        validate_normalized(nt)
    except (*_LOAD_ERRORS, KeyError) as exc:
        raise typer.BadParameter(f"cannot load analysis input {source}: {_load_reason(exc)}") from exc
    if kind == "artifact":
        _require_selected_trace(nt, source, trace_id, option)
    return _AnalysisInput(nt, kind)


class _PxOutputTooLarge(Exception):
    """``px`` wrote more to stdout than ``TRACEGRAPH_MAX_ARTIFACT_BYTES`` allows."""


def _px_exec(command: list[str], *, timeout: float) -> bytes:
    """Run ``px`` and return its stdout, held to the artifact byte ceiling.

    Stdout goes to an anonymous temporary file rather than a pipe, and one thread polls both the
    child and the file's size: overflow, then the deadline, then exit are checked in that order
    with nothing to race, and a descendant that inherits stdout cannot hold a pipe open. The
    cost is disk instead of memory, up to about one poll interval past the limit. ``px`` is
    trusted like any executable the user installed: it is stopped and reaped, but processes it
    starts are not contained, and one still writing after ``px`` exits keeps the unlinked file
    growing until it stops. The capture is the file up to its size once ``px``'s exit has been
    observed. Stderr is
    discarded, as it was never shown. Raises what ``subprocess.run(check=True, timeout=...)``
    raised, plus :class:`_PxOutputTooLarge`; the child is killed and reaped on every early exit.
    """
    limit = _max_artifact_bytes()
    with tempfile.TemporaryFile() as out:
        proc = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL
        )
        try:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    returncode = proc.wait(
                        timeout=max(0.0, min(_PX_POLL_SECONDS, deadline - time.monotonic()))
                    )
                    break
                except subprocess.TimeoutExpired:
                    pass
                if limit and os.fstat(out.fileno()).st_size > limit:
                    raise _PxOutputTooLarge
                if time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired(command, timeout)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        # The same order holds when the exit was observed only after the deadline.
        size = os.fstat(out.fileno()).st_size
        if limit and size > limit:
            raise _PxOutputTooLarge
        if time.monotonic() > deadline:
            raise subprocess.TimeoutExpired(command, timeout)
        if returncode != 0:
            raise subprocess.CalledProcessError(returncode, command)
        return _read_px_output(out, size)


def _read_px_output(out: Any, size: int) -> bytes:
    """The first ``size`` bytes of the captured stdout, ``size`` sampled after ``px`` exited.

    A process ``px`` left behind shares the file's offset. Rewinding it would let a write landing
    between the rewind and the read overwrite the capture, so on POSIX the bytes are read by
    position (``os.pread``) and the offset is never moved. Elsewhere the file is rewound, which
    leaves that race open.
    """
    if hasattr(os, "pread"):
        buf = bytearray()
        while len(buf) < size:
            chunk = os.pread(out.fileno(), min(_READ_CHUNK_BYTES, size - len(buf)), len(buf))
            if not chunk:
                break
            buf += chunk
        return bytes(buf)
    out.seek(0)
    return out.read(size)


def _px_run(command: list[str], *, action: str, timeout: int = _PX_TIMEOUT_SECONDS) -> str:
    """Run one read-only ``px`` command without echoing its potentially-sensitive output."""
    try:
        stdout = _px_exec(command, timeout=timeout)
    except FileNotFoundError as exc:
        raise _PxError(
            "Phoenix CLI `px` was not found; install/configure @arizeai/phoenix-cli first"
        ) from exc
    except OSError as exc:
        # The OS's own text for the errno, never str(exc): an OSError's message is caller-supplied.
        detail = os.strerror(exc.errno) if isinstance(exc.errno, int) else type(exc).__name__
        hint = (
            "; check that `px` on PATH is an executable file"
            if exc.errno in (errno.EACCES, errno.ENOEXEC) else ""
        )
        raise _PxError(f"Phoenix CLI `px` failed with an OS error ({detail}){hint}") from exc
    except subprocess.TimeoutExpired as exc:
        raise _PxError(f"{action} timed out after {timeout} seconds") from exc
    except subprocess.CalledProcessError as exc:
        raise _PxError(
            f"{action} failed with exit {exc.returncode}; verify Phoenix endpoint, authentication, "
            "and project configuration"
        ) from exc
    except _PxOutputTooLarge as exc:
        raise _PxError(
            f"{action} output exceeded the {_max_artifact_bytes()}-byte limit; raise "
            "TRACEGRAPH_MAX_ARTIFACT_BYTES, or set it to 0 to disable the limit"
        ) from exc
    try:
        return stdout.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _PxError(f"{action} returned output that is not UTF-8 text") from exc


def _px_floor() -> str:
    return ".".join(map(str, _PX_MIN_VERSION))


def _px_version() -> str:
    text = _px_run(["px", "--version"], action="px version check", timeout=10).strip()
    match = _PX_VERSION_RE.search(text)
    if match is None:
        raise _PxError(f"could not determine the Phoenix CLI version; install px >= {_px_floor()}")
    parsed = tuple(int(part) for part in match.groups())
    if parsed < _PX_MIN_VERSION:
        raise _PxError(
            f"Phoenix CLI {match.group(0)} is too old; install px >= {_px_floor()} with "
            "`npm install -g @arizeai/phoenix-cli@latest`"
        )
    return match.group(0)


def _px_json(command: list[str], *, action: str) -> Any:
    text = _px_run(command, action=action)
    try:
        return load_json(text)
    except ValueError as exc:
        raise _PxError(f"{action} returned invalid JSON") from exc


def _px_project_args(project: str | None) -> list[str]:
    return ["--project", project] if project else []


def _px_read_command(*args: str, project: str | None = None) -> list[str]:
    """A read-only ``px`` command that prints machine-readable JSON and no progress UI."""
    return ["px", *args, "--format", "raw", "--no-progress", *_px_project_args(project)]


def _normalize_read(raw: RawTrace) -> NormalizedTrace:
    """Normalize adapter output, printing its read disclosures to stderr first.

    They describe evidence this read could not interpret, not the run, so they belong next to
    the command that read it rather than in the artifact, which records the run itself.
    """
    for warning in raw.ingest_warnings:
        err_console.print(f"[yellow]warning:[/] {escape(warning)}")
    return normalize(raw)


def _px_normalize(payload: Any, trace_id: str) -> NormalizedTrace:
    try:
        from tracegraph.adapters import PhoenixExportAdapter

        adapter = PhoenixExportAdapter(payload)
        nt = _normalize_read(adapter.ingest(trace_id))
        validate_normalized(nt)
        return nt
    except (ValueError, KeyError) as exc:
        raise _PxError(
            f"px returned an unsupported or incomplete trace export: {_load_reason(exc)}"
        ) from exc


def _px_trace(trace_id: str, *, project: str | None = None) -> NormalizedTrace:
    """Read one annotated trace through ``px`` without persisting its raw body."""
    command = _px_read_command("trace", "get", trace_id, "--include-annotations", project=project)
    payload = _px_json(command, action="px trace get")
    return _px_normalize(payload, trace_id)


def _px_latest_trace(*, project: str | None = None) -> tuple[NormalizedTrace, bool, int]:
    """Select the newest error, or the newest trace when the scan contains no error."""
    command = _px_read_command(
        "trace", "list", "--limit", str(_PX_SCAN_LIMIT), "--include-annotations", project=project
    )
    payload = _px_json(command, action="px trace list")
    if not isinstance(payload, list):
        raise _PxError("px trace list returned an unsupported response; expected a JSON array")
    if not payload:
        raise _PxError("the configured Phoenix project has no traces")

    try:
        from tracegraph.adapters import PhoenixExportAdapter

        adapter = PhoenixExportAdapter(payload)
        ids = adapter.discover()
    except ValueError as exc:
        raise _PxError(
            f"px returned an unsupported or incomplete trace list: {_load_reason(exc)}"
        ) from exc

    statuses: list[str] = []
    for trace in payload:
        # px derives this aggregate from child span statuses (scripts/
        # verify_phoenix_cli_contract.py checks that against the pinned version). The
        # report below independently normalizes those spans, so selection and diagnosis
        # deliberately remain separate checks rather than treating the aggregate as evidence.
        status = trace.get("status")
        if status not in {"OK", "ERROR"}:
            raise _PxError(
                "px trace list returned a trace without the required OK/ERROR status"
            )
        statuses.append(status)

    # The pinned CLI contract test verifies that trace list emits newest-first order.
    error_index = next(
        (
            index for index, status in enumerate(statuses) if status == "ERROR"
        ),
        None,
    )
    selected_index = error_index if error_index is not None else 0
    selected_id = ids[selected_index]
    nt = _px_normalize(payload[selected_index], selected_id)
    return nt, error_index is not None, len(payload)


def _argument_text(value: str) -> str:
    # JSON quoting makes controls visible; nonprinting Unicode (including bidi controls)
    # also uses escapes. Identifiers remain identifiers, not anonymized aliases.
    return json.dumps(value, ensure_ascii=not value.isprintable())


def _print_evidence(text: str) -> None:
    """Keep evidence identifiers and paths literal and copyable, even on narrow terminals."""
    console.print(text, markup=False, highlight=False, emoji=False, soft_wrap=True)


def _show_investigation_command(args: list[str]) -> None:
    if any(not arg.isprintable() for arg in args):
        console.print(
            "  Nonprinting argument: no copyable shell command. Use these escaped argv values:",
            markup=False,
        )
        _print_evidence("  " + json.dumps(args, ensure_ascii=True))
        return
    _print_evidence("  " + shlex.join(args))


_DESCRIPTOR_ALIAS = re.compile(r"^/(dev/(fd/|std(in|out|err)$)|proc/[^/]+(/task/[^/]+)?/fd/)")


def _is_descriptor_alias(source: str) -> bool:
    """Whether ``source`` names a file descriptor of this process rather than a file.

    ``/dev/stdin``, ``/dev/fd/N`` and ``/proc/<pid>/fd/N`` pass ``is_file()`` when the
    descriptor is a regular file, yet another process opening the same path gets its own
    descriptor, so a copied command would not read this input. ``realpath`` cannot tell:
    on Linux ``/proc/self/fd/0`` resolves straight through to the redirected file, and on
    macOS ``/dev/fd/0`` reports a virtual inode unrelated to ``fstat(0)``. So test the
    spelling the loader opens (``Path`` drops ``.`` and trailing slashes, and a directory
    descriptor such as ``/proc/self/fd/N/trace.json`` is an alias too), then resolve the
    directory with ``realpath`` (a symlinked directory into ``/dev/fd`` shows that spelling,
    and ``..`` applies after the link it follows, not before) and follow the final
    component's symlink chain one hop at a time. Hops are bounded like the kernel's limit;
    a loop or a dangling link stops the walk and is left to ``is_file``. Known gap: a symlink
    to a directory descriptor (``link -> /proc/self/fd/N``, then ``link/trace.json``) resolves
    past the alias; closing it means re-implementing realpath's component walk with a hook.
    """
    path = os.path.join(os.getcwd(), source)
    for _ in range(40):
        path = str(Path(path))
        if _DESCRIPTOR_ALIAS.match("/" + path.lstrip("/")):
            return True
        path = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
        if _DESCRIPTOR_ALIAS.match(path):
            return True
        try:
            target = os.readlink(path)
        except OSError:
            return False
        path = os.path.join(os.path.dirname(path), target)
    return False

def _failure_entries(nt: NormalizedTrace, report: AnalysisReport) -> list[list[FailureFinding]]:
    """The primary failures as the terminal lists them: one per entry, except that a failed
    Claude Code interaction joins the entry of the one failed request directly inside it.

    Claude Code marks the interaction failed when a request ends it, so one failure is two
    primary findings. Containment does not prove that, so the pair is display only: the report
    keeps both, and an interaction stays on its own when it recorded a message or holds another
    failed request, or when more than containment leads to the request. A message left out by
    ``--redact-errors`` counts as none. Steps are matched by name and kind, so OpenInference
    spans that carry the same ones are joined too. Phoenix input never is: it does not carry
    Claude Code's convention and never keeps a message.
    """
    if nt.trace.source_kind == "phoenix_cli":
        return [[finding] for finding in report.primary_failures]
    steps = nt.steps_by_id()
    causes = incoming_edges_by_step(nt.edges_of(EdgeType.CAUSED_BY))
    primary = {finding.step.step_id: finding for finding in report.primary_failures}
    failed_inside: dict[str, list[str]] = {}  # interaction -> the failed requests in it
    for step in nt.steps:
        if (step.kind, step.name, step.status) != (
            StepKind.LLM, "claude_code.llm_request", StepStatus.ERROR
        ):
            continue
        for edge in causes.get(step.step_id, []):
            if edge.origin is not EdgeOrigin.SPAN_LINK:  # a link does not put it inside
                failed_inside.setdefault(edge.dst, []).append(step.step_id)

    enclosing: dict[str, str] = {}  # request -> interaction
    for outer_id, requests in failed_inside.items():
        outer, request = steps[outer_id], requests[0]
        if (
            (outer.kind, outer.name) == (StepKind.AGENT, "claude_code.interaction")
            and "error_msg" in outer.unknown_fields
            and len(requests) == 1
            and [edge.origin for edge in causes[request]] == [EdgeOrigin.SPAN_PARENT_FALLBACK]
            and outer_id in primary
        ):
            enclosing[request] = outer_id
    joined = set(enclosing.values())
    return [
        [finding, primary[enclosing[step_id]]] if step_id in enclosing else [finding]
        for step_id, finding in primary.items()
        if step_id not in joined
    ]


def _render_next_steps(
    report: AnalysisReport,
    entries: list[list[FailureFinding]],
    *,
    limit: int,
    source: str | None = None,
    source_kind: str | None = None,
    saved_artifact: Path | None = None,
    json_out: Path | None = None,
    project: str | None = None,
    allow_missing_parents: bool = False,
) -> None:
    """Called only after requested writes succeed; never saves or executes guidance.

    ``allow_missing_parents``: the trace was read from an OTLP export only because that option
    was given, so the ingest command shown needs it too.
    """
    if json_out is not None:
        _print_evidence("\nSaved JSON report: " + _argument_text(str(json_out)))
    shown = entries[:limit]
    if not shown:
        return
    console.print("\n[bold]Next investigation steps[/]")
    console.print(
        "  IDs identify evidence, not anonymous data. explain may display raw names/errors; "
        "review before sharing. Recorded predecessors do not prove exception propagation."
    )
    if json_out is None and len(entries) > limit:
        console.print("  No JSON report saved. Request --json-out with a chosen report path.")

    is_artifact = source_kind == "artifact"
    # Checking a named pipe's type does not open or read it again.
    replay = source is not None and (
        source == "-" or not Path(source).is_file() or _is_descriptor_alias(source)
    )
    target = str(saved_artifact) if saved_artifact is not None else (
        source if is_artifact and not replay else None
    )
    if target is None:
        target = "CHOOSE_NEW_ARTIFACT_PATH"
        console.print(
            "  Template only: replace CHOOSE_NEW_ARTIFACT_PATH with a new, unused path. "
            "No artifact was saved by this diagnosis."
        )
        if source is None:
            args = ["tracegraph", "phoenix", "diagnose"]
            if project is not None:
                args.append("--project=" + project)
            args.extend(["--save-artifact=" + target, "--", report.trace_id])
            console.print("  Re-fetch the selected trace explicitly; its upstream data may have changed. "
                          "If re-fetch changed the trace, diagnose it again before explaining.")
            _show_investigation_command(args)
        elif is_artifact:
            console.print(
                "  Replay the original artifact stream into your chosen file first; "
                "this consumed stream cannot be recovered by tracegraph."
            )
        else:
            ingest, label = (
                ("ingest-otlp", "OTLP") if source_kind == "otlp" else ("ingest-phoenix", "Phoenix")
            )
            if replay:
                console.print(f"  Replay the original {label} export on stdin for this ingest command.")
            _show_investigation_command([
                "tracegraph", ingest, "--file=" + ("-" if replay else source),
                "--trace=" + report.trace_id, "--out=" + target,
                *(["--allow-missing-parents"] if allow_missing_parents else []),
            ])
        console.print("  After saving, use the step IDs below.")
    for entry in shown:
        for finding in entry:
            _show_investigation_command([
                "tracegraph", "explain", "--", target, finding.step.step_id,
            ])


def _render_analysis(
    report: AnalysisReport, entries: list[list[FailureFinding]], *, limit: int
) -> None:
    status_style = "red" if report.status == StepStatus.ERROR.value else "green"
    console.print(
        f"[bold {status_style}]{escape(report.trace_id)}[/]  "
        f"{report.step_count} steps · {report.error_count} error"
    )

    console.print("\n[bold]What failed — candidates to investigate[/]")
    if not entries:
        console.print("  [green]No error step found.[/]")
    for finding, *enclosing in entries[:limit]:
        step = finding.step
        console.print(f"  [red]✗[/] {escape(step.name or step.kind)} ({step.kind}, step {step.seq})")
        _print_evidence(f"    step_id: {_argument_text(step.step_id)}")
        shown = {item.step_id: item.name or item.kind for item in finding.causal_steps}
        shown[step.step_id] = step.name or step.kind
        for edge in finding.causal_edges:
            origin = f" [{edge.origin}]" if edge.origin else ""
            console.print(
                f"    {escape(shown.get(edge.cause, edge.cause))} → "
                f"{escape(shown.get(edge.effect, edge.effect))}[dim]{escape(origin)}[/]"
            )
        for outer in enclosing:
            console.print(
                "    enclosing step is also marked failed: "
                f"{escape(outer.step.name or outer.step.kind)} "
                f"({outer.step.kind}, step {outer.step.seq})"
            )
            _print_evidence(f"    step_id: {_argument_text(outer.step.step_id)}")
    remaining = len(entries) - limit
    if remaining > 0:
        console.print(f"  [dim]… {remaining} more failure candidate(s) not shown; "
                      f"use --limit {len(entries)} to show all.[/]")
    if report.propagated_failures:
        names = ", ".join(escape(item.name or item.kind) for item in report.propagated_failures)
        console.print(f"  [dim]propagated/context errors: {names}[/]")

    console.print("\n[bold]Repeated behavior[/]")
    if report.patterns:
        for pattern in report.patterns:
            labels = " → ".join(escape(label or "(unnamed)") for label in pattern.labels)
            console.print(f"  • {pattern.pattern_id}@v{pattern.pattern_version}: {labels}")
    else:
        console.print("  [dim]No high-signal failure pattern found.[/]")

    metrics = report.metrics
    console.print("\n[bold]Telemetry[/]")
    console.print(
        "  wall="
        + (f"{metrics.wall_duration_ms:g} ms" if metrics.wall_duration_ms is not None else "unavailable")
        + " · tokens="
        + (str(metrics.total_tokens) if metrics.total_tokens is not None else "unavailable")
        + " · cost="
        + (
            f"{metrics.total_cost} {metrics.cost_currency or ''}".rstrip()
            if metrics.total_cost is not None
            else "unavailable"
        )
    )
    for evaluation in metrics.evaluations:
        console.print(
            f"  eval {escape(evaluation.name)}: "
            f"label={escape(evaluation.label or 'unavailable')} "
            f"score={evaluation.score if evaluation.score is not None else 'unavailable'}"
        )

    if report.decision_evidence:
        console.print("\n[bold]External decision evidence[/]")
        for item in report.decision_evidence:
            console.print(
                f"  {escape(item.source)} · verdict={escape(item.verdict)} · "
                f"generation={item.graph_generation} · "
                f"artifact={escape(item.artifact_digest)}"
            )

    if report.comparison:
        comparison = report.comparison
        # The map holds every automatic preset, zeros included, unless a step may be missing.
        incomplete = not comparison.pattern_count_deltas
        scope = " (recorded steps only)" if incomplete else ""
        console.print(f"\n[bold]Compared with baseline{scope}[/]")
        topology = "identical" if comparison.topology_identical else "changed"
        console.print(f"  topology: {topology}")
        for change in comparison.behavior_changes:
            console.print(
                f"  • {escape(change.name or change.logical_step_key)}: "
                f"{change.before or 'missing'} → {change.after or 'missing'}"
            )
        deltas = ", ".join(
            f"{key}={value:+}" for key, value in comparison.pattern_count_deltas.items() if value
        )
        if incomplete:
            deltas = "unavailable"
        if deltas:
            console.print(f"  pattern deltas: {deltas}")
        metric_deltas = comparison.metric_deltas
        wall_delta = metric_deltas["wall_duration_ms"]
        token_delta = metric_deltas["total_tokens"]
        cost_delta = metric_deltas["total_cost"]
        wall_text = f"{wall_delta:+g} ms" if wall_delta is not None else "unavailable"
        token_text = f"{token_delta:+d}" if token_delta is not None else "unavailable"
        cost_text = (
            f"{Decimal(str(cost_delta)):+f} {report.metrics.cost_currency}"
            if cost_delta is not None and report.metrics.cost_currency
            else "unavailable"
        )
        console.print(
            f"  telemetry delta: wall={wall_text} · tokens={token_text} · cost={cost_text}"
        )

    console.print("\n[bold]Data fidelity / privacy[/]")
    console.print(
        f"  {report.causal_fidelity} · links_preserved={report.links_preserved} · "
        f"privacy={report.privacy_profile}"
    )
    for warning in report.warnings:
        console.print(f"  [yellow]⚠ {escape(warning)}[/]")


def _is_dir_safe(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _artifact_files(paths: list[Path]) -> list[Path]:
    """Expand files and directories (``*.json``) into artifact paths."""
    files: list[Path] = []
    for path in paths:
        files.extend(sorted(path.glob("*.json")) if _is_dir_safe(path) else [path])
    if not files:
        raise typer.BadParameter("no artifact files found")
    return files


@dataclass(frozen=True)
class _LoadedArtifact:
    path: Path
    trace: NormalizedTrace
    digest: str


def _load_artifact_evidence(path: Path) -> _LoadedArtifact:
    """Load and validate the exact bytes whose digest will identify review evidence."""
    raw = _read_artifact_bytes(path)
    digest = f"sha256:{hashlib.sha256(raw).hexdigest()}"
    nt = artifact.loads(raw.decode("utf-8"))
    del raw  # only the digest and the parsed trace are retained per file
    validate_normalized(nt)
    return _LoadedArtifact(path=path, trace=nt, digest=digest)


def _load(path: Path) -> NormalizedTrace:
    """Load + validate an explicitly-named artifact, mapping failures to clean CLI errors."""
    try:
        return _load_validated(path)
    except _LOAD_ERRORS as exc:
        raise _load_error(path, exc) from exc


def _warn_skipped(skipped: list[tuple[Path, str]]) -> None:
    """Emit the stderr warning for directory-discovered files that weren't valid artifacts."""
    if not skipped:
        return
    # escape() the dynamic names/reasons so a filename containing Rich markup (e.g.
    # "weird[x].json") renders literally instead of being mis-parsed as style tags.
    detail = ", ".join(f"{f.name} ({why})" for f, why in skipped)
    err_console.print(
        f"[yellow]⚠ skipped {len(skipped)} non-artifact file(s): {escape(detail)}[/]"
    )


def _resolves_to(path: Path, target: Path | None, reached: set[tuple[int, int]]) -> bool:
    """Whether ``path`` is ``target``.

    ``reached`` holds the :func:`_file_identities` of ``target``, asked for once per scan. When it
    is empty they are asked for again, since one failed lookup must not last for the whole scan.
    """
    if target is None:
        return False
    if (reached or _file_identities(target)) & _file_identities(path):
        return True
    try:
        return _resolved(path) == target or (
            path.exists() and target.exists() and path.samefile(target)
        )
    except (OSError, RuntimeError):
        return False


def _beside_out(path: Path, out: Path) -> bool:
    """Whether ``path``, already known to be the ``--out`` file, is that file's own entry.

    True when it resolves to ``out`` or into ``out``'s real directory. Only directories are
    compared, never names, so a spelling alias on a case- or normalization-insensitive
    filesystem counts as ``out`` itself. The cost is that a hardlink under another name in
    ``out``'s directory counts too. When the directories cannot be compared, this answers
    True, so every miss leaves the file out silently as before rather than warning. So does
    a file with a single name (link count 1): whatever path reached it, such as a descriptor
    alias (``/dev/fd/N``) or a bind mount, it cannot be ``out`` under another name.
    """
    try:
        real, fd = _resolved(path), _descriptor(path)
        reached = _opened_descriptor(path) or (os.stat(path) if fd is None else _fd_stat(fd))
        if real == out or reached.st_nlink < 2:
            return True
        here, there = os.stat(real.parent), os.stat(out.parent)
    except (OSError, RuntimeError, ValueError):
        return True
    return (here.st_dev, here.st_ino) == (there.st_dev, there.st_ino)


def _warn_linked(linked: list[Path]) -> None:
    """Emit the stderr warning for directory files left out as ``--out`` under another name."""
    if not linked:
        return
    detail = ", ".join(f.name for f in linked)
    err_console.print(
        f"[yellow]⚠ left out {len(linked)} file(s) that are the --out file under another "
        f"name (a hardlink): {escape(detail)}[/]"
    )


def _discover_artifacts(
    paths: list[Path], *, exclude: Path | None = None
) -> tuple[list[tuple[Path, bool]], list[Path]]:
    """Expand files and directories into ``(path, explicitly_named)`` in load order.

    A directory file that is the ``exclude`` (``--out``) file is left out. When it is that
    file under another name in another directory (a hardlink), it is also returned in the
    second list and named in a warning, which is printed even if discovery then fails.
    """
    discovered: list[tuple[Path, bool]] = []
    linked: list[Path] = []
    try:
        excluded = _resolved(exclude) if exclude is not None else None
        reached = _file_identities(excluded) if excluded is not None else set()
    except (OSError, RuntimeError) as exc:
        raise typer.BadParameter(f"cannot resolve a path: {_load_reason(exc)}") from exc
    try:
        for p in paths:
            if _is_dir_safe(p):
                for f in sorted(p.glob("*.json")):
                    if not _resolves_to(f, excluded, reached):
                        discovered.append((f, False))
                    elif excluded is not None and not _beside_out(f, excluded):
                        linked.append(f)
            else:
                if _resolves_to(p, excluded, reached):
                    raise typer.BadParameter("--out must not overwrite an input artifact")
                discovered.append((p, True))
    finally:
        _warn_linked(linked)
    if not discovered:
        raise typer.BadParameter("no artifact files found")
    return discovered, linked


def _no_valid_artifacts(skipped: list[tuple[Path, str]]) -> typer.BadParameter:
    return typer.BadParameter(
        f"no valid artifacts found ({len(skipped)} discovered file(s) were not "
        "tracegraph artifacts)"
    )


def _strict_refused(skipped: list[tuple[Path, str]]) -> typer.BadParameter:
    return typer.BadParameter(
        f"--strict: {len(skipped)} discovered file(s) could not be loaded as tracegraph "
        "artifacts (listed above); fix or remove them, or drop --strict to skip them"
    )


def _strict_refused_linked(linked: list[Path]) -> typer.BadParameter:
    return typer.BadParameter(
        f"--strict: {len(linked)} discovered file(s) are the --out file under another name "
        "(listed above); choose another --out, or drop --strict to leave them out"
    )


def _duplicate_trace_id(tid: str, first: Path, again: Path) -> typer.BadParameter:
    return typer.BadParameter(
        f"duplicate trace_id {tid!r}: {first} and {again}. Each artifact "
        "must carry a unique trace_id — rename or deduplicate before querying."
    )


def _load_many_evidence(
    paths: list[Path], *, exclude: Path | None = None, strict: bool = False
) -> list[_LoadedArtifact]:
    """Expand files and directories (``*.json``) into a list of validated traces.

    Directory expansion is **lenient** and **non-recursive** (top-level ``*.json`` only,
    not subdirectories): a directory of artifacts may legitimately also hold unrelated JSON
    (configs, exports), so a globbed ``*.json`` that isn't a valid artifact is skipped (with
    a warning) rather than crashing the whole query. An **explicitly named** file is
    **strict**: if the user points directly at a file, a load failure is a clean, fatal
    error — they meant that file. With ``strict``, a skipped directory file is an error too,
    raised after the skip warning, so a corrupt artifact cannot silently drop out of a batch.

    Rejects duplicate ``trace_id`` across the loaded set. The portable artifact is a system
    of record keyed by ``trace_id``, so two files claiming the same id are ambiguous — and
    ``query --explain`` looks up the originating trace by id when rendering an ancestor
    chain, so silently keeping the last-loaded copy would attach matches from one artifact
    to a different artifact's causal graph.
    """
    discovered, linked = _discover_artifacts(paths, exclude=exclude)
    loaded: list[_LoadedArtifact] = []
    skipped: list[tuple[Path, str]] = []
    for f, explicit in discovered:
        if explicit:
            try:
                loaded.append(_load_artifact_evidence(f))
            except _LOAD_ERRORS as exc:
                # Flush what we've already skipped before aborting, so strays discovered
                # earlier in the argument list aren't silently dropped by the fatal error.
                _warn_skipped(skipped)
                raise _load_error(f, exc) from exc
            continue
        try:
            loaded.append(_load_artifact_evidence(f))
        except _LOAD_ERRORS as exc:
            skipped.append((f, _load_reason(exc)))

    _warn_skipped(skipped)
    if strict and skipped:
        raise _strict_refused(skipped)
    if strict and linked:
        raise _strict_refused_linked(linked)
    if not loaded:
        raise _no_valid_artifacts(skipped)

    seen: dict[str, Path] = {}
    for item in loaded:
        tid = item.trace.trace.trace_id
        if tid in seen:
            raise _duplicate_trace_id(tid, seen[tid], item.path)
        seen[tid] = item.path
    return loaded


def _store_cls(backend: QueryBackend) -> type[Any]:
    if backend is QueryBackend.MEMORY:
        return InMemoryStore
    try:
        from tracegraph.store.ladybug import LadybugStore
    except ModuleNotFoundError as exc:
        if exc.name != "ladybug":
            raise
        raise typer.BadParameter(
            "--backend ladybug requires the optional agent-tracegraph[cypher] dependency"
        ) from exc
    return LadybugStore


def _store_from_artifact(path: Path, backend: QueryBackend) -> Any:
    # _store_cls may raise its own clean BadParameter (missing ladybug) — keep it outside the
    # try so we only translate *load* failures, not backend-selection ones.
    cls = _store_cls(backend)
    try:
        # Bounded read through the common boundary rather than cls.load_artifact(path),
        # which would re-open the file without the size ceiling.
        nt = artifact.loads(_read_artifact_bytes(path).decode("utf-8"))
        return cls.from_trace(nt)
    except _LOAD_ERRORS as exc:
        raise _load_error(path, exc) from exc


def _store_from_trace(nt: NormalizedTrace, backend: QueryBackend) -> Any:
    cls = _store_cls(backend)
    try:
        return cls.from_trace(nt)
    except _LOAD_ERRORS as exc:
        # A trace another backend accepts can still exceed this one (e.g. INT64 seq).
        raise typer.BadParameter(
            f"cannot load trace {nt.trace.trace_id} into the {backend.value} backend: "
            f"{_load_reason(exc)}"
        ) from exc


def _close_store(store: Any) -> None:
    """Release a backend store's resources (no-op for backends without close())."""
    close = getattr(store, "close", None)
    if close is not None:
        close()


def _close_stores(stores: dict[str, Any]) -> None:
    """Close every store, even when one close raises; re-raise the first failure."""
    first: BaseException | None = None
    for store in stores.values():
        try:
            _close_store(store)
        except BaseException as exc:  # noqa: BLE001 - must keep closing the rest
            if first is None:
                first = exc
    stores.clear()
    if first is not None:
        raise first


def _search_with_backend(
    traces: list[NormalizedTrace],
    pattern,
    backend: QueryBackend,
) -> list[Match]:
    """Match a pattern across traces.

    Never returns a live store: each backend store is opened, queried, and closed
    within this call (including on exceptions), so a directory sweep holds at most
    one open backend DB at a time. A caller that needs stores afterwards (``query
    --explain``) rebuilds them lazily for just the traces it renders."""
    matches: list[Match] = []
    fell_back = False
    for nt in traces:
        found, _, trace_fell_back = _match_trace(nt, pattern, backend)
        matches.extend(found)
        fell_back = fell_back or trace_fell_back
    if fell_back:
        _note_fallback()
    return matches


def _match_trace(
    nt: NormalizedTrace, pattern, backend: QueryBackend, *, room: int | None = None
) -> tuple[list[Match], int, bool]:
    """One trace's first ``room`` matches (all when ``None``), how many it has in total, and
    whether the backend fell back to Python.

    A backend store is opened and closed within the call, including on exceptions, and the
    matches are labelled while it is still open."""
    tid = nt.trace.trace_id
    if backend is QueryBackend.MEMORY:
        index = build_index(nt)
        paths, total = first_matches(iter_matches(nt, pattern, index=index), index[0], room)
        return [match_for(tid, index[0], path) for path in paths], total, False
    store = _store_from_trace(nt, backend)
    try:
        steps = nt.steps_by_id()
        paths, total = store.first_matches(pattern, room)
        found = [match_for(tid, steps, path) for path in paths]
        return found, total, getattr(store, "fell_back_to_python", False)
    finally:
        _close_store(store)


def _note_fallback() -> None:
    # Honesty signal (off result stdout): the ladybug accelerator did not run this pattern as
    # Cypher and ran the pure-Python matcher instead. Results are identical — this just tells
    # the user the accelerator deferred. Only reached with the ladybug backend, so it imports.
    from tracegraph.store.ladybug import MAX_NATIVE_PREDICATES

    err_console.print(
        "[dim]⚠ LadybugDB does not run patterns with a gap or more than "
        f"{MAX_NATIVE_PREDICATES} predicates; ran the pure-Python matcher over the raw "
        "causal graph — the results are the same.[/]"
    )


@dataclass
class _QueryPass:
    n_traces: int = 0
    total: int = 0
    #: Traces whose "no match" may be wrong. Counted by ``query`` only while nothing has matched.
    may_hide: int = 0
    matches: list[Match] = field(default_factory=list)
    traces: dict[str, NormalizedTrace] = field(default_factory=dict)  # what --explain renders
    # Scan state, read once every file has been loaded.
    skipped: list[tuple[Path, str]] = field(default_factory=list)
    seen: dict[str, Path] = field(default_factory=dict)
    duplicate: tuple[str, Path, Path] | None = None
    failure: Exception | None = None
    fell_back: bool = False


def _query_pass(
    paths: list[Path],
    pattern,
    backend: QueryBackend,
    *,
    limit: int | None,
    keep_traces: bool,
    strict: bool = False,
) -> _QueryPass:
    """Load, validate and match one artifact at a time, keeping only what ``query`` prints.

    Equivalent to ``_load_many_evidence`` followed by ``_search_with_backend`` and slicing to
    ``limit``, without holding every trace and every match: each file is handled by
    :func:`_query_file`, whose trace is released when it returns unless ``keep_traces`` is set
    and one of its matches is kept, and only the first ``limit`` paths become :class:`Match`
    objects (the total still counts them all; a labelling fault past the limit, which would be
    an internal bug, is therefore not raised). The two-phase error order is preserved: every
    file is loaded and validated even after matching fails, and a matching failure is raised
    only after the load, "no valid artifacts" and duplicate trace_id errors would have been.
    ``MemoryError`` and interrupts propagate at once, after flushing the skip warnings
    collected so far.
    """
    discovered, _ = _discover_artifacts(paths)
    scan = _QueryPass()
    try:
        for f, explicit in discovered:
            failed = scan.failure is not None
            _query_file(scan, f, explicit, pattern, backend, limit=limit, keep_traces=keep_traces)
            if not failed and scan.failure is not None:
                _release_frames(scan.failure)
    except BaseException:
        _warn_skipped(scan.skipped)
        raise
    _warn_skipped(scan.skipped)
    if strict and scan.skipped:
        raise _strict_refused(scan.skipped)
    if not scan.n_traces:
        raise _no_valid_artifacts(scan.skipped)
    if scan.duplicate is not None:
        raise _duplicate_trace_id(*scan.duplicate)
    if scan.failure is not None:
        raise scan.failure
    if scan.fell_back:
        _note_fallback()
    return scan


def _release_frames(exc: BaseException) -> None:
    """Drop the locals of the finished frames in ``exc``'s traceback chain, keeping the
    exception itself, its chaining and the traceback's line numbers. A deferred matching
    failure would otherwise keep its trace and match list alive while later files load."""
    seen: set[int] = set()
    cur: BaseException | None = exc
    pending = [exc]
    while pending:
        cur = pending.pop()
        if cur is None or id(cur) in seen:
            continue
        seen.add(id(cur))
        traceback.clear_frames(cur.__traceback__)
        pending.extend(e for e in (cur.__context__, cur.__cause__) if e is not None)


def _query_file(
    scan: _QueryPass,
    f: Path,
    explicit: bool,
    pattern,
    backend: QueryBackend,
    *,
    limit: int | None,
    keep_traces: bool,
) -> None:
    try:
        nt = _load_artifact_evidence(f).trace
    except _LOAD_ERRORS as exc:
        if not explicit:
            scan.skipped.append((f, _load_reason(exc)))
            return
        pending, scan.skipped = scan.skipped, []
        _warn_skipped(pending)
        raise _load_error(f, exc) from exc
    scan.n_traces += 1
    tid = nt.trace.trace_id
    if tid in scan.seen:
        scan.duplicate = scan.duplicate or (tid, scan.seen[tid], f)
        return
    scan.seen[tid] = f
    if scan.duplicate is not None or scan.failure is not None:
        return  # an error is already certain; keep validating the rest
    room = None if limit is None else max(limit - len(scan.matches), 0)
    try:
        found, count, fell_back = _match_trace(nt, pattern, backend, room=room)
        if not scan.total and not count and _could_be_hidden(nt, pattern):
            scan.may_hide += 1
    except MemoryError:
        raise
    except Exception as exc:  # noqa: BLE001 - re-raised by _query_pass, in today's order
        scan.failure = exc
        return
    scan.matches.extend(found)
    scan.total += count
    scan.fell_back = scan.fell_back or fell_back
    if keep_traces and found:
        scan.traces[tid] = nt


def _label(step) -> str:
    # escape() both producer-controlled strings. Span names and error text routinely contain
    # square brackets ("tool[0]", "[Errno 2] ..."), which Rich reads as markup: it would strip
    # them from the rendered name, so the operator silently sees a *wrong* name or error
    # rather than a mangled one. Every other render path in this module already escapes.
    base = escape(step.name or step.kind.value)
    suffix = "  ⚠ lossy-projection" if step.projection_lossy else ""
    if step.status is StepStatus.ERROR:
        return f"[bold red]{step.seq}: {base}  ✗ {escape(step.error_msg or 'error')}[/]{suffix}"
    if step.source is StepSource.INTERRUPT:
        # Paused, not finished: green would read as success, which is the misreading the
        # interrupt step exists to prevent.
        return f"[yellow]{step.seq}: {base}  ⏸ interrupted[/]{suffix}"
    if step.source is StepSource.SCHEDULED:
        # Scheduled and unwritten: no outcome at all, so neither green nor the interrupt's
        # yellow, which marks a task that did run up to its pause.
        return f"[dim]{step.seq}: {base}  ◌ scheduled[/]{suffix}"
    return f"[green]{step.seq}: {base}[/]{suffix}"


def _print_missing_steps(nt: NormalizedTrace, *, indent: str = "") -> None:
    """The warnings that a step is, or may be, missing from the trace; nothing without such a gap."""
    if has_missing_parents(nt):
        console.print(f"{indent}[yellow]⚠ {MISSING_PARENT_FIDELITY_WARNING}[/]")
    omitted = omitted_step_warning(nt)
    if omitted:
        console.print(f"{indent}[yellow]⚠ {omitted}[/]")


def _render_tree(nt: NormalizedTrace) -> None:
    children: dict[str, list[str]] = {}
    for e in nt.edges_of(EdgeType.TREE_PARENT):
        children.setdefault(e.dst, []).append(e.src)
    has_parent = {e.src for e in nt.edges_of(EdgeType.TREE_PARENT)}
    steps = nt.steps_by_id()
    # (seq, step_id) — the canonical tie-break used everywhere else. Sorting this *set* by
    # seq alone left equal-seq steps in hash order, so the rendered tree could differ between
    # runs under PYTHONHASHSEED randomization.
    order = sorted(
        children.keys() | {s.step_id for s in nt.steps}, key=lambda i: (steps[i].seq, i)
    )

    def add_subtree(root_node: Tree, rid: str) -> None:
        # Iterative DFS: a recursive walk overflows on deep-linear traces (one super-step
        # per node). Push children in reverse-seq order so they render seq-ascending as they
        # pop, and each child's branch is rendered under its own parent.
        stack: list[tuple[Tree, str]] = [(root_node, rid)]
        while stack:
            rich_parent, nid = stack.pop()
            branch = rich_parent.add(_label(steps[nid]))
            for child in sorted(children.get(nid, []), key=lambda i: (steps[i].seq, i), reverse=True):
                stack.append((branch, child))

    # The header is producer-controlled too: a trace id or source kind containing brackets
    # would raise MarkupError on an otherwise valid artifact, exactly as the step labels did.
    root_tree = Tree(
        f"[bold]{escape(nt.trace.trace_id)}[/] ({escape(nt.trace.source_kind)})"
    )
    for rid in [i for i in order if i not in has_parent]:
        add_subtree(root_tree, rid)
    console.print(root_tree)

    n_err = sum(1 for s in nt.steps if s.status is StepStatus.ERROR)
    n_tool = sum(1 for s in nt.steps if s.kind.value == "TOOL")
    n_lossy = sum(1 for s in nt.steps if s.projection_lossy)
    n_paused = sum(1 for s in nt.steps if s.source is StepSource.INTERRUPT)
    n_scheduled = sum(1 for s in nt.steps if s.source is StepSource.SCHEDULED)
    # Appended only when present, so the summary of every trace without interrupt or
    # scheduled steps stays byte-identical to what earlier releases printed.
    paused = f" · {n_paused} interrupted" if n_paused else ""
    scheduled = f" · {n_scheduled} scheduled" if n_scheduled else ""
    console.print(
        f"\n[dim]{len(nt.steps)} steps · {n_tool} tool · "
        f"{n_err} error · {n_lossy} lossy-projection{paused}{scheduled}[/]"
    )
    # The tree projects CAUSED_BY, so a heuristic parent can place a step whether or not
    # any step is lossy.
    if has_heuristic_edges(nt):
        console.print(f"[yellow]⚠ {HEURISTIC_PARENT_FIDELITY_WARNING}[/]")
    # A step whose cause is missing is drawn like a root.
    _print_missing_steps(nt)


_REDACT_ERRORS = (
    "Leave error messages out of the artifact: a failed step keeps its error status and "
    "lists its message as unknown. "
)
_REDACT_ERRORS_HELP = _REDACT_ERRORS + "Step names are still recorded as given."
#: For spans, whose step name is not always the span name.
_REDACT_SPAN_ERRORS_HELP = _REDACT_ERRORS + (
    "Step names are still recorded: the span name as given, or the tool_name attribute of a "
    "Claude Code tool step."
)
_ALLOW_MISSING_PARENTS_HELP = (
    "Read an OTLP trace in which a span names a parent span that is not in the export, instead "
    "of refusing it: the span is kept without that parent and the trace records that a step is "
    "missing (otlp.missing_span_parent). "
)
#: Printed by `ingest` without --graph: the artifact may not tell a stopped run from a finished one.
_NO_GRAPH_NOTE = (
    "no --graph given, so tasks scheduled at the newest root checkpoint that recorded nothing "
    "(as after the recursion limit, a killed process, or an interrupt_before/interrupt_after "
    "breakpoint) are not listed, and a run stopped that way can read like a finished one; pass "
    "--graph path/to/file.py:attr to list them."
)


@app.command()
def ingest(
    sqlite: Path = typer.Option(..., help="Path to a LangGraph SqliteSaver DB file."),
    thread: str = typer.Option(..., "--thread", "-t", help="thread_id to ingest."),
    out: Path = typer.Option(None, "--out", "-o", help="Artifact path (default <thread>.json)."),
    error_channel: str = typer.Option(
        "error",
        help="State channel that signals a step error. A step is an error where the channel "
             "first holds one; a node writing it again while it is set is disclosed, not "
             "recorded.",
    ),
    graph: str = typer.Option(
        None,
        "--graph",
        help=(
            "Compiled graph that wrote the thread, as path/to/file.py:attr or pkg.module:attr, "
            "to report tasks it schedules but that recorded nothing. Imports and runs that "
            "module, and the graph's state callbacks while reading; never a node."
        ),
    ),
    redact_errors: bool = typer.Option(False, "--redact-errors", help=_REDACT_ERRORS_HELP),
) -> None:
    """Ingest a LangGraph thread's checkpoint history into a portable artifact."""
    from tracegraph.sqlite_snapshot import ingest_snapshot

    target = out or artifact.default_path(thread)
    _distinct_paths([sqlite], [target])
    # Passed only when given, so an ingest without --graph or --redact-errors makes exactly the
    # call it always has.
    extra: dict[str, Any] = {}
    if redact_errors:
        extra["include_error_messages"] = False
    if graph is not None:
        from tracegraph.graph_ref import load_graph

        try:
            extra["graph"] = load_graph(graph)
        except ValueError as exc:
            raise typer.BadParameter(str(exc), param_hint="--graph") from exc
    try:
        nt = _normalize_read(ingest_snapshot(sqlite, thread, error_channel=error_channel, **extra))
        _save_ingested(nt, target, explicit=out is not None)
    except (OSError, ValueError, KeyError) as exc:
        raise typer.BadParameter(f"cannot ingest checkpoint: {_load_reason(exc)}") from exc
    console.print(f"[green]ingested {len(nt.steps)} steps[/] → {escape(str(target))}")
    if graph is None:
        err_console.print(f"[yellow]note:[/] {escape(_NO_GRAPH_NOTE)}")


def _print_diagnostic(text: str) -> None:
    """One stderr line, literal: ids and reasons can hold Rich markup from the producer."""
    err_console.print(text, markup=False, highlight=False, soft_wrap=True)


def _ingest_every_trace(
    adapter: Any, ids: list[str], source: str, out_dir: Path, *, strict: bool
) -> None:
    """Write one artifact per trace of an export, reading all of them before writing any.

    A trace that cannot be read is reported and the others go on. Everything that can refuse
    the whole run (``strict``, two traces sharing a file name, an output that is the input) is
    checked before the first write; only a failing write can stop it half way.
    """
    owners: dict[str, str] = {}
    for tid in ids:
        # Distinct ids can share a name: "AB" and "ab" where case is ignored, or an id spelled
        # like the hashed name of another. Readable or not, neither may touch the other's file.
        first = owners.setdefault(artifact.default_path(tid).name.casefold(), tid)
        if first != tid:
            raise typer.BadParameter(
                f"traces {_argument_text(first)} and {_argument_text(tid)} would share one file "
                "name; nothing was written. Ingest them one at a time with --trace and --out"
            )

    artifacts: list[tuple[Path, str]] = []
    refused: list[tuple[str, str]] = []
    # Keyed by the warning without its leading item count, which differs from trace to trace.
    warned_items: Counter[str] = Counter()
    warned_traces: Counter[str] = Counter()
    for tid in ids:
        try:
            raw = adapter.ingest(tid)
            text = artifact.checked_dumps(normalize(raw))
        except ValueError as exc:  # the id came from the adapter, so a KeyError is a bug
            refused.append((tid, _load_reason(exc)))
            continue
        for warning in raw.ingest_warnings:
            items, _, rest = warning.partition(" ")
            if items.isdecimal():
                warned_items[rest] += int(items)
            else:
                rest = warning
            warned_traces[rest] += 1
        artifacts.append((out_dir / artifact.default_path(tid), text))

    for rest, count in warned_traces.items():
        total = f"{warned_items[rest]} " if rest in warned_items else ""
        _print_diagnostic(f"warning: in {count} trace(s): {total}{rest}")
    if refused:
        _print_diagnostic(f"warning: {len(refused)} of {len(ids)} trace(s) could not be read:")
    for tid, reason in refused:
        name = artifact.default_path(tid).name
        _print_diagnostic(
            f"  {_argument_text(tid)}: {reason}"
            + (f" ({name} is there from before this run)" if os.path.lexists(out_dir / name) else "")
        )
    if not artifacts:
        raise typer.BadParameter("no trace in the export could be read; nothing was written")
    if strict and refused:
        raise typer.BadParameter(
            f"--strict: {len(refused)} trace(s) could not be read (listed above); nothing was "
            "written. Drop --strict to ingest the others"
        )
    try:
        # Before the checks below, so that they see the directory the writes will.
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise typer.BadParameter(
            f"cannot create --out-dir {out_dir}: {_load_reason(exc)}"
        ) from exc
    inputs = [Path(source)] if source != "-" else []
    for target, _ in artifacts:
        # One output per call: outputs are already distinct, and comparing them is quadratic.
        _distinct_paths(inputs, [target], stdin=source == "-")

    replaced = written = 0
    for target, text in artifacts:
        try:
            existed = os.path.lexists(target)
            write_text_atomic(target, text)
        except (OSError, ValueError) as exc:
            raise typer.BadParameter(
                f"cannot save artifact {target}: {_load_reason(exc)} (at least {written} of "
                f"{len(artifacts)} were written)"
            ) from exc
        written += 1
        replaced += existed
    console.print(
        f"[green]ingested {written} of {len(ids)} traces[/] "
        f"({written - replaced} new, {replaced} replaced) → {escape(str(out_dir))}"
    )


@app.command(name="ingest-otlp")
def ingest_otlp(
    file: str = typer.Option(..., "--file", "-f", help="OTLP JSON/JSONL span export (resourceSpans), or '-' for stdin."),
    trace: str = typer.Option(None, "--trace", "-t", help="traceId to ingest (default: the file's only trace)."),
    out: Path = typer.Option(None, "--out", "-o", help="Artifact path (default <traceId>.json)."),
    out_dir: str = typer.Option(
        None,
        "--out-dir",
        metavar="DIRECTORY",
        help="Ingest every trace of the export into this directory, one artifact each, replacing "
        "files of the same name. A trace that cannot be read is reported and left out.",
    ),
    strict: bool = typer.Option(
        False,
        "--strict",
        help="With --out-dir: write nothing and exit 2 when any trace cannot be read.",
    ),
    redact_errors: bool = typer.Option(False, "--redact-errors", help=_REDACT_SPAN_ERRORS_HELP),
    allow_missing_parents: bool = typer.Option(
        False,
        "--allow-missing-parents",
        help=_ALLOW_MISSING_PARENTS_HELP + "A trace that declares graph.node.parent_id is still refused.",
    ),
) -> None:
    """Ingest one trace of an OpenInference/OTLP span export, or all with --out-dir."""
    from tracegraph.adapters import OTLPSpanAdapter

    if out_dir is not None and (trace is not None or out is not None):
        raise typer.BadParameter("--out-dir ingests every trace; it takes neither --trace nor --out")
    if strict and out_dir is None:
        raise typer.BadParameter("--strict needs --out-dir")
    if out_dir is not None:
        # As a Path, "" (an unset shell variable) would be the working directory, whose
        # package.json a trace id could name.
        if not out_dir:
            raise typer.BadParameter("--out-dir is empty; name a directory ('.' for this one)")
    try:
        # Bounded read through the common size-limited boundary (from_file would
        # read_text the whole file with no ceiling). KeyError joins the usual load
        # errors: the adapter raises it for an unknown/missing trace id.
        adapter = OTLPSpanAdapter.from_json(
            _read_source(file),
            include_error_messages=not redact_errors,
            allow_missing_parents=allow_missing_parents,
        )
        if out_dir is not None:
            ids = _discover_traces(adapter, what="file")
        else:
            trace = _select_trace(
                adapter,
                trace,
                what="file",
                advice="pass --trace, or --out-dir to ingest every trace",
            )
            nt = _normalize_read(adapter.ingest(trace))
    except (*_LOAD_ERRORS, KeyError) as exc:
        raise typer.BadParameter(f"cannot ingest OTLP export {file}: {_load_reason(exc)}") from exc
    if out_dir is not None:
        _ingest_every_trace(adapter, ids, file, Path(out_dir), strict=strict)
        return
    target = out or artifact.default_path(trace)
    _distinct_paths([Path(file)] if file != "-" else [], [target], stdin=file == "-")
    _save_ingested(nt, target, explicit=out is not None)
    console.print(f"[green]ingested {len(nt.steps)} spans[/] → {escape(str(target))}")


@app.command(name="ingest-phoenix")
def ingest_phoenix(
    file: str = typer.Option(..., "--file", "-f", help="Phoenix CLI trace JSON or '-' for stdin."),
    trace: str = typer.Option(None, "--trace", "-t", help="traceId (required for multi-trace exports); on an artifact it must be the artifact's own."),
    out: Path = typer.Option(None, "--out", "-o", help="Body-free artifact path."),
) -> None:
    """Ingest one Phoenix CLI trace export into a body-free portable artifact."""
    try:
        payload = load_json(_read_source(file))
        is_artifact = isinstance(payload, dict) and "schema_version" in payload
        if is_artifact:
            nt = artifact.from_obj(payload)
        else:
            # Forced adapter: this command names the format, so no shape routing. A document
            # that analyze would call ambiguous is read here as Phoenix, by ingest-otlp as OTLP.
            from tracegraph.adapters import PhoenixExportAdapter

            adapter = PhoenixExportAdapter(payload)
            nt = _normalize_read(adapter.ingest(_select_trace(adapter, trace, what="Phoenix export")))
        validate_normalized(nt)
    except (*_LOAD_ERRORS, KeyError) as exc:
        raise typer.BadParameter(f"cannot load analysis input {file}: {_load_reason(exc)}") from exc
    if nt.trace.source_kind != "phoenix_cli":
        raise typer.BadParameter("--file must contain a Phoenix CLI trace export")
    if is_artifact:
        _require_selected_trace(nt, file, trace, "--trace")
    target = out or artifact.default_path(nt.trace.trace_id)
    _distinct_paths([Path(file)] if file != "-" else [], [target], stdin=file == "-")
    _save_ingested(nt, target, explicit=out is not None)
    console.print(f"[green]ingested {len(nt.steps)} Phoenix spans[/] → {escape(str(target))}")


@app.command(name="analyze")
def analyze_command(
    source: str = typer.Argument(..., help="Tracegraph artifact, OTLP span export (JSON or Collector JSONL), Phoenix CLI export, or '-' for stdin."),
    trace: str = typer.Option(None, "--trace", "-t", help="Trace id for a multi-trace OTLP or Phoenix input; on an artifact it must be the artifact's own."),
    baseline: str = typer.Option(None, "--baseline", help="Explicit artifact, OTLP export, or Phoenix export baseline."),
    baseline_trace: str = typer.Option(None, "--baseline-trace", help="Trace id in a multi-trace OTLP or Phoenix baseline; on an artifact it must be the artifact's own."),
    json_out: Path = typer.Option(None, "--json-out", help="Write deterministic body-free JSON report."),
    limit: int = typer.Option(3, "--limit", "-l", help="Failure candidates to investigate rendered in the terminal."),
    allow_missing_parents: bool = typer.Option(
        False,
        "--allow-missing-parents",
        help=_ALLOW_MISSING_PARENTS_HELP + "For OTLP input; such a trace cannot be compared with --baseline.",
    ),
) -> None:
    """Automatically diagnose failures, retries, telemetry, and an optional baseline."""
    if limit <= 0:
        raise typer.BadParameter("--limit must be a positive integer")
    _distinct_paths(
        [Path(p) for p in (source, baseline) if p and p != "-"],
        [json_out] if json_out else [],
        stdin="-" in (source, baseline),
    )
    loaded = _load_analysis_input(source, trace, allow_missing_parents=allow_missing_parents)
    nt = loaded.trace
    baseline_nt = (
        _load_analysis_source(
            baseline,
            baseline_trace,
            option="--baseline-trace",
            allow_missing_parents=allow_missing_parents,
        )
        if baseline
        else None
    )
    try:
        report = build_analysis(nt, baseline=baseline_nt)
    except ValueError as exc:
        # The one refusal that is a usage error: a comparison with a step known to be missing.
        if baseline_nt is None or not (
            has_missing_parents(nt) or has_missing_parents(baseline_nt)
        ):
            raise
        raise typer.BadParameter(f"cannot compare these inputs: {exc}") from exc
    entries = _failure_entries(nt, report)
    _render_analysis(report, entries, limit=limit)
    if json_out:
        _save_report(report, json_out)
    _render_next_steps(report, entries, limit=limit, source=source,
                       source_kind=loaded.source, json_out=json_out,
                       allow_missing_parents=loaded.source == "otlp" and has_missing_parents(nt))


_CHECK_EXIT = {"PASS": 0, "FAIL": 1, "INSUFFICIENT_EVIDENCE": 3}
_CHECK_STYLE = {"PASS": "green", "FAIL": "bold red", "INSUFFICIENT_EVIDENCE": "yellow"}


def _check_input(
    source: str, trace_id: str | None, option: str, *, allow_missing_parents: bool = False
) -> NormalizedTrace:
    # NaN/Infinity are not JSON; a gate must not pass a file a strict parser would reject.
    return _load_analysis_input(
        source,
        trace_id,
        strict_json=True,
        option=option,
        allow_missing_parents=allow_missing_parents,
    ).trace


def _render_check(report: regression_check.CheckReport, *, limit: int) -> None:
    style = _CHECK_STYLE[report.verdict]
    console.print(f"[{style}]{report.verdict}[/]  [dim]current {report.current.artifact_digest[:19]}… "
                  f"vs baseline {report.baseline.artifact_digest[:19]}…[/]")
    for rule in report.rules:
        params = ",".join(f"{key}={value}" for key, value in sorted(rule.params.items()))
        label = rule.rule_id + (f" ({params})" if params else "")
        console.print(f"  [{_CHECK_STYLE[rule.outcome]}]{rule.outcome}[/] {escape(label)}")
        for reason in rule.reasons:
            console.print(f"      [dim]{escape(reason)}[/]")
        for item in rule.evidence[:limit]:
            _print_evidence(f"      • {json.dumps(item.model_dump(mode='json'), sort_keys=True)}")
        if len(rule.evidence) > limit:
            console.print(f"      [dim]… {len(rule.evidence) - limit} more in --json-out[/]")
        for limitation in rule.limitations:
            console.print(f"      [dim]limitation: {escape(limitation)}[/]")


@app.command(name="check")
def check_command(
    current: str = typer.Argument(..., help="Current run: artifact, OTLP export, Phoenix export, or '-' for stdin."),
    baseline: str = typer.Option(None, "--baseline", help="Baseline run to compare against (required; never chosen for you)."),
    rules: list[str] = typer.Option(None, "--rule", help=f"Rule to evaluate, repeatable (required): {regression_check.RULE_HELP}."),
    trace: str = typer.Option(None, "--trace", "-t", help="Trace id in a multi-trace current input; on an artifact it must be the artifact's own."),
    baseline_trace: str = typer.Option(None, "--baseline-trace", help="Trace id in a multi-trace baseline input; on an artifact it must be the artifact's own."),
    json_out: Path = typer.Option(None, "--json-out", help="Write the versioned check report (tracegraph.check v1)."),
    limit: int = typer.Option(5, "--limit", "-l", help="Evidence items rendered per rule."),
    allow_missing_parents: bool = typer.Option(
        False,
        "--allow-missing-parents",
        help=_ALLOW_MISSING_PARENTS_HELP + "For OTLP input; rules a missing step could change give INSUFFICIENT_EVIDENCE.",
    ),
) -> None:
    """Check a run against an explicit baseline with explicit rules.

    Exits 0 for PASS, 1 for FAIL, 3 for INSUFFICIENT_EVIDENCE and 2 for invalid input; no report
    is written on exit 2.
    """
    if baseline is None:
        raise typer.BadParameter("a baseline is required; tracegraph never picks one", param_hint="--baseline")
    if limit <= 0:
        raise typer.BadParameter("--limit must be a positive integer")
    if current == "-" and baseline == "-":
        raise typer.BadParameter("stdin can supply only one of the current run and the baseline")
    try:
        specs = regression_check.parse_rules(rules or [])
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--rule") from exc
    try:
        _distinct_paths(
            [Path(p) for p in (current, baseline) if p != "-"],
            [json_out] if json_out else [],
            stdin="-" in (current, baseline),
        )
    except (OSError, RuntimeError) as exc:
        # Resolving a path can fail on its own (a symlink loop, a name too long to stat); that
        # is a usage error, not a crash a gate would read as FAIL.
        raise typer.BadParameter(f"cannot resolve a path: {_load_reason(exc)}") from exc
    current_nt = _check_input(
        current, trace, "--trace", allow_missing_parents=allow_missing_parents
    )
    baseline_nt = _check_input(
        baseline, baseline_trace, "--baseline-trace", allow_missing_parents=allow_missing_parents
    )
    try:
        report = regression_check.evaluate(current_nt, baseline_nt, specs)
    except ValueError as exc:
        raise typer.BadParameter(f"cannot check these inputs: {exc}") from exc
    if json_out:
        try:
            regression_check.save_atomic(report, json_out)
        except OSError as exc:
            raise typer.BadParameter(f"cannot write report: {_load_reason(exc)}") from exc
    _render_check(report, limit=limit)
    raise typer.Exit(_CHECK_EXIT[report.verdict])


@phoenix_app.command(name="diagnose")
def phoenix_diagnose(
    trace_id: str | None = typer.Argument(
        None, help="Phoenix trace id (default: latest failed trace)."
    ),
    project: str = typer.Option(None, "--project", help="Phoenix project name or id."),
    baseline: str = typer.Option(None, "--baseline", help="Explicit Phoenix baseline trace id."),
    save_artifact: Path = typer.Option(None, "--save-artifact", help="Save the body-free artifact."),
    json_out: Path = typer.Option(None, "--json-out", help="Write deterministic body-free JSON report."),
    limit: int = typer.Option(3, "--limit", "-l", help="Failure candidates to investigate rendered in the terminal."),
) -> None:
    """Diagnose an explicit trace or automatically select a recent failure."""
    if limit <= 0:
        raise typer.BadParameter("--limit must be a positive integer")
    _distinct_paths([], [p for p in (save_artifact, json_out) if p is not None])
    try:
        _px_version()
        if trace_id:
            nt = _px_trace(trace_id, project=project)
        else:
            nt, selected_error, scanned = _px_latest_trace(project=project)
            trace_id = nt.trace.trace_id
            if selected_error:
                console.print(
                    f"[cyan]selected latest failed Phoenix trace[/] {escape(trace_id)}"
                )
            else:
                console.print(
                    f"[yellow]No failed trace found in the latest {scanned}; "
                    f"diagnosing the newest trace[/] {escape(trace_id)}"
                )
        baseline_nt = _px_trace(baseline, project=project) if baseline else None
    except _PxError as exc:
        # Phoenix or `px` is unavailable or answered unusably: report it as `doctor` does
        # (exit 1), keeping 2 for an invalid invocation.
        err_console.print(f"[bold red]FAIL[/] {escape(str(exc))}")
        raise typer.Exit(1) from exc
    report = build_analysis(nt, baseline=baseline_nt)
    entries = _failure_entries(nt, report)
    _render_analysis(report, entries, limit=limit)
    if save_artifact:
        _save_artifact(nt, save_artifact)
        _print_evidence("\nSaved artifact: " + _argument_text(str(save_artifact)))
    if json_out:
        _save_report(report, json_out)
    _render_next_steps(report, entries, limit=limit, saved_artifact=save_artifact,
                       json_out=json_out, project=project)


@phoenix_app.command(name="doctor")
def phoenix_doctor(
    project: str = typer.Option(None, "--project", help="Phoenix project name or id."),
) -> None:
    """Check the read-only Phoenix CLI, connection, authentication, and project access."""
    try:
        version = _px_version()
        projects = _px_json(
            _px_read_command("project", "list", "--limit", "1"), action="px project list"
        )
        if not isinstance(projects, list):
            raise _PxError("px project list returned an unsupported response; expected a JSON array")
        traces = _px_json(
            _px_read_command("trace", "list", "--limit", "1", project=project),
            action="px trace list",
        )
        if not isinstance(traces, list):
            raise _PxError("px trace list returned an unsupported response; expected a JSON array")
        if traces:
            from tracegraph.adapters import PhoenixExportAdapter

            PhoenixExportAdapter(traces)
    except (ValueError, _PxError) as exc:
        err_console.print(f"[bold red]FAIL[/] {escape(str(exc))}")
        raise typer.Exit(1) from exc

    target = escape(project or "configured project")
    if not traces:
        console.print(
            f"[bold yellow]WARN[/] px {version} can access {target}, but it has no traces yet."
        )
        console.print("  Instrument and run the agent once, then retry `tracegraph phoenix diagnose`.")
        return
    console.print(f"[bold green]READY[/] px {version} can read {target}.")
    console.print("  Run `tracegraph phoenix diagnose` to inspect the latest failed trace.")


@app.command()
def inspect(artifact_path: Path = typer.Argument(..., help="Artifact JSON from `ingest`.")) -> None:
    """Render a trace's derived causal tree."""
    _render_tree(_load(artifact_path))


@app.command()
def validate(
    artifacts: list[Path] = typer.Argument(..., help="Artifact JSON files and/or directories."),
) -> None:
    """Validate artifacts against the canonical schema and causal-graph contract."""
    # Resolve the size-limit configuration ONCE, before the per-file loop: a bad
    # TRACEGRAPH_MAX_ARTIFACT_BYTES is a configuration error and must abort the command,
    # not be reported as "INVALID" against every (perfectly valid) file.
    _max_artifact_bytes()
    files = _artifact_files(artifacts)
    failures = 0
    for path in files:
        try:
            nt = _load(path)
        except typer.BadParameter as exc:
            # _load already narrowed to load-shaped failures (_LOAD_ERRORS); anything else
            # is a real tracegraph bug and must propagate, not print as "INVALID".
            failures += 1
            console.print(f"[bold red]INVALID[/] {escape(str(path))}: {escape(str(exc))}")
            continue
        console.print(
            f"[green]OK[/] {escape(str(path))}  [dim]{escape(nt.trace.trace_id)} · {len(nt.steps)} steps[/]"
        )

    if failures:
        console.print(f"\n[bold red]{failures} invalid artifact(s)[/]")
        raise typer.Exit(1)
    console.print(f"\n[green]{len(files)} artifact(s) valid[/]")


@app.command()
def explain(
    artifact_path: Path = typer.Argument(..., help="Artifact JSON from `ingest`."),
    step_id: str = typer.Argument(..., help="Step id to explain (full or unique suffix)."),
    backend: QueryBackend = typer.Option(
        QueryBackend.MEMORY,
        "--backend",
        case_sensitive=False,
        help="Query backend to use for raw causal traversal.",
    ),
) -> None:
    """Trace a step's raw causal chain back toward its root cause."""
    store = _store_from_artifact(artifact_path, backend)
    try:
        trace = store.trace()
        steps = trace.steps_by_id()
        heuristic = has_heuristic_edges(trace)
        may_omit = bool(_step_omitting_codes(trace))
        # An exact full-id match always wins — even when that id is also a *suffix* of a longer
        # namespaced id (e.g. "abc" vs "ns:abc"). Only fall back to suffix matching when the
        # input isn't itself a full step id, so a valid id is never rejected as "ambiguous".
        if step_id in steps:
            chosen = step_id
        else:
            suffix = [sid for sid in steps if sid.endswith(step_id)]
            if len(suffix) != 1:
                raise typer.BadParameter(
                    f"{step_id!r} matched {len(suffix)} steps; use a unique id or suffix."
                )
            chosen = suffix[0]
        result = explain_chain(store, chosen, steps=steps)
    finally:
        _close_store(store)
    target = result.target
    # Unescaped, a name or error containing "[...]" raises MarkupError and kills the command.
    console.print(f"[bold]{escape(target.name or target.kind.value)}[/] (step {target.seq}) "
                  f"\\[{target.status.value}] {escape(target.error_msg or '')}")
    if not result.chain:
        # With a step missing somewhere, one without causes need not be a root.
        console.print(
            "[dim]no recorded causes[/]"
            if may_omit
            else "[dim]no causes (this is a root step)[/]"
        )
    for s in result.chain:
        flag = " [yellow]⚠ projection-lossy[/]" if s.projection_lossy else ""
        console.print(f"  ← {escape(s.name or s.kind.value)} (step {s.seq}){flag}")
    # "Recorded", not "real": an adapter may have reconstructed a cause, and the capture record
    # does not always say which.
    if result.is_lossy:
        console.print(
            "\n[yellow]Some steps had more than one recorded cause; the single-parent tree view "
            "drops some of them, and this raw chain lists every recorded ancestor.[/]"
        )
    if heuristic and result.chain:
        console.print(f"\n[yellow]⚠ {HEURISTIC_PARENT_FIDELITY_WARNING}[/]")
    # Whatever the chain holds: a missing step can cut it short as well as empty it.
    if may_omit:
        console.print()
        _print_missing_steps(trace)


@app.command()
def diff(
    a: Path = typer.Argument(..., help="Artifact JSON for run A."),
    b: Path = typer.Argument(..., help="Artifact JSON for run B."),
    structure: bool = typer.Option(False, "--structure", help="Compare topology only, ignore labels."),
) -> None:
    """Structurally diff two runs (rooted-tree isomorphism over the derived tree).

    Exits 0 when isomorphic, 1 when not (so CI can gate on structural regressions). A run that
    may be missing a step is named on stderr; the verdict covers the recorded steps only.
    """
    nt_a, nt_b = _load(a), _load(b)
    console.print(f"[dim]Derived TREE_PARENT comparison; lossy steps: A={sum(s.projection_lossy for s in nt_a.steps)}, B={sum(s.projection_lossy for s in nt_b.steps)}[/]")
    # --structure ignores names when comparing but still prints them, so the reported
    # subtrees can be found in the runs.
    if structure:
        result = tree_diff(nt_a, nt_b, structure_only, display_label=default_label)
    else:
        result = tree_diff(nt_a, nt_b)
    incomplete = [
        f"run {run} may be missing a step ({', '.join(codes)})"
        for run, codes in (("A", _step_omitting_codes(nt_a)), ("B", _step_omitting_codes(nt_b)))
        if codes
    ]
    if incomplete:
        _print_diagnostic(
            f"warning: {'; '.join(incomplete)}. The verdict covers the recorded steps only."
        )
    if result.identical:
        console.print("[green]IDENTICAL[/] — the two runs are structurally isomorphic.")
        raise typer.Exit(0)
    console.print("[bold yellow]NOT IDENTICAL[/]")
    for line in result.changes:
        console.print(f"  • {escape(line)}")
    console.print("[dim](divergence localization is heuristic; the identical/not verdict is exact)[/]")
    raise typer.Exit(1)


@app.command()
def presets() -> None:
    """List the named cross-trace query patterns."""
    for name, pattern in PRESETS.items():
        # escape() the pattern: its rendering uses [gap …] markers that Rich would otherwise
        # parse as style tags and silently swallow (the gap connector would vanish).
        version = f"@v{pattern.pattern_version}"
        review = "  [cyan]review-exportable[/]" if is_review_exportable(pattern) else ""
        console.print(
            f"[bold]{name}{version}[/]  [dim]{escape(pattern.description)}[/]{review}"
        )
        console.print(f"    {escape(str(pattern))}")


@app.command()
def query(
    preset: str = typer.Argument(..., help="Preset pattern name (see `tracegraph presets`)."),
    artifacts: list[Path] = typer.Argument(..., help="Artifact JSON files and/or directories."),
    limit: int | None = typer.Option(
        None,
        "--limit",
        "-l",
        help="Cap total matches across all traces (useful when scanning hundreds). "
             "Match order is unchanged — the cap simply truncates the tail.",
    ),
    explain: bool = typer.Option(
        False,
        "--explain",
        help="For each match, render the raw causal ancestor chain of the matched "
             "effect (the last step in the path) — same shape as `tracegraph explain`.",
    ),
    backend: QueryBackend = typer.Option(
        QueryBackend.MEMORY,
        "--backend",
        case_sensitive=False,
        help="Query backend to use for pattern matching and optional explanations.",
    ),
    strict: bool = typer.Option(
        False,
        "--strict",
        help="Fail (exit 2) if a directory holds a *.json file that is not a valid artifact, "
             "instead of skipping it with a warning.",
    ),
) -> None:
    """Find a causal pattern across one or many traces. Exits 1 if no match is found.

    When nothing matches, stderr says how many traces may hold a match that is not visible.
    """
    pattern = PRESETS.get(preset)
    if pattern is None:
        raise typer.BadParameter(
            f"unknown preset {preset!r}; available: {', '.join(PRESETS)}"
        )
    if limit is not None and limit <= 0:
        raise typer.BadParameter("--limit must be a positive integer")
    found = _query_pass(
        artifacts, pattern, backend, limit=limit, keep_traces=explain, strict=strict
    )
    matches = found.matches
    # --explain stores are built lazily below, AFTER --limit truncation, so a 10-of-500
    # cap opens at most 10 backend DBs regardless of how many traces matched.
    stores: dict[str, Any] = {}
    try:
        total = found.total
        truncated = limit is not None and total > limit
        # escape() the pattern str (its [gap …] markers would be eaten as Rich markup otherwise).
        console.print(
            f"[bold]{pattern.pattern_id}@v{pattern.pattern_version}[/]: {escape(str(pattern))}  "
            f"[dim](over {found.n_traces} trace(s))[/]\n"
        )
        if not matches:
            console.print("[dim]no matches[/]")
            if found.may_hide:
                _print_diagnostic(
                    f"warning: {found.may_hide} of {found.n_traces} trace(s) searched may hold a "
                    "match that is not visible: a step or a failure may be missing, or a value "
                    "this pattern reads is unknown."
                )
            raise typer.Exit(1)

        # Lazily build stores only for the traces that actually appear in the (possibly
        # truncated) match set — --explain over a 10-of-500 cap shouldn't pay 500 store loads.
        traces_by_id = found.traces
        steps_maps: dict[str, dict] = {}
        for m in matches:
            console.print(
                f"[green]{escape(m.trace_id)}[/]: "
                + " → ".join(escape(label) for label in m.labels)
            )
            if explain:
                store = stores.get(m.trace_id)
                if store is None:
                    store = _store_from_trace(traces_by_id[m.trace_id], backend)
                    stores[m.trace_id] = store
                steps_map = steps_maps.get(m.trace_id)
                if steps_map is None:
                    steps_map = traces_by_id[m.trace_id].steps_by_id()
                    steps_maps[m.trace_id] = steps_map
                # The effect (last step in the matched path) is what we trace back from —
                # the rest of the match is by construction part of its causal chain, but
                # explain() surfaces every cause including ones the pattern didn't constrain.
                result = explain_chain(store, m.step_ids[-1], steps=steps_map)
                if not result.chain:
                    console.print(
                        "    [dim]← (no recorded causes)[/]"
                        if _step_omitting_codes(traces_by_id[m.trace_id])
                        else "    [dim]← (no causes — matched effect is a root step)[/]"
                    )
                for s in result.chain:
                    flag = " [yellow]⚠ projection-lossy[/]" if s.projection_lossy else ""
                    # Same fallback label as `tracegraph explain` and the tree renderers.
                    console.print(f"    ← {escape(s.name or s.kind.value)} (step {s.seq}){flag}")
                # Causal-honesty signal: when the matched effect (or anything in the chain)
                # has more than one recorded cause, the single-parent tree projection dropped
                # at least one. `tracegraph explain` surfaces this same warning — `query
                # --explain` must too, or a fan-in effect's lossiness becomes invisible
                # (target lossiness doesn't show up in the per-step ⚠ flags above, since
                # we only flag chain ancestors there).
                # A lossy step can be an ancestor outside the matched path, hence "chain".
                if result.is_lossy:
                    console.print(
                        "    [yellow]⚠ some steps in this chain had more than one recorded cause — "
                        "the single-parent tree drops some of them; this raw chain lists every "
                        "recorded ancestor.[/]"
                    )
                heuristic = has_heuristic_edges(traces_by_id[m.trace_id])
                if heuristic and result.chain:
                    console.print(f"    [yellow]⚠ {HEURISTIC_PARENT_FIDELITY_WARNING}[/]")
                _print_missing_steps(traces_by_id[m.trace_id], indent="    ")

        n_traces = len({m.trace_id for m in matches})
        suffix = f" — truncated from {total}" if truncated else ""
        console.print(
            f"\n[dim]{len(matches)} match(es) across {n_traces} trace(s){suffix}[/]"
        )
    finally:
        _close_stores(stores)


@app.command()
def summarize(
    preset: str = typer.Argument(..., help="Strictly adjacent preset (see `tracegraph presets`)."),
    artifacts: list[Path] = typer.Argument(..., help="Artifact JSON files and/or directories."),
    out: Path | None = typer.Option(
        None, "--out", "-o", help="Also write the versioned motif-summary JSON report here."
    ),
    strict: bool = typer.Option(
        False,
        "--strict",
        help="Fail (exit 2) if a directory holds a *.json file that is not a valid artifact, "
             "instead of skipping it with a warning, or holds the --out file under another "
             "name (a hardlink), instead of leaving it out with a warning.",
    ),
) -> None:
    """Group a preset's matches across artifacts by observed shape. Exits 1 if none match."""
    pattern = PRESETS.get(preset)
    if pattern is None:
        raise typer.BadParameter(
            f"unknown preset {preset!r}; available: {', '.join(PRESETS)}"
        )
    try:
        aggregator = motifs.MotifAggregator(pattern)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc

    discovered, linked = _discover_artifacts(artifacts, exclude=out)
    # The same precedence as `query`: every input is loaded and validated first, so a load,
    # --strict, "no valid artifacts" or duplicate error wins over a failure while grouping.
    scan = _QueryPass()
    try:
        for f, explicit in discovered:
            failed = scan.failure is not None
            _summarize_file(scan, aggregator, f, explicit)
            if not failed and scan.failure is not None:
                _release_frames(scan.failure)  # only once its frames have finished
    finally:
        _warn_skipped(scan.skipped)
    if strict and scan.skipped:
        raise _strict_refused(scan.skipped)
    if strict and linked:
        raise _strict_refused_linked(linked)
    if not scan.seen:
        raise _no_valid_artifacts(scan.skipped)
    if scan.duplicate is not None:
        raise _duplicate_trace_id(*scan.duplicate)
    if scan.failure is not None:
        raise scan.failure

    summary = aggregator.summary(
        discovered=len(discovered), valid=len(scan.seen), skipped=len(scan.skipped)
    )
    if out is not None:
        try:
            motifs.save_atomic(summary, out)
        except OSError as exc:
            raise typer.BadParameter(f"cannot write report: {_load_reason(exc)}") from exc
    _render_summary(pattern, summary)
    if not summary.groups:
        raise typer.Exit(1)


def _summarize_file(
    scan: _QueryPass, aggregator: motifs.MotifAggregator, f: Path, explicit: bool
) -> None:
    """Load, validate and fold one artifact; its trace is released when this returns."""
    try:
        loaded = _load_artifact_evidence(f)
    except _LOAD_ERRORS as exc:
        if not explicit:
            scan.skipped.append((f, _load_reason(exc)))
            return
        raise _load_error(f, exc) from exc
    tid = loaded.trace.trace.trace_id
    if tid in scan.seen:
        scan.duplicate = scan.duplicate or (tid, scan.seen[tid], f)
        return
    scan.seen[tid] = f
    if scan.duplicate is not None or scan.failure is not None:
        return  # an error is already certain; keep validating the rest
    try:
        aggregator.add(loaded.trace, loaded.digest)
    except MemoryError:
        raise
    except Exception as exc:  # noqa: BLE001 - re-raised by summarize, after the input errors
        scan.failure = exc


def _render_summary(pattern, summary: motifs.MotifSummary) -> None:
    # Names, source kinds and step ids are producer strings: escape() keeps Rich markup out.
    show = console.print
    cov = summary.coverage
    show(
        f"[bold]{pattern.pattern_id}@v{pattern.pattern_version}[/]: {escape(str(pattern))}  "
        f"[dim](over {cov.artifacts_valid} trace(s))[/]\n"
    )
    if not summary.groups:
        show(f"[dim]no matches in {cov.artifacts_valid} valid artifact(s)[/]")
    for n, group in enumerate(summary.groups, 1):
        sig = group.signature
        shape = ""
        for i, step in enumerate(sig.steps):
            if i:
                shape += " →" + escape(f"[{sig.edge_origins[i - 1] or 'no origin'}]") + "→ "
            name = step.name if step.name is not None else "unknown name"
            kind = step.kind or "unknown kind"
            status = step.status or "unknown status"
            shape += escape(f"{name} [{kind}, {step.source}] ({status})")
        show(
            f"[bold]{n}.[/] {group.trace_count} trace(s), {group.match_count} match(es): {shape}"
        )
        unknown = sorted({f for step in sig.steps for f in step.unknown})
        heuristic = sig.heuristic_edges.replace("_", " ")
        detail = (f"source {sig.source_kind}, fidelity {sig.causal_fidelity}, links "
                  f"{sig.links_preserved}, heuristic edges {heuristic}")
        if unknown:
            detail += f", unknown {', '.join(unknown)}"
        show(f"   [dim]{escape(detail)}[/]")
        for rep in group.representatives:
            show(
                f"   [dim]e.g. {rep.artifact_digest} steps {escape(', '.join(rep.step_ids))}[/]"
            )
    show(
        f"\n[dim]{cov.artifacts_valid} valid of {cov.artifacts_discovered} discovered "
        f"({cov.artifacts_skipped} skipped); {cov.traces_matched} trace(s) matched. "
        f"May hide matches: {cov.traces_may_hide_matches} trace(s); disclosed capture gaps: "
        f"{cov.traces_with_disclosed_gaps}; no capture record: {cov.traces_without_provenance}; "
        f"unconfirmed matches (not grouped): {cov.unconfirmed_matches} in "
        f"{cov.traces_with_unconfirmed_matches} trace(s).[/]"
    )
    if summary.groups:
        show(
            "[dim]A group is an observed preset shape; it does not show a shared root cause.[/]"
        )


@app.command(name="export-review-candidates")
def export_review_candidates(
    preset: str = typer.Argument(..., help="Review-exportable preset pattern name."),
    artifacts: list[Path] = typer.Argument(..., help="Artifact JSON files and/or directories."),
    out: Path = typer.Option(..., "--out", "-o", help="Versioned review-candidate JSON report."),
    backend: QueryBackend = typer.Option(
        QueryBackend.MEMORY,
        "--backend",
        case_sensitive=False,
        help="Pattern-matching backend; both backends produce identical candidates.",
    ),
    strict: bool = typer.Option(
        False,
        "--strict",
        help="Fail (exit 2) if a directory holds a *.json file that is not a valid artifact, "
             "instead of skipping it with a warning, or holds the --out file under another "
             "name (a hardlink), instead of leaving it out with a warning.",
    ),
) -> None:
    """Export body-free, versioned governance review candidates. Empty matches succeed."""
    pattern = PRESETS.get(preset)
    if pattern is None:
        raise typer.BadParameter(
            f"unknown preset {preset!r}; available: {', '.join(PRESETS)}"
        )
    if not is_review_exportable(pattern):
        raise typer.BadParameter(f"preset {preset!r} is not review-exportable")

    loaded = _load_many_evidence(artifacts, exclude=out, strict=strict)
    traces = [item.trace for item in loaded]
    matches = _search_with_backend(traces, pattern, backend)
    traces_by_id = {item.trace.trace.trace_id: item.trace for item in loaded}
    digests_by_id = {item.trace.trace.trace_id: item.digest for item in loaded}
    try:
        report = build_candidate_report(pattern, matches, traces_by_id, digests_by_id)
        save_candidate_report(report, out)
    except (OSError, ValueError) as exc:
        raise typer.BadParameter(f"cannot export review candidates: {exc}") from exc
    console.print(
        f"[green]exported {len(report.candidates)} review candidate(s)[/] "
        f"from {len(matches)} match(es) → {escape(str(out))}"
    )


@app.command(name="export-incident-memo")
def export_incident_memo(
    artifact_path: Path = typer.Argument(..., help="Path to artifact JSON file."),
    out: Path = typer.Option(..., "--out", "-o", help="Destination markdown memo file path."),
) -> None:
    """Export a strict-allowlist incident post-mortem memo for memtomem LTM."""
    _distinct_paths([artifact_path], [out])
    try:
        loaded = _load_artifact_evidence(artifact_path)
    except _LOAD_ERRORS as exc:
        raise _load_error(artifact_path, exc) from exc
    from tracegraph.analysis.memo import build_incident_memo, save_incident_memo

    memo_content = build_incident_memo(loaded.trace, loaded.digest)
    try:
        save_incident_memo(memo_content, out)
    except OSError as exc:
        raise typer.BadParameter(f"cannot save incident memo: {_load_reason(exc)}") from exc
    console.print(f"[green]exported incident memo[/] → {escape(str(out))}")


def main() -> None:
    # Producer strings can hold a lone surrogate (JSON "\ud800" loads as one), which a strict
    # stream refuses to encode: printing it would end the command in a traceback. Escape what
    # the stream's encoding cannot carry instead.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None and not stream.closed:  # reconfiguring a closed one raises
            reconfigure(errors="backslashreplace")
    app()


def _stdin_file() -> os.stat_result | None:
    """The regular file stdin is redirected from, or ``None`` for a pipe, a terminal, or a
    stream with no descriptor (``io.UnsupportedOperation`` is both an ``OSError`` and a
    ``ValueError``)."""
    try:
        st = os.fstat(sys.stdin.fileno())
    except (AttributeError, OSError, ValueError):
        return None
    return st if stat.S_ISREG(st.st_mode) else None


_FD_ALIAS = re.compile(r"/dev/fd/(\d+)")


#: What macOS was seen to raise for a descriptor's node while others look up ``/dev/fd``.
_MISREAD = (errno.EBADF, errno.EINVAL)


def _descriptor(path: Path) -> int | None:
    """N when ``path`` leads to the node ``/dev/fd/N``, as ``/dev/stdin`` does on macOS.

    While other processes look up ``/dev/fd``, macOS can fail ``stat("/dev/fd/N")`` or report a
    symlink there, on which ``realpath`` can fail (#253). So the last component is not looked up
    once it is the node: only the directories are resolved, and links are followed one at a time.
    ``None`` is not proof: some spellings only ``realpath`` can follow. Linux has no such node
    (``/dev/fd`` leads into ``/proc``).
    """
    current = os.fspath(path)
    try:
        for _ in range(40):  # bounded; a loop is left to the caller's checks
            directory, name = os.path.split(current)
            if alias := _FD_ALIAS.fullmatch(os.path.join(os.path.realpath(directory), name)):
                return int(alias.group(1))
            current = os.path.join(directory, os.readlink(current))
    except (OSError, ValueError, RecursionError):
        # Not a link, a NUL byte, more digits than int() accepts, or a chain of directory links
        # too long for realpath, which recurses on Python 3.12.
        pass
    return None


def _fd_stat(fd: int) -> os.stat_result:
    """``os.fstat``, with a number too large for a descriptor reported as a closed one."""
    try:
        return os.fstat(fd)
    except OverflowError as exc:
        raise OSError(errno.EBADF, os.strerror(errno.EBADF)) from exc


def _resolved(path: Path) -> Path:
    """``path.resolve()``, also when a descriptor's node is misreported."""
    try:
        return path.resolve()
    except OSError as exc:
        fd = _descriptor(path) if exc.errno in _MISREAD else None
        if fd is None:
            raise
        return Path(f"/dev/fd/{fd}")


def _same_path(a: Path, b: Path) -> bool:
    """Whether two paths resolve alike or are one existing file by ``samefile``.

    When a descriptor's node is misreported, the descriptor itself is compared instead. Every
    other failed lookup stays an error.
    """
    if _resolved(a) == _resolved(b):
        return True
    try:
        return a.exists() and b.exists() and a.samefile(b)
    except OSError as exc:
        fds = _descriptor(a), _descriptor(b)
        if exc.errno not in _MISREAD or fds == (None, None):
            raise
        left, right = (
            path.stat() if fd is None else _fd_stat(fd) for path, fd in zip((a, b), fds, strict=True)
        )
        return os.path.samestat(left, right)


def _file_identity(path: Path) -> tuple[int, int] | None:
    """``(st_dev, st_ino)`` of the regular file a read of ``path`` would reach, else ``None``.

    Metadata only: nothing is opened, since opening a FIFO wakes its writer and opening a
    terminal can make it the controlling one. A path that resolves to ``/dev/fd/N`` (which
    ``/dev/stdin`` and symlinks to it do on macOS) is a virtual node whose ``stat()`` reports a
    device unrelated to the file behind it, so descriptor N, already open in this process, is
    ``fstat``'ed instead. On Linux ``/proc/self/fd/N`` resolves to the file itself. A path that
    cannot be stat'ed is ``None``: the caller's own checks report it. ``realpath`` can name
    another file than the system opens (a missing directory before ``..``, or a path too long for
    it), so this only adds refusals and never clears a path.
    """
    try:
        fd = _descriptor(path)
        if fd is None:
            real = os.path.realpath(path)
            alias = _FD_ALIAS.fullmatch(real)
            fd = int(alias.group(1)) if alias else None
        st = os.stat(real) if fd is None else _fd_stat(fd)
    except (OSError, ValueError):  # a missing path, a NUL byte, a closed descriptor
        return None
    return (st.st_dev, st.st_ino) if stat.S_ISREG(st.st_mode) else None


def _opened_descriptor(path: Path) -> os.stat_result | None:
    """The regular file behind ``path`` when macOS opens it as a descriptor's node, else ``None``.

    Opening ``/dev/fd/N`` there duplicates descriptor N, so the system itself reads the spelling:
    ``/DEV/fd/N`` and ``/dev/fd/<N + 2**32>`` are N too (#260). A path is opened only when it is a
    regular file or a symlink on the device of ``/dev/fd``, or when its lookup fails as macOS
    misreports a node (``_MISREAD``), so never a pipe or a terminal by name. In 80,000 lookups
    under load ``stat`` misreported one 17,367 times and ``open`` was never wrong.

    Any other failure to open one is a usage error: the file behind it is unknown, not absent.
    Closing the duplicate drops the process's POSIX locks on the file; this program takes none.
    """
    if sys.platform != "darwin":
        return None
    try:
        node = os.stat(path)
    except ValueError:
        return None
    except OSError as exc:
        if exc.errno not in _MISREAD:
            return None
    else:
        if not (stat.S_ISREG(node.st_mode) or stat.S_ISLNK(node.st_mode)):
            return None
        try:
            if node.st_dev != os.stat("/dev/fd").st_dev:
                return None
        except OSError:  # no /dev/fd to name a descriptor with
            return None
    failure = None
    for mode in (os.O_RDONLY, os.O_WRONLY):  # a node opens only in a mode its descriptor has
        try:
            fd = os.open(path, mode | os.O_NONBLOCK | os.O_NOCTTY)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EBADF):  # another mode, or closed
                failure = exc
            continue
        try:
            found = os.fstat(fd)
        except OSError as exc:
            failure = exc
            break
        finally:
            os.close(fd)
        return found if stat.S_ISREG(found.st_mode) else None
    if failure is not None:
        raise typer.BadParameter(f"cannot resolve a path: {_load_reason(failure)}") from failure
    return None


def _file_identities(path: Path) -> set[tuple[int, int]]:
    """The regular files ``path`` may reach, by each way of asking.

    A caller refuses on any match, so asking the system as well never clears a path.
    """
    known = _file_identity(path)
    found = {known} if known is not None else set()
    if sys.platform != "darwin":
        return found
    try:
        # missing/../link opens only once "missing" is made, so ask about where it would lead.
        named = path if os.path.lexists(path) else Path(os.path.realpath(path))
    except (OSError, ValueError, RecursionError):
        named = path
    opened = _opened_descriptor(named)
    if opened is not None:
        found.add((opened.st_dev, opened.st_ino))
    return found


def _distinct_paths(inputs: list[Path], outputs: list[Path], *, stdin: bool = False) -> None:
    """Refuse an output that is an input or an earlier output.

    Paths are compared by the identity of the file each one reaches (:func:`_file_identities`),
    which a descriptor alias such as ``/dev/stdin`` needs, and then resolved and with ``samefile``
    (:func:`_same_path`). A match comes first, so a failed lookup cannot replace it. With
    ``stdin``, one input was read from ``-``: it has no path, so when stdin is redirected from a
    regular file that file joins the inputs by device and inode. Either way a hardlink or a
    symlink to an input is caught too.
    """
    if not outputs:
        return
    seen = list(inputs)
    taken = {ident for path in inputs for ident in _file_identities(path)}
    stdin_file = _stdin_file() if stdin else None
    if stdin_file is not None:
        taken.add((stdin_file.st_dev, stdin_file.st_ino))
    try:
        for output in outputs:
            idents = _file_identities(output)
            if idents & taken or any(_same_path(output, previous) for previous in seen):
                raise typer.BadParameter("output must not overwrite an input or another output")
            seen.append(output)
            taken |= idents
    except (OSError, RuntimeError) as exc:
        # Resolving a path can fail on its own (a symlink loop, a name too long to stat); that
        # is a usage error, not a crash a gate would read as FAIL.
        raise typer.BadParameter(f"cannot resolve a path: {_load_reason(exc)}") from exc


def _save_report(report: AnalysisReport, target: Path) -> None:
    """Write a JSON report, turning an unwritable destination into a clean usage error.

    The analysis has already run and been rendered by the time we get here, so an
    unwrapped OSError would replace a completed result with a raw traceback.
    """
    try:
        save_analysis_report(report, target)
    except OSError as exc:
        raise typer.BadParameter(f"cannot write report: {_load_reason(exc)}") from exc


def _save_artifact(nt: NormalizedTrace, target: Path) -> None:
    """Write an artifact to an explicit destination, with the same clean-error contract."""
    try:
        artifact.save_atomic(nt, target)
    except (OSError, ValueError) as exc:
        raise typer.BadParameter(f"cannot save artifact: {_load_reason(exc)}") from exc


def _save_ingested(nt: NormalizedTrace, target: Path, *, explicit: bool) -> None:
    try:
        artifact.save_atomic(nt, target, replace=explicit)
    except FileExistsError as exc:
        raise typer.BadParameter("default output exists; pass --out to explicitly replace a file") from exc
    except (OSError, ValueError) as exc:
        raise typer.BadParameter(f"cannot save artifact: {_load_reason(exc)}") from exc


if __name__ == "__main__":
    main()
