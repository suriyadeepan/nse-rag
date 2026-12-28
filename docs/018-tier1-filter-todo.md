# F09.6 TODO — Tier 1 Deterministic Noise Reduction

- [x] **T001:** `DocType.UNKNOWN`; parsers stop defaulting to Reg 30; triage rule-5 bypass removed; regression tests.
- [x] **T002:** Add loss-of-share-certificate + newspaper-advertisement needles; whitespace-normalized matching; tests.
- [x] **T003:** Audit groups Reg 30 noise by `title`; per-type URL/dup stats; 1M chunk cap; tests.
- [x] **T004:** Full suite green; ruff on touched files.
- [x] **T005:** Live-manifest sample check of big noise buckets; manifest backup; dry-run reset report. GATE: operator approval.
- [ ] **T006:** Mechanism proof (no real writes): ambiguous-only Gemma selection + tests; download-eligibility test; reset+triage+audit proven on a manifest copy → `eval/f09.6-manifest-audit.md` + JSON. Real reset deferred to F09.7 (approval-gated).
- [ ] **T007:** Journal; PR to `main`.
