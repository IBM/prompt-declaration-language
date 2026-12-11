# PDL error-case corpus

Golden tests for what a user sees when their PDL program is wrong. Each entry is
a small broken program, run through the real `pdl` (or `pdl-lint`) command, with
its exit code, stdout and stderr recorded. A change to an error message shows up
as a diff of these recordings, in the same commit as the code that caused it.

The recordings describe PDL as it behaves today, faults included: a message that
leaks a Python traceback, or a run that exits 0 when it should not, is recorded
as it is, so that the commit that fixes it shows the fix.

## Layout

```
corpus/<ERROR-ID>/
    case.json      how to run it and what exit code to expect
    prog.pdl       the reproducer (plus any sibling files it needs)
    expected.txt   golden transcript: exit code + stdout + stderr, normalized
```

`<ERROR-ID>` names the kind of error, grouped by where it arises:

| Prefix | Area |
| --- | --- |
| `E-CLI` | the command line: the program path, `-d`/`-f` data, model defaults |
| `E-PARSE` | reading the program: YAML syntax, encoding, repeated keys |
| `E-SCHEMA` | the program parses as YAML but is not a valid PDL program |
| `E-EXPR` | `${ ... }` expressions |
| `E-TYPE` | `spec:` and function-argument type checks |
| `E-RUNTIME` | everything else that fails while the program runs |
| `E-CODE` | `code:` blocks (Python, shell commands, nested PDL) |
| `E-PARSER` | `parser:` on a block's result |
| `E-MODEL` | model calls |
| `E-LINT` | `pdl-lint` |

An ID may need more than one entry, in which case the extras take the ID plus a
hyphenated suffix naming the variant: `E-SCHEMA-009-object` is the
mapping-expected variant of `E-SCHEMA-009`.

## Running

```bash
pytest tests/errors/                      # everything
pytest tests/errors/ -k E-SCHEMA          # one area
python tests/errors/regen.py E-PARSE      # rewrite goldens after a change
```

Regenerating is not a rubber stamp: **read the diff**. A golden diff is the
record of what users now see and belongs in the same commit as the code that
caused it.

## What the harness guarantees

**Offline.** `sitecustomize_stub/sitecustomize.py` goes on `PYTHONPATH` and
patches `socket.connect` to raise on any non-loopback address. An entry that
tries to reach the network fails rather than hanging or silently passing in CI.
`E-MODEL-*` entries get their failures from a LiteLLM stub selected by
`PDL_TEST_MODEL`.

**Deterministic.** Scrubbed environment, fixed `TZ`, fixed `PYTHONHASHSEED`, a
private working directory per run, and normalization of paths, addresses and
timings.

**The same on every Python version CI runs** (3.11 to 3.15). A Python traceback
is kept but shortened: its header, its final exception line, and any frame from
the user's own code (`<code-block>`, a Jinja expression) stay, and each run of
frames from PDL or a library becomes one `  ...` line. Those frames, and the
caret lines under them, are printed differently by each version. See
`_collapse_tracebacks` in `harness.py`.

## Flags for known faults

Both make a fix impossible to miss: when the fault goes away, a test fails until
the flag is removed, so the case file records the fix too.

`"traceback_expected": true` marks an entry whose output exposes a Python
traceback today. `test_no_traceback` asserts that no entry does, and treats a
flagged one as an expected failure.

`"unstable_order": true` marks an entry whose output order varies with the hash
seed. The harness pins the seed to keep goldens stable, which would otherwise
hide the problem; `test_order_instability_is_real` reruns the entry under six
seeds and fails if the instability has gone.

## Adding an entry

1. `mkdir corpus/E-THING-001` and write `prog.pdl`.
2. Write `case.json` with `title` and `expect_exit`.
3. `python tests/errors/regen.py E-THING-001`, then read the golden.
4. Set `traceback_expected` if the golden shows a traceback.

Other `case.json` keys: `entry` (`pdl`, `pdl-lint`, or `python-m-pdl`), `argv`,
`env`, `cwd` (a subdirectory to run in, for behaviour that depends on where the
project root is), and `skip` (with the reason). `argv` entries may contain
`{WORKDIR}`, replaced with the run directory, for cases that need an absolute
path.

The `.pdl` files here are broken on purpose, so repo-wide sweeps skip this
directory: see `tests/pdl_files.py`, and the `[tool.pdl-lint]` ignore list in
`pyproject.toml`.
