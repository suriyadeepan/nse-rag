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

Operator approved 2027-01-01: commit, local FP32 deletion, cloud
migration + demo, cloud FP32 deletion. All executed; see cloud section.

## Cloud (EC2, appended after demo)

Same migration run on EC2 via SSH tunnel: scale identical
(0.13938669198), 35,033/35,033 points, probes 5/5
(`eval/f107a-migration-cloud.json`). Cloud FP32 snapshot taken first;
deleted only after the demo passed.

| Measure | FP32 (before) | uint8 (after) |
|---|---|---|
| Disk settled `du -sm` | 284 MB | **191 MB (−32.7%)** |
| Container RAM idle (only uint8 resident*) | 123.6 MiB | 172.3 MiB |

*RAM right after deletion still includes page cache / recently touched
segments; both arms use `on_disk=True`, so RAM is mostly cache, not
vector storage. Treat as indicative only.

Demo (`https://15.207.74.20/ui.html`, 5 questions, verbatim in
`eval/f107a-demo-answers.json`): **4/5 passed** — Q001, Q003, Q004,
Q005 answered correctly with citations matching the reference answers;
Q002 abstained ("insufficient evidence"). Pass bar (≥4/5) met.
Answer latency 3.9–12.5 s per question.

New image `nse-rag:u8-2418594` (PAIL-built amd64, pushed to ECR);
demo container redeployed on `f104_chunks_768_u8`. Rollback (old image
`80165c1` + cloud FP32 snapshot) kept until demo passed, per spec.
