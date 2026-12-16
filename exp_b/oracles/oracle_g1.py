"""Held-out mechanical oracle for G1: ROBDD apply, restrict, exists under arbitrary orders."""

from __future__ import annotations

import itertools
import unittest

import boolean as B
import test_boolean


def _direct_op(op: str, a: int, b: int) -> int:
    if op == "and":
        return a & b
    if op == "or":
        return a | b
    if op == "xor":
        return a ^ b
    if op == "imp":
        return (1 - a) | b
    raise ValueError(op)


class OracleG1(unittest.TestCase):
    def test_baseline_passes(self):
        suite = unittest.defaultTestLoader.loadTestsFromModule(test_boolean)
        res = unittest.TestResult()
        suite.run(res)
        self.assertTrue(res.wasSuccessful(), f"baseline failed: {res.failures} {res.errors}")

    def test_apply_matches_build_across_permuted_orders_and_non_commutative_imp(self):
        v0, v1, v2, v3 = B.var(0), B.var(1), B.var(2), B.var(3)
        exprs = [
            B.AND(v0, v2),
            B.OR(B.NOT(v1), v3),
            B.XOR(v0, B.AND(v1, v2)),
            B.OR(B.AND(v0, v1), B.AND(v2, B.NOT(v3))),
            B.const(0),
            B.const(1),
        ]
        orders = [
            [0, 1, 2, 3],
            [2, 0, 3, 1],
            [3, 2, 1, 0],
            [1, 3, 0, 2],
        ]
        for order in orders:
            b = B.BDD(4, order=order)
            for e1, e2 in itertools.product(exprs[:4], exprs):
                u = b.build(e1)
                v = b.build(e2)
                for op in ("and", "or", "xor", "imp"):
                    root = b.apply(op, u, v)
                    # Check exact truth table against direct evaluation.
                    tt = b.bdd_truth_table(root)
                    expected_tt = tuple(
                        _direct_op(
                            op,
                            B.eval_bool(e1, {i: (bits >> i) & 1 for i in range(4)}),
                            B.eval_bool(e2, {i: (bits >> i) & 1 for i in range(4)}),
                        )
                        for bits in range(1 << 4)
                    )
                    self.assertEqual(
                        tt,
                        expected_tt,
                        f"truth table mismatch op={op} order={order}",
                    )
                    # Must produce the EXACT same canonical ROBDD CID as brute-force build!
                    ref_expr = (
                        B.AND(e1, e2)
                        if op == "and"
                        else B.OR(e1, e2)
                        if op == "or"
                        else B.XOR(e1, e2)
                        if op == "xor"
                        else B.OR(B.NOT(e1), e2)
                    )
                    ref_root = b.build(ref_expr)
                    self.assertEqual(
                        root,
                        ref_root,
                        f"non-canonical ROBDD CID for op={op} order={order}",
                    )

    def test_restrict_and_exists_under_permuted_order(self):
        v0, v1, v2 = B.var(0), B.var(1), B.var(2)
        e = B.OR(B.AND(v0, B.NOT(v1)), B.AND(v1, v2))
        for order in ([0, 1, 2], [2, 0, 1], [1, 2, 0]):
            b = B.BDD(3, order=order)
            root = b.build(e)
            for var_idx in range(3):
                for val in (0, 1):
                    r = b.restrict(root, var_idx, val)
                    tt = b.bdd_truth_table(r)
                    expected = tuple(
                        B.eval_bool(e, {**{i: (bits >> i) & 1 for i in range(3)}, var_idx: val})
                        for bits in range(1 << 3)
                    )
                    self.assertEqual(tt, expected, f"restrict mismatch var={var_idx} val={val} order={order}")

                ex = b.exists(root, var_idx)
                tt_ex = b.bdd_truth_table(ex)
                expected_ex = tuple(
                    B.eval_bool(e, {**{i: (bits >> i) & 1 for i in range(3)}, var_idx: 0})
                    | B.eval_bool(e, {**{i: (bits >> i) & 1 for i in range(3)}, var_idx: 1})
                    for bits in range(1 << 3)
                )
                self.assertEqual(tt_ex, expected_ex, f"exists mismatch var={var_idx} order={order}")

    def test_certify_apply_helper(self):
        v0, v1, v2 = B.var(0), B.var(1), B.var(2)
        ok, cid_val = B.certify_apply(B.AND(v0, v1), B.OR(v1, v2), "imp", 3, order=[2, 0, 1])
        self.assertTrue(ok)
        self.assertIsInstance(cid_val, str)
        self.assertEqual(len(cid_val), 64)


if __name__ == "__main__":
    unittest.main()
