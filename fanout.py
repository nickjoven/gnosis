"""
fanout.py — a practical, multi-process fan-out of the ingest pipeline.

At scale, across every core, this shows:
  1. parallel MAP + commutative REDUCE converge to the SAME store as one process,
     regardless of how the work is sharded (the monoid property, at scale);
  2. the global AUDIT catches cross-shard conflicts that per-shard audits miss;
  3. CIDs are identical across fully isolated processes (varied PYTHONHASHSEED)
     — the determinism a container boundary would guarantee.

Run: python3 fanout.py
"""

import json
import os
import random
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor

from ingest import ingest, map_shard_quiet, reduce_and_audit

HERE = os.path.dirname(os.path.abspath(__file__))


def gen_batch(n_subjects, variants, seed=0):
    rng = random.Random(seed)
    raws = []
    for i in range(n_subjects):
        subj = f"const_{i}"
        raws.append({"kind": "measurement", "subject": subj, "value": rng.random()})
        num = rng.randint(1, 49)
        den = rng.randint(num + 1, 100)
        for k in range(1, variants + 1):  # `variants` encodings of one rational -> dedup
            raws.append({"kind": "ratio", "subject": subj,
                         "encoding": {"fraction": [num * k, den * k]}, "grounds": subj})
    for i in range(0, n_subjects, 50):     # cross-shard conflicts: a 2nd value for some subjects
        raws.append({"kind": "ratio", "subject": f"const_{i}",
                     "encoding": {"fraction": [1, 7]}, "grounds": f"const_{i}"})
    raws.append({"kind": "ratio", "subject": "bad", "encoding": {"fraction": [1, 0]}, "grounds": "bad"})
    raws.append({"kind": "ratio", "subject": "floating", "encoding": {"fraction": [1, 3]}, "grounds": "floating"})
    rng.shuffle(raws)
    return raws


def fanout_map(raws, n_workers):
    shards = [raws[i::n_workers] for i in range(n_workers)]
    with ProcessPoolExecutor(max_workers=n_workers) as ex:
        results = list(ex.map(map_shard_quiet, shards))
    sealed = [s for sl, _ in results for s in sl]
    map_errs = [e for _, el in results for e in el]
    return sealed, map_errs, results


def main():
    n_workers = os.cpu_count()
    raws = gen_batch(n_subjects=4000, variants=3)
    print(f"items: {len(raws):,}   workers: {n_workers}")

    t = time.perf_counter()
    store_seq, err_seq = ingest(raws, workers=1, on_error=lambda e: None)
    t_seq = time.perf_counter() - t

    t = time.perf_counter()
    sealed, map_errs, results = fanout_map(raws, n_workers)
    store_par, audit_errs = reduce_and_audit(sealed, on_error=lambda e: None)
    t_par = time.perf_counter() - t
    err_par = map_errs + audit_errs

    print(f"\nsequential: {t_seq:.2f}s    fan-out({n_workers}p): {t_par:.2f}s    "
          f"speedup {t_seq / t_par:.1f}x   ({len(raws) / t_par:,.0f} items/s)")
    print(f"store nodes: seq {len(store_seq):,}  fan-out {len(store_par):,}  "
          f"-> identical: {set(store_seq) == set(store_par)}")
    print(f"dedup: {len(raws):,} raw items -> {len(store_par):,} unique nodes")
    print(f"error kinds identical (seq vs fan-out): "
          f"{sorted(e.kind for e in err_seq) == sorted(e.kind for e in err_par)}")

    # cross-shard conflicts are invisible per shard, visible after merge
    per_shard = sum(
        sum(1 for x in reduce_and_audit(sl, on_error=lambda e: None)[1] if x.kind == "conflict")
        for sl, _ in results
    )
    glob = sum(1 for x in audit_errs if x.kind == "conflict")
    print(f"\nconflicts: per-shard audits saw {per_shard}, global audit saw {glob}  "
          f"(+{glob - per_shard} only visible after the merge)")

    # determinism across fully isolated processes (container-grade)
    print("\ndeterminism across isolated processes (fresh interpreter, varied PYTHONHASHSEED):")
    sample = json.dumps(raws[:1000])
    outs = []
    for seed in ("0", "1", "random"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        r = subprocess.run([sys.executable, "iso_worker.py"], input=sample,
                           capture_output=True, text=True, env=env, cwd=HERE)
        outs.append(r.stdout.strip())
    print(f"  PYTHONHASHSEED 0 / 1 / random -> identical CID set: {len(set(outs)) == 1}")
    print("  (the property a container boundary would guarantee; see Dockerfile)")


if __name__ == "__main__":
    main()
