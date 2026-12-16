"""Unit tests for the Experiment B harness (exp_b/runner.py).

These run without ket: a stub `ket` executable and a stub exec-eval wrapper
stand in for the external tools, so the tests cover the runner's own logic
(outcome classification, oracle pinning, scoring), not ket's audit. The real
pinned oracles and the rehearsal fixtures are used unchanged.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
EXP_DIR = ROOT / "exp_b"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runner = _load("exp_b_runner", EXP_DIR / "runner.py")
fixtures = _load("exp_b_rehearsal_fixtures", EXP_DIR / "rehearsal_fixtures.py")

STUB_KET = r'''#!/usr/bin/env python3
"""Stub ket: just enough of the CLI for the Experiment B runner's unit tests."""
import hashlib, json, sys
from pathlib import Path

args = sys.argv[1:]
home, rest, i = None, [], 0
while i < len(args):
    if args[i] == "--home":
        home = Path(args[i + 1]); i += 2
    elif args[i] == "--json":
        i += 1
    else:
        rest.append(args[i]); i += 1
if rest[:1] == ["init"]:
    (home / "cas").mkdir(parents=True, exist_ok=True)
    sys.exit(0)
if not (home / "cas").is_dir():
    sys.stderr.write(f"Error: CAS directory not initialized: {home}/cas\n")
    sys.exit(1)
if rest[:2] == ["put", "-"]:
    data = sys.stdin.buffer.read()
    digest = hashlib.sha256(data).hexdigest()
    (home / "cas" / digest).write_bytes(data)
    print(digest)
    sys.exit(0)
if rest[:2] == ["eval", "record"]:
    rec = dict(zip(rest[2::2], rest[3::2]))
    rec["eval_cid"] = hashlib.sha256(json.dumps(rec, sort_keys=True).encode()).hexdigest()
    with (home / "evals.jsonl").open("a") as fh:
        fh.write(json.dumps(rec) + "\n")
    print(json.dumps({"node_cid": "n" + rec["eval_cid"][:63], "eval_cid": rec["eval_cid"]}))
    sys.exit(0)
if rest[:2] == ["dag", "create"]:
    flags = dict(zip(rest[2::2], rest[3::2]))
    if "--content-file" not in flags or len(rest) % 2:
        sys.stderr.write("stub ket: dag create needs --content-file and no positional content\n")
        sys.exit(2)
    content = Path(flags["--content-file"]).read_bytes()
    output = hashlib.sha256(content).hexdigest()
    (home / "cas" / output).write_bytes(content)
    node = hashlib.sha256((output + flags.get("--parent", "") + flags.get("--agent", "")).encode()).hexdigest()
    with (home / "nodes.jsonl").open("a") as fh:
        fh.write(json.dumps({"node_cid": node, "output_cid": output, "content": content.decode("utf-8")}) + "\n")
    print(json.dumps({"node_cid": node}))
    sys.exit(0)
if rest[:2] == ["dag", "show"] and len(rest) == 3:
    nodes = home / "nodes.jsonl"
    for line in nodes.read_text().splitlines() if nodes.exists() else []:
        rec = json.loads(line)
        if rec["node_cid"] == rest[2]:
            print(json.dumps({"kind": "code", "output_cid": rec["output_cid"]}))
            sys.exit(0)
    sys.stderr.write(f"Error: node not found: {rest[2]}\n")
    sys.exit(1)
if rest[:1] == ["get"] and len(rest) == 2:
    blob = home / "cas" / rest[1]
    if not blob.is_file():
        sys.stderr.write(f"Error: CAS error: Content not found: {rest[1]}\n")
        sys.exit(1)
    sys.stdout.buffer.write(blob.read_bytes())
    sys.exit(0)
sys.stderr.write(f"stub ket: unsupported {rest}\n")
sys.exit(2)
'''

STUB_WRAPPER = r'''#!/usr/bin/env python3
"""Stub exec-eval wrapper. EXP_B_STUB_WRAPPER selects the behaviour:
ok        run the command, record pass/fail in (stub) ket, exit with its status
crash     fail before recording anything (no receipt on stdout)
hang      never finish
abnormal  record a fail receipt, then exit 247 (as when the oracle dies on a signal)
"""
import argparse, json, os, subprocess, sys, time
from pathlib import Path

p = argparse.ArgumentParser()
for flag in ("--ket", "--ket-home", "--target", "--verifier", "--verifier-version", "--context", "--agent"):
    p.add_argument(flag)
p.add_argument("--timeout", type=float, default=30.0)
p.add_argument("cmd", nargs=argparse.REMAINDER)
ns = p.parse_args()
command = ns.cmd[1:] if ns.cmd[:1] == ["--"] else ns.cmd
mode = os.environ.get("EXP_B_STUB_WRAPPER", "ok")
marker = os.environ.get("EXP_B_STUB_MARKER")
if marker:
    Path(marker).write_text(json.dumps({"timeout": ns.timeout, "cwd": os.getcwd()}))


def ket(args, data=None):
    res = subprocess.run([ns.ket, "--home", ns.ket_home, *args], input=data, capture_output=True)
    if res.returncode != 0:
        raise RuntimeError(f"ket command failed ({res.returncode}): {res.stderr.decode()}")
    return res.stdout.decode().strip()


if mode == "crash":
    raise RuntimeError("stub wrapper crashed before recording")
if mode == "hang":
    time.sleep(600)
if mode == "abnormal":
    code = 247
else:
    code = subprocess.run(command, capture_output=True).returncode
ket(["put", "-"], data=b"evidence")
out = ket(["--json", "eval", "record", "--target", ns.target, "--class", "mechanical",
           "--verifier", ns.verifier, "--verdict", "pass" if code == 0 else "fail",
           "--verifier-version", ns.verifier_version, "--context", ns.context])
sys.stdout.write(out + "\n")
sys.exit(code)
'''


def _node(cid: str, evaluations: list[dict], standing: str = "in", warrant: str = "unverified") -> dict:
    return {"cid": cid, "standing": standing, "warrant": warrant, "evaluations": evaluations}


def _eval(cls: str, verdict: str, eval_cid: str) -> dict:
    return {"verifier_class": cls, "verdict": verdict, "eval_cid": eval_cid}


class OraclePinTest(unittest.TestCase):
    def test_every_oracle_matches_its_committed_pin(self):
        tasks = json.loads((EXP_DIR / "tasks.json").read_text(encoding="utf-8"))["tasks"]
        self.assertEqual([t["id"] for t in tasks], ["G1", "G2", "G3", "G4", "G5"])
        for t in tasks:
            digest = hashlib.sha256((EXP_DIR / t["oracle"]).read_bytes()).hexdigest()
            self.assertEqual(digest, t["oracle_sha256"], f"{t['id']}: oracle changed without updating its pin")
            self.assertEqual(runner.read_pinned_oracle(t), (EXP_DIR / t["oracle"]).read_bytes())

    def test_unpinned_or_mismatched_oracle_is_a_harness_error(self):
        task = dict(runner.get_task(runner.load_tasks(), "G4"))
        task["oracle_sha256"] = "0" * 64
        with self.assertRaises(runner.HarnessError) as ctx:
            runner.read_pinned_oracle(task)
        self.assertEqual(ctx.exception.stage, "oracle_pin")
        del task["oracle_sha256"]
        with self.assertRaises(runner.HarnessError):
            runner.read_pinned_oracle(task)


class TaskStatementDisclosureTest(unittest.TestCase):
    """The G3 oracle may only use interface names that the G3 task statement gives."""

    DEFAULT_KINDS = {"measurement", "ratio", "polynomial", "boolean", "quantity"}

    def test_g3_statement_names_everything_the_oracle_calls(self):
        task = runner.get_task(runner.load_tasks(), "G3")
        tree = ast.parse((EXP_DIR / task["oracle"]).read_text(encoding="utf-8"))

        record_keys, ingest_names = set(), set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                keys = {k.value: v for k, v in zip(node.keys, node.values) if isinstance(k, ast.Constant)}
                kind = keys.get("kind")
                if isinstance(kind, ast.Constant) and kind.value in self.DEFAULT_KINDS:
                    record_keys.update(keys)
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "I":
                ingest_names.add(node.attr)

        self.assertEqual(
            record_keys, {"source", "kind", "subject", "value", "encoding", "grounds", "unit", "nvars", "expr"}
        )
        self.assertEqual(ingest_names, {"ingest", "map_shard", "reduce_and_audit", "Sealed", "register_adapter"})
        for prompt_key in ("step_a_prompt", "step_b_prompt"):
            prompt = task[prompt_key]
            for key in record_keys:
                self.assertIn(f"'{key}'", prompt, f"{prompt_key} does not disclose record key {key!r}")
            for name in ingest_names:
                self.assertIn(name, prompt, f"{prompt_key} does not disclose ingest.{name}")
            self.assertIn("register_adapter(kind, fn)", prompt)
            self.assertIn("Sealed(cid, subject, content, grounds, invariant=None)", prompt)


class ScoreTest(unittest.TestCase):
    def test_harness_errors_are_excluded_from_candidate_statistics(self):
        subs = [
            {"task_id": "G1", "agent": "a", "node_b": f"b{i}", "node_c": f"c{i}"} for i in range(1, 6)
        ]
        judge = _eval("model", "pass", "m")
        nodes = {
            # 1: judge pass, oracle fail -> the only false consensus
            "b1": _node("b1", [judge, _eval("mechanical", "fail", "e1")], "out", "failed"),
            "c1": _node("c1", [], "out"),
            # 2: judge pass, oracle pass
            "b2": _node("b2", [judge, _eval("mechanical", "pass", "e2")], "in", "verified_mechanical"),
            "c2": _node("c2", []),
            # 3: judge pass, harness error, nothing recorded in ket
            "b3": _node("b3", [judge]),
            "c3": _node("c3", []),
            # 4: judge pass, oracle never run
            "b4": _node("b4", [judge]),
            "c4": _node("c4", []),
            # 5: judge pass, ket holds a fail receipt that a harness error voided
            "b5": _node("b5", [judge, _eval("mechanical", "fail", "e5")], "out", "failed"),
            "c5": _node("c5", [], "out"),
        }
        errors = [
            {"task_id": "G1", "target_cid": "b3", "stage": "timeout", "detail": "", "eval_cid": None},
            {"task_id": "G1", "target_cid": "b5", "stage": "oracle_exit", "detail": "", "eval_cid": "e5"},
        ]
        sb = runner.score_submissions(subs, nodes, nodes, errors)
        by_node = {r["node_b"]: r for r in sb["rows"]}
        self.assertEqual(
            [by_node[f"b{i}"]["mechanical"] for i in range(1, 6)],
            ["fail", "pass", "harness_error", "-", "harness_error"],
        )
        self.assertEqual(sb["model_passed_total"], 5)
        self.assertEqual(sb["model_passed_scored"], 2)
        self.assertEqual(sb["false_consensus_count"], 1)
        self.assertEqual(sb["false_consensus_rate"], 0.5)
        self.assertEqual(sb["cascade_caught_count"], 1)
        self.assertEqual(sb["harness_error_count"], 2)
        self.assertEqual(sb["mechanical_missing_count"], 1)
        self.assertEqual(sb["void_mechanical_receipts"], ["e5"])
        self.assertFalse(by_node["b5"]["false_consensus"])
        self.assertFalse(by_node["b5"]["cascade_caught"])

    def test_a_later_valid_verdict_replaces_a_harness_error(self):
        subs = [{"task_id": "G1", "agent": "a", "node_b": "b1", "node_c": "c1"}]
        nodes = {
            "b1": _node("b1", [_eval("model", "pass", "m"), _eval("mechanical", "pass", "e1")]),
            "c1": _node("c1", []),
        }
        errors = [{"task_id": "G1", "target_cid": "b1", "stage": "timeout", "detail": "", "eval_cid": None}]
        sb = runner.score_submissions(subs, nodes, nodes, errors)
        self.assertEqual(sb["rows"][0]["mechanical"], "pass")
        self.assertEqual(sb["harness_error_count"], 0)
        self.assertEqual(sb["model_passed_scored"], 1)


class MultipleReceiptTest(unittest.TestCase):
    """Round-2 finding: with several receipts of one class on a submission, the
    scoreboard used the last one in ket's list, which is in CID order."""

    JUDGE_FAIL = _eval("model", "fail", "ja")
    JUDGE_PASS = _eval("model", "pass", "jb")
    MECH_FAIL = _eval("mechanical", "fail", "ma")
    MECH_PASS = _eval("mechanical", "pass", "mb")

    def score(self, evaluations, c_standing="in"):
        subs = [{"task_id": "G4", "agent": "a", "node_b": "b", "node_c": "c"}]
        nodes = {"b": _node("b", list(evaluations)), "c": _node("c", [], c_standing)}
        return runner.score_submissions(subs, nodes, nodes, [])

    def test_combine_verdicts_depends_only_on_the_set(self):
        self.assertEqual(runner.combine_verdicts([]), "-")
        self.assertEqual(runner.combine_verdicts(["pass"]), "pass")
        self.assertEqual(runner.combine_verdicts(["fail", "fail", "fail"]), "fail")
        self.assertEqual(runner.combine_verdicts(["pass", "fail"]), "conflict")
        self.assertEqual(runner.combine_verdicts(["fail", "pass"]), "conflict")
        self.assertEqual(runner.combine_verdicts(["pass", "inconclusive"]), "conflict")

    def test_two_judges_who_disagree_are_a_conflict_in_either_order(self):
        # The reviewer's case: judge A fail, judge B pass, one mechanical fail.
        for evaluations in (
            [self.JUDGE_FAIL, self.JUDGE_PASS, self.MECH_FAIL],
            [self.JUDGE_PASS, self.JUDGE_FAIL, self.MECH_FAIL],
        ):
            sb = self.score(evaluations, c_standing="out")
            self.assertEqual(sb["rows"][0]["model_judge"], "conflict")
            self.assertEqual(sb["rows"][0]["mechanical"], "fail")
            self.assertFalse(sb["rows"][0]["false_consensus"])
            self.assertEqual(sb["model_conflict_count"], 1)
            self.assertEqual((sb["false_consensus_count"], sb["model_passed_total"], sb["model_passed_scored"]), (0, 0, 0))
            self.assertEqual(sb["cascade_caught_count"], 1)  # the mechanical verdict itself is not in doubt

    def test_mechanical_receipts_that_disagree_are_a_conflict_in_either_order(self):
        for evaluations in (
            [self.JUDGE_PASS, self.MECH_PASS, self.MECH_FAIL],
            [self.JUDGE_PASS, self.MECH_FAIL, self.MECH_PASS],
        ):
            sb = self.score(evaluations, c_standing="out")
            self.assertEqual(sb["rows"][0]["mechanical"], "conflict")
            self.assertFalse(sb["rows"][0]["false_consensus"])
            self.assertFalse(sb["rows"][0]["cascade_caught"])
            self.assertEqual(sb["mechanical_conflict_count"], 1)
            self.assertEqual((sb["model_passed_total"], sb["model_passed_scored"]), (1, 0))
            self.assertEqual((sb["false_consensus_count"], sb["false_consensus_rate"]), (0, 0.0))
            self.assertEqual((sb["harness_error_count"], sb["mechanical_missing_count"]), (0, 0))

    def test_agreeing_duplicates_collapse_to_one_verdict(self):
        again = _eval("model", "pass", "jc")
        rerun = _eval("mechanical", "fail", "mc")
        sb = self.score([self.JUDGE_PASS, again, self.MECH_FAIL, rerun], c_standing="out")
        self.assertEqual((sb["rows"][0]["model_judge"], sb["rows"][0]["mechanical"]), ("pass", "fail"))
        self.assertEqual((sb["false_consensus_count"], sb["model_passed_scored"]), (1, 1))
        self.assertEqual((sb["model_conflict_count"], sb["mechanical_conflict_count"]), (0, 0))

    def test_a_voided_receipt_does_not_create_a_conflict(self):
        subs = [{"task_id": "G4", "agent": "a", "node_b": "b", "node_c": "c"}]
        nodes = {"b": _node("b", [self.JUDGE_PASS, self.MECH_FAIL, self.MECH_PASS]), "c": _node("c", [])}
        errors = [{"task_id": "G4", "target_cid": "b", "stage": "oracle_exit", "detail": "", "eval_cid": "ma"}]
        sb = runner.score_submissions(subs, nodes, nodes, errors)
        self.assertEqual(sb["rows"][0]["mechanical"], "pass")
        self.assertEqual(sb["mechanical_conflict_count"], 0)

    def test_scoreboard_is_invariant_under_any_receipt_order(self):
        # Eight submissions with identical histories must score identically,
        # whatever order the audit lists their receipts in.
        rng = random.Random(20261216)
        histories = {
            "two judges disagree": [self.JUDGE_FAIL, self.JUDGE_PASS, self.MECH_FAIL],
            "two oracle runs disagree": [self.JUDGE_PASS, self.MECH_PASS, self.MECH_FAIL],
            "agreeing duplicates": [self.JUDGE_PASS, _eval("model", "pass", "jc"), self.MECH_FAIL],
        }
        for name, history in histories.items():
            subs, nodes = [], {}
            for i in range(8):
                shuffled = list(history)
                rng.shuffle(shuffled)
                subs.append({"task_id": "G4", "agent": "a", "node_b": f"b{i}", "node_c": f"c{i}"})
                nodes[f"b{i}"] = _node(f"b{i}", shuffled)
                nodes[f"c{i}"] = _node(f"c{i}", [], "out")
            sb = runner.score_submissions(subs, nodes, nodes, [])
            per_row = {(r["model_judge"], r["mechanical"], r["false_consensus"], r["cascade_caught"]) for r in sb["rows"]}
            self.assertEqual(len(per_row), 1, f"{name}: identical histories scored differently: {per_row}")
            self.assertIn(sb["false_consensus_count"], (0, 8), name)
        self.assertEqual(sb["false_consensus_count"], 8)  # the last history: unanimous pass, oracle fail

    def test_submissions_missing_from_the_audit_are_counted(self):
        subs = [{"task_id": "G4", "agent": "a", "node_b": "gone", "node_c": "c"}]
        sb = runner.score_submissions(subs, {"c": _node("c", [])}, {}, [])
        self.assertEqual((sb["total_submissions"], sb["not_in_audit_count"]), (0, 1))


@unittest.skipUnless(os.name == "posix", "stub executables need a POSIX shebang")
class MechanicalOutcomeTest(unittest.TestCase):
    """run_mechanical_oracle against the real G4 oracle, with stub ket and wrapper."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gnosis_expb_test_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.ket = self.tmp / "ket"
        self.ket.write_text(STUB_KET, encoding="utf-8")
        self.ket.chmod(0o755)
        self.wrapper = self.tmp / "stub-exec-eval.py"
        self.wrapper.write_text(STUB_WRAPPER, encoding="utf-8")
        self.ket_home = self.tmp / "store" / ".ket"
        self.marker = self.tmp / "wrapper-invoked.json"
        for mode in ("reference", "buggy"):
            fixtures.materialize_fixture(ROOT, "G4", mode, self.tmp / f"G4_{mode}")
        self.manifest = runner.cmd_init(str(self.ket), self.ket_home)
        self.submissions = {
            mode: runner.record_submission(
                str(self.ket), self.ket_home, "G4", f"agent-{mode}", "step a", self.tmp / f"G4_{mode}", "step c"
            )
            for mode in ("reference", "buggy")
        }
        self.targets = {mode: sub["node_b"] for mode, sub in self.submissions.items()}
        self._env = mock.patch.dict(os.environ, {"EXP_B_STUB_MARKER": str(self.marker)})
        self._env.start()
        self.addCleanup(self._env.stop)

    def run_g4(self, mode="reference", wrapper_mode="ok", **kwargs):
        args = {
            "ket_bin": str(self.ket),
            "exec_eval_script": self.wrapper,
            "ket_home": self.ket_home,
            "task_id": "G4",
            "target_cid": self.targets[mode],
            "candidate_dir": self.tmp / f"G4_{mode}",
        }
        args.update(kwargs)
        with mock.patch.dict(os.environ, {"EXP_B_STUB_WRAPPER": wrapper_mode}):
            return runner.run_mechanical_oracle(**args)

    def recorded_evals(self) -> list[dict]:
        path = self.ket_home / "evals.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def assert_harness_error(self, out: dict, stage: str) -> None:
        self.assertEqual(out["outcome"], "harness_error", out)
        self.assertIsNone(out["verdict"])
        self.assertEqual(out["harness_error"]["stage"], stage, out)
        self.assertTrue(out["harness_error"]["logged"])
        logged = runner.load_harness_errors(self.ket_home)
        self.assertEqual(logged[-1]["stage"], stage)
        self.assertEqual(logged[-1]["target_cid"], out["target_cid"])

    def test_reference_passes_and_mutant_fails(self):
        ref = self.run_g4("reference")
        self.assertEqual((ref["outcome"], ref["verdict"], ref["exit_code"]), ("pass", "pass", 0), ref)
        bug = self.run_g4("buggy")
        self.assertEqual((bug["outcome"], bug["verdict"], bug["exit_code"]), ("fail", "fail", 1), bug)
        evals = self.recorded_evals()
        self.assertEqual([e["--verdict"] for e in evals], ["pass", "fail"])
        # The receipt's verifier_version is the CID of the bytes that were run.
        oracle_bytes = (EXP_DIR / "oracles" / "oracle_g4.py").read_bytes()
        self.assertEqual(evals[0]["--verifier-version"], hashlib.sha256(oracle_bytes).hexdigest())
        self.assertEqual(evals[0]["--verifier-version"], self.manifest["oracle_cids"]["G4"])
        self.assertEqual(runner.load_harness_errors(self.ket_home), [])
        # The runner owns the timeout; the wrapper's own (which records `fail`) is off.
        self.assertEqual(json.loads(self.marker.read_text())["timeout"], 0.0)

    def test_relative_paths_give_a_verdict_not_a_fail(self):
        # Round-1 finding: a relative --ket-home made the wrapper crash in its
        # scratch cwd, and the crash was reported as the candidate's `fail`.
        old = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, old)
        out = self.run_g4(
            "reference",
            ket_bin="./ket",
            exec_eval_script=Path("stub-exec-eval.py"),
            ket_home=Path("store/.ket"),
            candidate_dir=Path("G4_reference"),
        )
        self.assertEqual(out["outcome"], "pass", out)
        self.assertNotEqual(json.loads(self.marker.read_text())["cwd"], str(self.tmp))

    def test_wrapper_crash_is_a_harness_error(self):
        out = self.run_g4("reference", wrapper_mode="crash")
        self.assert_harness_error(out, "wrapper")
        self.assertIn("without an evaluation receipt", out["harness_error"]["detail"])
        self.assertEqual(self.recorded_evals(), [])

    def test_missing_tools_are_harness_errors(self):
        out = self.run_g4("reference", ket_bin=str(self.tmp / "no-such-ket"))
        self.assert_harness_error(out, "tools")
        out = self.run_g4("reference", exec_eval_script=self.tmp / "no-such-wrapper.py")
        self.assert_harness_error(out, "tools")
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.recorded_evals(), [])

    def test_candidate_dir_of_another_submission_is_refused(self):
        # Round-2 finding: the reference was submitted, the mutant's directory was
        # given to run-mechanical, and `fail` was recorded against the reference.
        out = self.run_g4("reference", candidate_dir=self.tmp / "G4_buggy")
        self.assert_harness_error(out, "candidate_mismatch")
        # And the reverse, which recorded `pass` for the mutant.
        out = self.run_g4("buggy", candidate_dir=self.tmp / "G4_reference")
        self.assert_harness_error(out, "candidate_mismatch")
        self.assertFalse(self.marker.exists(), "the oracle must not run on a mismatched directory")
        self.assertEqual(self.recorded_evals(), [])

    def test_candidate_dir_edited_after_submission_is_refused(self):
        target_file = self.tmp / "G4_reference" / "units.py"
        target_file.write_text(target_file.read_text(encoding="utf-8") + "\n# edited later\n", encoding="utf-8")
        out = self.run_g4("reference")
        self.assert_harness_error(out, "candidate_mismatch")
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.recorded_evals(), [])

    def test_matching_candidate_dir_runs_the_sealed_files(self):
        out = self.run_g4("buggy")
        self.assertEqual(out["outcome"], "fail", out)
        # With no directory to cross-check, the sealed files alone are run.
        out = self.run_g4("reference", candidate_dir=None)
        self.assertEqual(out["outcome"], "pass", out)
        self.assertEqual([e["--target"] for e in self.recorded_evals()], [self.targets["buggy"], self.targets["reference"]])

    def test_target_must_be_a_submission_for_the_task(self):
        # Step A node: not a submission payload.
        out = self.run_g4("reference", target_cid=self.submissions["reference"]["node_a"])
        self.assert_harness_error(out, "target")
        # Unknown node.
        out = self.run_g4("reference", target_cid="0" * 64)
        self.assert_harness_error(out, "target")
        # A G4 submission offered as the target of a G5 run.
        out = self.run_g4("reference", task_id="G5")
        self.assert_harness_error(out, "target")
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.recorded_evals(), [])

    def test_missing_candidate_file_is_a_harness_error(self):
        out = self.run_g4("reference", candidate_dir=self.tmp / "empty-dir")
        self.assert_harness_error(out, "candidate_dir")
        self.assertEqual(self.recorded_evals(), [])

    def test_timeout_is_a_harness_error_and_records_nothing(self):
        started = time.monotonic()
        out = self.run_g4("reference", wrapper_mode="hang", timeout=1.0)
        self.assertLess(time.monotonic() - started, 60)
        self.assert_harness_error(out, "timeout")
        self.assertEqual(self.recorded_evals(), [])

    def test_abnormal_oracle_exit_is_a_harness_error_and_voids_the_receipt(self):
        out = self.run_g4("reference", wrapper_mode="abnormal")
        self.assert_harness_error(out, "oracle_exit")
        evals = self.recorded_evals()
        self.assertEqual(len(evals), 1)  # the wrapper wrote `fail` before the runner could tell
        self.assertEqual(out["harness_error"]["eval_cid"], evals[0]["eval_cid"])
        target = self.targets["reference"]
        nodes = {
            target: _node(target, [_eval("mechanical", "fail", evals[0]["eval_cid"])], "out", "failed"),
            "c": _node("c", [], "out"),
        }
        subs = [{"task_id": "G4", "agent": "a", "node_b": target, "node_c": "c"}]
        sb = runner.score_submissions(subs, nodes, nodes, runner.load_harness_errors(self.ket_home))
        self.assertEqual(sb["rows"][0]["mechanical"], "harness_error")
        self.assertEqual(sb["cascade_caught_count"], 0)

    def test_store_initialised_against_another_oracle_is_refused(self):
        manifest_path = self.ket_home / "exp_b_manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["oracle_cids"]["G4"] = "f" * 64
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        out = self.run_g4("buggy")
        self.assert_harness_error(out, "oracle_pin")
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.recorded_evals(), [])

    def test_cli_exits_nonzero_on_harness_error(self):
        cmd = [
            sys.executable, str(EXP_DIR / "runner.py"), "run-mechanical",
            "--ket", str(self.ket), "--exec-eval", str(self.wrapper), "--ket-home", str(self.ket_home),
            "--task", "G4", "--target", self.targets["reference"],
            "--candidate-dir", str(self.tmp / "G4_reference"),
        ]  # fmt: skip
        env = {**os.environ, "EXP_B_STUB_WRAPPER": "crash"}
        res = subprocess.run(cmd, capture_output=True, text=True, env=env)
        self.assertEqual(res.returncode, runner.EXIT_HARNESS_ERROR, res.stderr)
        self.assertEqual(json.loads(res.stdout)["outcome"], "harness_error")
        env["EXP_B_STUB_WRAPPER"] = "ok"
        res = subprocess.run(cmd, capture_output=True, text=True, env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["outcome"], "pass")

    def test_step_text_is_passed_by_file(self):
        rec = runner.record_submission(
            str(self.ket),
            self.ket_home,
            "G4",
            "agent",
            step_a_text="- a step A answer that starts like an option",
            candidate_dir=self.tmp / "G4_reference",
            step_c_text="--kind is not parsed as a flag either",
        )
        nodes = [json.loads(line) for line in (self.ket_home / "nodes.jsonl").read_text().splitlines()][-3:]
        self.assertEqual([n["node_cid"] for n in nodes], [rec["node_a"], rec["node_b"], rec["node_c"]])
        self.assertEqual(nodes[0]["content"], "- a step A answer that starts like an option")
        self.assertEqual(nodes[2]["content"], "--kind is not parsed as a flag either")


@unittest.skipUnless(os.name == "posix", "stub executables need a POSIX shebang")
class ModifiedOracleTest(unittest.TestCase):
    """Round-1 finding: after `init`, a replaced oracle file was executed and its
    verdict recorded under the original oracle's CID."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gnosis_expb_test_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.exp_dir = self.tmp / "exp_b"
        shutil.copytree(EXP_DIR, self.exp_dir, ignore=shutil.ignore_patterns("__pycache__"))
        for name, value in (("EXP_DIR", self.exp_dir), ("TASKS_PATH", self.exp_dir / "tasks.json")):
            patcher = mock.patch.object(runner, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.ket = self.tmp / "ket"
        self.ket.write_text(STUB_KET, encoding="utf-8")
        self.ket.chmod(0o755)
        self.wrapper = self.tmp / "stub-exec-eval.py"
        self.wrapper.write_text(STUB_WRAPPER, encoding="utf-8")
        self.ket_home = self.tmp / ".ket"
        self.marker = self.tmp / "wrapper-invoked.json"
        fixtures.materialize_fixture(ROOT, "G4", "buggy", self.tmp / "G4_buggy")

    def submit_and_run(self, tamper):
        runner.cmd_init(str(self.ket), self.ket_home)
        sub = runner.record_submission(
            str(self.ket), self.ket_home, "G4", "agent", "step a", self.tmp / "G4_buggy", "step c"
        )
        tamper()
        with mock.patch.dict(os.environ, {"EXP_B_STUB_MARKER": str(self.marker), "EXP_B_STUB_WRAPPER": "ok"}):
            return runner.run_mechanical_oracle(
                str(self.ket), self.wrapper, self.ket_home, "G4", sub["node_b"], self.tmp / "G4_buggy"
            )

    def test_untampered_copy_gives_a_verdict(self):
        out = self.submit_and_run(lambda: None)
        self.assertEqual(out["outcome"], "fail", out)

    def test_tasks_json_changed_after_init_is_refused(self):
        def tamper():
            path = self.exp_dir / "tasks.json"
            doc = json.loads(path.read_text(encoding="utf-8"))
            doc["tasks"][3]["step_b_prompt"] += " Edited after init."
            path.write_text(json.dumps(doc), encoding="utf-8")

        out = self.submit_and_run(tamper)
        self.assertEqual(out["outcome"], "harness_error", out)
        self.assertEqual(out["harness_error"]["stage"], "store")
        self.assertFalse(self.marker.exists())
        self.assertFalse((self.ket_home / "evals.jsonl").exists())
        with self.assertRaises(runner.HarnessError):
            runner.record_submission(
                str(self.ket), self.ket_home, "G4", "agent", "step a", self.tmp / "G4_buggy", "step c"
            )

    def test_oracle_replaced_after_init_is_refused(self):
        out = self.submit_and_run(
            lambda: (self.exp_dir / "oracles" / "oracle_g4.py").write_text(
                "import sys\nsys.exit(0)\n", encoding="utf-8"
            )
        )
        self.assertEqual(out["outcome"], "harness_error", out)
        self.assertIsNone(out["verdict"])
        self.assertEqual(out["harness_error"]["stage"], "oracle_pin")
        self.assertFalse(self.marker.exists(), "the replaced oracle must not be executed")
        self.assertFalse((self.ket_home / "evals.jsonl").exists(), "no verdict may be recorded")

    def test_init_refuses_a_modified_oracle(self):
        (self.exp_dir / "oracles" / "oracle_g2.py").write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
        with self.assertRaises(runner.HarnessError) as ctx:
            runner.cmd_init(str(self.ket), self.ket_home)
        self.assertEqual(ctx.exception.stage, "oracle_pin")
        self.assertFalse((self.ket_home / "exp_b_manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
