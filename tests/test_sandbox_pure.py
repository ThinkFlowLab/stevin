"""The sandbox's argv builders and request checks (fast; runs nothing)."""

import re
from pathlib import Path

import pytest

from sandbox import docker as dk
from sandbox.chain import Limits
from sandbox.runner import collect_files, python_spec


def test_python_spec_writes_the_program_and_grants_only_its_directory(tmp_path):
    s = python_spec("print(1)", scratch_root=tmp_path, limits=Limits(), files={"data.csv": b"1,2"}, venv=Path("/venv"), run_id="abc")
    assert (tmp_path / "abc" / "work" / "main.py").read_text() == "print(1)" and (s.cwd / "data.csv").read_bytes() == b"1,2"
    assert s.rwx == (s.cwd,) and s.meta == tmp_path / "abc" / "report.json" and s.meta.parent not in s.rwx
    assert s.argv == ("/venv/bin/python", "-I", "main.py") and s.unit == "stevin-abc"
    assert s.env["HOME"] == str(s.cwd) and s.env["TMPDIR"] == str(s.cwd) and s.env["MPLBACKEND"] == "Agg"


@pytest.mark.parametrize("name", ["../x", "a/b", ".hidden", "main.py"])
def test_input_file_names_cannot_leave_the_directory(tmp_path, name):
    with pytest.raises(ValueError):
        python_spec("pass", scratch_root=tmp_path, limits=Limits(), files={name: b"x"}, venv=Path("/venv"))


def test_files_handed_back_are_small_plain_and_not_the_inputs(tmp_path):
    (tmp_path / "main.py").write_text("x")
    (tmp_path / "plot.png").write_bytes(b"p" * 100)
    (tmp_path / "big.bin").write_bytes(b"b" * 5000)
    (tmp_path / ".cache").write_text("c")
    (tmp_path / "link").symlink_to("/etc/passwd")
    assert list(collect_files(tmp_path, max_bytes=1000)) == ["plot.png"]


def test_the_container_has_no_network_no_swap_no_capabilities_and_a_fixed_image():
    spec = dk.ContainerSpec(name="stevin-x", image="stevin-sandbox-sage:1", work=Path("/scratch/x/work"), command=dk.LANGUAGES["sage"][1],
                            limits=Limits(memory_mb=1024), cpus=7, uid=1000, gid=1000)
    argv = dk.docker_argv(spec)
    pairs = dict(zip(argv, argv[1:]))
    assert pairs["--network"] == "none" and pairs["--memory"] == pairs["--memory-swap"] == "1024m"
    assert pairs["--cap-drop"] == "ALL" and pairs["--security-opt"] == "no-new-privileges" and pairs["--user"] == "1000:1000"
    assert "--read-only" in argv and "--rm" in argv and "--privileged" not in argv
    assert pairs["-v"] == "/scratch/x/work:/work" and argv.count("-v") == 1             # one mount, the scratch directory
    assert argv[argv.index("stevin-sandbox-sage:1") + 1:] == ["main.sage"]          # the image, then only our own arguments


def test_rootless_docker_is_read_from_its_security_options():
    """Rootless Docker shifts user IDs: only the container's uid 0 (the user outside) can write the bind-mounted work
    directory, so there the container runs as 0:0; rootful Docker keeps the service's own user."""
    assert dk.is_rootless('["name=seccomp,profile=builtin","name=rootless","name=cgroupns"]')
    assert dk.is_rootless("[name=seccomp,profile=builtin name=rootless name=cgroupns]")      # Go's printed list
    assert not dk.is_rootless('["name=apparmor","name=seccomp,profile=builtin","name=cgroupns"]')
    assert not dk.is_rootless("") and not dk.is_rootless("null")
    d = dk.Docker("img", cpus=1)
    assert d.user(1001, 1001) == (1001, 1001)
    d.rootless = True
    assert d.user(1001, 1001) == (0, 0)


def test_every_container_language_has_a_fixed_command():
    """No placeholder (`{}`, `{name}`) is left to fill; awk's own braces hold statements."""
    for lang, (fname, cmd) in dk.LANGUAGES.items():
        assert fname.startswith("main.") and cmd[0] == dk.SAGE and not any(re.search(r"\{\w*\}", c) for c in cmd), lang
