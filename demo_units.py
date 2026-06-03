"""
Units: canonical base-unit dedup, dimensional cross-audit, the unit-confusion guard.

Run: python3 demo_units.py
"""

import units as U
from units import quantity, canonical_cid, same_quantity, add, mul, dim, Incommensurable

print("== dedup: same quantity, different units -> one address ==")
print(f"  1 mile == 1609.344 m : {same_quantity(quantity(1, 'mile'), quantity(1609.344, 'm'))}")
print(f"  60 mph == 26.8224 m/s: {same_quantity(quantity(60, 'mph'), quantity(26.8224, 'm/s'))}")
print(f"  1 mile == 1 km       : {same_quantity(quantity(1, 'mile'), quantity(1, 'km'))}")

print("\n== dimensional homogeneity (the cross-audit): only commensurables add ==")
print(f"  5 m + 3 ft = {add(quantity(5, 'm'), quantity(3, 'ft')).magnitude:.4f} m  (ok, both length)")
try:
    add(quantity(5, 'm'), quantity(3, 's'))
except Incommensurable as e:
    print(f"  5 m + 3 s -> caught: {e}")

print("\n== the unit-confusion guard (Mars Climate Orbiter class) ==")
lbf = quantity(1, "lbf")
N = quantity(1, "N")
print(f"  1 lbf and 1 N share a dimension (force): {lbf.dim == N.dim}")
print(f"  but are DIFFERENT addresses:             {canonical_cid(lbf)[:12]} vs {canonical_cid(N)[:12]}")
print(f"  same_quantity(1 lbf, 1 N): {same_quantity(lbf, N)}   "
      f"-> a silent lbf-for-N substitution is impossible; the address differs.")

print("\n== the dimension is the invariant (survives unit change) ==")
print(f"  mile dim {U._show(quantity(1,'mile').dim)} == m dim {U._show(quantity(1,'m').dim)}: "
      f"{quantity(1,'mile').dim == quantity(1,'m').dim}")
# a buggy registry: mile mis-dimensioned as a speed
buggy = dict(U.UNITS, mile=(1609.344, dim(L=1, T=-1)))
bad = quantity(1, "mile", registry=buggy)
good = quantity(1609.344, "m")
print(f"  buggy 'mile' (L·T^-1) vs 1609.344 m (L): same magnitude, "
      f"dims agree: {bad.dim == good.dim}  -> cross-audit would flag it")
