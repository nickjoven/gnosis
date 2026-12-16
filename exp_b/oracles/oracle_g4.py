"""Held-out mechanical oracle for G4: compound SI unit parser, div/power, convert."""

from __future__ import annotations

import unittest

import test_units
import units as U


class OracleG4(unittest.TestCase):
    def test_baseline_passes(self):
        suite = unittest.defaultTestLoader.loadTestsFromModule(test_units)
        res = unittest.TestResult()
        suite.run(res)
        self.assertTrue(res.wasSuccessful(), f"baseline failed: {res.failures} {res.errors}")

    def test_compound_unit_equivalences_and_precedence(self):
        # kg*m/s^2 == N
        q_force_1 = U.quantity(10.0, "kg*m/s^2")
        q_force_2 = U.quantity(10.0, "N")
        self.assertTrue(U.same_quantity(q_force_1, q_force_2))

        # Precedence: left-associative '*' and '/'
        # m/s*s == (m/s)*s == m, whereas m/(s*s) == m/s^2
        self.assertTrue(U.same_quantity(U.quantity(5.0, "m/s*s"), U.quantity(5.0, "m")))
        self.assertTrue(U.same_quantity(U.quantity(5.0, "m/(s*s)"), U.quantity(5.0, "m/s^2")))
        self.assertFalse(U.same_quantity(U.quantity(5.0, "m/s*s"), U.quantity(5.0, "m/(s*s)")))

        # Negative and zero exponents
        self.assertTrue(U.same_quantity(U.quantity(9.8, "m*s^-2"), U.quantity(9.8, "m/s^2")))
        self.assertTrue(U.same_quantity(U.quantity(3.0, "m^0"), U.quantity(3.0, "s^0")))
        self.assertEqual(U.quantity(3.0, "m^0").dim, U.dim())

        # Compound conversion scaling: km/hr == 1000/3600 m/s
        self.assertTrue(U.same_quantity(U.quantity(36.0, "km/hr"), U.quantity(10.0, "m/s")))

        # Unknown unit fails loud
        with self.assertRaises(ValueError):
            U.parse_unit("furlong/fortnight")

    def test_div_power_convert_and_negative_zero(self):
        d = U.quantity(100.0, "m")
        t = U.quantity(10.0, "s")
        v = U.div(d, t)
        self.assertTrue(U.same_quantity(v, U.quantity(10.0, "m/s")))

        with self.assertRaises(ZeroDivisionError):
            U.div(d, U.quantity(0.0, "s"))

        area = U.power(U.quantity(3.0, "m"), 2)
        self.assertTrue(U.same_quantity(area, U.quantity(9.0, "m^2")))
        inv_t = U.power(U.quantity(2.0, "s"), -1)
        self.assertTrue(U.same_quantity(inv_t, U.quantity(0.5, "s^-1")))

        # Negative zero must normalize to +0.0 CID
        self.assertEqual(
            U.canonical_cid(U.quantity(-0.0, "m")),
            U.canonical_cid(U.quantity(0.0, "m")),
        )

        # convert() returns scalar in target unit, rejects incommensurable
        self.assertAlmostEqual(U.convert(U.quantity(1.0, "km/hr"), "m/s"), 1000.0 / 3600.0, places=9)
        self.assertAlmostEqual(U.convert(U.quantity(10.0, "N"), "kg*m/s^2"), 10.0, places=9)
        with self.assertRaises(U.Incommensurable):
            U.convert(U.quantity(10.0, "N"), "m/s")


if __name__ == "__main__":
    unittest.main()
