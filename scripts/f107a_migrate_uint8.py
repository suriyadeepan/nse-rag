"""F10.7a: migrate a FP32 Qdrant collection to uint8 storage (spec s3.7).

Scroll source (payload + vectors) -> fit scale on all dense components
(quantile 0.999) -> create uint8 target -> upsert quantized, preserving
ids, payloads and sparse vectors -> verify count + self-retrieval probes.
Resumable: ids already in target are skipped on re-run.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
from qdrant_client import models

from nse_rag.qdrant_store import DENSE_VECTOR, SPARSE_VECTOR, QdrantChunkStore
from nse_rag.uint8_quantizer import SCALE_PAYLOAD_KEY, Uint8Quantizer

BATCH = 512


def _scroll(client, collection, offset=None):
    return client.scroll(
        collection_name=collection, limit=BATCH, offset=offset,
        with_payload=True, with_vectors=True,
    )


def fit_scale(client, source: str) -> Uint8Quantizer:
    parts, offset = [], None
    while True:
        points, offset = _scroll(client, source, offset)
        if not points:
            break
        for pt in points:
            vec = (pt.vector or {}).get(DENSE_VECTOR) if isinstance(pt.vector, dict) else None
            if vec is not None:
                parts.append(np.abs(np.asarray(vec, dtype=np.float64)))
        if offset is None:
            break
    return Uint8Quantizer.fit([p.reshape(1, -1) for p in parts]) if parts else (_ for _ in ()).throw(ValueError("no dense vectors"))


def existing_ids(client, collection: str) -> set:
    ids, offset = set(), None
    while True:
        points, offset = client.scroll(
            collection_name=collection, limit=BATCH, offset=offset,
            with_payload=False, with_vectors=False,
        )
        ids.update(pt.id for pt in points)
        if not points or offset is None:
            return ids


def migrate(url: str, source: str, target: str, dim: int = 768) -> dict:
    started = time.time()
    probe_store_src = QdrantChunkStore.from_url(url, collection=source, dim=dim)
    quantizer = fit_scale(probe_store_src.client, source)
    dst = QdrantChunkStore.from_url(url, collection=target, dim=dim, uint8_scale=quantizer.scale)
    dst.ensure_collection()
    done_ids = existing_ids(dst.client, target)

    copied = skipped = 0
    probes = []  # (point_id, fp32 vector) first 5 copied, for verification
    offset = None
    while True:
        points, offset = _scroll(dst.client, source, offset)
        if not points:
            break
        structs = []
        for pt in points:
            vecs = pt.vector if isinstance(pt.vector, dict) else {}
            dense = vecs.get(DENSE_VECTOR)
            if dense is None:
                continue
            if pt.id in done_ids:
                skipped += 1
                continue
            payload = dict(pt.payload or {})
            payload[SCALE_PAYLOAD_KEY] = quantizer.scale
            vectors = {DENSE_VECTOR: quantizer.quantize(dense)}
            sparse = vecs.get(SPARSE_VECTOR)
            if sparse is not None:
                vectors[SPARSE_VECTOR] = models.SparseVector(
                    indices=list(sparse.indices), values=[float(v) for v in sparse.values]
                )
            structs.append(models.PointStruct(id=pt.id, payload=payload, vector=vectors))
            if len(probes) < 5:
                probes.append((pt.id, dense))
            copied += 1
        for start in range(0, len(structs), 256):
            dst.client.upsert(collection_name=target, points=structs[start:start + 256])
        if offset is None:
            break

    src_count = probe_store_src.client.count(source, exact=True).count
    dst_count = dst.client.count(target, exact=True).count
    probe_hits = []
    for pid, vec in probes:
        hits = dst.search_dense(vec, limit=1)
        hit_id = None
        if hits:
            node = hits[0].node
            from nse_rag.qdrant_store import deterministic_point_id
            hit_id = deterministic_point_id(
                str(node.metadata.get("doc_id", "")), int(node.metadata.get("page_number", 1)),
                int(node.metadata.get("ordinal", 0)),
            )
        probe_hits.append({"point_id": str(pid), "top1_matches": hit_id == str(pid)})
    return {
        "source": source, "target": target, "scale": quantizer.scale,
        "source_count": src_count, "target_count": dst_count,
        "copied": copied, "skipped_existing": skipped,
        "probes_top1": probe_hits, "seconds": round(time.time() - started, 1),
        "counts_match": src_count == dst_count,
        "probes_pass": all(p["top1_matches"] for p in probe_hits),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:6333")
    ap.add_argument("--source", default="f104_chunks_768")
    ap.add_argument("--target", default="f104_chunks_768_u8")
    ap.add_argument("--dim", type=int, default=768)
    ap.add_argument("--out", default="eval/f107a-migration.json")
    args = ap.parse_args()
    report = migrate(args.url, args.source, args.target, args.dim)
    Path(args.out).write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    if not (report["counts_match"] and report["probes_pass"]):
        raise SystemExit("VERIFICATION FAILED")


if __name__ == "__main__":
    main()
