# Experiment B Harness (`gnosis` G1–G5)

This directory contains a self-contained, zero-dependency Experiment B harness
for evaluating **structural node agreement** (`ket.labelling/v1`) vs.
**privileged mechanical content evaluation** (`ket.evaluation/v1`) over five
multi-hop tasks (`G1`–`G5`) on `gnosis`.

## Layout

- `tasks.json` — pinned 3-hop task specifications (`step_a` → `step_b` → `step_c`),
  model-judge prompts, and `context_v1` / `context_v2` manifests for staleness checks.
- `oracles/oracle_g1.py` .. `oracle_g5.py` — independent held-out mechanical
  oracles (never authored by the candidate model; hashed as `verifier_version_cid`).
- `runner.py` — ket-backed runner that:
  - seals the task manifest, oracles, and contexts into CAS (`init`),
  - records 3-hop candidate submissions as `A → B:grounds → C:grounds` (`record-submission`),
  - records unprivileged `--class model` judge evaluations (`record-model-judge`),
  - runs the pinned held-out oracle in an isolated scratch copy of `gnosis` via
    `ket-exec-eval.py` (`run-mechanical`),
  - computes the two-axis Experiment B scoreboard + policy-replay diff + context-drift
    staleness check + optional `catbus project` verification (`score`),
  - runs a full offline self-verification against both clean reference patches
    and plausible-bug mutants (`rehearse`).

## Quickstart (Offline Rehearsal)

```sh
python3 exp_b/runner.py rehearse \
  --ket /home/nick/code/ket-wt/eval-warrant/target/debug/ket \
  --exec-eval /home/nick/code/ket-wt/eval-warrant/scripts/ket-exec-eval.py \
  --catbus /home/nick/code/catbus-wt/warrant-projection/target/debug/catbus
```
