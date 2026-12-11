"""Golden tests for what a user sees when their PDL program is wrong.

Each corpus entry is run in a private working directory with a scrubbed,
offline environment and its transcript is diffed against ``expected.txt``.

Regenerate goldens after an intentional change to a message::

    python tests/errors/regen.py            # every entry
    python tests/errors/regen.py E-PARSE    # entries whose ID starts with this

Then read the diff. A golden diff is the point of this suite: it is the record
of what the user now sees, and it belongs in the same commit as the code change.
"""

from __future__ import annotations

import pytest

from .harness import Case, has_traceback, load_cases, run_case

CASES = load_cases()
CASE_IDS = [c.id for c in CASES]

_TRANSCRIPTS: dict[str, str] = {}


def _transcript(case: Case, tmp_path_factory: pytest.TempPathFactory) -> str:
    """One run per entry, shared by every test that reads its transcript.

    Each run is a fresh `pdl` process, which dominates the suite's time, and
    the golden, exit-code and traceback checks all read the same output.
    """
    if case.skip:
        pytest.skip(case.skip)
    if case.id not in _TRANSCRIPTS:
        workdir = tmp_path_factory.mktemp(case.id)
        _TRANSCRIPTS[case.id] = run_case(case, workdir)
    return _TRANSCRIPTS[case.id]


def test_corpus_is_not_empty():
    assert CASES, "no corpus entries found under tests/errors/corpus/"


@pytest.mark.parametrize("case", CASES, ids=CASE_IDS)
def test_golden(case: Case, tmp_path_factory: pytest.TempPathFactory):
    """The output matches its recorded golden transcript."""
    actual = _transcript(case, tmp_path_factory)
    if not case.golden_path.exists():
        pytest.fail(
            f"{case.id}: no golden yet. Run `python tests/errors/regen.py {case.id}`"
            f" and review the result.\n\n{actual}"
        )
    expected = case.golden_path.read_text(encoding="utf-8")
    assert actual == expected, (
        f"{case.id} output changed.\n"
        f"If this is intentional, run `python tests/errors/regen.py {case.id}`"
        f" and commit the golden alongside the code change."
    )


@pytest.mark.parametrize("case", CASES, ids=CASE_IDS)
def test_exit_code(case: Case, tmp_path_factory: pytest.TempPathFactory):
    """The entry exits with the code its case declares."""
    if case.expect_exit is None:
        pytest.skip("case does not pin an exit code")
    actual = _transcript(case, tmp_path_factory)
    assert f"$ exit: {case.expect_exit}\n" in actual


@pytest.mark.parametrize("case", CASES, ids=CASE_IDS)
def test_no_traceback(case: Case, tmp_path_factory: pytest.TempPathFactory):
    """No entry exposes a Python traceback to the user.

    Entries known to do so today carry `"traceback_expected": true` and are
    expected failures. When a fix removes the traceback, this test fails until
    the flag is removed, so the case file records the fix as well.
    """
    actual = _transcript(case, tmp_path_factory)
    leaked = has_traceback(actual)
    if case.traceback_expected:
        if not leaked:
            pytest.fail(
                f"{case.id} no longer shows a traceback. Remove "
                f'"traceback_expected" from its case.json.'
            )
        pytest.xfail(f"{case.id} is a known traceback leak")
    assert not leaked, f"{case.id} exposed a Python traceback to the user:\n\n{actual}"


# Entries whose output is assembled from unordered set operations. Pinned
# separately because the harness fixes PYTHONHASHSEED to keep goldens stable,
# which would otherwise hide the instability from this suite entirely.
_ORDER_SENSITIVE = [c for c in CASES if c.unstable_order]


@pytest.mark.parametrize("case", _ORDER_SENSITIVE, ids=[c.id for c in _ORDER_SENSITIVE])
def test_order_instability_is_real(case: Case, tmp_path_factory):
    """The `unstable_order` flag is still true, rather than a stale annotation.

    When a fix makes the output order stable, this fails until the flag is
    removed.
    """
    seen = set()
    for seed in range(6):
        rundir = tmp_path_factory.mktemp(f"{case.id}-seed{seed}")
        seen.add(run_case(case, rundir, hash_seed=str(seed)))
    assert len(seen) > 1, (
        f"{case.id} is flagged unstable_order but produced identical output "
        'across six hash seeds; remove "unstable_order" from its case.json.'
    )
