"""
gnosis — a content-addressed scientific encyclopedia for engines.

Names are not identity. A concept *is* its canonical structure, addressed by the
BLAKE3 hash of that structure. Human labels ("Stern-Brocot tree", "Farey mediant")
live in a detachable projection and never enter the address — so two human
framings of the same structural claim collapse to one node.

Proof-by-port of the discipline in ket/PORTING.md: a minimal, greenfield
substrate implementing the contract (Address, Seal log, Projection) to test
whether it transfers. The gate is canonicalization: same meaning -> same CID.
"""

from __future__ import annotations
import json
from dataclasses import dataclass, field

try:
    import blake3

    def _hash(b: bytes) -> str:
        return blake3.blake3(b).hexdigest()
except ImportError:  # spike fallback; structure is identical, only the CID alg differs
    import hashlib

    def _hash(b: bytes) -> str:
        return hashlib.sha256(b).hexdigest()


# Fields that are HUMAN PROJECTION — names, prose, attribution. They are stripped
# before addressing, so they never bind identity. This is "hash the names":
# whatever you call it, two structurally identical claims are one node.
PROJECTION_FIELDS = {"label", "name", "prose", "aka", "note", "attribution"}

EDGE_KINDS = {"grounds", "derives", "proposes"}


def canonical_bytes(content: dict) -> bytes:
    """Deterministic byte form of a claim's MEANING.

    - projection fields (names/prose) removed — they are not identity;
    - keys sorted recursively, separators fixed.
    Same meaning -> same bytes, regardless of human framing or key order.
    """

    def strip(v):
        if isinstance(v, dict):
            return {k: strip(x) for k, x in v.items() if k not in PROJECTION_FIELDS}
        if isinstance(v, list):
            return [strip(x) for x in v]
        return v

    return json.dumps(strip(content), sort_keys=True, separators=(",", ":")).encode()


def cid(content: dict) -> str:
    return _hash(canonical_bytes(content))


class Gnosis:
    """The substrate: a CAS of canonical claims + a detachable name projection.

    The encyclopedia is the grounded closure of the typed claim graph. Names are
    a view of it, not part of it.
    """

    def __init__(self):
        self.cas: dict[str, bytes] = {}            # cid -> canonical bytes (Address)
        self.content: dict[str, dict] = {}         # cid -> stripped content (for reads)
        self.labels: dict[str, set[str]] = {}      # cid -> human labels (PROJECTION)

    def add(self, claim: dict) -> str:
        """Seal a claim. Returns its CID. Idempotent: same meaning -> same CID.

        A human `label` (if present) is recorded in the projection, never in the
        address — so re-adding the same claim under a different name dedups to
        one node and merely accrues another label.
        """
        c = cid(claim)
        self.cas[c] = canonical_bytes(claim)
        self.content[c] = json.loads(self.cas[c])
        for k in ("label", "name", "aka"):
            if claim.get(k):
                self.labels.setdefault(c, set()).add(claim[k])
        return c

    def verify(self, c: str) -> bool:
        """Self-audit: the stored bytes still hash to their address."""
        return _hash(self.cas[c]) == c

    def parents(self, c: str):
        """Typed edges (grounds/derives/proposes) — part of canonical content."""
        return [(p["cid"], p["edge"]) for p in self.content[c].get("parents", [])]

    def closure(self, c: str) -> set[str]:
        """The grounded closure reachable from a claim — the encyclopedia entry."""
        seen, stack = set(), [c]
        while stack:
            x = stack.pop()
            if x in seen or x not in self.content:
                continue
            seen.add(x)
            stack.extend(p for p, _ in self.parents(x))
        return seen
