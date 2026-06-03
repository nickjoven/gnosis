"""
units.py — dimensional analysis: a canonical SI base-unit form for quantities.

A physical quantity reduces to (magnitude in base units, dimension vector over
the 7 SI base dimensions). That canonical form is the address: 1 mile and
1609.344 m -> one CID; 60 mph and 26.8224 m/s -> one CID; 1 mile and 1 km differ.

Two routes, two roles:
  - form      = (magnitude, dimension), content-addressed;
  - invariant = the DIMENSION, which survives any change of unit system (the
                "rotation" here is the choice of units; magnitude moves, dimension
                does not). It is the part the cross-audit checks.

The cross-audit is dimensional homogeneity: you may only add commensurable
quantities, and a conversion must preserve the dimension. A magnitude that
matches but a dimension that does not is a unit-confusion bug — surfaced, not
silently summed.

Issue it solves: the unit-confusion class (Mars Climate Orbiter: pound-force
used as newtons). Content-addressing makes 1 lbf and 1 N *different addresses*,
so one can never be silently substituted for the other.
"""

from __future__ import annotations
from dataclasses import dataclass

from gnosis import cid

DIMS = ("M", "L", "T", "I", "Theta", "N", "J")  # the 7 SI base dimensions


def dim(**kw):
    return tuple(kw.get(d, 0) for d in DIMS)


# name -> (factor to base unit, dimension)
UNITS = {
    "m": (1.0, dim(L=1)),
    "km": (1000.0, dim(L=1)),
    "mile": (1609.344, dim(L=1)),
    "ft": (0.3048, dim(L=1)),
    "in": (0.0254, dim(L=1)),
    "s": (1.0, dim(T=1)),
    "min": (60.0, dim(T=1)),
    "hr": (3600.0, dim(T=1)),
    "kg": (1.0, dim(M=1)),
    "g": (0.001, dim(M=1)),
    "lb": (0.45359237, dim(M=1)),                 # pound-mass
    "N": (1.0, dim(M=1, L=1, T=-2)),              # newton
    "lbf": (4.4482216152605, dim(M=1, L=1, T=-2)),  # pound-force (same dimension as N!)
    "mph": (0.44704, dim(L=1, T=-1)),
    "m/s": (1.0, dim(L=1, T=-1)),
}


class Incommensurable(Exception):
    pass


@dataclass(frozen=True)
class Quantity:
    magnitude: float  # in base units
    dim: tuple


def quantity(value, unit, registry=UNITS):
    f, d = registry[unit]
    return Quantity(value * f, d)


def canonical_cid(q: Quantity, decimals=9) -> str:
    return cid({"kind": "quantity",
                "magnitude": round(q.magnitude, decimals) + 0.0,
                "dim": list(q.dim)})


def same_quantity(a: Quantity, b: Quantity) -> bool:
    return canonical_cid(a) == canonical_cid(b)


def add(a: Quantity, b: Quantity) -> Quantity:
    if a.dim != b.dim:  # the cross-audit: the dimension invariant must agree
        raise Incommensurable(f"cannot add {_show(a.dim)} and {_show(b.dim)}")
    return Quantity(a.magnitude + b.magnitude, a.dim)


def mul(a: Quantity, b: Quantity) -> Quantity:
    return Quantity(a.magnitude * b.magnitude, tuple(x + y for x, y in zip(a.dim, b.dim)))


def _show(d):
    parts = [f"{name}^{e}" if e != 1 else name for name, e in zip(DIMS, d) if e]
    return "·".join(parts) or "dimensionless"
