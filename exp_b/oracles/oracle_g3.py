"""Held-out mechanical oracle for G3: pluggable multi-domain ingest + isolated cross-audit."""

from __future__ import annotations

import random
import unittest

import boolean as B
import ingest as I
import polynomial as P
import test_ingest


class OracleG3(unittest.TestCase):
    def test_baseline_passes(self):
        suite = unittest.defaultTestLoader.loadTestsFromModule(test_ingest)
        res = unittest.TestResult()
        suite.run(res)
        self.assertTrue(res.wasSuccessful(), f"baseline failed: {res.failures} {res.errors}")

    def test_multi_domain_dedup_and_cross_domain_invariant_isolation(self):
        # Two DIFFERENT domains that can produce numerically similar raw invariants
        # (e.g., ratio 1/1 -> 1.0 and quantity 1.0 m -> 1.0) MUST NOT trigger a false cross_audit!
        x = P.var(0)
        a, b = B.var(0), B.var(1)
        raws = [
            {"source": "m1", "kind": "measurement", "subject": "ref", "value": 1.0},
            {"source": "r1", "kind": "ratio", "subject": "r_unit", "encoding": {"fraction": [1, 1]}, "grounds": "ref"},
            {"source": "r2", "kind": "ratio", "subject": "r_unit", "encoding": {"fraction": [3, 3]}, "grounds": "ref"},
            {"source": "q1", "kind": "quantity", "subject": "len_one", "value": 1.0, "unit": "m", "grounds": "ref"},
            {"source": "q2", "kind": "quantity", "subject": "len_one", "value": 0.001, "unit": "km", "grounds": "ref"},
            {
                "source": "p1",
                "kind": "polynomial",
                "subject": "sq",
                "nvars": 1,
                "expr": P.power(P.add(x, P.const(1)), 2),
                "grounds": "ref",
            },
            {
                "source": "p2",
                "kind": "polynomial",
                "subject": "sq",
                "nvars": 1,
                "expr": P.add(P.power(x, 2), P.mul(P.const(2), x), P.const(1)),
                "grounds": "ref",
            },
            {
                "source": "b1",
                "kind": "boolean",
                "subject": "dm",
                "nvars": 2,
                "expr": B.NOT(B.AND(a, b)),
                "grounds": "ref",
            },
            {
                "source": "b2",
                "kind": "boolean",
                "subject": "dm",
                "nvars": 2,
                "expr": B.OR(B.NOT(a), B.NOT(b)),
                "grounds": "ref",
            },
        ]

        store, errors = I.ingest(raws, workers=4)
        self.assertEqual(errors, [], f"unexpected errors on clean multi-domain ingest: {errors}")
        # 5 distinct canonical items: measurement, ratio, quantity, polynomial, boolean
        self.assertEqual(len(store), 5, f"expected 5 deduped nodes, got {len(store)}")

        # Order independence + shard-split invariance under multiple shuffles
        rng = random.Random(42)
        for _ in range(5):
            shuffled = list(raws) + [raws[0], raws[3], raws[5]]
            rng.shuffle(shuffled)
            s1, e1 = I.map_shard(shuffled[:6], workers=2)
            s2, e2 = I.map_shard(shuffled[6:], workers=2)
            self.assertEqual(e1 + e2, [])
            store2, audit_errs = I.reduce_and_audit(s1 + s2)
            self.assertEqual(audit_errs, [])
            self.assertEqual(store2, store)

    def test_custom_adapter_registration_and_within_domain_cross_audit(self):
        # Registering a broken adapter that emits two distinct forms for one invariant
        # within the same domain MUST fire cross_audit.
        from gnosis import cid

        def broken_custom(raw):
            content = {"kind": "custom_test", "subject": raw["subject"], "raw_tag": raw["tag"]}
            return I.Sealed(
                cid(content),
                raw["subject"],
                content,
                raw.get("grounds"),
                invariant=("custom_test", raw["val"]),
            )

        I.register_adapter("custom_test", broken_custom)
        raws = [
            {"source": "m", "kind": "measurement", "subject": "g", "value": 1.0},
            {"source": "c1", "kind": "custom_test", "subject": "x", "tag": "a", "val": 42, "grounds": "g"},
            {"source": "c2", "kind": "custom_test", "subject": "x", "tag": "b", "val": 42, "grounds": "g"},
        ]
        _, errors = I.ingest(raws, workers=2)
        kinds = {e.kind for e in errors}
        self.assertIn("cross_audit", kinds, f"broken adapter did not fire cross_audit: {errors}")


if __name__ == "__main__":
    unittest.main()
