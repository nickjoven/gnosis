"""
Tests for the core invariants: meaning-dedup, names-as-projection, self-audit.

Assertions check *equality relationships* between CIDs, not specific hash
values, so they hold whether the BLAKE3 module or the sha256 fallback is used.
"""

import unittest

from gnosis import Gnosis, cid, canonical_bytes


class TestGnosis(unittest.TestCase):
    def setUp(self):
        self.g = Gnosis()
        self.m = self.g.add(
            {
                "kind": "measurement",
                "observable": "omega_lambda",
                "value": 0.6847,
                "label": "Planck 2018",
            }
        )

    def claim(self, num, den, label):
        return {
            "kind": "ratio_claim",
            "observable": "omega_lambda",
            "numerator": num,
            "denominator": den,
            "parents": [{"cid": self.m, "edge": "grounds"}],
            "label": label,
        }

    def test_synonyms_dedup(self):
        """Same meaning, different name + key order -> one CID."""
        a = self.g.add(self.claim(13, 19, "Stern-Brocot depth-6 forcing"))
        b = cid(
            {
                "label": "Farey mediant 13/19",
                "parents": [{"edge": "grounds", "cid": self.m}],
                "denominator": 19,
                "observable": "omega_lambda",
                "numerator": 13,
                "kind": "ratio_claim",
            }
        )
        self.assertEqual(a, b)

    def test_different_structure_differs(self):
        """Same name, different structure -> different CID."""
        a = self.g.add(self.claim(13, 19, "same name"))
        c = self.g.add(self.claim(13, 18, "same name"))
        self.assertNotEqual(a, c)

    def test_names_not_in_identity(self):
        """The label never enters the address or the canonical bytes."""
        self.assertEqual(cid(self.claim(13, 19, "one")), cid(self.claim(13, 19, "two")))
        self.assertNotIn(b"Stern-Brocot", canonical_bytes(self.claim(13, 19, "Stern-Brocot")))

    def test_projection_accrues_labels(self):
        """The name dispute lives in the projection, on one node."""
        self.g.add(self.claim(13, 19, "Stern-Brocot depth-6 forcing"))
        a = self.g.add(self.claim(13, 19, "Farey mediant 13/19"))
        self.assertEqual(
            self.g.labels[a],
            {"Stern-Brocot depth-6 forcing", "Farey mediant 13/19"},
        )

    def test_self_audit(self):
        a = self.g.add(self.claim(13, 19, "x"))
        self.assertTrue(self.g.verify(a))

    def test_closure_is_grounded(self):
        """The encyclopedia entry is the claim plus its grounding leaf."""
        a = self.g.add(self.claim(13, 19, "x"))
        self.assertEqual(self.g.closure(a), {a, self.m})

    def test_dedup_count(self):
        """Four inputs, two of them synonyms -> three nodes."""
        self.g.add(self.claim(13, 19, "Stern-Brocot depth-6 forcing"))
        self.g.add(self.claim(13, 19, "Farey mediant 13/19"))
        self.g.add(self.claim(13, 18, "other"))
        self.assertEqual(len(self.g.cas), 3)  # measurement + 13/19 + 13/18


if __name__ == "__main__":
    unittest.main()
