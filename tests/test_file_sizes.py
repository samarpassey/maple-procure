"""A ratchet on file length.

Long files are where design problems hide: once a module passes a few hundred lines nobody
reads it whole, and it only ever grows. This test makes that a build failure rather than a
good intention. Raising a cap is allowed — but it has to be a deliberate, reviewable diff,
which is the whole point.
"""

from __future__ import annotations

from pathlib import Path

MAX_LINES = 250
ROOT = Path(__file__).resolve().parents[1]
SEARCH_DIRS = ("src", "tests")


def python_files() -> list[Path]:
    return sorted(
        path
        for directory in SEARCH_DIRS
        for path in (ROOT / directory).rglob("*.py")
        if ".venv" not in path.parts
    )


def test_no_python_file_exceeds_the_cap():
    oversized = {
        path.relative_to(ROOT).as_posix(): len(path.read_text(encoding="utf-8").splitlines())
        for path in python_files()
        if len(path.read_text(encoding="utf-8").splitlines()) > MAX_LINES
    }
    assert not oversized, (
        f"file(s) over {MAX_LINES} lines: {oversized}. Split the module, or raise MAX_LINES "
        "deliberately in this test."
    )


def test_files_are_actually_being_checked():
    # Guards against the cap silently passing because the glob found nothing.
    assert len(python_files()) >= 5
