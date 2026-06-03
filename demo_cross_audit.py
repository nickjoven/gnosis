"""
The form<->invariant cross-audit: catching a canonicalizer bug that dedup misses.

Two encodings of 13/19 (13/19 and 26/38) should be one node. A correct
canonicalizer reduces both and they dedup. A *buggy* one that forgets to reduce
gives them two distinct form-CIDs — dedup sees nothing wrong, because the forms
differ. But both have the same invariant (the value 0.6842…), so the cross-audit
fires: one value, two canonical forms.

Run: python3 demo_cross_audit.py
"""

from ingest import ingest, unreducing_map_one

batch = [
    {"source": "a", "kind": "measurement", "subject": "omega_lambda", "value": 0.6847},
    {"source": "b", "kind": "ratio", "subject": "omega_lambda", "encoding": {"fraction": [13, 19]}, "grounds": "omega_lambda"},
    {"source": "c", "kind": "ratio", "subject": "omega_lambda", "encoding": {"fraction": [26, 38]}, "grounds": "omega_lambda"},
]

print("== correct canonicalizer ==")
store_ok, err_ok = ingest(batch, on_error=lambda e: None)
print(f"  nodes: {len(store_ok)}   (13/19 and 26/38 reduced and deduped)")
print(f"  cross_audit errors: {[e.kind for e in err_ok if e.kind == 'cross_audit']}   -> form and invariant agree\n")

print("== buggy canonicalizer (forgets to reduce) ==")
store_bug, err_bug = ingest(batch, mapper=unreducing_map_one, on_error=lambda e: None)
print(f"  nodes: {len(store_bug)}   (26/38 NOT reduced -> a second, bogus form)")
ca = [e for e in err_bug if e.kind == "cross_audit"]
print(f"  cross_audit fired: {bool(ca)}")
for e in ca:
    print(f"    value {e.source}: {e.detail}")
print("\n  Note: dedup-by-form alone saw nothing — the two forms looked distinct.")
print("  Only the invariant route (the value) revealed they are the same rational.")
