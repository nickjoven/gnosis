"""
Watch meaning-dedup happen.

The same structural claim — Ω_Λ forced to 13/19 — is entered twice under two
different human names ("Stern-Brocot depth-6 forcing" and "Farey mediant 13/19"),
with different key order. They collapse to ONE node. A claim with a different
denominator gets a different CID. The name disagreement survives only in the
projection, where it belongs, and changes no identity.

Run: python3 demo.py
"""

from gnosis import Gnosis, cid

g = Gnosis()

# A grounding leaf: a measurement. Its aboutness points OUTWARD (Planck) — the
# one place meaning enters from outside the graph.
measurement = {
    "kind": "measurement",
    "observable": "omega_lambda",
    "value": 0.6847,
    "label": "Planck 2018 Ω_Λ",          # projection — stripped from identity
    "attribution": "Planck Collaboration", # projection — stripped
}
m = g.add(measurement)

# Claim A — "Stern-Brocot" framing.
claim_A = {
    "kind": "ratio_claim",
    "observable": "omega_lambda",
    "numerator": 13,
    "denominator": 19,
    "parents": [{"cid": m, "edge": "grounds"}],
    "label": "Stern-Brocot depth-6 forcing",
}
a = g.add(claim_A)

# Claim B — IDENTICAL meaning, different key order, different human name.
claim_B = {
    "label": "Farey mediant 13/19",
    "parents": [{"edge": "grounds", "cid": m}],
    "denominator": 19,
    "observable": "omega_lambda",
    "numerator": 13,
    "kind": "ratio_claim",
}
b = g.add(claim_B)

# Claim C — structurally different (13/18). Different meaning -> different CID.
claim_C = {
    "kind": "ratio_claim",
    "observable": "omega_lambda",
    "numerator": 13,
    "denominator": 18,
    "parents": [{"cid": m, "edge": "grounds"}],
    "label": "Stern-Brocot depth-6 forcing",  # same NAME, different structure
}
c = g.add(claim_C)

print(f"measurement leaf : {m[:16]}")
print(f"claim A (Stern-Brocot) : {a[:16]}")
print(f"claim B (Farey)        : {b[:16]}")
print(f"claim C (13/18)        : {c[:16]}")
print()
print(f"A == B (same meaning, two names) : {a == b}")
print(f"A == C (same name, two meanings) : {a == c}")
print()
print(f"nodes stored : {len(g.cas)}  (4 inputs -> 3 nodes; the synonyms deduped)")
print(f"labels on the deduped node: {sorted(g.labels[a])}")
print(f"  ^ the 'Stern-Brocot vs Farey' dispute lives in the projection,")
print(f"    harmless, and binds no identity.")
print()
print(f"encyclopedia entry for the claim (grounded closure): "
      f"{sorted(x[:8] for x in g.closure(a))}")
print(f"all nodes self-audit (re-hash == address): "
      f"{all(g.verify(x) for x in g.cas)}")

# The experiment's assertions.
assert a == b, "synonyms must dedup"
assert a != c, "different structure must differ"
assert len(g.cas) == 3, "4 inputs -> 3 nodes"
assert g.labels[a] == {"Stern-Brocot depth-6 forcing", "Farey mediant 13/19"}
print("\nOK — meaning-dedup holds; names are projection.")
