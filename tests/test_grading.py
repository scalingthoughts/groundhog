"""PASS_TO_PASS grading: broken means failed or vanished, not merely renamed."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from groundhog.validate import grade  # noqa: E402

P, F, E = "PASSED", "FAILED", "ERROR"


def test_everything_passing_is_clean():
    assert grade({"t::a": P, "t::b": P}, ["t::a"], ["t::b"]) == (True, [], [])


def test_a_failing_or_erroring_old_test_is_broken():
    target, broken, renamed = grade({"t::a": P, "t::b": F, "t::c": E}, ["t::a"], ["t::b", "t::c"])
    assert target and broken == ["t::b", "t::c"] and renamed == []


def test_a_vanished_test_is_broken():
    assert grade({"t::a": P}, ["t::a"], ["t::gone"]) == (True, ["t::gone"], [])


def test_the_click_version_id_is_renamed_not_broken():
    # The real case from the hard-task run: the ID embeds the installed
    # package version, which differs between validation and grading.
    old = "tests/test_deprecations.py::test_attr_deprecated[click-__version__-8.5.0.dev0]"
    new = "tests/test_deprecations.py::test_attr_deprecated[click-__version__-8.2.1]"
    kept = "tests/test_deprecations.py::test_attr_deprecated[click-safecall-_safecall]"
    results = {new: P, kept: P, "tests/test_x.py::test_target": P}
    target, broken, renamed = grade(results, ["tests/test_x.py::test_target"], [old, kept])
    assert target and broken == [] and renamed == [old]


def test_a_renamed_test_that_fails_is_still_broken():
    results = {"t::p[new]": F, "t::a": P}
    assert grade(results, ["t::a"], ["t::p[old]"]) == (True, ["t::p[old]"], [])


def test_one_new_name_excuses_only_one_missing_name():
    results = {"t::p[x]": P, "t::a": P}
    target, broken, renamed = grade(results, ["t::a"], ["t::p[1]", "t::p[2]"])
    assert renamed == ["t::p[1]"] and broken == ["t::p[2]"]


def test_an_expected_name_cannot_excuse_another():
    # t::p[2] passing is expected in its own right; it must not cover t::p[1].
    results = {"t::p[2]": P, "t::a": P}
    assert grade(results, ["t::a"], ["t::p[1]", "t::p[2]"]) == (True, ["t::p[1]"], [])


def test_a_renamed_target_test_still_counts_as_met():
    assert grade({"t::f[new]": P}, ["t::f[old]"], []) == (True, [], ["t::f[old]"])


def test_unparametrized_tests_are_never_excused():
    assert grade({"t::other": P, "t::a": P}, ["t::a"], ["t::gone"]) == (True, ["t::gone"], [])


def test_same_size_edit_is_not_graded_from_stale_bytecode(tmp_path, monkeypatch):
    """A .pyc is trusted when the source's whole-second mtime and size match.

    An agent that changes `return 1` to `return 2` within a second of the last
    test run must be graded on the new code, not the cached old one.
    """
    import os
    import sys

    from groundhog.validate import run

    # Bytecode must be written for the bug to exist; some shells turn it off.
    monkeypatch.delenv("PYTHONDONTWRITEBYTECODE", raising=False)
    (tmp_path / "lib.py").write_text("def f():\n    return 1\n")
    (tmp_path / "test_lib.py").write_text("from lib import f\n\ndef test_f():\n    assert f() == 2\n")
    cmd = f"{sys.executable} -m pytest -q -p no:cacheprovider test_lib.py"
    assert not run(cmd, tmp_path, 60).passed
    stamp = (tmp_path / "lib.py").stat()
    (tmp_path / "lib.py").write_text("def f():\n    return 2\n")
    # Same size, and the same mtime as the compiled version: exactly what a
    # fast edit looks like to Python's bytecode check.
    os.utime(tmp_path / "lib.py", ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert run(cmd, tmp_path, 60).passed
