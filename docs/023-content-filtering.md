# F10.3 — Journal

## 2026-12-29 start
- Spec `docs/feat/F10.3-pdf-content-filtering-3-tier.md` approved; decisions
  A001=(a) agent dispositions REVIEW itself, A002=(b) rule-based KEEP lane
  kept with strict all-checks rules, probe-gated.
- Baseline F10.2 (merged): 539 eligible = 299 PDF + 230 HTML + 10 dup.

## Probe (live, manifest copy, 2026-12-29)
- Trimmed copy `manifest-f103-probe-copy.sqlite3` (539 eligible rows only).
- Probe 2/group = 24 docs in 41s: keep 17, drop 1, review 4, dup 2.
  Gemma latency 0.9–4.3s/doc, 0 errors. SEBI thin HTML -> REVIEW as required.
- Rules-only scan of all 529: keep_lane 121, gemma 398, review 10 (SEBI thin),
  deterministic drop 0 (F10.1 already removed metadata noise upstream;
  boilerplate rules verified by offline fixtures instead).
- Keep-lane spot-check (agent read extracted text of lane samples: BF Utilities,
  Matangi Rubber results; CARE Dalmia/IL&FS; India Ratings press releases):
  all real documents, correct company, money/rating evidence present.
  Zero false keeps seen -> keep lane ENABLED for bulk.
- Backup `manifest.sqlite3.bak-f103-pre-content` taken before bulk.

## Bulk run (live, 2026-12-29) + final results
- Caffeinated tmux run (`caffeinate -dimsu` + `filter_content_f103.py`),
  539 docs in 861s. Gemma: 398 docs, mean 1.81s/doc, 0 error docs.
- Raw dispositions: keep 509, drop 1 (transcript-announcement PDF),
  review 19, excluded_dup 10. Rules scan had predicted keep_lane 121 /
  gemma 398 / review 10 / rule-drop 0.
- Agent disposition of 19 REVIEWs (A001=a, `disposition_reviews_f103.py`):
  read first/mid/last pages myself. 7 NSE filings + 2 SEBI prospectuses are
  substantive -> content_keep. 10 SEBI thin landing HTML (52–76 words,
  title+breadcrumb only) -> content_drop (nothing to chunk).
- FINAL: keep 518, drop 11, dup 10, review 0. Est. chunks for KEEP: 4,040.
- Audit `eval/f10.3-content-audit.md/.json`: CRISIL HTML 114/114 keep
  (114 = factsheets; +2 crisil dup rows under pdf host group are the
  dup pointers), India Ratings 106/106 keep, CARE 9/9, SEBI PDF 10/10,
  Tier1: results 13/14 keep (1 dup), reg30 253/260 keep (7 dup).
- Preservation verified vs `bak-f103-pre-content`: status + filter_reason
  diffs = 0 on all 539; classifications 831 -> 1,389 (+539 judged rows
  +19 agent rows); F001 indexed = 7,548; F10.1 REVIEW in window = 293.
- Full suite: `IS_TESTING=1 uv run pytest -q` -> 231 passed.
- No PAIL bugs hit this run (0 Gemma errors).
