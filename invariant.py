"""
invariant.py — identity by what survives the transformation.

The dual of canonicalization. Instead of picking a canonical representative
(gauge-fix / form / meter), compute a quantity invariant under a symmetry group,
so the identity *survives* the transformation: a rotated matrix, a relabeled
graph — same content, same address.

Wheels: in production these are `numpy.linalg.eigvals` (matrix spectrum) and
`networkx.weisfeiler_lehman_graph_hash` (graph invariant). Neither is installable
in this sandbox, so we use their dependency-free equivalents:

  - **power-sum traces** tr(M), tr(M²), … — conjugation-invariant (survive
    change of basis / rotation), eigensolver-free, and complete for k = n
    (Newton's identities recover the spectrum). They also dodge the float
    eigenvalue-*ordering* ambiguity, which suits a content address.
  - **1-WL** color refinement — the relabeling-invariant graph signature
    `weisfeiler_lehman_graph_hash` computes.

The continuous invariant is quantized (rounded) before hashing — that rounding
is "form constrains uniqueness" applied to the invariant, so numerically-equal
signatures collapse to one CID. Invariant (survives rotation) + quantization
(a metrical grid) compose into a content address.
"""

from __future__ import annotations
import hashlib
import math
from collections import Counter
from itertools import permutations

from gnosis import cid


# --- tiny linear algebra (lists of lists; in production this is numpy) ---


def _matmul(A, B):
    Bt = list(zip(*B))
    return [[sum(a * b for a, b in zip(row, col)) for col in Bt] for row in A]


def _transpose(A):
    return [list(r) for r in zip(*A)]


def _trace(A):
    return sum(A[i][i] for i in range(len(A)))


def _q(x, decimals=9):
    r = round(float(x), decimals)
    return r + 0.0  # normalize -0.0 -> 0.0


def power_sums(M):
    """[tr(M), tr(M²), …, tr(Mⁿ)] — the complete similarity invariant, eigensolver-free.

    tr((R⁻¹MR)ᵏ) = tr(R⁻¹MᵏR) = tr(Mᵏ), so every entry survives a basis change /
    rotation. Newton's identities turn these into the characteristic polynomial,
    so for k = n they determine the spectrum.
    """
    n = len(M)
    acc = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]  # M⁰
    out = []
    for _ in range(n):
        acc = _matmul(acc, M)
        out.append(_trace(acc))
    return out


def matrix_invariant_cid(M, decimals=9):
    """A rotation/basis-invariant content address: M and R⁻¹MR hash identically."""
    sig = [_q(p, decimals) for p in power_sums(M)]
    return cid({"kind": "matrix_invariant", "power_sums": sig})


def gram_invariant_cid(points, decimals=9):
    """Rotation-invariant address for a point cloud via the Gram matrix.
    (RX)(RX)ᵀ = X Xᵀ, so rotating the points leaves the address fixed."""
    X = points
    return matrix_invariant_cid(_matmul(X, _transpose(X)), decimals)


def rotation_2d(theta):
    c, s = math.cos(theta), math.sin(theta)
    return [[c, -s], [s, c]]


def conjugate(M, R):
    """RᵀMR — change M into the rotated basis (a similarity transform)."""
    return _matmul(_matmul(_transpose(R), M), R)


def rotate_points(X, R):
    """Rotate each row vector: X Rᵀ."""
    return _matmul(X, _transpose(R))


def l2(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


# --- graph invariants (adjacency as {node: set(neighbors)}) ---


def _adj_to_matrix(adj):
    nodes = sorted(adj)
    idx = {v: i for i, v in enumerate(nodes)}
    n = len(nodes)
    M = [[0.0] * n for _ in range(n)]
    for v in adj:
        for u in adj[v]:
            M[idx[v]][idx[u]] = 1.0
    return M


def graph_spectral_cid(adj, decimals=6):
    """Cheap, WEAK invariant: the adjacency spectrum (relabeling-invariant since a
    relabeling is a permutation similarity PᵀAP). INCOMPLETE — cospectral
    non-isomorphic graphs collide here."""
    return matrix_invariant_cid(_adj_to_matrix(adj), decimals)


def _short(s: str) -> str:
    return hashlib.blake2b(s.encode(), digest_size=8).hexdigest()


def wl_hash(adj, rounds=3):
    """1-WL color refinement -> a relabeling-invariant structural signature.
    Stronger than the spectrum: separates the standard cospectral pair. This is
    the dependency-free stand-in for networkx.weisfeiler_lehman_graph_hash."""
    labels = {v: str(len(adj[v])) for v in adj}  # init by degree (structural)
    for _ in range(rounds):
        labels = {
            v: _short(labels[v] + "|" + ",".join(sorted(labels[u] for u in adj[v])))
            for v in adj
        }
    # graph invariant = sorted multiset of final structural labels
    return sorted(Counter(labels.values()).items())


def graph_wl_cid(adj, rounds=3):
    return cid({"kind": "graph_wl", "wl": wl_hash(adj, rounds)})


def is_isomorphic(adj1, adj2):
    """Ground truth by brute force — only for tiny graphs (the mock's test pairs).
    In production this is networkx.is_isomorphic / nauty."""
    n1, n2 = sorted(adj1), sorted(adj2)
    if len(n1) != len(n2):
        return False
    edges1 = {(min(a, b), max(a, b)) for a in adj1 for b in adj1[a]}
    for perm in permutations(n2):
        m = dict(zip(n1, perm))
        mapped = {(min(m[a], m[b]), max(m[a], m[b])) for (a, b) in edges1}
        edges2 = {(min(a, b), max(a, b)) for a in adj2 for b in adj2[a]}
        if mapped == edges2:
            return True
    return False
