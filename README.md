# gnosis

A content-addressed scientific encyclopedia **for an engine**, not a human.

A concept is not its name. It is its canonical structure, addressed by the
BLAKE3 hash of that structure. "Stern-Brocot tree," "Farey mediant" — to an
engine these are not signal; they're entry points for the training prior to
overwrite the substrate. So they are stripped: **hash the names.** Whatever you
call it, two structurally identical claims are *one node*.

This is the **proof-by-port** from [`ket/PORTING.md`](../ket/PORTING.md): a
minimal, greenfield substrate built to test whether the discipline transfers to
something that isn't harmonics or ket. It implements the contract's load-bearing
core and stops there.

## The thesis, demonstrated

```
$ python3 demo.py
claim A (Stern-Brocot) : 9a114ff0e78d3cbf
claim B (Farey)        : 9a114ff0e78d3cbf      # same meaning, two names -> ONE node
claim C (13/18)        : c931e0cce99fd27f      # same name, two meanings -> different
A == B : True
A == C : False
labels on the deduped node: ['Farey mediant 13/19', 'Stern-Brocot depth-6 forcing']
```

Identity is by **structure**, not name. Inclusion is by **grounded
reachability**, not fame. The name lives in a detachable projection; the
"Stern-Brocot vs Farey" dispute is a harmless projection-layer annotation that
binds no identity.

## How it maps to the contract

| Contract capability (PORTING.md §1) | Here |
|---|---|
| **Address** | `cid(content)` = BLAKE3 of canonical bytes |
| **Canonicalization** (the gate) | `canonical_bytes`: strip projection fields, sort keys recursively — *same meaning → same bytes* |
| **Seal log / store** | `Gnosis.cas` (cid → canonical bytes) |
| **Projection (detachable names)** | `Gnosis.labels` (cid → human labels) |
| **Verify** | `Gnosis.verify` (re-hash == address) |
| **Typed edges / closure** | `parents` (grounds/derives/proposes) in content; `closure()` is the encyclopedia entry |

## What this proves — and what it doesn't

**Proves:** with canonicalization, meaning-dedup is real and names are pure
projection. The encyclopedia is the grounded closure of the typed claim graph,
content-addressed, self-auditing. An engine navigates it by structure; there is
no alphabetical index because alphabetical order is a name-artifact.

**Doesn't (the honest 90%):**

1. **Canonicalization for rich content.** Here, claims are already *structured*
   (typed fields), so canonical form is just key-sorting + projection-stripping.
   The real difficulty is canonicalizing genuine claims so that *structurally*
   equivalent statements — not just key-reordered ones — collapse. That is the
   residual *language problem*; this spike assumes claims arrive structured.
2. **Grounding points outward.** The graph is self-consistent and *about nothing*
   until its `grounds` leaves touch reality (here, a Planck measurement). You can
   content-address the *record*, but the leaf still refers outside the graph —
   the one place a human or instrument must vouch.

## Status

A spike. Greenfield Python + BLAKE3, no remote. Working name `gnosis` — rename
freely. The point was to watch dedup happen on a real pair; it does.
