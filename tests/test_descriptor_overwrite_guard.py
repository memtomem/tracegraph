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
                # Path drops "./", so a chain that is too long once joined is followed too.
                path = os.fspath(Path(os.path.dirname(path), readlink(path)))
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
    restart.kind = request.param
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


# --- other ways to spell a descriptor (#260): the system is asked, not the spelling ---


def _both_guards(input_path, output_path):
    """Whether each guard refuses the pair as an overwrite."""
    answers = []
    for check in (
        lambda: cli_mod._distinct_paths([input_path], [output_path]),
        lambda: cli_mod._discover_artifacts([input_path], exclude=output_path),
    ):
        try:
            check()
            answers.append(False)
        except typer.BadParameter as exc:
            assert REFUSED in str(exc), exc
            answers.append(True)
    return answers


def _spelled(spelling, fd):
    return spelling.format(fd, wide=fd + 2**32)


def _assert_reaches(path, source, other):
    for pair in ((path, source), (source, path)):
        assert _both_guards(*pair) == [True, True], pair
    for pair in ((path, other), (other, path)):
        assert _both_guards(*pair) == [False, False], pair


SPELLINGS = pytest.mark.parametrize("spelling", ["/DEV/fd/{}", "/dev/fd/{wide}", "/DEV/fd/{wide}"])


@macos_only
@SPELLINGS
@pytest.mark.parametrize("reached", ["direct", "symlink", "missing-directory"])
def test_other_spellings_reach_the_file_behind_the_descriptor(tmp_path, opened, spelling, reached):
    source, fd = opened
    path = Path(_spelled(spelling, fd))
    if reached != "direct":
        (tmp_path / "link").symlink_to(path)
        path = tmp_path / "link"
    if reached == "missing-directory":
        path = Path(f"{tmp_path}/missing/../link")
    _assert_reaches(path, source, _artifact(tmp_path / "other.json"))


@macos_only
@SPELLINGS
def test_other_spellings_of_a_write_only_descriptor(tmp_path, spelling):
    source = _artifact(tmp_path / "source.json")
    fd = os.open(source, os.O_WRONLY)
    try:
        path = Path(_spelled(spelling, fd))
        _assert_reaches(path, source, _artifact(tmp_path / "other.json"))
    finally:
        os.close(fd)


@macos_only
@pytest.mark.parametrize("spelling", ["/dev/fd/0", "/DEV/fd/0", f"/dev/fd/{2**32}"])
@pytest.mark.parametrize("command", ["analyze", "summarize"])
def test_a_command_keeps_the_input_behind_any_spelling(tmp_path, command, spelling):
    source = _artifact(tmp_path / "source.json")
    before = source.read_bytes()
    args = {"analyze": ["analyze", spelling, "--json-out", source],
            "summarize": ["summarize", "error", spelling, "--out", source]}[command]
    res = _cli(args, source)
    assert source.read_bytes() == before
    assert res.returncode == 2, (res.stdout, res.stderr)
    assert REFUSED in _text(res.stderr)


@macos_only
@pytest.mark.parametrize("end", ["DEV/fd/{}", "DEV/stdin"])
def test_a_long_chain_of_links_to_another_spelling(tmp_path, opened, end):
    source, fd = opened
    (tmp_path / "middle").symlink_to("./" * 275 + "../" * 60 + end.format(fd))
    (tmp_path / "first").symlink_to("./" * 275 + "middle")
    stdin = os.dup(0)
    os.dup2(fd, 0)
    try:
        _assert_reaches(tmp_path / "first", source, _artifact(tmp_path / "other.json"))
    finally:
        os.dup2(stdin, 0)
        os.close(stdin)


@macos_only
def test_a_long_chain_to_a_misreported_descriptor(tmp_path, opened, misreported):
    # _descriptor cannot follow it: the links are too long once joined.
    source, fd = opened
    (tmp_path / "last").symlink_to(f"/dev/fd/{fd}")
    (tmp_path / "middle").symlink_to("./" * 275 + "last")
    first = tmp_path / "first"
    first.symlink_to("./" * 275 + "middle")
    assert cli_mod._descriptor(first) is None
    if misreported.kind != "symlink":
        with pytest.raises(OSError):
            for _ in range(3):
                os.stat(first)
    for inputs, output in (([first], source), ([source], first)):
        misreported()
        with pytest.raises(typer.BadParameter, match=REFUSED):
            cli_mod._distinct_paths(inputs, [output])
    misreported()
    with pytest.raises(typer.BadParameter, match=REFUSED):
        cli_mod._discover_artifacts([first], exclude=source)


@macos_only
@SPELLINGS
def test_a_second_hardlink_scanned_through_another_spelling_is_named(tmp_path, opened, spelling):
    # --strict refuses what is named here, so it must not be left out silently.
    source, fd = opened
    (tmp_path / "second-name.json").hardlink_to(source)
    cohort = tmp_path / "cohort"
    kept = _artifact(cohort / "kept.json")
    scanned = cohort / "scanned.json"
    scanned.symlink_to(_spelled(spelling, fd))
    assert cli_mod._discover_artifacts([cohort], exclude=source) == ([(kept, False)], [scanned])


@macos_only
def test_a_path_realpath_guesses_wrong_is_judged_by_the_file_it_opens(
    tmp_path, monkeypatch, opened
):
    # From this directory, realpath on Python 3.13 and later takes link/../d for ./d.
    source, fd = opened
    other = _artifact(tmp_path / "other.json")
    other_fd = os.open(other, os.O_RDONLY)
    monkeypatch.chdir(tmp_path)
    while len(os.getcwd()) < 905:
        name = "d" * min(200, 905 - len(os.getcwd()))
        os.mkdir(name)
        monkeypatch.chdir(name)
    os.makedirs("real/sub")
    os.mkdir("real/d")
    link = "l" * 150
    os.symlink("real/sub", link)
    os.symlink("/DEV/fd", "d")
    os.symlink(f"/dev/fd/{fd}", f"real/d/{other_fd}")
    path = Path(f"{link}/../d/{other_fd}")
    try:
        assert os.path.samestat(os.fstat(fd), source.stat())
        with pytest.raises(typer.BadParameter, match=REFUSED):
            cli_mod._distinct_paths([path], [source])
        cli_mod._distinct_paths([path], [other])
        with pytest.raises(typer.BadParameter, match=REFUSED):
            cli_mod._distinct_paths([source], [path])
        cli_mod._distinct_paths([other], [path])
    finally:
        os.close(other_fd)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs FIFOs")
@pytest.mark.parametrize("platform", [sys.platform, "linux"])
def test_the_guard_opens_nothing_but_a_descriptor_node(tmp_path, monkeypatch, platform):
    # Opening a FIFO wakes its writer, and a terminal can become the controlling one.
    fifo, link = tmp_path / "fifo", tmp_path / "link"
    os.mkfifo(fifo)
    link.symlink_to(fifo)
    ordinary = _artifact(tmp_path / "a.json")

    def refuse(path, *args, **kwargs):
        raise AssertionError(f"opened {path}")

    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(os, "open", refuse)
    for path in (fifo, link, ordinary, tmp_path, tmp_path / "new.json", Path("/dev/null"),
                 Path("/dev/tty")):
        assert cli_mod._opened_descriptor(path) is None


@needs_dev_fd
def test_off_macos_a_descriptor_is_not_opened(monkeypatch, opened):
    def refuse(path, *args, **kwargs):
        raise AssertionError(f"opened {path}")

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "open", refuse)
    assert cli_mod._opened_descriptor(Path(f"/dev/fd/{opened[1]}")) is None


@macos_only
def test_asking_the_system_leaves_the_descriptors_alone(opened):
    import fcntl  # not on every platform

    source, fd = opened
    before = sorted(os.listdir("/dev/fd")), fcntl.fcntl(fd, fcntl.F_GETFL)
    for path in (f"/DEV/fd/{fd}", f"/dev/fd/{fd + 2**32}", f"/dev/fd/{fd}"):
        found = cli_mod._opened_descriptor(Path(path))
        assert found is not None and os.path.samestat(found, source.stat())
    assert (sorted(os.listdir("/dev/fd")), fcntl.fcntl(fd, fcntl.F_GETFL)) == before


@macos_only
@pytest.mark.parametrize("answer", ["symlink", errno.EBADF, errno.EINVAL])
def test_a_misreported_node_is_still_opened(monkeypatch, opened, answer):
    # What os.stat was seen to answer while other processes look up /dev/fd.
    source, fd = opened
    want = source.stat()
    read, write = os.pipe()
    nodes = [Path(f"/DEV/fd/{n}") for n in (fd, read)]
    real = os.stat

    def misreporting(path, *args, **kwargs):
        if path not in nodes:
            return real(path, *args, **kwargs)
        if answer == "symlink":
            return os.stat_result((stat.S_IFLNK | 0o755, *real(path)[1:]))
        raise OSError(answer, os.strerror(answer), str(path))

    monkeypatch.setattr(os, "stat", misreporting)
    try:
        found = cli_mod._opened_descriptor(nodes[0])
        assert found is not None and os.path.samestat(found, want)
        assert cli_mod._opened_descriptor(nodes[1]) is None  # a pipe is not a file to protect
    finally:
        os.close(read)
        os.close(write)


@macos_only
@pytest.mark.parametrize("fails", ["open", "fstat"])
def test_a_descriptor_that_cannot_be_asked_is_refused(tmp_path, monkeypatch, opened, fails):
    # Out of descriptors for a moment, say: the file is unknown, so writing is not safe.
    source, fd = opened
    path = Path(f"/DEV/fd/{fd}")
    file = source.stat()
    real = getattr(os, fails)

    def failing(target, *args, **kwargs):
        if fails == "open":
            hit = target == path and not args[0] & os.O_WRONLY
        else:  # Python itself calls fstat on what it opens
            hit = os.path.samestat(real(target), file)
        if not hit:
            return real(target, *args, **kwargs)
        raise OSError(errno.ENFILE, os.strerror(errno.ENFILE))

    monkeypatch.setattr(os, fails, failing)
    for check in (
        lambda: cli_mod._distinct_paths([path], [source]),
        lambda: cli_mod._distinct_paths([source], [path]),
        lambda: cli_mod._discover_artifacts([path], exclude=source),
        lambda: cli_mod._discover_artifacts([source], exclude=path),
    ):
        with pytest.raises(typer.BadParameter, match="cannot resolve a path"):
            check()


@macos_only
@pytest.mark.parametrize("code", [errno.EBADF, errno.EINVAL, errno.EIO])
def test_a_failed_lookup_of_dev_fd_itself_opens_nothing(tmp_path, monkeypatch, code):
    ordinary = _artifact(tmp_path / "a.json")
    real = os.stat

    def failing(path, *args, **kwargs):
        if path == "/dev/fd":
            raise OSError(code, os.strerror(code), path)
        return real(path, *args, **kwargs)

    def refuse(path, *args, **kwargs):
        raise AssertionError(f"opened {path}")

    monkeypatch.setattr(os, "stat", failing)
    monkeypatch.setattr(os, "open", refuse)
    assert cli_mod._opened_descriptor(ordinary) is None


@macos_only
def test_a_scan_asks_about_the_output_once(tmp_path, monkeypatch, opened):
    _, fd = opened
    cohort = [_artifact(tmp_path / "cohort" / f"{i}.json") for i in range(5)]
    out = Path(f"/DEV/fd/{fd}")
    asked = []
    real = cli_mod._opened_descriptor
    monkeypatch.setattr(cli_mod, "_opened_descriptor", lambda p: asked.append(p) or real(p))
    cli_mod._discover_artifacts([tmp_path / "cohort"], exclude=out)
    assert sorted(asked) == sorted([out, *cohort])


@needs_dev_fd
def test_one_failed_lookup_of_the_output_does_not_last_for_the_whole_scan(
    tmp_path, monkeypatch, opened
):
    source, fd = opened
    cohort = tmp_path / "cohort"
    _artifact(cohort / "kept.json")
    out = os.path.realpath(source)
    real, failed = os.stat, []

    def failing_once(path, *args, **kwargs):
        if path == out and not failed:
            failed.append(path)
            raise OSError(errno.EIO, os.strerror(errno.EIO), path)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", failing_once)
    with pytest.raises(typer.BadParameter, match=REFUSED):
        cli_mod._discover_artifacts([cohort, Path(f"/dev/fd/{fd}")], exclude=source)
    assert failed


@macos_only
@SPELLINGS
def test_a_second_hardlink_is_not_left_out_when_its_descriptor_cannot_be_asked_again(
    tmp_path, monkeypatch, opened, spelling
):
    # The scan has matched it to --out; only its link count is asked for once more.
    source, fd = opened
    (tmp_path / "second-name.json").hardlink_to(source)
    scanned = tmp_path / "cohort" / "scanned.json"
    scanned.parent.mkdir()
    scanned.symlink_to(_spelled(spelling, fd))
    real, calls = os.open, []

    def failing_later(path, *args, **kwargs):
        if path == scanned:
            calls.append(path)
            if len(calls) > 1:
                raise OSError(errno.ENFILE, os.strerror(errno.ENFILE))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", failing_later)
    with pytest.raises(typer.BadParameter, match="cannot resolve a path"):
        cli_mod._discover_artifacts([scanned.parent], exclude=source)
    assert len(calls) > 1


@macos_only
def test_a_closed_descriptor_or_a_nul_byte_has_no_file(tmp_path):
    fd = os.open(tmp_path, os.O_RDONLY)
    os.close(fd)
    for path in (f"/DEV/fd/{fd}", f"/dev/fd/{fd + 2**32}", "a\0b"):
        assert cli_mod._opened_descriptor(Path(path)) is None
