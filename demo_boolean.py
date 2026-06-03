"""
Boolean functions: ROBDD canonical form, truth-table cross-audit.

Run: python3 demo_boolean.py
"""

import boolean as B
from boolean import var, const, NOT, AND, OR, XOR, bool_cid, BDD, BuggyBDD

NV = 3
a, b, c = var(0), var(1), var(2)

print("== dedup: distributivity & De Morgan -> one ROBDD ==")
f1 = OR(AND(a, b), AND(a, c))       # (a&b) | (a&c)
f2 = AND(a, OR(b, c))               # a & (b|c)
f3 = NOT(OR(NOT(a), AND(NOT(b), NOT(c))))  # De Morgan tangle of the same function
g = OR(a, b)                        # a different function
print(f"  (a&b)|(a&c) : {bool_cid(f1, NV)[:12]}")
print(f"  a&(b|c)     : {bool_cid(f2, NV)[:12]}   equal: {bool_cid(f1, NV) == bool_cid(f2, NV)}")
print(f"  De Morgan   : {bool_cid(f3, NV)[:12]}   equal: {bool_cid(f1, NV) == bool_cid(f3, NV)}")
print(f"  a|b (other) : {bool_cid(g, NV)[:12]}   equal: {bool_cid(f1, NV) == bool_cid(g, NV)}")

print("\n== the ROBDD's unique table IS a CAS (isomorphic subgraphs share by CID) ==")
bdd = BDD(NV)
root = bdd.build(f1)
print(f"  a&(b|c) reduces to {bdd.size(root)} decision nodes (canonical, shared)")

print("\n== cross-audit: walk the canonical ROBDD vs evaluate the formula ==")
ok_ok, _ = B.certify(f1, NV, builder=BDD)
ok_bug, _ = B.certify(f1, NV, builder=BuggyBDD)
print(f"  correct builder certifies:                {ok_ok}")
print(f"  buggy builder (swapped cofactors) certifies: {ok_bug}")
print(f"  truth table is the COMPLETE invariant: two functions collide iff truly equal.")

print("\n== equivalence checking: the EDA problem, as a CID comparison ==")
xor_chain = XOR(XOR(a, b), c)              # parity of a,b,c
or_of_odd = OR(AND(a, NOT(b), NOT(c)), AND(NOT(a), b, NOT(c)),
               AND(NOT(a), NOT(b), c), AND(a, b, c))  # same parity, sum-of-products
print(f"  parity == its SOP form: {bool_cid(xor_chain, NV) == bool_cid(or_of_odd, NV)}")
