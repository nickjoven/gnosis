"""
Identity that survives the transformation — rotation and relabeling.

Run: python3 demo_invariant.py
"""

import math

import invariant as I
from gnosis import cid

print("== a matrix that survives rotation ==")
M = [[2.0, 1.0], [1.0, 3.0]]                 # symmetric content
R = I.rotation_2d(math.radians(37))
M_rot = I.conjugate(M, R)                     # same content, rotated basis
print(f"  raw-bytes CID:  M {cid({'m': M})[:12]}   M_rot {cid({'m': M_rot})[:12]}  (differ)")
print(f"  invariant CID:  M {I.matrix_invariant_cid(M)[:12]}   "
      f"M_rot {I.matrix_invariant_cid(M_rot)[:12]}  "
      f"(equal: {I.matrix_invariant_cid(M) == I.matrix_invariant_cid(M_rot)})")

print("\n== a point cloud that survives rotation (Gram) ==")
X = [[1.0, 0.0], [0.0, 2.0], [1.0, 1.0]]
X_rot = I.rotate_points(X, R)
print(f"  invariant CID equal under rotation: "
      f"{I.gram_invariant_cid(X) == I.gram_invariant_cid(X_rot)}")

print("\n== a graph that survives relabeling (the 'hash the names' case) ==")
star = {0: {1, 2, 3, 4}, 1: {0}, 2: {0}, 3: {0}, 4: {0}}            # K_{1,4}
star_relabeled = {9: {1, 7, 3, 5}, 1: {9}, 7: {9}, 3: {9}, 5: {9}}  # same graph, renamed
print(f"  WL CID equal under relabeling:       "
      f"{I.graph_wl_cid(star) == I.graph_wl_cid(star_relabeled)}")
print(f"  spectral CID equal under relabeling: "
      f"{I.graph_spectral_cid(star) == I.graph_spectral_cid(star_relabeled)}")

print("\n== the completeness dial: a cospectral collision ==")
cycle_iso = {0: {1, 3}, 1: {0, 2}, 2: {1, 3}, 3: {0, 2}, 4: set()}  # C4 ∪ K1
print(f"  K(1,4) vs C4+K1 isomorphic?        {I.is_isomorphic(star, cycle_iso)}")
print(f"  spectral CID equal (cospectral!)?  "
      f"{I.graph_spectral_cid(star) == I.graph_spectral_cid(cycle_iso)}   "
      f"<- weak invariant COLLIDES")
print(f"  WL CID equal?                      "
      f"{I.graph_wl_cid(star) == I.graph_wl_cid(cycle_iso)}   "
      f"<- richer invariant SEPARATES")

print("\n== the invariant is also a similarity metric (precise + fuzzy) ==")
M2 = [[2.0, 1.0], [1.0, 3.05]]               # M, slightly perturbed
d_same = I.l2(I.power_sums(M), I.power_sums(I.conjugate(M, R)))
d_near = I.l2(I.power_sums(M), I.power_sums(M2))
print(f"  ||invariant(M) - invariant(rotated M)|| = {d_same:.2e}   (exact match)")
print(f"  ||invariant(M) - invariant(perturbed M)|| = {d_near:.4f}   (near match)")
print("  -> exact equivalence collapses to one CID; near-equivalence is a small distance.")

print("\nOK — identity survives rotation and relabeling; spectrum collides where WL separates.")
