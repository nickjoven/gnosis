"""
Tests: dedup, the error taxonomy, and the commutative-monoid properties.
"""

import random
import unittest

from ingest import ingest, map_one, IngestError, Sealed

SILENT = lambda e: None


def base_batch():
    return [
        {"source": "a", "kind": "measurement", "subject": "omega_lambda", "value": 0.6847},
        {"source": "b", "kind": "ratio", "subject": "omega_lambda", "encoding": {"fraction": [13, 19]}, "grounds": "omega_lambda"},
        {"source": "c", "kind": "ratio", "subject": "omega_lambda", "encoding": {"fraction": [26, 38]}, "grounds": "omega_lambda"},
        {"source": "d", "kind": "ratio", "subject": "omega_lambda", "encoding": {"continued_fraction": [0, 1, 2, 5, 1]}, "grounds": "omega_lambda"},
    ]


class TestIngest(unittest.TestCase):
    def test_encodings_dedup_to_one_node(self):
        store, errors = ingest(base_batch(), on_error=SILENT)
        self.assertEqual(len(store), 2)   # one measurement + one ratio (3 encodings merged)
        self.assertEqual(errors, [])

    def test_form_error_surfaces(self):
        batch = [{"source": "x", "kind": "ratio", "subject": "s", "encoding": {"fraction": [1, 0]}, "grounds": "s"}]
        _, errors = ingest(batch, on_error=SILENT)
        self.assertEqual([e.kind for e in errors if e.kind == "form"], ["form"])

    def test_ungrounded_surfaces(self):
        batch = [{"source": "x", "kind": "ratio", "subject": "s", "encoding": {"fraction": [1, 2]}, "grounds": "s"}]
        _, errors = ingest(batch, on_error=SILENT)
        self.assertIn("ungrounded", [e.kind for e in errors])

    def test_conflict_surfaces(self):
        batch = base_batch() + [
            {"source": "e", "kind": "ratio", "subject": "omega_lambda", "encoding": {"fraction": [11, 16]}, "grounds": "omega_lambda"}
        ]
        _, errors = ingest(batch, on_error=SILENT)
        self.assertIn("conflict", [e.kind for e in errors])

    def test_order_independent(self):
        b = base_batch()
        s1, _ = ingest(b, on_error=SILENT)
        sh = b[:]
        random.Random(7).shuffle(sh)
        s2, _ = ingest(sh, on_error=SILENT)
        self.assertEqual(set(s1), set(s2))

    def test_idempotent_under_duplication(self):
        b = base_batch()
        s1, _ = ingest(b, on_error=SILENT)
        s2, _ = ingest(b + b, on_error=SILENT)
        self.assertEqual(set(s1), set(s2))

    def test_shards_union_equals_sequential(self):
        b = base_batch()
        mid = len(b) // 2
        sa, _ = ingest(b[:mid], on_error=SILENT)
        sb, _ = ingest(b[mid:], on_error=SILENT)
        seq, _ = ingest(b, on_error=SILENT)
        self.assertEqual({**sa, **sb}.keys(), seq.keys())

    def test_map_one_is_pure_and_total(self):
        self.assertIsInstance(map_one({"kind": "nope"}), IngestError)
        self.assertIsInstance(
            map_one({"kind": "measurement", "subject": "s", "value": 1.0}), Sealed
        )

    def test_cross_audit_clean_when_canonicalizer_correct(self):
        # 13/19 and 26/38 reduce, dedup, and agree with their invariant.
        _, errors = ingest(base_batch(), on_error=SILENT)
        self.assertNotIn("cross_audit", [e.kind for e in errors])

    def test_map_reduce_split_matches_ingest(self):
        from ingest import map_shard, reduce_and_audit
        b = base_batch()
        sealed, _ = map_shard(b, on_error=SILENT)
        store_split, _ = reduce_and_audit(sealed, on_error=SILENT)
        store_whole, _ = ingest(b, on_error=SILENT)
        self.assertEqual(set(store_whole), set(store_split))

    def test_cross_shard_conflict_only_visible_globally(self):
        from ingest import map_shard, reduce_and_audit
        shard_a = [
            {"kind": "measurement", "subject": "x", "value": 0.5},
            {"kind": "ratio", "subject": "x", "encoding": {"fraction": [1, 2]}, "grounds": "x"},
        ]
        shard_b = [
            {"kind": "ratio", "subject": "x", "encoding": {"fraction": [1, 3]}, "grounds": "x"},
        ]
        sa, _ = map_shard(shard_a, on_error=SILENT)
        sb, _ = map_shard(shard_b, on_error=SILENT)
        _, ea = reduce_and_audit(sa, on_error=SILENT)
        _, eb = reduce_and_audit(sb, on_error=SILENT)
        self.assertNotIn("conflict", [e.kind for e in ea] + [e.kind for e in eb])
        _, eg = reduce_and_audit(sa + sb, on_error=SILENT)  # union -> the conflict appears
        self.assertIn("conflict", [e.kind for e in eg])

    def test_cross_audit_catches_buggy_canonicalizer(self):
        from ingest import unreducing_map_one
        batch = [
            {"source": "a", "kind": "measurement", "subject": "omega_lambda", "value": 0.6847},
            {"source": "b", "kind": "ratio", "subject": "omega_lambda", "encoding": {"fraction": [13, 19]}, "grounds": "omega_lambda"},
            {"source": "c", "kind": "ratio", "subject": "omega_lambda", "encoding": {"fraction": [26, 38]}, "grounds": "omega_lambda"},
        ]
        # Correct mapper: no cross-audit failure (they dedup).
        _, ok = ingest(batch, on_error=SILENT)
        self.assertNotIn("cross_audit", [e.kind for e in ok])
        # Buggy mapper: two distinct forms share one invariant -> caught.
        store, bug = ingest(batch, mapper=unreducing_map_one, on_error=SILENT)
        self.assertIn("cross_audit", [e.kind for e in bug])
        self.assertEqual(len(store), 3)  # the bug left a second, bogus form


if __name__ == "__main__":
    unittest.main()
