"""The overwrite guard and paths that lead to an open descriptor, such as ``/dev/stdin`` (#253).

On macOS ``stat("/dev/fd/N")`` can fail, or describe another kind of file, while other processes
look up ``/dev/fd`` at the same time. The guard then missed, and the input was overwritten. It
must also ask the descriptor itself (``fstat``), so that a wrong answer about that path neither
hides an input nor refuses a valid command.
"""

import errno
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import typer

from tracegraph import artifact
from tracegraph import cli as cli_mod
from tracegraph.model import RawTrace, Step, StepKind, StepStatus, Trace
from tracegraph.normalize import normalize

macos_only = pytest.mark.skipif(
    sys.platform != "darwin", reason="/dev/fd/N is a node of its own only on macOS"
)
needs_dev_fd = pytest.mark.skipif(not os.path.isdir("/dev/fd"), reason="needs /dev/fd")
REFUSED = "must not overwrite"


def _artifact(path, trace_id="t"):
    path.parent.mkdir(parents=True, exist_ok=True)
    step = Step(step_id=f"{trace_id}-0", trace_id=trace_id, seq=0, name="plan",
                kind=StepKind.CHAIN, status=StepStatus.OK)
    artifact.save(normalize(RawTrace(trace=Trace(trace_id=trace_id, source_kind="x"),
                                     steps=[step], causal_edges=[])), path)
    return path


def _cli(args, stdin_path):
    with open(stdin_path, "rb") as stdin:
        return subprocess.run(
            [sys.executable, "-c", "from tracegraph.cli import main; main()", *map(str, args)],
            stdin=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=120,
        )


def _text(stderr):
    return re.sub(r"[\s│╭╮╰╯─]+", " ", stderr)


@pytest.fixture
def opened(tmp_path):
    """``(file, descriptor)``: an artifact and an open descriptor on it."""
    source = _artifact(tmp_path / "source.json")
    fd = os.open(source, os.O_RDONLY)
    yield source, fd
    os.close(fd)


@pytest.fixture(params=["node", "symlink"])
def alias(request, tmp_path, opened):
    node = Path(f"/dev/fd/{opened[1]}")
    if request.param == "node":
        return node
    link = tmp_path / "links" / "alias.json"
    link.parent.mkdir()
    link.symlink_to(node)
    return link


@pytest.fixture(params=["symlink", "fails-1", "fails-2", "fails-3"])
def misreported(request, monkeypatch, opened):
    """Answer lookups of the ``/dev/fd/N`` node as macOS was seen to under load.

    ``symlink``: ``lstat`` reports a symlink. ``fails-K``: ``stat`` works until the K-th lookup
    of each check, and fails from there on. Call the fixture's value to start a new check.
    """
    node = f"/dev/fd/{opened[1]}"
    count = 0
    real_stat, real_lstat, readlink = os.stat, os.lstat, os.readlink

    def reaches_node(path):
        for _ in range(40):
            if path == node:
                return True
            try:
                path = os.path.join(os.path.dirname(path), readlink(path))
            except OSError:
                return False
        return False

    def lstat(path, *args, **kwargs):
        if isinstance(path, (str, os.PathLike)) and os.fspath(path) == node:
            return os.stat_result((stat.S_IFLNK | 0o755, *real_lstat(path)[1:]))
        return real_lstat(path, *args, **kwargs)

    def failing_stat(path, *args, **kwargs):
        nonlocal count
        follows = kwargs.get("follow_symlinks", True)
        if follows and isinstance(path, (str, os.PathLike)) and reaches_node(os.fspath(path)):
            count += 1
            if count >= int(request.param[-1]):
                raise OSError(errno.EBADF, os.strerror(errno.EBADF), os.fspath(path))
        return real_stat(path, *args, **kwargs)

    def restart():
        nonlocal count
        count = 0

    if request.param == "symlink":
        monkeypatch.setattr(os, "lstat", lstat)
    else:
        monkeypatch.setattr(os, "stat", failing_stat)
    return restart


# --- regression: some of these fail without the fix, which ones depends on the Python version ---


@macos_only
@pytest.mark.parametrize("descriptor_is", ["input", "output"])
def test_a_misreported_descriptor_does_not_change_the_answer(
    tmp_path, opened, alias, misreported, descriptor_is
):
    source, _ = opened
    other = _artifact(tmp_path / "other.json")

    def check(path):
        misreported()
        pair = ([alias], [path]) if descriptor_is == "input" else ([path], [alias])
        cli_mod._distinct_paths(*pair)

    with pytest.raises(typer.BadParameter, match=REFUSED):
        check(source)
    check(other)
    check(tmp_path / "new.json")


@macos_only
@pytest.mark.parametrize("descriptor_is", ["input", "output"])
def test_discovery_with_a_misreported_descriptor(
    tmp_path, opened, alias, misreported, descriptor_is
):
    source, _ = opened
    other = _artifact(tmp_path / "other.json")

    def discover(path):
        misreported()
        named, out = (alias, path) if descriptor_is == "input" else (path, alias)
        return named, cli_mod._discover_artifacts([named], exclude=out)

    with pytest.raises(typer.BadParameter, match=REFUSED):
        discover(source)
    named, found = discover(other)
    assert found == ([(named, True)], [])


@macos_only
@pytest.mark.parametrize("links", [1, 2])
def test_a_scanned_symlink_to_a_misreported_descriptor_is_left_out(
    tmp_path, opened, alias, misreported, links
):
    # With a second hardlink it is also named, which is what --strict refuses.
    source, _ = opened
    if links == 2:
        (tmp_path / "second-name.json").hardlink_to(source)
    cohort = tmp_path / "cohort"
    kept = _artifact(cohort / "kept.json")
    scanned = cohort / "scanned.json"
    scanned.symlink_to(alias)
    misreported()
    named = [scanned] if links == 2 else []
    assert cli_mod._discover_artifacts([cohort], exclude=source) == ([(kept, False)], named)


def _failing(monkeypatch, code):
    def samefile(self, other):
        raise OSError(code, os.strerror(code), str(self))

    monkeypatch.setattr(Path, "samefile", samefile)


@pytest.mark.parametrize("code", [errno.EBADF, errno.EINVAL, errno.EIO])
def test_a_failed_comparison_of_two_ordinary_files_is_still_an_error(tmp_path, monkeypatch, code):
    first, second = _artifact(tmp_path / "a.json"), _artifact(tmp_path / "b.json")
    _failing(monkeypatch, code)
    with pytest.raises(typer.BadParameter, match="cannot resolve a path"):
        cli_mod._distinct_paths([first], [second])


@macos_only
def test_another_kind_of_failure_beside_a_descriptor_is_still_an_error(
    tmp_path, monkeypatch, opened
):
    other = _artifact(tmp_path / "other.json")
    _failing(monkeypatch, errno.EIO)
    with pytest.raises(typer.BadParameter, match="cannot resolve a path"):
        cli_mod._distinct_paths([Path(f"/dev/fd/{opened[1]}")], [other])


@macos_only
def test_a_failed_comparison_with_a_descriptor_number_out_of_range_is_an_error(
    tmp_path, monkeypatch, opened
):
    # The system takes the number modulo 2**32, so the path exists, but fstat cannot take it.
    other = _artifact(tmp_path / "other.json")
    _failing(monkeypatch, errno.EBADF)
    with pytest.raises(typer.BadParameter, match="cannot resolve a path"):
        cli_mod._distinct_paths([Path(f"/dev/fd/{opened[1] + 2**32}")], [other])


@macos_only
@pytest.mark.parametrize("same", [True, False])
def test_a_failed_comparison_uses_the_file_the_output_path_opens(tmp_path, monkeypatch, same):
    # From this directory, realpath on Python 3.13 and later takes link/../A for ./A, but the
    # system opens real/A.
    monkeypatch.chdir(tmp_path)
    while len(os.getcwd()) < 905:
        name = "d" * min(200, 905 - len(os.getcwd()))
        os.mkdir(name)
        monkeypatch.chdir(name)
    os.makedirs("real/sub")
    for name in ("A", "real/A", "real/B"):
        Path(name).write_text("{}")
    link = "l" * 150
    os.symlink("real/sub", link)
    fd = os.open("real/A", os.O_RDONLY)
    _failing(monkeypatch, errno.EBADF)
    try:
        pair = [Path(f"/dev/fd/{fd}")], [Path(f"{link}/../{'A' if same else 'B'}")]
        if same:
            with pytest.raises(typer.BadParameter, match=REFUSED):
                cli_mod._distinct_paths(*pair)
        else:
            cli_mod._distinct_paths(*pair)
    finally:
        os.close(fd)


@macos_only
def test_discovery_refuses_a_pipe_descriptor_misreported_as_a_symlink(monkeypatch):
    # A pipe has no file identity, so --out must be recognised by its resolved path alone.
    read, write = os.pipe()
    second = os.dup(read)
    nodes = {f"/dev/fd/{fd}" for fd in (read, second)}
    real = os.lstat

    def lstat(path, *args, **kwargs):
        found = real(path, *args, **kwargs)
        if isinstance(path, (str, os.PathLike)) and os.fspath(path) in nodes:
            return os.stat_result((stat.S_IFLNK | 0o755, *found[1:]))
        return found

    monkeypatch.setattr(os, "lstat", lstat)
    try:
        for out in (read, second):
            with pytest.raises(typer.BadParameter, match=REFUSED):
                cli_mod._discover_artifacts([Path(f"/dev/fd/{read}")], exclude=Path(f"/dev/fd/{out}"))
    finally:
        for fd in (read, write, second):
            os.close(fd)


@needs_dev_fd
def test_a_failed_comparison_of_two_pipe_descriptors_is_still_refused(monkeypatch):
    # A pipe has no file identity to fall back on. Linux refuses before samefile is reached.
    read, write = os.pipe()
    second = os.dup(read)
    _failing(monkeypatch, errno.EBADF)
    try:
        with pytest.raises(typer.BadParameter, match=REFUSED):
            cli_mod._distinct_paths([Path(f"/dev/fd/{read}")], [Path(f"/dev/fd/{second}")])
    finally:
        for fd in (read, write, second):
            os.close(fd)


# --- compatibility: holds with and without the fix, except where a test says otherwise ------


@needs_dev_fd
@pytest.mark.parametrize("source_arg", ["-", "/dev/stdin"])
def test_an_output_through_a_missing_directory_is_still_the_input(tmp_path, source_arg):
    source = _artifact(tmp_path / "source.json")
    before = source.read_bytes()
    out = f"{tmp_path}/missing/../source.json"
    res = _cli(["analyze", source_arg, "--json-out", out], source)
    assert res.returncode == 2, (res.stdout, res.stderr)
    assert REFUSED in _text(res.stderr)
    assert source.read_bytes() == before


@needs_dev_fd
def test_two_descriptors_of_one_pipe_are_the_same_file():
    read, write = os.pipe()
    second = os.dup(read)
    other_read, other_write = os.pipe()
    try:
        with pytest.raises(typer.BadParameter, match=REFUSED):
            cli_mod._distinct_paths([Path(f"/dev/fd/{read}")], [Path(f"/dev/fd/{second}")])
        cli_mod._distinct_paths([Path(f"/dev/fd/{read}")], [Path(f"/dev/fd/{other_read}")])
    finally:
        for fd in (read, write, second, other_read, other_write):
            os.close(fd)


@needs_dev_fd
def test_a_relative_symlink_whose_absolute_spelling_is_too_long(tmp_path, monkeypatch, opened):
    # macOS accepts 1024 bytes: the relative name opens, the absolute one does not.
    # Python 3.13 and later missed this without the fix; 3.12 did not.
    source, fd = opened
    monkeypatch.chdir(tmp_path)
    while len(os.getcwd()) < 905:
        name = "d" * min(200, 905 - len(os.getcwd()))
        os.mkdir(name)
        monkeypatch.chdir(name)
    link = Path("l" * 150)
    link.symlink_to(f"/dev/fd/{fd}")
    with pytest.raises(typer.BadParameter, match=REFUSED):
        cli_mod._distinct_paths([link], [source])
    with pytest.raises(typer.BadParameter, match=REFUSED):
        cli_mod._discover_artifacts([link], exclude=source)


@needs_dev_fd
def test_links_that_are_too_long_once_joined(tmp_path, opened):
    source, fd = opened
    (tmp_path / "last").symlink_to(f"/dev/fd/{fd}")
    (tmp_path / "middle").symlink_to("./" * 275 + "last")
    (tmp_path / "first").symlink_to("./" * 275 + "middle")
    with pytest.raises(typer.BadParameter, match=REFUSED):
        cli_mod._distinct_paths([tmp_path / "first"], [source])
    with pytest.raises(typer.BadParameter, match=REFUSED):
        cli_mod._discover_artifacts([tmp_path / "first"], exclude=source)


@macos_only
@pytest.mark.parametrize("spelling", ["/DEV/fd/{}", "/dev/fd/{wide}"])
def test_other_spellings_of_a_descriptor_match_the_descriptor(tmp_path, opened, spelling):
    _, fd = opened
    link = tmp_path / "link"
    link.symlink_to(spelling.format(fd, wide=fd + 2**32))
    with pytest.raises(typer.BadParameter, match=REFUSED):
        cli_mod._distinct_paths([Path(f"/dev/fd/{fd}")], [link])


@needs_dev_fd
def test_an_output_through_a_missing_directory_to_a_descriptor_link(tmp_path, opened):
    source, fd = opened
    (tmp_path / "link").symlink_to(f"/dev/fd/{fd}")
    out = Path(f"{tmp_path}/missing/../link")
    with pytest.raises(typer.BadParameter, match=REFUSED):
        cli_mod._distinct_paths([source], [out])
    with pytest.raises(typer.BadParameter, match=REFUSED):
        cli_mod._discover_artifacts([source], exclude=out)


@macos_only
def test_a_descriptor_link_from_a_deleted_working_directory(tmp_path, monkeypatch, opened):
    # The message is not asserted: 3.14 refuses because it cannot resolve the relative path.
    source, fd = opened
    (tmp_path / "link").symlink_to(f"/dev/fd/{fd}")
    gone = tmp_path / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    gone.rmdir()
    with pytest.raises(typer.BadParameter):
        cli_mod._distinct_paths([Path("../link")], [source])


@needs_dev_fd
def test_a_directory_descriptor_the_system_cannot_reach_is_kept_as_named(tmp_path):
    # Expanding it as an empty directory would drop an input the user named.
    fd = os.open(tmp_path, os.O_RDONLY)
    try:
        named = Path(f"{tmp_path}/missing/../../../../../../../../../../dev/fd/{fd}")
        assert cli_mod._discover_artifacts([named]) == ([(named, True)], [])
    finally:
        os.close(fd)


def test_an_output_link_that_leads_below_itself_is_left_out_of_a_scan(tmp_path):
    # Resolving it again gives another path, so --out must be resolved once.
    kept = _artifact(tmp_path / "cohort" / "kept.json")
    out = kept.parent / "report.json"
    out.symlink_to("report.json/sub")
    try:
        out.resolve()
    except (OSError, RuntimeError):
        pytest.skip("this Python refuses to resolve the loop")
    assert cli_mod._discover_artifacts([kept.parent], exclude=out) == ([(kept, False)], [])


def test_a_long_chain_of_directory_links_is_not_a_crash(tmp_path):
    # Python 3.12's realpath recurses once per link.
    (tmp_path / "d0").mkdir()
    for i in range(1050):
        (tmp_path / f"d{i + 1}").symlink_to(f"d{i}")
    named = tmp_path / "d1050" / "a.json"
    assert cli_mod._descriptor(named) is None
    assert cli_mod._discover_artifacts([named]) == ([(named, True)], [])


@pytest.mark.skipif(sys.version_info >= (3, 14), reason="Path.exists() hides the error there")
def test_an_over_long_directory_before_dot_dot_is_still_an_error(tmp_path):
    first, second = _artifact(tmp_path / "a.json"), _artifact(tmp_path / "b.json")
    with pytest.raises(typer.BadParameter, match="cannot resolve a path"):
        cli_mod._distinct_paths([first], [tmp_path / ("z" * 300) / ".." / second.name])


@needs_dev_fd
def test_an_over_long_output_beside_a_descriptor_input_is_a_usage_error(tmp_path):
    source = _artifact(tmp_path / "source.json")
    before = source.read_bytes()
    res = _cli(["analyze", "/dev/stdin", "--json-out", tmp_path / ("x" * 300)], source)
    assert res.returncode == 2, (res.stdout, res.stderr)
    assert "Traceback" not in res.stderr
    assert source.read_bytes() == before


@needs_dev_fd
@pytest.mark.parametrize("number", [str(2**32 + 999), "9" * 4301], ids=["wide", "digit-limit"])
@pytest.mark.parametrize("command", ["analyze", "summarize"])
def test_a_descriptor_number_out_of_range_is_not_a_crash(tmp_path, number, command):
    source = _artifact(tmp_path / "source.json")
    out = tmp_path / "out.json"
    args = {"analyze": ["analyze", f"/dev/fd/{number}", "--json-out", out],
            "summarize": ["summarize", "error", f"/dev/fd/{number}", "--out", out]}[command]
    res = _cli(args, source)
    assert res.returncode == 2, (res.stdout, res.stderr)
    assert "Traceback" not in res.stderr
    assert not out.exists()


@macos_only
@pytest.mark.parametrize("descriptor_is", ["scanned", "output"])
def test_strict_still_refuses_a_second_name_reached_through_a_descriptor(tmp_path, descriptor_is):
    # macOS only: on Linux a scanned symlink to the descriptor resolves to --out itself.
    cohort = tmp_path / "cohort"
    _artifact(cohort / "kept.json", "kept")
    elsewhere = _artifact(tmp_path / "elsewhere" / "report.json", "report")
    link = tmp_path / "out.json" if descriptor_is == "output" else cohort / "scanned.json"
    link.symlink_to("/dev/stdin")
    if descriptor_is == "output":
        (cohort / "scanned.json").hardlink_to(elsewhere)
        out = link
    else:
        (tmp_path / "second-name.json").hardlink_to(elsewhere)
        out = elsewhere
    before = elsewhere.read_bytes()
    res = _cli(["summarize", "error", "--strict", cohort, "--out", out], elsewhere)
    assert res.returncode == 2, (res.stdout, res.stderr)
    err = _text(res.stderr)
    warning = "left out 1 file(s) that are the --out file under another name (a hardlink): scanned.json"
    assert err.index(warning) < err.index("--strict: 1 discovered file(s) are the --out file")
    assert elsewhere.read_bytes() == before
