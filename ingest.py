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
  collision  - a CID already holds *different* content (canonicalizer/hash bug)
  ungrounded - a derived claim whose grounds don't resolve (about nothing)
  conflict   - two claims assert different values for one canonical subject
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
            return Sealed(cid(content), raw["subject"], content, raw.get("grounds"))
        return IngestError(src, "malformed", f"unknown kind {kind!r}")
    except ZeroDivisionError:
        return IngestError(src, "form", "denominator is zero")
    except (KeyError, TypeError, ValueError) as e:
        return IngestError(src, "malformed", str(e))


def _default_surface(e: IngestError) -> None:
    print(f"  ! {e.kind:10} {e.source}: {e.detail}", file=sys.stderr)


def ingest(raws, workers: int = 4, fail_fast: bool = False, on_error=_default_surface):
    """Fan out the MAP across agents, surface errors immediately, then merge.

    Returns (store: {cid: content}, errors: [IngestError]). The store is the same
    regardless of order, duplicates, or shard split — the monoid property.
    """
    errors: list[IngestError] = []
    sealed: list[Sealed] = []

    # MAP — parallel, pure; surface each error the moment it lands.
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(map_one, r) for r in raws]
        for fut in as_completed(futs):
            res = fut.result()
            if isinstance(res, IngestError):
                errors.append(res)
                on_error(res)
                if fail_fast:
                    for f in futs:
                        f.cancel()
                    return {}, errors
            else:
                sealed.append(res)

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

    return store, errors
