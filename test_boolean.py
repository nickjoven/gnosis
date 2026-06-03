"""
Tests: ROBDD canonical dedup, the truth-table cross-audit, equivalence checking.
"""

import unittest

import boolean as B
from boolean import var, const, NOT, AND, OR, XOR, bool_cid, BDD, BuggyBDD

NV = 3
a, b, c = var(0), var(1), var(2)


class TestBoolean(unittest.TestCase):
    def test_distributivity_and_demorgan_dedup(self):
        f1 = OR(AND(a, b), AND(a, c))
        f2 = AND(a, OR(b, c))
        f3 = NOT(OR(NOT(a), AND(NOT(b), NOT(c))))
        self.assertEqual(bool_cid(f1, NV), bool_cid(f2, NV))
        self.assertEqual(bool_cid(f1, NV), bool_cid(f3, NV))

    def test_distinct_functions_differ(self):
        self.assertNotEqual(bool_cid(AND(a, b), NV), bool_cid(OR(a, b), NV))

    def test_parity_equals_sum_of_products(self):
        parity = XOR(XOR(a, b), c)
        sop = OR(AND(a, NOT(b), NOT(c)), AND(NOT(a), b, NOT(c)),
                 AND(NOT(a), NOT(b), c), AND(a, b, c))
        self.assertEqual(bool_cid(parity, NV), bool_cid(sop, NV))

    def test_constants_and_tautology(self):
        self.assertEqual(bool_cid(OR(a, NOT(a)), NV), bool_cid(const(1), NV))
        self.assertEqual(bool_cid(AND(a, NOT(a)), NV), bool_cid(const(0), NV))

    def test_cross_audit_certifies_correct_builder(self):
        ok, _ = B.certify(AND(a, OR(b, c)), NV, builder=BDD)
        self.assertTrue(ok)

    def test_cross_audit_catches_buggy_builder(self):
        ok, _ = B.certify(AND(a, OR(b, c)), NV, builder=BuggyBDD)
        self.assertFalse(ok)

    def test_robdd_is_reduced(self):
        bdd = BDD(NV)
        root = bdd.build(AND(a, OR(b, c)))
        self.assertEqual(bdd.size(root), 3)  # canonical, shared subgraphs


if __name__ == "__main__":
    unittest.main()
