# Experiment B harness (`gnosis` G1–G5)

A harness for comparing two kinds of evaluation of the same candidate work on
five three-step tasks (`G1`–`G5`) over `gnosis`:

- an unprivileged model judge that reads the submission (`--class model` receipts), and
- a mechanical oracle that executes it (`--class mechanical` receipts).

Submissions and receipts are recorded in a ket store, and the scoreboard is
computed from ket's warrant audit of that store.

## Status

- **No experiment results are committed here.** The only numbers the harness
  produces today come from `rehearse`, which runs hand-written fixtures (one
  reference solution and one deliberately buggy mutant per task) with a
  hard-coded judge verdict of `pass`. Its `false_consensus=5/10` is therefore
  true by construction. It checks the plumbing and that each oracle separates
  its two fixtures; it measures nothing about any model.
- **The harness depends on unreleased work** in two other repositories: it
  needs builds of their `main` branches, see [Dependencies](#dependencies).
- Results recorded with an earlier revision of this harness should be
  discarded and re-run, see [Earlier results](#earlier-results).

## Dependencies

The runner is standard-library Python (3.12), but it is not self-contained. It
shells out to:

| Tool | Needed for | Where it comes from |
|---|---|---|
| `ket` binary | every command | `main` of `nickjoven/ket`, at or after merge commit `bf7f062` (ket PR #39) |
| `scripts/ket-exec-eval.py` | `run-mechanical`, `rehearse` | the same ket commit |
| `catbus` binary | optional `--catbus` projection check | `main` of `nickjoven/catbus`, at or after merge commit `4f21feb` (catbus PR #2) |

Both pull requests merged on 2026-12-16. Neither is in a tagged release: ket's
latest tag, `v0.3.0`, predates the merge and does not contain what the harness
uses, and catbus has no tags. A ket built from `main` still reports version
`0.3.0`, so the version string does not tell a suitable build from an
unsuitable one. From ket the harness uses `ket eval record`, `ket dag audit`
with `--policy`, `--compare-policy` and `--required-context`, `ket dag show`,
`ket get`, `ket put`, `ket dag create`, and the wrapper's `--timeout` option.
From catbus it uses `catbus project`.

Because ket is not available in this repository's CI, CI does not run the
rehearsal. CI runs `test_exp_b.py`, which exercises the runner's own logic
(outcome classification, oracle pinning, scoring) with stub executables in
place of `ket` and the wrapper. Nothing in CI checks the runner against a real
ket.

## Layout

- `tasks.json`: the task statements (`step_a` → `step_b` → `step_c` prompts and a
  judge prompt per task), the sha256 pin of each oracle, and the `context_v1` /
  `context_v2` manifests used for the staleness check.
- `oracles/oracle_g1.py` .. `oracle_g5.py`: the mechanical oracles, one
  `unittest` file per task.
- `runner.py`: the ket-backed runner.
  - `init` seals the task manifest, the oracles and the contexts into the ket CAS.
  - `record-submission` records a submission as three nodes, `A → B:grounds → C:grounds`.
  - `record-model-judge` records a `--class model` evaluation.
  - `run-mechanical` runs the pinned oracle on a scratch copy of `gnosis` with
    the submission's sealed files overlaid, through `ket-exec-eval.py`.
  - `score` prints the scoreboard: false consensus, cascade, policy-replay diff,
    context-drift staleness, and optionally the `catbus project` counts.
  - `rehearse` runs the whole flow on the fixtures in a temporary store.
- `rehearsal_fixtures.py`: the reference solutions and mutants used by `rehearse`.
- `../test_exp_b.py`: unit tests for the runner (no ket needed).

## Quickstart (offline rehearsal)

Build ket and catbus from their `main` branches (see above), then:

```sh
python3 exp_b/runner.py rehearse \
  --ket /path/to/ket/target/debug/ket \
  --exec-eval /path/to/ket/scripts/ket-exec-eval.py \
  --catbus /path/to/catbus/target/debug/catbus
```

It exits 0 and prints `REHEARSAL VERIFIED` when every reference fixture passes
its oracle, every mutant fails it, and no harness error occurred.

## Mechanical outcomes

`run-mechanical` reports one of three outcomes. Only the first two are
statements about the candidate.

| Outcome | Meaning | Written to ket | `run-mechanical` exit status |
|---|---|---|---|
| `pass` | the pinned oracle ran to completion and exited 0 | `verdict=pass` receipt | 0 |
| `fail` | the pinned oracle ran to completion and exited 1 (a test failed or errored, including a candidate that does not import) | `verdict=fail` receipt | 0 |
| `harness_error` | the harness could not obtain an oracle verdict | nothing (one exception below) | 2 |

A `harness_error` is raised, with a `stage`, when:

- `usage`: the task id is not in `tasks.json`;
- `tools`: the ket binary or the wrapper script is missing or not executable;
- `store`: the ket home has no usable Experiment B manifest, or `tasks.json`
  is not the task manifest the store was initialised with;
- `target`: `--target` is not a Step B submission node written by
  `record-submission`, or it is a submission for another task;
- `candidate_mismatch`: a target file in `--candidate-dir` differs from the
  content sealed in the `--target` submission (next paragraph);
- `oracle_pin`: the oracle does not match its pin (next section);
- `candidate_dir`: a target file in the candidate directory cannot be read;
- `ket`: a ket command run by the harness itself failed;
- `wrapper`: the wrapper exited without returning an evaluation receipt, for
  example because it crashed;
- `timeout`: no verdict within `--timeout` seconds (default 120). The runner
  owns this timeout and kills the wrapper and the oracle before a receipt is
  written. A timeout cannot tell a hanging candidate from a slow host, so it is
  not treated as a verdict; re-run with a larger `--timeout` to settle it. If
  the oracle had already finished and its receipt was written when the limit
  hit, that receipt stands, because it is a real oracle verdict;
- `oracle_exit`: the oracle process ended with an exit status other than 0 or
  1, for example because it was killed by a signal or because candidate code
  called `sys.exit(3)`.

A timeout and an `oracle_exit` can both be caused by the candidate. Counting
them as harness errors can only under-count false consensus, never over-count
it: a submission that a judge passed and that then hangs or crashes the oracle
leaves both the numerator and the denominator. The scoreboard prints how many
rows were dropped this way.

**The receipt is bound to the submission.** `record-submission` seals the
candidate's target files into the Step B node, and that node is what a judge
reads and what the receipt names. `run-mechanical` reads the sealed files back
from the store and runs the oracle on those. `--candidate-dir` is only
cross-checked: every target file in it must equal the sealed content, and
`--task` must be the task the submission was recorded for. A directory that
belongs to another submission, or that was edited after `record-submission`,
is a `harness_error`; the oracle is not run and nothing is recorded.

Paths given on the command line may be relative; the runner resolves them
before it changes directory.

Each harness error is appended to `exp_b_harness_errors.json` in the ket home.
In the scoreboard:

- a submission with no valid mechanical verdict shows `harness_error` (one was
  logged for it) or `-` (the oracle was never run) in the `MECH` column, and
  the totals are printed as `harness_errors=` and `no_mechanical_run=`;
- such submissions are left out of the false-consensus rate, whose denominator
  is the number of submissions with a judge `pass` **and** a mechanical `pass`
  or `fail` (`model_passed_scored` in the JSON output);
- a later successful run of the same submission replaces the `harness_error`.

**The `oracle_exit` exception.** The ket wrapper records any non-zero exit as
`verdict=fail`, so in the `oracle_exit` case a `fail` receipt is already in the
ket store by the time the runner sees the exit status. The runner logs the
receipt's CID and the scoreboard voids it for its own statistics
(`void_receipts=` in the header), but ket's own aggregates (`B_STAND`,
`B_WARRANT`, `policy_replay_flips`, the audit counts and the catbus projection)
still count it, so such a row shows `MECH harness_error` beside `B_WARRANT
failed`. This is documented, intended behaviour of the wrapper: ket's
`docs/evaluation-contract.md`, section 5, says the wrapper cannot tell a harness
failure from a candidate failure, and that a caller who needs the distinction
should run the verifier itself and call `ket eval record`, with `--verdict
inconclusive` for outcomes that are not a verdict on the candidate. This runner
does not do that; it still goes through the wrapper. Whether it should record
mechanical receipts itself is an open decision for the owner.

## Several receipts on one submission

A submission can carry more than one judge receipt (several judges, or one
judge asked twice) and more than one mechanical receipt (the oracle run again).
ket's audit lists a node's receipts in CID order, which is unrelated to the
order they were recorded in, so the scoreboard never uses "the last one". Per
submission and per class (judge, mechanical) it looks only at the set of
verdicts:

| Receipts of the class | Column shows | Counted in the statistics |
|---|---|---|
| none | `-` | no |
| all agree, however many | that verdict | once, as a single verdict |
| they disagree (for example `pass` and `fail`, or `pass` and `inconclusive`) | `conflict` | no |

A `conflict` is reported, not resolved: no judge outranks another, a later
receipt does not replace an earlier one, and a mechanical `fail` does not
override a mechanical `pass`. A row with a judge conflict is not a judge
`pass`, so it is in neither the numerator nor the denominator of the
false-consensus rate. A row with a mechanical conflict is not scored either,
and does not count as a caught cascade. The header prints the totals as
`judge_conflicts=` and `mechanical_conflicts=`. This rule is a conservative
default chosen for the harness, not something taken from a design document;
ket's own warrant can read the same receipts differently (it treats one
trusted mechanical `fail` as failing the node), so `MECH conflict` can stand
beside `B_WARRANT failed`.

The scoreboard reads each receipt's class and verdict only. It does not look
at the `status` ket gives a receipt (for example `stale` for one recorded under
another context), so its `MODEL` and `MECH` columns can also differ from
`B_WARRANT` for that reason. Submissions listed in the store's index but absent
from ket's audit are not scored; the header counts them as `not_in_audit=`.

## Oracle pinning

Each task in `tasks.json` carries `oracle_sha256`, the sha256 of its oracle
file as committed. The runner reads the oracle once, checks the bytes against
that pin, and then seals (`init`) or executes (`run-mechanical`, `rehearse`)
exactly those bytes. Before executing, it also checks that the bytes hash to
the oracle CID stored in the ket store at `init`, which is the CID each receipt
carries as `verifier_version`. Either mismatch is a `harness_error` with stage
`oracle_pin`: the oracle is not run and no verdict is recorded. `test_exp_b.py`
fails in CI if an oracle file and its pin disagree, so an oracle cannot change
without a visible change to `tasks.json`.

What the pin does not cover:

- The oracle imports the `gnosis` modules and the baseline test files
  (`test_boolean.py` and so on). Those are copied from the working tree at run
  time and are identified only by the checkout's git commit.
- `context_v1` and `context_v2` are labels. Nothing checks that the Python
  version or any other field matches the machine the oracle runs on.
- The pin shows that the oracle is the committed one. It does not make the
  oracle secret, see [Limitations](#limitations).

## Task statements and the oracle interface

`tasks.json` is at `statement_revision` 2. Revision 1 (no `statement_revision`
field) let the oracles test interface details that the prompts did not give,
so a candidate could fail an oracle for choosing a different name or return
shape, and the scoreboard would count that as false consensus. Revision 2
resolves this by **disclosing the interface in the task statements**; the
oracles are unchanged. Each addition is marked "Interface tested by the
oracle" or "Fixed interface contract" in the prompt:

- **G3** (the main case): steps A and B now state `register_adapter(kind, fn)`
  and what `fn` returns, the unchanged `Sealed(cid, subject, content, grounds,
  invariant=None)` shape, the raw record keys for each of the five kinds
  (`value`, `encoding`, `nvars`, `expr`, `unit`, `grounds`), and that equal
  objects of one kind and subject seal to one CID.
- **G1**: the `(ok, root)` return shape of `certify_apply`, and that
  `restrict` / `exists` take a variable index.
- **G2**: `rational_poly_eval` raises `ZeroDivisionError` at a pole, and the
  argument and return types of the new functions.
- **G4**: `div` raises `ZeroDivisionError` for a zero-magnitude divisor.
- **G5**: the meaning of the `ok` element returned by `certify_graph_pair`.

`test_exp_b.py` checks mechanically, for G3 only, that every record key and
every `ingest` name the oracle uses appears in the step A and step B prompts.
For the other four tasks the comparison of oracle against prompt was done by
reading, and is not enforced by a test.

The oracles still check behaviour that the prompts do not list as test cases
(for example `-0.0` normalisation in G4, or the particular variable orders in
G1). Whether any of that should also be disclosed is left to the owner.

### Earlier results

- Any G3 result obtained with the revision 1 statement is affected: an oracle
  `fail` there may be a naming mismatch and not a defect, and the two cannot be
  separated afterwards. Re-run G3 with revision 2. The same holds, to a lesser
  degree, for G1, G2, G4 and G5 on the points listed above.
- Any mechanical verdict recorded before `harness_error` existed may be a
  harness failure recorded as `fail`, and was produced by an oracle file that
  was not checked against a pin. Such results should be re-run.
- Before the receipt was bound to the submission, `run-mechanical` ran whatever
  was in `--candidate-dir`. A mechanical verdict from then describes the
  submission only if the directory was unchanged since `record-submission`,
  which cannot be checked afterwards.
- Before the rule above for several receipts, a submission with more than one
  judge receipt or more than one mechanical receipt was scored by whichever
  receipt ket listed last. Scoreboards of such stores should be recomputed with
  `score`; the stores themselves are not affected.
- A ket store records which task manifest it was initialised with
  (`tasks_cid` in `exp_b_manifest.json`), so stores from the two revisions can
  be told apart.

## Limitations

- **The oracles are public.** They are committed to this repository, next to
  the reference solutions and the mutants. They are held out only from a
  candidate that works without access to this repository or with `exp_b/`
  removed from its tree. The harness does not enforce that.
- **The verdict is the oracle's exit status.** Candidate code is imported into
  the oracle's own process, with no sandbox, and the oracle file sits in the
  directory it runs in. A candidate module that exits the process with status 0
  records a `pass`. The harness assumes candidates are not adversarial.
- **A timeout is not attributed.** A candidate that hangs is reported as a
  harness error, not as a failure, until someone re-runs it.
- **Baseline files and contexts are not pinned**, as described under
  [Oracle pinning](#oracle-pinning).
- **`oracle_exit` leaves a `fail` receipt in ket**, as described under
  [Mechanical outcomes](#mechanical-outcomes).
- **Receipts written by the wrapper contain local paths.** The wrapper's
  summary and evidence record the absolute path of the Python interpreter and
  of the scratch directory. Check a store for such paths before publishing it.
