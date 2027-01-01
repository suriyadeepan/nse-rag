# F10.7a — uint8 integration: before/after report (local)

Spec: `docs/feat/F10.7a-uint8-integration.md` (§9). Measured locally on
`nse-qdrant-gateb` (Qdrant v1.21.0), collection `f104_chunks_768`
(35,033 points, 768-dim), 2027-01-01. FP32 side measured before migration;
uint8 side after, optimizer green both times. Cloud numbers appended after
the §6 demo, before cloud FP32 deletion.

| Measure | FP32 (before) | uint8 (after) | Difference |
|---|---|---|---|
| Disk, settled `du -sm` collection dir | 284 MB | **191 MB** | **−93 MB (−32.7%)** |
| Search warm p50 (300 searches) | 3.45 ms | 3.04–3.10 ms | ~0.4 ms faster (noise-level) |
| Search warm p95 | 4.56 ms | 3.87–5.12 ms | no clear change |
| Build/migration time | — (existing) | 40.5 s for 35,033 pts | one-off |
| Container RAM, idle | 137 MiB (FP32 only resident) | 259 MiB (both collections resident) | not comparable — see note |
| Container RAM, burst peak | n/a | ~264 MiB (both resident) | not comparable — see note |

Methods/caveats:
- Disk `du` includes payload, sparse vectors, WAL and segments for both
  arms, so −32.7% understates the dense-vector saving itself (F10.7 raw
  dense: 119.6 → 29.9 MB, −75%).
- RAM: both collections live in the same container right now, so the
  uint8 figure includes the still-present FP32 collection. A clean
  per-collection RAM number is only possible after the FP32 collection
  is deleted (approval gate). `on_disk=True` is identical both sides.
- Answer latency: not re-measured locally (no local answering run);
  F10.7 measured ~7.3 s both arms. Cloud demo (§6) records it.
- Scale fitted by migration on all 35,033×768 components (q0.999):
  0.13938669198 — stored in every point payload (`uint8_scale`), read by
  search. Verification: counts 35,033 = 35,033; 5/5 self-retrieval
  probes top-1 (`eval/f107a-migration.json`).
- Snapshot taken before migration:
  `f104_chunks_768-3044122807559048-2027-01-01-04-59-18-2.snapshot`.

## Plain summary

Same 35,033 chunks, now one byte per number instead of four: disk down
about a third overall. Search speed unchanged. Quality was already
proven equal in F10.7. Nothing deleted yet — the old FP32 copy is still
there until you approve.

## Gate

Per spec §7: merge, local FP32 deletion, cloud migration/demo and cloud
FP32 deletion each need explicit approval. Implementation committed:
not yet (waiting at this gate).
