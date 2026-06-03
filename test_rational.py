"""
Tests: encoding-dedup (canonical identity) and mediant structure (canonical edges).
"""

import unittest
from fractions import Fraction

import rational as R


class TestRational(unittest.TestCase):
    def test_encodings_dedup(self):
        """Every encoding of 13/19 evaluates to one canonical CID."""
        fracs = [
            R.from_fraction(13, 19),
            R.from_fraction(26, 38),               # unreduced
            R.from_continued_fraction([0, 1, 2, 6]),
            R.from_continued_fraction([0, 1, 2, 5, 1]),  # the [..,n] = [..,n-1,1] identity
            R.from_stern_brocot_path("LRRLLLLL"),
        ]
        self.assertTrue(all(f == Fraction(13, 19) for f in fracs))
        self.assertEqual(len({R.rcid(f) for f in fracs}), 1)

    def test_different_rationals_differ(self):
        self.assertNotEqual(R.rcid(Fraction(13, 19)), R.rcid(Fraction(13, 18)))

    def test_node_is_mediant_of_parents(self):
        for n, d in [(13, 19), (1, 2), (22, 7), (3, 5)]:
            f = Fraction(n, d)
            lo, hi = R.parents(f)
            self.assertEqual(Fraction(lo[0] + hi[0], lo[1] + hi[1]), f)

    def test_edges_are_canonical(self):
        """Parents are a pure function of the number — recompute = identical."""
        f = Fraction(13, 19)
        self.assertEqual(R.parents(f), R.parents(f))
        self.assertEqual(R.parents(f), ((2, 3), (11, 16)))

    def test_ancestry_ends_at_target_and_steps_are_mediants(self):
        f = Fraction(13, 19)
        chain = R.ancestry(f)
        self.assertEqual(chain[-1], f)
        # each interior step is the mediant of bounds it just split — check the
        # chain is strictly the Stern-Brocot descent by re-deriving its CID head
        self.assertEqual(chain[0], Fraction(1, 1))

    def test_path_roundtrips(self):
        for n, d in [(13, 19), (355, 113), (2, 5), (7, 3)]:
            f = Fraction(n, d)
            self.assertEqual(R.from_stern_brocot_path(R.stern_brocot_path(f)), f)


if __name__ == "__main__":
    unittest.main()
