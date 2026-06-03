"""
ingest.py — a constructive, agentic, parallel ingest pipeline for gnosis.

Why it parallelizes: content-addressing makes the store a *commutative monoid*.
Every CID is a pure function of content; dedup is set-union (commutative,
associative, idempotent). So independent agents can ingest in any order or
interleaving and converge to the same store — no write-write conflicts, no
locks. The construction is embarrassingly parallel; the only thing that needs
surfacing is an *error*, because that is the one place the build is not
well-formed.

Shape:  MAP (parallel, pure, fail-fast per item)
        -> REDUCE (commutative union + collision check)
        -> AUDIT (store-relative: grounding, conflict).
Errors are surfaced the instant a worker produces one (an `on_error` callback),
with the offending source, and never silently corrupt the store. In a real
deployment the MAP workers are LLM agents emitting claims; this is the harness
that canonicalizes, addresses, validates, and merges what they produce.

Error taxonomy (mirrors DESIGN.md's conflict types):
  malformed  - couldn't parse
  form       - violates the schema/meter (e.g. denominator 0)
  collision  - a CID already holds *different* content (form over-merge / hash bug)
  ungrounded - a derived claim whose grounds don't resolve (about nothing)
  conflict   - two claims assert different values for one canonical subject
  cross_audit- canonical form and an independent invariant disagree on identity
               (canonicalizer under-merge / too-weak invariant)
"""

from __future__ import annotations
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from fractions import Fraction

import rational as R
from gnosis import cid


@dataclass(frozen=True)
class Sealed:
    cid: str
    subject: str
    content: dict
    grounds: str | None
    invariant: float | None = None  # computed independently of the form


@dataclass(frozen=True)
class IngestError:
    source: str
    kind: str
    detail: str


def _evaluate(enc: dict) -> Fraction:
    if "fraction" in enc:
        return R.from_fraction(*enc["fraction"])
    if "continued_fraction" in enc:
        return R.from_continued_fraction(enc["continued_fraction"])
    if "stern_brocot" in enc:
        return R.from_stern_brocot_path(enc["stern_brocot"])
    raise ValueError(f"unknown encoding {sorted(enc)}")


def map_one(raw: dict):
    """Pure per-item stage — parse, form-check, canonicalize, address. Parallel-safe."""
    src = raw.get("source", repr(raw))
    kind = raw.get("kind")
    try:
        if kind == "measurement":
            content = {"kind": "measurement", "subject": raw["subject"], "value": float(raw["value"])}
            return Sealed(cid(content), raw["subject"], content, None)
        if kind == "ratio":
            f = _evaluate(raw["encoding"])  # ZeroDivisionError here -> form error
            content = {"kind": "ratio_claim", "subject": raw["subject"], "num": f.numerator, "den": f.denominator}
            # invariant: the value via division — an independent route from the
            # gcd-reduction that produced the form. A correct canonicalizer makes
            # the two agree; a bug makes them disagree (caught in the cross-audit).
            inv = round(f.numerator / f.denominator, 12)
            return Sealed(cid(content), raw["subject"], content, raw.get("grounds"), inv)
        return IngestError(src, "malformed", f"unknown kind {kind!r}")
    except ZeroDivisionError:
        return IngestError(src, "form", "denominator is zero")
    except (KeyError, TypeError, ValueError) as e:
        return IngestError(src, "malformed", str(e))


def _default_surface(e: IngestError) -> None:
    print(f"  ! {e.kind:10} {e.source}: {e.detail}", file=sys.stderr)


def map_shard(raws, workers: int = 4, fail_fast: bool = False, on_error=_default_surface, mapper=map_one):
    """Parallel, pure MAP — parse / canonicalize / address. The fan-out unit:
    no shared state, no global view, so it is freely shardable and containerizable.
    Returns (sealed: [Sealed], errors: [IngestError])."""
    errors: list[IngestError] = []
    sealed: list[Sealed] = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(mapper, r) for r in raws]
        for fut in as_completed(futs):
            res = fut.result()
            if isinstance(res, IngestError):
                errors.append(res)
                on_error(res)
                if fail_fast:
                    for f in futs:
                        f.cancel()
                    return sealed, errors
            else:
                sealed.append(res)
    return sealed, errors


def reduce_and_audit(sealed, on_error=_default_surface):
    """Global REDUCE (commutative union + collision) + AUDIT (grounding, conflict,
    cross-audit). Must see the FULL union — a cross-shard conflict is invisible
    per shard — so this is the coordinator step, run once on the merged sealed set.
    Returns (store: {cid: content}, errors: [IngestError])."""
    errors: list[IngestError] = []

    # REDUCE — commutative union by CID; collision = same address, different content.
    store: dict[str, dict] = {}
    meta: dict[str, Sealed] = {}
    for s in sealed:
        if s.cid in store and store[s.cid] != s.content:
            err = IngestError(s.subject, "collision", f"{s.cid[:12]} already holds different content")
            errors.append(err)
            on_error(err)
            continue
        store[s.cid] = s.content  # idempotent: re-adding identical content is a no-op
        meta[s.cid] = s

    # AUDIT — store-relative checks (order-independent set/group-by).
    grounded_subjects = {s.subject for s in meta.values() if s.content["kind"] == "measurement"}
    by_subject: dict[str, set] = {}
    for s in meta.values():
        if s.content["kind"] == "ratio_claim":
            if s.grounds not in grounded_subjects:
                err = IngestError(s.subject, "ungrounded", f"no grounds for {s.grounds!r}")
                errors.append(err)
                on_error(err)
            by_subject.setdefault(s.subject, set()).add((s.content["num"], s.content["den"]))
    for subj, vals in by_subject.items():
        if len(vals) > 1:
            err = IngestError(subj, "conflict", f"{len(vals)} distinct values {sorted(vals)}")
            errors.append(err)
            on_error(err)

    # CROSS-AUDIT — form vs invariant must agree on identity. The invariant (the
    # value, computed independently of the canonical form) must resolve to ONE
    # form. Two distinct form-CIDs sharing an invariant means the form route
    # failed to merge what the invariant route says is identical: a canonicalizer
    # under-merge (or a too-weak invariant). This is verify_projection applied to
    # the canonicalizer — and it catches what dedup-by-form alone cannot, because
    # the two forms looked distinct. (The opposite — one form, two invariants — is
    # a hash collision, already caught as `collision`.)
    inv_to_forms: dict[float, set] = {}
    for c, s in meta.items():
        if s.invariant is not None:
            inv_to_forms.setdefault(s.invariant, set()).add(c)
    for inv, forms in inv_to_forms.items():
        if len(forms) > 1:
            err = IngestError(str(inv), "cross_audit", f"value resolves to {len(forms)} distinct canonical forms")
            errors.append(err)
            on_error(err)

    return store, errors


def ingest(raws, workers: int = 4, fail_fast: bool = False, on_error=_default_surface, mapper=map_one):
    """Single-node ingest: MAP then REDUCE+AUDIT. Composes the two distributable
    halves. The store is identical regardless of order, duplicates, or shard
    split — the commutative-monoid property.

    Returns (store: {cid: content}, errors: [IngestError]).
    """
    sealed, map_errors = map_shard(raws, workers, fail_fast, on_error, mapper)
    if fail_fast and map_errors:
        return {}, map_errors
    store, audit_errors = reduce_and_audit(sealed, on_error)
    return store, map_errors + audit_errors


def map_shard_quiet(raws):
    """Top-level, picklable shard worker for multiprocessing / containers: a
    silent MAP over one shard. The unit a separate process or container runs."""
    return map_shard(raws, workers=1, on_error=lambda e: None)


def unreducing_map_one(raw: dict):
    """A deliberately broken canonicalizer that forgets to reduce fractions.
    Used to demonstrate the cross-audit catching what dedup-by-form misses: two
    unreduced forms of one rational look distinct (no dedup), but share an
    invariant (the value), so the cross-audit fires."""
    if raw.get("kind") == "ratio" and "fraction" in raw.get("encoding", {}):
        n, d = raw["encoding"]["fraction"]
        if d == 0:
            return IngestError(raw.get("source", repr(raw)), "form", "denominator is zero")
        content = {"kind": "ratio_claim", "subject": raw["subject"], "num": n, "den": d}  # NOT reduced
        return Sealed(cid(content), raw["subject"], content, raw.get("grounds"), round(n / d, 12))
    return map_one(raw)
