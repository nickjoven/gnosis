"""
Agentic parallel ingest: errors surface immediately, the store is order-free.

Run: python3 demo_ingest.py
"""

import random

from ingest import ingest

# What a fleet of agents emitted — some good, some not.
batch = [
    {"source": "agentA", "kind": "measurement", "subject": "omega_lambda", "value": 0.6847},
    {"source": "agentB", "kind": "ratio", "subject": "omega_lambda", "encoding": {"fraction": [13, 19]}, "grounds": "omega_lambda"},
    {"source": "agentC", "kind": "ratio", "subject": "omega_lambda", "encoding": {"fraction": [26, 38]}, "grounds": "omega_lambda"},   # dup of 13/19
    {"source": "agentD", "kind": "ratio", "subject": "omega_lambda", "encoding": {"continued_fraction": [0, 1, 2, 5, 1]}, "grounds": "omega_lambda"},  # also 13/19
    {"source": "agentE", "kind": "ratio", "subject": "omega_lambda", "encoding": {"fraction": [11, 16]}, "grounds": "omega_lambda"},   # CONFLICT: different value
    {"source": "agentF", "kind": "ratio", "subject": "spectral_tilt", "encoding": {"fraction": [1, 0]}, "grounds": "spectral_tilt"},   # FORM: den 0
    {"source": "agentG", "kind": "ratio", "subject": "fine_structure", "encoding": {"fraction": [1, 137]}, "grounds": "fine_structure"},  # UNGROUNDED
]

print("== ingest (errors surface immediately as agents finish) ==")
store, errors = ingest(batch, workers=4)
print(f"\nstored nodes: {len(store)}   errors: {len(errors)}")
print("(the three 13/19 encodings deduped to one node; omega_lambda has a live conflict)\n")

print("== the construction is order-free (commutative monoid) ==")
shuffled = batch[:]
random.Random(1).shuffle(shuffled)
store2, errors2 = ingest(shuffled, workers=4, on_error=lambda e: None)
store3, _ = ingest(batch + batch, workers=4, on_error=lambda e: None)  # duplicated input
print(f"  same store under shuffle:     {set(store) == set(store2)}")
print(f"  same store under duplication: {set(store) == set(store3)}   (idempotent)")
print(f"  same error kinds either order: "
      f"{sorted(e.kind for e in errors) == sorted(e.kind for e in errors2)}")

print("\n== shard it across agents, merge by union == sequential ==")
mid = len(batch) // 2
s_a, _ = ingest(batch[:mid], on_error=lambda e: None)
s_b, _ = ingest(batch[mid:], on_error=lambda e: None)
merged = {**s_a, **s_b}                       # union — the monoid merge
seq, _ = ingest(batch, on_error=lambda e: None)
print(f"  shard-A ∪ shard-B == sequential store: {set(merged) == set(seq)}")

print("\n== fail-fast: stop and surface on first error ==")
_, ff = ingest(batch, fail_fast=True, on_error=lambda e: None)
print(f"  surfaced {len(ff)} error then halted (vs {len(errors)} in full run)")
