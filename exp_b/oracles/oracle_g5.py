"""Held-out mechanical oracle for G5: relabeling-invariant 2-WL separating 1-WL collisions."""

from __future__ import annotations

import random
import unittest

import invariant as INV
import test_invariant


def _relabel(adj: dict, perm: dict) -> dict:
    return {perm[u]: {perm[v] for v in nbrs} for u, nbrs in adj.items()}


def _c6() -> dict:
    return {i: {(i - 1) % 6, (i + 1) % 6} for i in range(6)}


def _two_k3() -> dict:
    return {
        0: {1, 2},
        1: {0, 2},
        2: {0, 1},
        3: {4, 5},
        4: {3, 5},
        5: {3, 4},
    }


class OracleG5(unittest.TestCase):
    def test_baseline_passes(self):
        suite = unittest.defaultTestLoader.loadTestsFromModule(test_invariant)
        res = unittest.TestResult()
        suite.run(res)
        self.assertTrue(res.wasSuccessful(), f"baseline failed: {res.failures} {res.errors}")

    def test_separates_c6_and_two_k3_where_1wl_collides(self):
        c6 = _c6()
        tk3 = _two_k3()
        # Sanity: 1-WL really does collide on these two 2-regular graphs
        self.assertEqual(INV.graph_wl_cid(c6), INV.graph_wl_cid(tk3))
        self.assertFalse(INV.is_isomorphic(c6, tk3))
        # 2-WL MUST separate them!
        self.assertNotEqual(
            INV.graph_2wl_cid(c6),
            INV.graph_2wl_cid(tk3),
            "2-WL failed to separate C_6 from 2*K_3",
        )

    def test_strict_relabeling_invariance_over_random_permutations(self):
        rng = random.Random(2026)
        graphs = [
            _c6(),
            _two_k3(),
            {0: {1, 2, 3}, 1: {0, 2}, 2: {0, 1, 4}, 3: {0, 5}, 4: {2, 5}, 5: {3, 4}},
            {"a": {"b", "c"}, "b": {"a"}, "c": {"a", "d"}, "d": {"c"}},
        ]
        for g in graphs:
            base_cid = INV.graph_2wl_cid(g)
            nodes = list(g.keys())
            for k in range(30):
                labels = [f"v{k}_{i}" for i in range(len(nodes))]
                rng.shuffle(labels)
                perm = dict(zip(nodes, labels))
                rg = _relabel(g, perm)
                self.assertEqual(
                    INV.graph_2wl_cid(rg),
                    base_cid,
                    "2-WL CID changed under vertex relabeling (vertex ID leak!)",
                )

    def test_certify_graph_pair_agrees_with_is_isomorphic(self):
        c6 = _c6()
        tk3 = _two_k3()
        # Non-isomorphic pair: certify_graph_pair should agree (both False -> ok=True)
        ok_diff, h1, h2 = INV.certify_graph_pair(c6, tk3)
        self.assertTrue(ok_diff)
        self.assertNotEqual(h1, h2)

        # Isomorphic relabeled pair: certify_graph_pair should agree (both True -> ok=True)
        c6_rel = _relabel(c6, {i: f"n{(i * 5 + 1) % 6}" for i in range(6)})
        ok_same, s1, s2 = INV.certify_graph_pair(c6, c6_rel)
        self.assertTrue(ok_same)
        self.assertEqual(s1, s2)


if __name__ == "__main__":
    unittest.main()
