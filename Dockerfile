# The containerized MAP unit. Each container ingests one shard with no shared
# state; its output is a pure function of its input shard, so N containers fan
# out freely and a coordinator merges (REDUCE+AUDIT) their outputs.
#
#   docker build -t gnosis .
#   cat shard.json | docker run -i --rm gnosis        # -> sorted CID list
#
# Idempotency is guaranteed by construction: the CID is BLAKE3 of canonical
# bytes, independent of process, container, host, or hash seed. fanout.py proves
# this across isolated processes; the container boundary only strengthens the
# isolation, it does not change the address.
FROM python:3.12-slim
WORKDIR /gnosis
RUN pip install --no-cache-dir blake3
COPY gnosis.py rational.py ingest.py iso_worker.py ./
ENTRYPOINT ["python", "iso_worker.py"]
