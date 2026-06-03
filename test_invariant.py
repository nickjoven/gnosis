"""
Tests: identity survives rotation/relabeling; the completeness dial; metric behavior.
"""

import math
import unittest

import invariant as I


class TestInvariant(unittest.TestCase):
    def setUp(self):
        self.M = [[2.0, 1.0], [1.0, 3.0]]
        self.R = I.rotation_2d(math.radians(37))

    def test_matrix_survives_rotation(self):
        M_rot = I.conjugate(self.M, self.R)
        self.assertEqual(I.matrix_invariant_cid(self.M), I.matrix_invariant_cid(M_rot))

    def test_distinct_matrices_differ(self):
        self.assertNotEqual(
            I.matrix_invariant_cid([[2.0, 1.0], [1.0, 3.0]]),
            I.matrix_invariant_cid([[2.0, 1.0], [1.0, 4.0]]),
        )

    def test_gram_survives_rotation(self):
        X = [[1.0, 0.0], [0.0, 2.0], [1.0, 1.0]]
        self.assertEqual(
            I.gram_invariant_cid(X), I.gram_invariant_cid(I.rotate_points(X, self.R))
        )

    def test_graph_survives_relabeling(self):
        star = {0: {1, 2, 3, 4}, 1: {0}, 2: {0}, 3: {0}, 4: {0}}
        relabeled = {9: {1, 7, 3, 5}, 1: {9}, 7: {9}, 3: {9}, 5: {9}}
        self.assertEqual(I.graph_wl_cid(star), I.graph_wl_cid(relabeled))
        self.assertEqual(I.graph_spectral_cid(star), I.graph_spectral_cid(relabeled))

    def test_cospectral_collision_and_wl_separation(self):
        star = {0: {1, 2, 3, 4}, 1: {0}, 2: {0}, 3: {0}, 4: {0}}        # K(1,4)
        cycle_iso = {0: {1, 3}, 1: {0, 2}, 2: {1, 3}, 3: {0, 2}, 4: set()}  # C4 ∪ K1
        self.assertFalse(I.is_isomorphic(star, cycle_iso))
        # weak invariant collides...
        self.assertEqual(I.graph_spectral_cid(star), I.graph_spectral_cid(cycle_iso))
        # ...richer invariant separates.
        self.assertNotEqual(I.graph_wl_cid(star), I.graph_wl_cid(cycle_iso))

    def test_invariant_is_a_metric(self):
        rotated = I.power_sums(I.conjugate(self.M, self.R))
        perturbed = I.power_sums([[2.0, 1.0], [1.0, 3.05]])
        base = I.power_sums(self.M)
        self.assertAlmostEqual(I.l2(base, rotated), 0.0, places=9)  # exact
        self.assertGreater(I.l2(base, perturbed), 0.0)              # near, not equal


if __name__ == "__main__":
    unittest.main()
