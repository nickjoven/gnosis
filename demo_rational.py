"""
Watch encoding-dedup and computed structure, on 13/19.

Run: python3 demo_rational.py
"""

from fractions import Fraction

import rational as R

target = Fraction(13, 19)

# Five structurally different encodings of the same rational.
encodings = {
    "fraction 13/19":          R.from_fraction(13, 19),
    "fraction 26/38 (unreduced)": R.from_fraction(26, 38),
    "continued fraction [0;1,2,6]": R.from_continued_fraction([0, 1, 2, 6]),
    "continued fraction [0;1,2,5,1]": R.from_continued_fraction([0, 1, 2, 5, 1]),
    "stern-brocot path " + R.stern_brocot_path(target): R.from_stern_brocot_path(
        R.stern_brocot_path(target)
    ),
}

print("five encodings -> one node:")
cids = set()
for name, frac in encodings.items():
    c = R.rcid(frac)
    cids.add(c)
    print(f"  {c[:16]}  {frac}   <- {name}")
print(f"\ndistinct CIDs: {len(cids)}  (encoding carried no identity)\n")

# The computed structure: 13/19 is the mediant of its two parents.
lo, hi = R.parents(target)
print(f"parents (computed, not asserted): {lo[0]}/{lo[1]}  and  {hi[0]}/{hi[1]}")
print(f"  mediant = ({lo[0]}+{hi[0]})/({lo[1]}+{hi[1]}) = "
      f"{lo[0]+hi[0]}/{lo[1]+hi[1]}  == 13/19: "
      f"{Fraction(lo[0]+hi[0], lo[1]+hi[1]) == target}")
print(f"  parent CIDs: {R.rcid(Fraction(*lo))[:12]}  {R.rcid(Fraction(*hi))[:12]}")
print("  -> the node's edges are a function of the number; recompute = same edges.\n")

# The whole derivation, computed from the number alone (no names, no citation).
chain = R.ancestry(target)
print(f"computed derivation (mediant chain from the roots, depth {len(chain)}):")
print("  " + " -> ".join(f"{f.numerator}/{f.denominator}" for f in chain))
print(f"  continued fraction: {[0, 1, 2, 6]}   stern-brocot path: {R.stern_brocot_path(target)}")

assert len(cids) == 1, "all encodings must dedup to one CID"
assert Fraction(lo[0] + hi[0], lo[1] + hi[1]) == target, "node must be the mediant of its parents"
print("\nOK — encoding is not identity; structure is computed; the hash sits between its parents.")
