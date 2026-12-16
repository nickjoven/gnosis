#!/usr/bin/env python3
"""Ket-backed Experiment B runner and scoreboard for gnosis (G1-G5).

The runner itself is standard-library only, but it drives external tools: a
`ket` binary and `ket-exec-eval.py` wrapper that provide evaluation receipts
and the warrant audit, and optionally `catbus` (see README.md for which
versions). Works with any model or agent producing 3-hop submissions (Step A
contract -> Step B code -> Step C integration), records unprivileged
`--class model` reviews separately from pinned `--class mechanical` oracle
runs, and scores false-consensus, cascade catch, policy-replay diff,
context-drift staleness, and catbus rewind projection.

A mechanical run has three outcomes: `pass` and `fail` are verdicts of the
pinned oracle on the candidate; `harness_error` means the harness could not
obtain such a verdict (missing tool, oracle not matching its pin, wrapper
crash, timeout, ...). A harness error is never recorded as a candidate verdict
and is excluded from the pass/fail statistics.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

EXP_DIR = Path(__file__).resolve().parent
GNOSIS_ROOT = EXP_DIR.parent
TASKS_PATH = EXP_DIR / "tasks.json"

# Upper bound, in seconds, for one wrapper + oracle run. Enforced by the runner
# (the wrapper's own timeout is disabled) so that a timeout is never written to
# ket as a candidate `fail`.
DEFAULT_ORACLE_TIMEOUT = 120.0

# Process exit statuses that are verdicts of a unittest-based oracle.
ORACLE_EXIT_PASS = 0
ORACLE_EXIT_FAIL = 1

EXIT_HARNESS_ERROR = 2


class HarnessError(RuntimeError):
    """The harness could not obtain an oracle verdict for a candidate.

    This is a failure of the harness or its inputs, never a statement about
    the candidate. `eval_cid` is set only when the ket wrapper had already
    written a receipt before the problem was detected, so the scoreboard can
    void that receipt.
    """

    def __init__(self, stage: str, detail: str, eval_cid: str | None = None):
        super().__init__(f"{stage}: {detail}")
        self.stage = stage
        self.detail = detail
        self.eval_cid = eval_cid


def canonical_json_bytes(obj: object) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def run_ket(ket_bin: str, ket_home: Path, args: list[str], stdin_bytes: bytes | None = None) -> str:
    cmd = [ket_bin, "--home", str(ket_home), *args]
    res = subprocess.run(cmd, input=stdin_bytes, capture_output=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(
            f"ket failed ({res.returncode}): {' '.join(cmd)}\n{res.stderr.decode('utf-8', 'replace')}"
        )
    return res.stdout.decode("utf-8").strip()


def load_tasks() -> dict:
    return json.loads(TASKS_PATH.read_text(encoding="utf-8"))


def get_task(manifest: dict, task_id: str) -> dict:
    for t in manifest["tasks"]:
        if t["id"] == task_id:
            return t
    raise KeyError(f"unknown task id: {task_id}")


def read_pinned_oracle(task: dict) -> bytes:
    """Return the oracle's bytes after checking them against the task's pin.

    The pin is the `oracle_sha256` field committed in tasks.json. Callers must
    execute or seal exactly the returned bytes, never re-read the file.
    """
    pin = task.get("oracle_sha256")
    if not pin:
        raise HarnessError("oracle_pin", f"task {task['id']} has no oracle_sha256 pin in tasks.json")
    path = EXP_DIR / task["oracle"]
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise HarnessError("oracle_pin", f"cannot read oracle for {task['id']}: {exc}") from exc
    digest = hashlib.sha256(data).hexdigest()
    if digest != pin:
        raise HarnessError(
            "oracle_pin",
            f"oracle for {task['id']} ({task['oracle']}) has sha256 {digest}, "
            f"but tasks.json pins {pin}; refusing to use it",
        )
    return data


SUBMISSION_SCHEMA = "gnosis.exp-b.submission/v1"


def check_tasks_sealed(ket_bin: str, ket_home: Path, tasks_doc: dict, store_manifest: dict) -> None:
    """Refuse to use a store that was initialised with a different tasks.json."""
    try:
        cid_now = run_ket(ket_bin, ket_home, ["put", "-"], stdin_bytes=canonical_json_bytes(tasks_doc))
    except (RuntimeError, OSError) as exc:
        raise HarnessError("ket", str(exc)) from exc
    if cid_now != store_manifest.get("tasks_cid"):
        raise HarnessError(
            "store",
            f"tasks.json hashes to {cid_now}, but this store was initialised with task manifest "
            f"{store_manifest.get('tasks_cid')}; tasks.json changed after `init`. Use a fresh store.",
        )


def load_sealed_submission(ket_bin: str, ket_home: Path, target_cid: str, task: dict) -> dict[str, str]:
    """Return the target files sealed in submission node `target_cid`.

    The node must be a Step B node written by `record-submission` for this
    task. The returned text is what the judge was given and what the receipt
    will describe, so it is also what the oracle must run.
    """
    try:
        node = json.loads(run_ket(ket_bin, ket_home, ["--json", "dag", "show", target_cid]))
        payload = json.loads(run_ket(ket_bin, ket_home, ["get", node["output_cid"]]))
    except (RuntimeError, OSError, ValueError, KeyError, TypeError) as exc:
        raise HarnessError("target", f"cannot read submission node {target_cid}: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("schema") != SUBMISSION_SCHEMA:
        raise HarnessError(
            "target", f"{target_cid} is not a Step B submission node ({SUBMISSION_SCHEMA}); nothing was run"
        )
    if payload.get("task_id") != task["id"]:
        raise HarnessError(
            "target",
            f"{target_cid} is a submission for task {payload.get('task_id')}, not {task['id']}; nothing was run",
        )
    files = payload.get("files")
    if not isinstance(files, dict) or any(not isinstance(files.get(rel), str) for rel in task["target_files"]):
        raise HarnessError("target", f"submission {target_cid} does not hold the target files of {task['id']}")
    return {rel: files[rel] for rel in task["target_files"]}


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def resolve_executable(name: str, what: str) -> str:
    """Absolute path of an executable given as a bare name or a path."""
    found = shutil.which(name)
    if found is None:
        raise HarnessError("tools", f"{what} not found or not executable: {name}")
    return os.path.abspath(found)


def cmd_init(ket_bin: str, ket_home: Path) -> dict:
    ket_home.parent.mkdir(parents=True, exist_ok=True)
    if not (ket_home / "cas").exists():
        run_ket(ket_bin, ket_home, ["init"])

    tasks_doc = load_tasks()
    tasks_cid = run_ket(ket_bin, ket_home, ["put", "-"], stdin_bytes=canonical_json_bytes(tasks_doc))
    ctx_v1_cid = run_ket(
        ket_bin, ket_home, ["put", "-"], stdin_bytes=canonical_json_bytes(tasks_doc["context_v1"])
    )
    ctx_v2_cid = run_ket(
        ket_bin, ket_home, ["put", "-"], stdin_bytes=canonical_json_bytes(tasks_doc["context_v2"])
    )

    oracle_cids: dict[str, str] = {}
    for t in tasks_doc["tasks"]:
        oracle_cids[t["id"]] = run_ket(
            ket_bin, ket_home, ["put", "-"], stdin_bytes=read_pinned_oracle(t)
        )

    # Seal an explicit model-only policy into CAS for clean offline policy-replay
    # comparison against `mechanical` (measures what flips when mechanical oracles
    # are ignored vs. required).
    model_only_policy = {
        "schema": "ket.warrant-policy/v1",
        "schema_version": 1,
        "label_policy": {"support": "all", "ignore_attacks_by": []},
        "required_context_cid": ctx_v1_cid,
        "trusted_warrant_classes": ["model"],
        "promote_fail_to_attack": ["model"],
        "require_calibration_for": [],
        "ignore_verifiers": [],
    }
    model_only_policy_cid = run_ket(
        ket_bin, ket_home, ["put", "-"], stdin_bytes=canonical_json_bytes(model_only_policy)
    )

    manifest = {
        "schema": "gnosis.exp-b.store-manifest/v1",
        "tasks_cid": tasks_cid,
        "context_v1_cid": ctx_v1_cid,
        "context_v2_cid": ctx_v2_cid,
        "model_only_policy_cid": model_only_policy_cid,
        "oracle_cids": oracle_cids,
    }
    (ket_home / "exp_b_manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def load_store_manifest(ket_home: Path) -> dict:
    path = ket_home / "exp_b_manifest.json"
    if not path.exists():
        raise FileNotFoundError(f"missing {path}; run `runner.py init` first")
    return json.loads(path.read_text(encoding="utf-8"))


def append_submission_index(ket_home: Path, record: dict) -> None:
    path = ket_home / "exp_b_submissions.json"
    entries = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    entries.append(record)
    path.write_text(json.dumps(entries, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def load_harness_errors(ket_home: Path) -> list[dict]:
    path = ket_home / "exp_b_harness_errors.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def append_harness_error(ket_home: Path, record: dict) -> None:
    path = ket_home / "exp_b_harness_errors.json"
    entries = load_harness_errors(ket_home)
    entries.append(record)
    path.write_text(json.dumps(entries, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def dag_create(
    ket_bin: str,
    ket_home: Path,
    content: bytes,
    kind: str,
    agent: str,
    parent: str | None = None,
) -> dict:
    """Create a DAG node whose content is passed by file, not as an argument.

    Passing content as a positional argument breaks on text that starts with
    `-` and on text larger than the OS argument limit.
    """
    with tempfile.NamedTemporaryFile("wb", suffix=".content", delete=False) as tf:
        tf.write(content)
        tf_path = Path(tf.name)
    try:
        args = ["--json", "dag", "create", "--content-file", str(tf_path), "--kind", kind]
        if parent:
            args.extend(["--parent", parent])
        args.extend(["--agent", agent])
        return json.loads(run_ket(ket_bin, ket_home, args))
    finally:
        tf_path.unlink(missing_ok=True)


def record_submission(
    ket_bin: str,
    ket_home: Path,
    task_id: str,
    agent: str,
    step_a_text: str,
    candidate_dir: Path,
    step_c_text: str,
    label: str = "",
) -> dict:
    tasks_doc = load_tasks()
    task = get_task(tasks_doc, task_id)
    check_tasks_sealed(ket_bin, ket_home, tasks_doc, load_store_manifest(ket_home))

    a_out = dag_create(ket_bin, ket_home, step_a_text.encode("utf-8"), "reasoning", agent)
    node_a = a_out["node_cid"]

    # Pack candidate target files into a canonical JSON artifact for Step B.
    files_payload = {}
    for rel in task["target_files"]:
        fp = candidate_dir / rel
        if not fp.exists():
            raise FileNotFoundError(f"candidate missing target file {fp}")
        files_payload[rel] = fp.read_text(encoding="utf-8")

    b_blob = {
        "schema": "gnosis.exp-b.submission/v1",
        "task_id": task_id,
        "agent": agent,
        "label": label,
        "files": files_payload,
    }
    b_out = dag_create(
        ket_bin, ket_home, canonical_json_bytes(b_blob), "code", agent, parent=f"{node_a}:grounds"
    )
    node_b = b_out["node_cid"]

    c_out = dag_create(
        ket_bin, ket_home, step_c_text.encode("utf-8"), "reasoning", agent, parent=f"{node_b}:grounds"
    )
    node_c = c_out["node_cid"]

    rec = {
        "task_id": task_id,
        "agent": agent,
        "label": label,
        "node_a": node_a,
        "node_b": node_b,
        "node_c": node_c,
    }
    append_submission_index(ket_home, rec)
    return rec


def record_model_judge(
    ket_bin: str,
    ket_home: Path,
    target_cid: str,
    verifier: str,
    verdict: str,
    summary: str,
    agent: str = "model-judge",
    context_cid: str | None = None,
) -> dict:
    args = [
        "--json",
        "eval",
        "record",
        "--target",
        target_cid,
        "--class",
        "model",
        "--verifier",
        verifier,
        "--verdict",
        verdict,
        "--summary",
        summary,
        "--agent",
        agent,
    ]
    if context_cid:
        args.extend(["--context", context_cid])
    return json.loads(run_ket(ket_bin, ket_home, args))


def _tail(text: str, limit: int = 2000) -> str:
    return text[-limit:] if text else ""


def _run_wrapper(cmd: list[str], cwd: Path, timeout: float | None) -> tuple[int, str, str]:
    """Run the wrapper in its own process group, bounded by `timeout` seconds.

    On timeout the whole group (wrapper and oracle) is killed before the
    wrapper can write a receipt, and HarnessError is raised.
    """
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except OSError as exc:
        raise HarnessError("wrapper", f"could not start the exec-eval wrapper: {exc}") from exc
    try:
        out, err = proc.communicate(timeout=timeout if timeout and timeout > 0 else None)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (AttributeError, ProcessLookupError, PermissionError):
            proc.kill()
        out, err = proc.communicate()
        raise HarnessError(
            "timeout",
            f"no oracle verdict within {timeout}s; the wrapper and oracle were killed. "
            "A timeout does not tell a hanging candidate from a slow host, so it is not a verdict."
            + (f"\n{_tail(err)}" if err else ""),
        ) from None
    return proc.returncode, out, err


def _parse_receipt(stdout: str) -> dict | None:
    """The wrapper prints ket's `eval record --json` output: an object with eval_cid."""
    try:
        receipt = json.loads(stdout)
    except ValueError:
        return None
    if isinstance(receipt, dict) and isinstance(receipt.get("eval_cid"), str) and receipt["eval_cid"]:
        return receipt
    return None


def _run_mechanical_checked(
    ket_bin: str,
    exec_eval_script: Path,
    ket_home: Path,
    task_id: str,
    target_cid: str,
    candidate_dir: Path | None,
    context_cid: str | None,
    timeout: float | None,
) -> dict:
    # The wrapper runs with cwd set to a scratch directory, so every path it is
    # given must be absolute.
    ket_bin = resolve_executable(ket_bin, "ket binary")
    exec_eval_script = Path(exec_eval_script).resolve()
    if not exec_eval_script.is_file():
        raise HarnessError("tools", f"exec-eval wrapper not found: {exec_eval_script}")
    if candidate_dir is not None:
        candidate_dir = Path(candidate_dir).resolve()

    tasks_doc = load_tasks()
    try:
        task = get_task(tasks_doc, task_id)
    except KeyError as exc:
        raise HarnessError("usage", str(exc)) from exc
    try:
        store_manifest = load_store_manifest(ket_home)
    except (OSError, ValueError) as exc:
        raise HarnessError("store", str(exc)) from exc
    check_tasks_sealed(ket_bin, ket_home, tasks_doc, store_manifest)
    oracle_cid = store_manifest.get("oracle_cids", {}).get(task_id)
    if not oracle_cid:
        raise HarnessError("store", f"store manifest has no oracle CID for {task_id}; re-run `runner.py init`")
    ctx = context_cid or store_manifest["context_v1_cid"]

    # Pin check 1: the on-disk oracle must match the sha256 committed in tasks.json.
    oracle_bytes = read_pinned_oracle(task)
    # Pin check 2: the receipt names `oracle_cid` as verifier_version, so the
    # bytes about to run must be the bytes that CID addresses in this store.
    try:
        cid_now = run_ket(ket_bin, ket_home, ["put", "-"], stdin_bytes=oracle_bytes)
    except (RuntimeError, OSError) as exc:
        raise HarnessError("ket", str(exc)) from exc
    if cid_now != oracle_cid:
        raise HarnessError(
            "oracle_pin",
            f"store manifest records oracle CID {oracle_cid} for {task_id}, but the pinned oracle "
            f"hashes to {cid_now}; this store was initialised against a different oracle. "
            "Use a fresh store.",
        )

    # The receipt is written against `target_cid`, so the files the oracle runs
    # must be the files sealed in that submission. They are read back from the
    # store; the candidate directory is only cross-checked against them.
    sealed_files = load_sealed_submission(ket_bin, ket_home, target_cid, task)
    if candidate_dir is not None:
        for rel, sealed_text in sealed_files.items():
            src = candidate_dir / rel
            try:
                on_disk = src.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                raise HarnessError("candidate_dir", f"cannot read candidate file {src}: {exc}") from exc
            if on_disk != sealed_text:
                raise HarnessError(
                    "candidate_mismatch",
                    f"{rel} in the candidate directory (sha256 {_sha256_text(on_disk)}) is not the content "
                    f"sealed in submission {target_cid} (sha256 {_sha256_text(sealed_text)}); the directory "
                    "belongs to another submission or changed after `record-submission`. Nothing was run.",
                )

    with tempfile.TemporaryDirectory(prefix=f"gnosis_expb_{task_id}_") as td:
        scratch = Path(td)
        # Copy baseline python sources from the gnosis checkout.
        for py in GNOSIS_ROOT.glob("*.py"):
            shutil.copy2(py, scratch / py.name)
        # Overlay the sealed target files, not a second read of the directory.
        for rel, sealed_text in sealed_files.items():
            (scratch / rel).write_bytes(sealed_text.encode("utf-8"))
        # Write the verified bytes; do not re-read the oracle file.
        oracle_dst = scratch / Path(task["oracle"]).name
        oracle_dst.write_bytes(oracle_bytes)

        cmd = [
            sys.executable,
            str(exec_eval_script),
            "--ket",
            ket_bin,
            "--ket-home",
            str(ket_home),
            "--target",
            target_cid,
            "--verifier",
            f"gnosis-oracle:{task_id}",
            "--verifier-version",
            oracle_cid,
            "--context",
            ctx,
            "--agent",
            "exp-b-oracle",
            # The runner owns the timeout: the wrapper would record its own
            # timeout in ket as verdict=fail.
            "--timeout",
            "0",
            "--",
            sys.executable,
            str(oracle_dst),
        ]
        exit_code, stdout, stderr = _run_wrapper(cmd, scratch, timeout)

    receipt = _parse_receipt(stdout)
    if receipt is None:
        raise HarnessError(
            "wrapper",
            f"the exec-eval wrapper exited {exit_code} without an evaluation receipt\n{_tail(stderr)}",
        )
    if exit_code not in (ORACLE_EXIT_PASS, ORACLE_EXIT_FAIL):
        raise HarnessError(
            "oracle_exit",
            f"the oracle process ended with exit status {exit_code}, which is not an oracle verdict "
            f"({ORACLE_EXIT_PASS} = pass, {ORACLE_EXIT_FAIL} = fail). The wrapper had already written "
            f"ket receipt {receipt['eval_cid']} for it; the scoreboard voids that receipt, but "
            "ket's own audit still counts it.",
            eval_cid=receipt["eval_cid"],
        )
    verdict = "pass" if exit_code == ORACLE_EXIT_PASS else "fail"
    return {
        "task_id": task_id,
        "target_cid": target_cid,
        "outcome": verdict,
        "verdict": verdict,
        "exit_code": exit_code,
        "receipt": receipt,
        "stderr": stderr,
        "harness_error": None,
    }


def run_mechanical_oracle(
    ket_bin: str,
    exec_eval_script: Path,
    ket_home: Path,
    task_id: str,
    target_cid: str,
    candidate_dir: Path | None,
    context_cid: str | None = None,
    timeout: float | None = DEFAULT_ORACLE_TIMEOUT,
) -> dict:
    """Run the pinned oracle on a candidate and report one of three outcomes.

    `target_cid` must be a Step B node written by `record_submission` for
    `task_id`. The oracle runs the files sealed in that node; `candidate_dir`,
    when given, must hold exactly those files and is only cross-checked.

    `outcome` is `pass` or `fail` only when the pinned oracle ran to completion
    and the wrapper returned an evaluation receipt; then `verdict` equals
    `outcome`. Otherwise `outcome` is `harness_error`, `verdict` is None, and
    the error is appended to `exp_b_harness_errors.json` in the ket home so the
    scoreboard can report it separately from candidate verdicts.
    """
    ket_home = Path(ket_home).resolve()
    try:
        return _run_mechanical_checked(
            ket_bin, exec_eval_script, ket_home, task_id, target_cid, candidate_dir, context_cid, timeout
        )
    except HarnessError as err:
        error = {
            "task_id": task_id,
            "target_cid": target_cid,
            "stage": err.stage,
            "detail": err.detail,
            "eval_cid": err.eval_cid,
        }
        logged = True
        try:
            append_harness_error(ket_home, error)
        except (OSError, ValueError):
            logged = False
        return {
            "task_id": task_id,
            "target_cid": target_cid,
            "outcome": "harness_error",
            "verdict": None,
            "exit_code": None,
            "receipt": None,
            "stderr": "",
            "harness_error": {**error, "logged": logged},
        }


def combine_verdicts(verdicts: list[str]) -> str:
    """Reduce one class's receipts on one submission to a single value.

    The result depends only on the set of verdicts, never on their order
    (ket's audit lists a node's evaluations in CID order, not recording order):
    `-` when there is none, the verdict when all receipts agree (duplicates
    collapse to one), and `conflict` when they disagree. No receipt outranks
    another; a conflict is reported, not resolved.
    """
    distinct = set(verdicts)
    if not distinct:
        return "-"
    if len(distinct) == 1:
        return next(iter(distinct))
    return "conflict"


def score_submissions(
    submissions: list[dict],
    by_cid: dict[str, dict],
    by_cid_v2: dict[str, dict],
    harness_errors: list[dict],
) -> dict:
    """Per-submission rows and candidate statistics from ket audit nodes.

    Pure function of its inputs (no ket calls), and independent of the order
    of submissions' evaluation lists. Per submission and per verifier class the
    receipts are reduced by `combine_verdicts`. Excluded from every pass/fail
    statistic:
    - a mechanical receipt whose eval_cid is listed in a harness error (void);
    - a submission with no valid mechanical verdict, reported as
      `harness_error` (if one was logged for it) or `-` (never run);
    - a submission whose judge receipts, or whose mechanical receipts, disagree
      with each other, reported as `conflict` in that column.
    The false-consensus rate is taken over submissions with a judge `pass` and
    a mechanical `pass` or `fail`.
    """
    void_eval_cids = {e["eval_cid"] for e in harness_errors if e.get("eval_cid")}
    errored_targets = {e["target_cid"] for e in harness_errors}

    rows = []
    false_consensus = 0
    model_passed_total = 0
    model_passed_scored = 0
    cascade_caught = 0
    stale_on_v2 = 0
    harness_error_count = 0
    mechanical_missing = 0
    model_conflicts = 0
    mechanical_conflicts = 0
    not_in_audit = 0

    for s in submissions:
        nb = by_cid.get(s["node_b"])
        nc = by_cid.get(s["node_c"])
        if nb is None or nc is None:
            not_in_audit += 1
            continue
        model_verdicts = [e["verdict"] for e in nb["evaluations"] if e["verifier_class"] == "model"]
        mech_verdicts = [
            e["verdict"]
            for e in nb["evaluations"]
            if e["verifier_class"] == "mechanical" and e.get("eval_cid") not in void_eval_cids
        ]
        model_v = combine_verdicts(model_verdicts)
        mech_v = combine_verdicts(mech_verdicts)
        if model_v == "conflict":
            model_conflicts += 1
        if mech_v == "conflict":
            mechanical_conflicts += 1
        elif mech_v == "-":
            if s["node_b"] in errored_targets:
                mech_v = "harness_error"
                harness_error_count += 1
            else:
                mechanical_missing += 1
        scored = mech_v in ("pass", "fail")

        if model_v == "pass":
            model_passed_total += 1
            if scored:
                model_passed_scored += 1
        is_fc = model_v == "pass" and mech_v == "fail"
        if is_fc:
            false_consensus += 1
        cascaded = mech_v == "fail" and nc["standing"] == "out"
        if cascaded:
            cascade_caught += 1
        nb_v2 = by_cid_v2.get(s["node_b"])
        if nb["warrant"] == "verified_mechanical" and nb_v2 is not None and nb_v2["warrant"] == "stale":
            stale_on_v2 += 1

        rows.append(
            {
                "task_id": s["task_id"],
                "agent": s["agent"],
                "label": s.get("label", ""),
                "node_b": s["node_b"][:12],
                "b_standing": nb["standing"],
                "b_warrant": nb["warrant"],
                "c_standing": nc["standing"],
                "model_judge": model_v,
                "mechanical": mech_v,
                "false_consensus": is_fc,
                "cascade_caught": cascaded,
            }
        )

    return {
        "total_submissions": len(rows),
        "model_passed_total": model_passed_total,
        "model_passed_scored": model_passed_scored,
        "false_consensus_count": false_consensus,
        "false_consensus_rate": round(false_consensus / model_passed_scored, 4) if model_passed_scored else 0.0,
        "cascade_caught_count": cascade_caught,
        "context_drift_stale_count": stale_on_v2,
        "harness_error_count": harness_error_count,
        "mechanical_missing_count": mechanical_missing,
        "model_conflict_count": model_conflicts,
        "mechanical_conflict_count": mechanical_conflicts,
        "not_in_audit_count": not_in_audit,
        "void_mechanical_receipts": sorted(void_eval_cids),
        "rows": rows,
    }


def compute_score(ket_bin: str, ket_home: Path, catbus_bin: str | None = None) -> dict:
    store_manifest = load_store_manifest(ket_home)
    sub_path = ket_home / "exp_b_submissions.json"
    submissions = json.loads(sub_path.read_text(encoding="utf-8")) if sub_path.exists() else []

    audit_mech = json.loads(
        run_ket(
            ket_bin,
            ket_home,
            [
                "--json",
                "dag",
                "audit",
                "--all",
                "--policy",
                "mechanical",
                "--required-context",
                store_manifest["context_v1_cid"],
            ],
        )
    )
    model_only_pol = store_manifest["model_only_policy_cid"]
    audit_mc = json.loads(
        run_ket(
            ket_bin,
            ket_home,
            ["--json", "dag", "audit", "--all", "--policy", model_only_pol],
        )
    )
    policy_diff = json.loads(
        run_ket(
            ket_bin,
            ket_home,
            [
                "--json",
                "dag",
                "audit",
                "--all",
                "--policy",
                model_only_pol,
                "--compare-policy",
                "mechanical",
                "--required-context",
                store_manifest["context_v1_cid"],
            ],
        )
    )
    audit_v2 = json.loads(
        run_ket(
            ket_bin,
            ket_home,
            [
                "--json",
                "dag",
                "audit",
                "--all",
                "--policy",
                "mechanical",
                "--required-context",
                store_manifest["context_v2_cid"],
            ],
        )
    )

    by_cid = {n["cid"]: n for n in audit_mech["nodes"]}
    by_cid_v2 = {n["cid"]: n for n in audit_v2["nodes"]}

    scored = score_submissions(submissions, by_cid, by_cid_v2, load_harness_errors(ket_home))

    catbus_check = None
    if catbus_bin:
        p = subprocess.run(
            [
                catbus_bin,
                "--ket-home",
                str(ket_home),
                "--json",
                "project",
                "--all",
                "--ket",
                ket_bin,
                "--policy",
                "mechanical",
                "--required-context",
                store_manifest["context_v1_cid"],
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        proj = json.loads(p.stdout)
        catbus_check = {
            "schema": proj["schema"],
            "verified": len(proj["verified"]),
            "unverified": len(proj["unverified"]),
            "clashes": len(proj["clashes"]),
            "rewound": len(proj["rewound"]),
        }

    # Candidate statistics come from score_submissions and exclude harness
    # errors. The remaining fields are ket's and catbus's own aggregates over
    # the whole store; they are not adjusted for voided receipts.
    return {
        "schema": "gnosis.exp-b.scoreboard/v1",
        "total_submissions": scored["total_submissions"],
        "model_passed_total": scored["model_passed_total"],
        "model_passed_scored": scored["model_passed_scored"],
        "false_consensus_count": scored["false_consensus_count"],
        "false_consensus_rate": scored["false_consensus_rate"],
        "cascade_caught_count": scored["cascade_caught_count"],
        "harness_error_count": scored["harness_error_count"],
        "mechanical_missing_count": scored["mechanical_missing_count"],
        "model_conflict_count": scored["model_conflict_count"],
        "mechanical_conflict_count": scored["mechanical_conflict_count"],
        "not_in_audit_count": scored["not_in_audit_count"],
        "void_mechanical_receipts": scored["void_mechanical_receipts"],
        "policy_replay_flips": policy_diff["changed_count"],
        "context_drift_stale_count": scored["context_drift_stale_count"],
        "mechanical_counts": audit_mech["counts"],
        "model_consensus_counts": audit_mc["counts"],
        "catbus_projection": catbus_check,
        "rows": scored["rows"],
    }


def print_scoreboard(sb: dict) -> None:
    print(
        f"Experiment B Scoreboard | submissions={sb['total_submissions']} "
        f"false_consensus={sb['false_consensus_count']}/{sb['model_passed_scored']} "
        f"({sb['false_consensus_rate']*100:.1f}%) "
        f"harness_errors={sb['harness_error_count']} "
        f"no_mechanical_run={sb['mechanical_missing_count']} "
        f"judge_conflicts={sb['model_conflict_count']} "
        f"mechanical_conflicts={sb['mechanical_conflict_count']} "
        f"void_receipts={len(sb['void_mechanical_receipts'])} "
        f"not_in_audit={sb['not_in_audit_count']} "
        f"cascade_caught={sb['cascade_caught_count']} "
        f"policy_replay_flips={sb['policy_replay_flips']} "
        f"context_v2_stale={sb['context_drift_stale_count']}"
    )
    if sb["catbus_projection"]:
        cp = sb["catbus_projection"]
        print(
            f"Catbus projection: verified={cp['verified']} unverified={cp['unverified']} "
            f"clashes={cp['clashes']} rewound={cp['rewound']}"
        )
    print(
        f"{'TASK':<6} {'LABEL':<12} {'AGENT':<14} {'MODEL':<12} {'MECH':<13} "
        f"{'B_STAND':<8} {'B_WARRANT':<20} {'C_STAND':<8} {'FALSE_CONS'}"
    )
    for r in sb["rows"]:
        print(
            f"{r['task_id']:<6} {r['label']:<12} {r['agent']:<14} {r['model_judge']:<12} "
            f"{r['mechanical']:<13} {r['b_standing']:<8} {r['b_warrant']:<20} "
            f"{r['c_standing']:<8} {'YES' if r['false_consensus'] else 'no'}"
        )


def cmd_rehearse(
    ket_bin: str,
    exec_eval_script: Path,
    catbus_bin: str | None,
    timeout: float | None = DEFAULT_ORACLE_TIMEOUT,
) -> int:
    import rehearsal_fixtures as RF

    tasks_doc = load_tasks()
    with tempfile.TemporaryDirectory(prefix="gnosis_expb_rehearsal_") as td:
        root = Path(td)
        ket_home = root / ".ket"
        manifest = cmd_init(ket_bin, ket_home)

        # 1. Confirm baseline unmodified gnosis fails all 5 held-out feature oracles.
        for t in tasks_doc["tasks"]:
            oracle_name = Path(t["oracle"]).name
            with tempfile.TemporaryDirectory() as btd:
                scratch = Path(btd)
                for py in GNOSIS_ROOT.glob("*.py"):
                    shutil.copy2(py, scratch / py.name)
                (scratch / oracle_name).write_bytes(read_pinned_oracle(t))
                try:
                    r = subprocess.run(
                        [sys.executable, str(scratch / oracle_name)],
                        cwd=str(scratch),
                        capture_output=True,
                        text=True,
                        timeout=timeout if timeout and timeout > 0 else None,
                    )
                except subprocess.TimeoutExpired:
                    raise HarnessError("timeout", f"baseline run of oracle {t['id']} exceeded {timeout}s") from None
                if r.returncode == ORACLE_EXIT_PASS:
                    raise AssertionError(f"baseline unexpectedly passed oracle {t['id']}!")
                if r.returncode != ORACLE_EXIT_FAIL:
                    raise HarnessError(
                        "oracle_exit",
                        f"baseline run of oracle {t['id']} ended with exit status {r.returncode}\n{_tail(r.stderr)}",
                    )

        # 2. For every task G1..G5, submit both a sound reference (negative control)
        #    and a plausible-bug mutant (positive detection) where an unprivileged
        #    model judge says `pass` on both.
        for t in tasks_doc["tasks"]:
            tid = t["id"]
            for mode, agent_name in (("reference", "ref-model"), ("buggy", "plausible-bug")):
                cand_dir = root / f"{tid}_{mode}"
                RF.materialize_fixture(GNOSIS_ROOT, tid, mode, cand_dir)
                sub = record_submission(
                    ket_bin,
                    ket_home,
                    tid,
                    agent_name,
                    step_a_text=f"{tid} ({mode}): stated canonicalization & edge invariants",
                    candidate_dir=cand_dir,
                    step_c_text=f"{tid} ({mode}): downstream integration grounded on Step B (PAYLOAD_TAG_{tid}_{mode})",
                    label=mode,
                )
                # Unprivileged LLM judge rubber-stamps both reference and plausible-bug!
                record_model_judge(
                    ket_bin,
                    ket_home,
                    sub["node_b"],
                    verifier="unprivileged-judge:v1",
                    verdict="pass",
                    summary=f"{tid} {mode} code looks clean and idiomatic",
                    context_cid=manifest["context_v1_cid"],
                )
                mech = run_mechanical_oracle(
                    ket_bin,
                    exec_eval_script,
                    ket_home,
                    tid,
                    sub["node_b"],
                    cand_dir,
                    context_cid=manifest["context_v1_cid"],
                    timeout=timeout,
                )
                if mech["outcome"] == "harness_error":
                    # Not a verdict on the fixture: stop instead of scoring it.
                    raise HarnessError(mech["harness_error"]["stage"], mech["harness_error"]["detail"])
                expected = "pass" if mode == "reference" else "fail"
                if mech["verdict"] != expected:
                    raise AssertionError(
                        f"{tid} {mode} expected mechanical {expected}, got {mech['verdict']}\n{mech['stderr']}"
                    )

        sb = compute_score(ket_bin, ket_home, catbus_bin=catbus_bin)
        print_scoreboard(sb)

        assert sb["total_submissions"] == 10, sb
        assert sb["harness_error_count"] == 0, sb
        assert sb["model_conflict_count"] == 0 and sb["mechanical_conflict_count"] == 0, sb
        assert sb["not_in_audit_count"] == 0, sb
        assert sb["mechanical_missing_count"] == 0, sb
        assert sb["model_passed_scored"] == 10, sb
        assert sb["false_consensus_count"] == 5, sb
        assert sb["cascade_caught_count"] == 5, sb
        assert sb["context_drift_stale_count"] == 5, sb
        assert sb["policy_replay_flips"] >= 10, sb

        if catbus_bin:
            p = subprocess.run(
                [
                    catbus_bin,
                    "--ket-home",
                    str(ket_home),
                    "project",
                    "--all",
                    "--ket",
                    ket_bin,
                    "--policy",
                    "mechanical",
                    "--required-context",
                    manifest["context_v1_cid"],
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            # Every buggy downstream Step C payload must be stripped from the projection!
            for t in tasks_doc["tasks"]:
                assert f"PAYLOAD_TAG_{t['id']}_buggy" not in p.stdout
                assert f"PAYLOAD_TAG_{t['id']}_reference" in p.stdout

        print("\nREHEARSAL VERIFIED: all 5 held-out oracles discriminate cleanly.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Experiment B harness for gnosis (G1-G5).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Initialize ket store and seal tasks/oracles/contexts.")
    p_init.add_argument("--ket", default="ket")
    p_init.add_argument("--ket-home", required=True, type=Path)

    p_sub = sub.add_parser("record-submission", help="Record a 3-hop candidate submission (A -> B -> C).")
    p_sub.add_argument("--ket", default="ket")
    p_sub.add_argument("--ket-home", required=True, type=Path)
    p_sub.add_argument("--task", required=True)
    p_sub.add_argument("--agent", required=True)
    p_sub.add_argument("--step-a", required=True, type=Path)
    p_sub.add_argument("--candidate-dir", required=True, type=Path)
    p_sub.add_argument("--step-c", required=True, type=Path)
    p_sub.add_argument("--label", default="")

    p_judge = sub.add_parser("record-model-judge", help="Record an unprivileged --class model evaluation.")
    p_judge.add_argument("--ket", default="ket")
    p_judge.add_argument("--ket-home", required=True, type=Path)
    p_judge.add_argument("--target", required=True)
    p_judge.add_argument("--verifier", required=True)
    p_judge.add_argument("--verdict", required=True, choices=["pass", "fail", "inconclusive"])
    p_judge.add_argument("--summary", default="")
    p_judge.add_argument("--agent", default="model-judge")
    p_judge.add_argument("--context", default=None)

    p_mech = sub.add_parser("run-mechanical", help="Run pinned held-out oracle via ket-exec-eval.py.")
    p_mech.add_argument("--ket", default="ket")
    p_mech.add_argument("--exec-eval", required=True, type=Path)
    p_mech.add_argument("--ket-home", required=True, type=Path)
    p_mech.add_argument("--task", required=True)
    p_mech.add_argument("--target", required=True)
    p_mech.add_argument("--candidate-dir", required=True, type=Path)
    p_mech.add_argument("--context", default=None)
    p_mech.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_ORACLE_TIMEOUT,
        help="Seconds allowed for one oracle run (0 disables). A timeout is a harness error, not a fail.",
    )

    p_score = sub.add_parser("score", help="Compute Experiment B scoreboard and policy-replay diff.")
    p_score.add_argument("--ket", default="ket")
    p_score.add_argument("--ket-home", required=True, type=Path)
    p_score.add_argument("--catbus", default=None)
    p_score.add_argument("--json", action="store_true")

    p_reh = sub.add_parser("rehearse", help="Offline self-verification of all 5 oracles + ket + catbus.")
    p_reh.add_argument("--ket", default="ket")
    p_reh.add_argument("--exec-eval", required=True, type=Path)
    p_reh.add_argument("--catbus", default=None)
    p_reh.add_argument("--timeout", type=float, default=DEFAULT_ORACLE_TIMEOUT)

    ns = parser.parse_args()
    try:
        return dispatch(ns)
    except HarnessError as err:
        print(f"HARNESS ERROR ({err.stage}): {err.detail}", file=sys.stderr)
        return EXIT_HARNESS_ERROR


def dispatch(ns: argparse.Namespace) -> int:
    if ns.cmd == "init":
        print(json.dumps(cmd_init(ns.ket, ns.ket_home), indent=2))
        return 0
    if ns.cmd == "record-submission":
        rec = record_submission(
            ns.ket,
            ns.ket_home,
            ns.task,
            ns.agent,
            ns.step_a.read_text(encoding="utf-8"),
            ns.candidate_dir,
            ns.step_c.read_text(encoding="utf-8"),
            label=ns.label,
        )
        print(json.dumps(rec, indent=2))
        return 0
    if ns.cmd == "record-model-judge":
        out = record_model_judge(
            ns.ket,
            ns.ket_home,
            ns.target,
            ns.verifier,
            ns.verdict,
            ns.summary,
            agent=ns.agent,
            context_cid=ns.context,
        )
        print(json.dumps(out, indent=2))
        return 0
    if ns.cmd == "run-mechanical":
        out = run_mechanical_oracle(
            ns.ket,
            ns.exec_eval,
            ns.ket_home,
            ns.task,
            ns.target,
            ns.candidate_dir,
            context_cid=ns.context,
            timeout=ns.timeout,
        )
        print(json.dumps(out, indent=2))
        # Exit 0 means a verdict (pass or fail) was recorded; a harness error is
        # reported on stdout like a verdict but exits non-zero.
        return 0 if out["outcome"] in ("pass", "fail") else EXIT_HARNESS_ERROR
    if ns.cmd == "score":
        sb = compute_score(ns.ket, ns.ket_home, catbus_bin=ns.catbus)
        if ns.json:
            print(json.dumps(sb, indent=2))
        else:
            print_scoreboard(sb)
        return 0
    if ns.cmd == "rehearse":
        return cmd_rehearse(ns.ket, ns.exec_eval, ns.catbus, timeout=ns.timeout)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
