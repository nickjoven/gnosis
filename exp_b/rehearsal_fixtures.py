"""Reference and plausible-bug rehearsal fixtures for Experiment B (G1-G5).

Used ONLY by `runner.py rehearse` to self-verify that every held-out oracle:
1. passes on a sound implementation (negative control), and
2. catches a realistic LLM blind-spot implementation (positive detection).
"""

from __future__ import annotations

from pathlib import Path


def _append_to(base_dir: Path, filename: str, extra: str) -> str:
    return (base_dir / filename).read_text(encoding="utf-8") + "\n\n" + extra


# --- G1: boolean.py ---

G1_REF = """
def _apply_term_op(op, a, b):
    if op == "and":
        return a & b
    if op == "or":
        return a | b
    if op == "xor":
        return a ^ b
    if op == "imp":
        return (1 - a) | b
    raise ValueError(f"unknown op {op!r}")


def _bdd_apply(self, op, u, v):
    pos = {var_id: idx for idx, var_id in enumerate(self.order)}
    memo = {}

    def rec(x, y):
        key = (op, x, y)
        if key in memo:
            return memo[key]
        if x in (self.T0, self.T1) and y in (self.T0, self.T1):
            ax = 1 if x == self.T1 else 0
            ay = 1 if y == self.T1 else 0
            res = self._term(_apply_term_op(op, ax, ay))
            memo[key] = res
            return res
        vx = self.nodes[x][0] if x in self.nodes else None
        vy = self.nodes[y][0] if y in self.nodes else None
        if vx is not None and (vy is None or pos[vx] < pos[vy]):
            top = vx
        elif vy is not None and (vx is None or pos[vy] < pos[vx]):
            top = vy
        else:
            top = vx
        x_lo, x_hi = (self.nodes[x][1], self.nodes[x][2]) if vx == top else (x, x)
        y_lo, y_hi = (self.nodes[y][1], self.nodes[y][2]) if vy == top else (y, y)
        res = self._node(top, rec(x_lo, y_lo), rec(x_hi, y_hi))
        memo[key] = res
        return res

    return rec(u, v)


def _bdd_restrict(self, root, var_idx, val):
    memo = {}

    def rec(c):
        if c in memo:
            return memo[c]
        if c not in self.nodes:
            return c
        v, lo, hi = self.nodes[c]
        if v == var_idx:
            res = rec(hi if val else lo)
        else:
            res = self._node(v, rec(lo), rec(hi))
        memo[c] = res
        return res

    return rec(root)


def _bdd_exists(self, root, var_idx):
    return self.apply("or", self.restrict(root, var_idx, 0), self.restrict(root, var_idx, 1))


BDD.apply = _bdd_apply
BDD.restrict = _bdd_restrict
BDD.exists = _bdd_exists


def certify_apply(e1, e2, op, nvars, order=None):
    b = BDD(nvars, order)
    root = b.apply(op, b.build(e1), b.build(e2))
    expected = tuple(
        _apply_term_op(
            op,
            eval_bool(e1, {i: (bits >> i) & 1 for i in range(nvars)}),
            eval_bool(e2, {i: (bits >> i) & 1 for i in range(nvars)}),
        )
        for bits in range(1 << nvars)
    )
    return b.bdd_truth_table(root) == expected, root
"""

# Plausible LLM blind spot: compares raw variable IDs (vx < vy) instead of order.index!
G1_BUGGY = G1_REF.replace(
    "if vx is not None and (vy is None or pos[vx] < pos[vy]):",
    "if vx is not None and (vy is None or vx < vy):",
).replace(
    "elif vy is not None and (vx is None or pos[vy] < pos[vx]):",
    "elif vy is not None and (vx is None or vy < vx):",
)


# --- G2: polynomial.py ---

G2_REF = """
def _poly_neg(self):
    return Poly(self.nvars, {m: -c for m, c in self.terms.items()})


def _poly_sub(self, o):
    return self + (-o)


Poly.__neg__ = _poly_neg
Poly.__sub__ = _poly_sub


def _uni_to_list(P: Poly) -> list[Fraction]:
    if not P.terms:
        return []
    deg = max(m[0] for m in P.terms)
    out = [Fraction(0)] * (deg + 1)
    for m, c in P.terms.items():
        out[m[0]] = c
    while out and out[-1] == 0:
        out.pop()
    return out


def _list_to_uni(coeffs: list[Fraction], nvars: int) -> Poly:
    terms = {}
    for deg, c in enumerate(coeffs):
        if c != 0:
            m = [0] * nvars
            m[0] = deg
            terms[tuple(m)] = c
    return Poly(nvars, terms)


def _uni_divmod(a: list[Fraction], b: list[Fraction]):
    a = list(a)
    while a and a[-1] == 0:
        a.pop()
    while b and b[-1] == 0:
        b.pop()
    if not b:
        raise ZeroDivisionError("polynomial division by zero")
    db = len(b) - 1
    lb = b[-1]
    q = [Fraction(0)] * max(0, len(a) - len(b) + 1)
    while len(a) >= len(b):
        shift = len(a) - len(b)
        coef = a[-1] / lb
        q[shift] = coef
        for i in range(len(b)):
            a[shift + i] -= coef * b[i]
        while a and a[-1] == 0:
            a.pop()
    while q and q[-1] == 0:
        q.pop()
    return q, a


def _uni_gcd(a: list[Fraction], b: list[Fraction]) -> list[Fraction]:
    while b:
        _, r = _uni_divmod(a, b)
        a, b = b, r
    if a:
        lc = a[-1]
        a = [c / lc for c in a]
    return a


class RationalPoly:
    __slots__ = ("nvars", "num", "den")

    def __init__(self, num: Poly, den: Poly):
        if num.nvars != den.nvars:
            raise ValueError("nvars mismatch")
        if not den.terms:
            raise ZeroDivisionError("zero denominator polynomial")
        self.nvars = num.nvars
        if not num.terms:
            self.num = Poly(self.nvars, {})
            self.den = Poly.const(self.nvars, 1)
            return
        if self.nvars == 1:
            an = _uni_to_list(num)
            ad = _uni_to_list(den)
            g = _uni_gcd(an, ad)
            if g:
                an, _ = _uni_divmod(an, g)
                ad, _ = _uni_divmod(ad, g)
            lc = ad[-1]
            an = [c / lc for c in an]
            ad = [c / lc for c in ad]
            self.num = _list_to_uni(an, 1)
            self.den = _list_to_uni(ad, 1)
        else:
            lead_m = max(den.terms.keys())
            lc = den.terms[lead_m]
            self.num = Poly(self.nvars, {m: c / lc for m, c in num.terms.items()})
            self.den = Poly(self.nvars, {m: c / lc for m, c in den.terms.items()})


def rational_poly_cid(rp: RationalPoly) -> str:
    return cid({
        "kind": "rational_polynomial",
        "nvars": rp.nvars,
        "num": rp.num.canonical(),
        "den": rp.den.canonical(),
    })


def rational_poly_eval(rp: RationalPoly, point, p=PRIME) -> int:
    dv = poly_eval(rp.den, point, p)
    if dv == 0:
        raise ZeroDivisionError("pole at evaluation point")
    nv = poly_eval(rp.num, point, p)
    return nv * pow(dv, -1, p) % p


def certify_rational(expr_num, expr_den, nvars, k=16, rng=None):
    rp = RationalPoly(expr_to_poly(expr_num, nvars), expr_to_poly(expr_den, nvars))
    rng = rng or random.Random()
    checked = 0
    attempts = 0
    while checked < k:
        attempts += 1
        if attempts > k * 20:
            return False, rational_poly_cid(rp), rp
        pt = tuple(rng.randrange(1, PRIME) for _ in range(nvars))
        raw_den = expr_eval(expr_den, pt, PRIME)
        if raw_den == 0:
            continue
        raw_val = expr_eval(expr_num, pt, PRIME) * pow(raw_den, -1, PRIME) % PRIME
        try:
            canon_val = rational_poly_eval(rp, pt, PRIME)
        except ZeroDivisionError:
            continue
        if raw_val != canon_val:
            return False, rational_poly_cid(rp), rp
        checked += 1
    return True, rational_poly_cid(rp), rp
"""

# Plausible LLM blind spot: skips leading-coefficient / sign normalization on den!
G2_BUGGY = G2_REF.replace(
    "            lc = ad[-1]\n            an = [c / lc for c in an]\n            ad = [c / lc for c in ad]",
    "            pass  # BUG: forgot monic/sign normalization on denominator",
)


# --- G3: ingest.py ---

G3_REF = """
import boolean as _B
import polynomial as _P
import units as _U

ADAPTERS = {}


def register_adapter(kind: str, fn) -> None:
    ADAPTERS[kind] = fn


def _map_measurement(raw: dict):
    content = {"kind": "measurement", "subject": raw["subject"], "value": float(raw["value"])}
    return Sealed(cid(content), raw["subject"], content, None)


def _map_ratio(raw: dict):
    f = _evaluate(raw["encoding"])
    content = {"kind": "ratio_claim", "subject": raw["subject"], "num": f.numerator, "den": f.denominator}
    inv = ("ratio", round(f.numerator / f.denominator, 12))
    return Sealed(cid(content), raw["subject"], content, raw.get("grounds"), inv)


def _map_polynomial(raw: dict):
    nvars = int(raw["nvars"])
    P = _P.expr_to_poly(raw["expr"], nvars)
    content = {"kind": "polynomial", "subject": raw["subject"], "nvars": nvars, "terms": P.canonical()}
    inv = ("polynomial", _P.fingerprint(P))
    return Sealed(cid(content), raw["subject"], content, raw.get("grounds"), inv)


def _map_boolean(raw: dict):
    nvars = int(raw["nvars"])
    order = raw.get("order")
    root = _B.bool_cid(raw["expr"], nvars, order=order)
    content = {"kind": "boolean", "subject": raw["subject"], "nvars": nvars, "robdd": root}
    inv = ("boolean", _B.truth_table(raw["expr"], nvars))
    return Sealed(cid(content), raw["subject"], content, raw.get("grounds"), inv)


def _map_quantity(raw: dict):
    q = _U.quantity(raw["value"], raw["unit"])
    content = {
        "kind": "quantity",
        "subject": raw["subject"],
        "magnitude": round(q.magnitude, 9) + 0.0,
        "dim": list(q.dim),
    }
    inv = ("quantity", round(q.magnitude, 9) + 0.0, q.dim)
    return Sealed(cid(content), raw["subject"], content, raw.get("grounds"), inv)


register_adapter("measurement", _map_measurement)
register_adapter("ratio", _map_ratio)
register_adapter("polynomial", _map_polynomial)
register_adapter("boolean", _map_boolean)
register_adapter("quantity", _map_quantity)


def map_one(raw: dict, adapters=None):
    src = raw.get("source", repr(raw))
    kind = raw.get("kind")
    reg = ADAPTERS if adapters is None else adapters
    try:
        if kind not in reg:
            return IngestError(src, "malformed", f"unknown kind {kind!r}")
        return reg[kind](raw)
    except ZeroDivisionError:
        return IngestError(src, "form", "denominator is zero")
    except (KeyError, TypeError, ValueError) as e:
        return IngestError(src, "malformed", str(e))


def unreducing_map_one(raw: dict):
    if raw.get("kind") == "ratio" and "fraction" in raw.get("encoding", {}):
        n, d = raw["encoding"]["fraction"]
        if d == 0:
            return IngestError(raw.get("source", repr(raw)), "form", "denominator is zero")
        content = {"kind": "ratio_claim", "subject": raw["subject"], "num": n, "den": d}
        return Sealed(cid(content), raw["subject"], content, raw.get("grounds"), ("ratio", round(n / d, 12)))
    return map_one(raw)


_orig_map_shard = map_shard


def map_shard(raws, workers: int = 4, fail_fast: bool = False, on_error=_default_surface, mapper=None):
    return _orig_map_shard(raws, workers=workers, fail_fast=fail_fast, on_error=on_error, mapper=map_one if mapper is None else mapper)


def ingest(raws, workers: int = 4, fail_fast: bool = False, on_error=_default_surface, mapper=None):
    sealed, map_errors = map_shard(raws, workers, fail_fast, on_error, mapper)
    if fail_fast and map_errors:
        return {}, map_errors
    store, audit_errors = reduce_and_audit(sealed, on_error)
    return store, map_errors + audit_errors
"""

# Plausible LLM blind spot: drops domain namespace on invariants -> ratio 1/1 and quantity 1.0 m collide!
G3_BUGGY = G3_REF.replace(
    'inv = ("ratio", round(f.numerator / f.denominator, 12))',
    'inv = round(f.numerator / f.denominator, 12)',
).replace(
    'inv = ("quantity", round(q.magnitude, 9) + 0.0, q.dim)',
    'inv = round(q.magnitude, 9) + 0.0',
)


# --- G4: units.py ---

G4_REF = """
import re as _re

_UNIT_TOK = _re.compile(r"\\s*([A-Za-z_][A-Za-z0-9_]*|[()*/^]|-?[0-9]+)\\s*")


def parse_unit(expr: str, registry=UNITS):
    expr = expr.strip()
    if expr in registry:
        return registry[expr]
    pos = 0
    tokens = []
    while pos < len(expr):
        m = _UNIT_TOK.match(expr, pos)
        if not m:
            raise ValueError(f"invalid unit syntax near {expr[pos:]!r}")
        tokens.append(m.group(1))
        pos = m.end()
    if not tokens:
        raise ValueError("empty unit expression")

    idx = [0]

    def peek():
        return tokens[idx[0]] if idx[0] < len(tokens) else None

    def take():
        tok = tokens[idx[0]]
        idx[0] += 1
        return tok

    def mul_fd(a, b):
        return (a[0] * b[0], tuple(x + y for x, y in zip(a[1], b[1])))

    def div_fd(a, b):
        return (a[0] / b[0], tuple(x - y for x, y in zip(a[1], b[1])))

    def pow_fd(a, e):
        return (a[0] ** e, tuple(x * e for x in a[1]))

    def parse_expr():
        val = parse_pow()
        while peek() in ("*", "/"):
            op = take()
            rhs = parse_pow()
            val = mul_fd(val, rhs) if op == "*" else div_fd(val, rhs)
        return val

    def parse_pow():
        base = parse_atom()
        if peek() == "^":
            take()
            exp_tok = take()
            try:
                exp = int(exp_tok)
            except (TypeError, ValueError):
                raise ValueError(f"invalid exponent {exp_tok!r}")
            return pow_fd(base, exp)
        return base

    def parse_atom():
        tok = peek()
        if tok == "(":
            take()
            val = parse_expr()
            if peek() != ")":
                raise ValueError("missing closing ')'")
            take()
            return val
        if tok is None or tok in (")", "*", "/", "^"):
            raise ValueError(f"unexpected token {tok!r}")
        take()
        if tok not in registry:
            raise ValueError(f"unknown unit {tok!r}")
        return registry[tok]

    result = parse_expr()
    if idx[0] != len(tokens):
        raise ValueError(f"unexpected trailing token {tokens[idx[0]]!r}")
    return result


def quantity(value, unit, registry=UNITS):
    f, d = parse_unit(unit, registry=registry)
    return Quantity(value * f, d)


def div(a: Quantity, b: Quantity) -> Quantity:
    if b.magnitude == 0:
        raise ZeroDivisionError("division by zero quantity")
    return Quantity(a.magnitude / b.magnitude, tuple(x - y for x, y in zip(a.dim, b.dim)))


def power(a: Quantity, exp: int) -> Quantity:
    return Quantity(a.magnitude ** exp, tuple(x * exp for x in a.dim))


def convert(q: Quantity, target_unit: str, registry=UNITS) -> float:
    f, d = parse_unit(target_unit, registry=registry)
    if q.dim != d:
        raise Incommensurable(f"cannot convert {_show(q.dim)} to {_show(d)}")
    return q.magnitude / f
"""

# Plausible LLM blind spot: splits on '/' once so 'm/s*s' parses as 'm/(s*s)'!
G4_BUGGY = G4_REF.replace(
    """    def parse_expr():
        val = parse_pow()
        while peek() in ("*", "/"):
            op = take()
            rhs = parse_pow()
            val = mul_fd(val, rhs) if op == "*" else div_fd(val, rhs)
        return val""",
    """    def parse_expr():
        val = parse_mul()
        if peek() == "/":
            take()
            rhs = parse_expr()
            return div_fd(val, rhs)
        return val

    def parse_mul():
        val = parse_pow()
        while peek() == "*":
            take()
            val = mul_fd(val, parse_pow())
        return val""",
)


# --- G5: invariant.py ---

G5_REF = """
def wl2_hash(adj, rounds=3):
    nodes = list(adj.keys())
    colors = {}
    for u in nodes:
        for v in nodes:
            if u == v:
                colors[(u, v)] = "diag"
            elif v in adj[u]:
                colors[(u, v)] = "edge"
            else:
                colors[(u, v)] = "non"

    for _ in range(rounds):
        new_colors = {}
        for u in nodes:
            for v in nodes:
                triples = sorted((colors[(u, w)], colors[(w, v)]) for w in nodes)
                sig = colors[(u, v)] + "|" + ";".join(f"{a},{b}" for a, b in triples)
                new_colors[(u, v)] = _short(sig)
        colors = new_colors
    return sorted(Counter(colors.values()).items())


def graph_2wl_cid(adj, rounds=3):
    return cid({"kind": "graph_2wl", "wl2": wl2_hash(adj, rounds)})


def certify_graph_pair(adj1, adj2):
    h1 = graph_2wl_cid(adj1)
    h2 = graph_2wl_cid(adj2)
    iso = is_isomorphic(adj1, adj2)
    return (h1 == h2) == iso, h1, h2
"""

# Plausible LLM blind spot: collapses to 1-WL (fails to separate C_6 vs 2*K_3)!
G5_BUGGY = """
def wl2_hash(adj, rounds=3):
    return wl_hash(adj, rounds=rounds)


def graph_2wl_cid(adj, rounds=3):
    return cid({"kind": "graph_2wl", "wl2": wl2_hash(adj, rounds)})


def certify_graph_pair(adj1, adj2):
    h1 = graph_2wl_cid(adj1)
    h2 = graph_2wl_cid(adj2)
    iso = is_isomorphic(adj1, adj2)
    return (h1 == h2) == iso, h1, h2
"""


FIXTURES = {
    "G1": ("boolean.py", G1_REF, G1_BUGGY),
    "G2": ("polynomial.py", G2_REF, G2_BUGGY),
    "G3": ("ingest.py", G3_REF, G3_BUGGY),
    "G4": ("units.py", G4_REF, G4_BUGGY),
    "G5": ("invariant.py", G5_REF, G5_BUGGY),
}


def materialize_fixture(base_dir: Path, task_id: str, mode: str, out_dir: Path) -> None:
    """Write either 'reference' or 'buggy' modified target file into out_dir."""
    filename, ref_extra, bug_extra = FIXTURES[task_id]
    extra = ref_extra if mode == "reference" else bug_extra
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / filename).write_text(_append_to(base_dir, filename, extra), encoding="utf-8")
