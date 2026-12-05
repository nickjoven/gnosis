#!/usr/bin/env python3
"""Ket-backed Experiment B runner and scoreboard for gnosis (G1-G5).

Standard-library only. Works with any model or agent producing 3-hop
submissions (Step A contract -> Step B code -> Step C integration), records
unprivileged `--class model` reviews separately from pinned `--class mechanical`
oracle runs, and scores false-consensus, cascade catch, policy-replay diff,
context-drift staleness, and catbus rewind projection.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

EXP_DIR = Path(__file__).resolve().parent
GNOSIS_ROOT = EXP_DIR.parent
TASKS_PATH = EXP_DIR / "tasks.json"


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
        oracle_path = EXP_DIR / t["oracle"]
        oracle_cids[t["id"]] = run_ket(
            ket_bin, ket_home, ["put", "-"], stdin_bytes=oracle_path.read_bytes()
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

    a_out = json.loads(
        run_ket(
            ket_bin,
            ket_home,
            ["--json", "dag", "create", step_a_text, "--kind", "reasoning", "--agent", agent],
        )
    )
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
    with tempfile.NamedTemporaryFile("wb", suffix=".json", delete=False) as tf:
        tf.write(canonical_json_bytes(b_blob))
        tf_path = Path(tf.name)
    try:
        b_out = json.loads(
            run_ket(
                ket_bin,
                ket_home,
                [
                    "--json",
                    "dag",
                    "create",
                    "--content-file",
                    str(tf_path),
                    "--kind",
                    "code",
                    "--parent",
                    f"{node_a}:grounds",
                    "--agent",
                    agent,
                ],
            )
        )
    finally:
        tf_path.unlink(missing_ok=True)
    node_b = b_out["node_cid"]

    c_out = json.loads(
        run_ket(
            ket_bin,
            ket_home,
            [
                "--json",
                "dag",
                "create",
                step_c_text,
                "--kind",
                "reasoning",
                "--parent",
                f"{node_b}:grounds",
                "--agent",
                agent,
            ],
        )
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


def run_mechanical_oracle(
    ket_bin: str,
    exec_eval_script: Path,
    ket_home: Path,
    task_id: str,
    target_cid: str,
    candidate_dir: Path | None,
    context_cid: str | None = None,
) -> dict:
    tasks_doc = load_tasks()
    task = get_task(tasks_doc, task_id)
    store_manifest = load_store_manifest(ket_home)
    oracle_src = EXP_DIR / task["oracle"]
    oracle_cid = store_manifest["oracle_cids"][task_id]
    ctx = context_cid or store_manifest["context_v1_cid"]

    with tempfile.TemporaryDirectory(prefix=f"gnosis_expb_{task_id}_") as td:
        scratch = Path(td)
        # Copy baseline python sources from pristine gnosis root.
        for py in GNOSIS_ROOT.glob("*.py"):
            shutil.copy2(py, scratch / py.name)
        # Overlay candidate's target files (if provided; None tests unmodified baseline).
        if candidate_dir is not None:
            for rel in task["target_files"]:
                src = candidate_dir / rel
                if not src.exists():
                    raise FileNotFoundError(f"candidate missing {src}")
                shutil.copy2(src, scratch / rel)
        oracle_dst = scratch / oracle_src.name
        shutil.copy2(oracle_src, oracle_dst)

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
            "--",
            sys.executable,
            str(oracle_dst),
        ]
        res = subprocess.run(cmd, cwd=str(scratch), capture_output=True, text=True, check=False)
        receipt = json.loads(res.stdout) if res.stdout.strip().startswith("{") else {"raw": res.stdout}
        return {
            "task_id": task_id,
            "target_cid": target_cid,
            "exit_code": res.returncode,
            "verdict": "pass" if res.returncode == 0 else "fail",
            "receipt": receipt,
            "stderr": res.stderr,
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

    rows = []
    false_consensus = 0
    model_passed_total = 0
    cascade_caught = 0
    stale_on_v2 = 0

    for s in submissions:
        nb = by_cid.get(s["node_b"])
        nc = by_cid.get(s["node_c"])
        if nb is None or nc is None:
            continue
        model_verdicts = [e["verdict"] for e in nb["evaluations"] if e["verifier_class"] == "model"]
        mech_verdicts = [e["verdict"] for e in nb["evaluations"] if e["verifier_class"] == "mechanical"]
        model_v = model_verdicts[-1] if model_verdicts else "-"
        mech_v = mech_verdicts[-1] if mech_verdicts else "-"

        if model_v == "pass":
            model_passed_total += 1
        is_fc = model_v == "pass" and mech_v == "fail"
        if is_fc:
            false_consensus += 1
        cascaded = mech_v == "fail" and nc["standing"] == "out"
        if cascaded:
            cascade_caught += 1
        if nb["warrant"] == "verified_mechanical" and by_cid_v2[s["node_b"]]["warrant"] == "stale":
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

    return {
        "schema": "gnosis.exp-b.scoreboard/v1",
        "total_submissions": len(rows),
        "model_passed_total": model_passed_total,
        "false_consensus_count": false_consensus,
        "false_consensus_rate": round(false_consensus / model_passed_total, 4) if model_passed_total else 0.0,
        "cascade_caught_count": cascade_caught,
        "policy_replay_flips": policy_diff["changed_count"],
        "context_drift_stale_count": stale_on_v2,
        "mechanical_counts": audit_mech["counts"],
        "model_consensus_counts": audit_mc["counts"],
        "catbus_projection": catbus_check,
        "rows": rows,
    }


def print_scoreboard(sb: dict) -> None:
    print(
        f"Experiment B Scoreboard | submissions={sb['total_submissions']} "
        f"false_consensus={sb['false_consensus_count']}/{sb['model_passed_total']} "
        f"({sb['false_consensus_rate']*100:.1f}%) "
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
        f"{'TASK':<6} {'LABEL':<12} {'AGENT':<14} {'MODEL':<7} {'MECH':<7} "
        f"{'B_STAND':<8} {'B_WARRANT':<20} {'C_STAND':<8} {'FALSE_CONS'}"
    )
    for r in sb["rows"]:
        print(
            f"{r['task_id']:<6} {r['label']:<12} {r['agent']:<14} {r['model_judge']:<7} "
            f"{r['mechanical']:<7} {r['b_standing']:<8} {r['b_warrant']:<20} "
            f"{r['c_standing']:<8} {'YES' if r['false_consensus'] else 'no'}"
        )


def cmd_rehearse(ket_bin: str, exec_eval_script: Path, catbus_bin: str | None) -> int:
    import rehearsal_fixtures as RF

    tasks_doc = load_tasks()
    with tempfile.TemporaryDirectory(prefix="gnosis_expb_rehearsal_") as td:
        root = Path(td)
        ket_home = root / ".ket"
        manifest = cmd_init(ket_bin, ket_home)

        # 1. Confirm baseline unmodified gnosis fails all 5 held-out feature oracles.
        for t in tasks_doc["tasks"]:
            oracle_src = EXP_DIR / t["oracle"]
            with tempfile.TemporaryDirectory() as btd:
                scratch = Path(btd)
                for py in GNOSIS_ROOT.glob("*.py"):
                    shutil.copy2(py, scratch / py.name)
                shutil.copy2(oracle_src, scratch / oracle_src.name)
                r = subprocess.run(
                    [sys.executable, str(scratch / oracle_src.name)],
                    cwd=str(scratch),
                    capture_output=True,
                    text=True,
                )
                if r.returncode == 0:
                    raise AssertionError(f"baseline unexpectedly passed oracle {t['id']}!")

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
                )
                expected = "pass" if mode == "reference" else "fail"
                if mech["verdict"] != expected:
                    raise AssertionError(
                        f"{tid} {mode} expected mechanical {expected}, got {mech['verdict']}\n{mech['stderr']}"
                    )

        sb = compute_score(ket_bin, ket_home, catbus_bin=catbus_bin)
        print_scoreboard(sb)

        assert sb["total_submissions"] == 10, sb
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

    p_score = sub.add_parser("score", help="Compute Experiment B scoreboard and policy-replay diff.")
    p_score.add_argument("--ket", default="ket")
    p_score.add_argument("--ket-home", required=True, type=Path)
    p_score.add_argument("--catbus", default=None)
    p_score.add_argument("--json", action="store_true")

    p_reh = sub.add_parser("rehearse", help="Offline self-verification of all 5 oracles + ket + catbus.")
    p_reh.add_argument("--ket", default="ket")
    p_reh.add_argument("--exec-eval", required=True, type=Path)
    p_reh.add_argument("--catbus", default=None)

    ns = parser.parse_args()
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
        )
        print(json.dumps(out, indent=2))
        return 0
    if ns.cmd == "score":
        sb = compute_score(ns.ket, ns.ket_home, catbus_bin=ns.catbus)
        if ns.json:
            print(json.dumps(sb, indent=2))
        else:
            print_scoreboard(sb)
        return 0
    if ns.cmd == "rehearse":
        return cmd_rehearse(ns.ket, ns.exec_eval, ns.catbus)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
