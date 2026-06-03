"""
iso_worker.py — a fully isolated MAP worker (one shard, fresh interpreter).

Reads a JSON list of raw items from stdin, runs the parallel-safe MAP, and
prints the sorted CID list. The unit a separate process or container runs: no
shared state, output is a pure function of input. Used by fanout.py to prove
CIDs are identical across isolated processes (varied PYTHONHASHSEED), and is the
ENTRYPOINT of the Dockerfile.

Usage:  cat shard.json | python3 iso_worker.py
        cat shard.json | docker run -i gnosis
"""

import json
import sys

from ingest import map_shard

raws = json.load(sys.stdin)
sealed, _ = map_shard(raws, workers=1, on_error=lambda e: None)
print(json.dumps(sorted(s.cid for s in sealed)))
