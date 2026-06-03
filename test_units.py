"""
Tests: canonical base-unit dedup, dimensional homogeneity, the unit-confusion guard.
"""

import unittest

import units as U
from units import quantity, canonical_cid, same_quantity, add, mul, dim, Incommensurable


class TestUnits(unittest.TestCase):
    def test_same_quantity_dedups_across_units(self):
        self.assertTrue(same_quantity(quantity(1, "mile"), quantity(1609.344, "m")))
        self.assertTrue(same_quantity(quantity(60, "mph"), quantity(26.8224, "m/s")))

    def test_distinct_quantities_differ(self):
        self.assertFalse(same_quantity(quantity(1, "mile"), quantity(1, "km")))

    def test_commensurable_add(self):
        self.assertAlmostEqual(add(quantity(5, "m"), quantity(3, "ft")).magnitude, 5.9144, places=6)

    def test_incommensurable_add_raises(self):
        with self.assertRaises(Incommensurable):
            add(quantity(5, "m"), quantity(3, "s"))

    def test_unit_confusion_guard(self):
        lbf, N = quantity(1, "lbf"), quantity(1, "N")
        self.assertEqual(lbf.dim, N.dim)                       # same dimension (force)
        self.assertNotEqual(canonical_cid(lbf), canonical_cid(N))  # but different address
        self.assertFalse(same_quantity(lbf, N))

    def test_dimension_is_invariant_under_unit_change(self):
        self.assertEqual(quantity(1, "mile").dim, quantity(1, "m").dim)
        self.assertEqual(quantity(1, "hr").dim, quantity(1, "s").dim)

    def test_mul_adds_dimensions(self):
        speed = mul(quantity(10, "m"), quantity(1, "s"))  # m·s
        self.assertEqual(speed.dim, dim(L=1, T=1))

    def test_buggy_dimension_detected(self):
        buggy = dict(U.UNITS, mile=(1609.344, dim(L=1, T=-1)))
        bad = quantity(1, "mile", registry=buggy)
        good = quantity(1609.344, "m")
        self.assertEqual(bad.magnitude, good.magnitude)  # same number...
        self.assertNotEqual(bad.dim, good.dim)           # ...different dimension -> flagged


if __name__ == "__main__":
    unittest.main()
