# Upload Any Week to the Cloud in 3 Scripts (F10.6)

Simple-English, copy-paste only. You pick the dates; the scripts do the rest.
You never check files by eye. Total work for you: run 2 commands, look at 5 answers.
Every command below starts with `caffeinate` — that stops the Mac sleeping
while it runs. It ends by itself when the command ends. Keep Terminal open.
Order matters: local work first (free), cloud spin-up only at upload time (costs money while idle).

## Before you start

- Open Terminal in the repo: `cd ~/repo/nse-rag` (instant, no `caffeinate` needed)
- Pick your week (Monday to Sunday), for example `2026-12-07` to `2026-12-13`.
- Use the **same dates** in Steps 1 and 2.

## Step 1 — Run the week locally, then upload and verify

(Script 2 does this whole step. It runs all local stages first, then
spins up the cloud by itself at upload time — you never run Script 1
by hand in the normal flow. Script 1 alone is only for demo-only days.)

```bash
caffeinate -dimsu bash scripts/f106_2_upload_week.sh --start 2026-12-07 --end 2026-12-13
```

What it does, in order: backs up the manifest → reads that week's rows
from the manifest (metadata + URLs are already in there, Jan 2020 to
Dec 2026 — nothing new to fetch) → filters the week → makes CRISIL title
chunks → downloads files from their URLs → checks content → agent review
→ cuts chunks and vectors → uploads to the cloud → prints cloud counts
before and after.

- It can take a while (Gemma filter is the slow part). `caffeinate` keeps
  the Mac awake the whole time. Progress shows in the Terminal.
- Safe to stop and re-run: finished work is skipped, never done twice.
- Done looks like: `UPLOAD DONE for 2026-12-07..2026-12-13.`
- Full report afterwards: `eval/f106-ingest-audit.md`
  (kept / dropped / waiting counts for the week).

## Step 2 — Demo it (optional, but recommended)

```bash
caffeinate -dimsu bash scripts/f106_3_demo.sh --start 2026-12-07 --end 2026-12-13
```

What it does: makes 5 questions from **that week's new documents** (each
one test-asked first, so all 5 are known to get an answer), then opens
the demo page `https://15.207.74.20/ui` in your browser.

You: paste the token once in the token box, paste each question, read the
answer, click a source link to confirm it opens the real document.
Say "happy" or tell the agent what looked wrong. Questions are also saved:
`eval/f106-demo-questions.md`

## Good to know

- **Automatic retries (in Step 1 run):** after upload, Script 2 retries
  waiting downloads (slow: 3.75s apart + jitter, browser cookies) and
  waiting embeds (needs PAIL up), then uploads anything recovered.
  Skip with `SKIP_RETRIES=1`. Run them by hand anytime:
  `caffeinate -dimsu uv run python scripts/retry_download_queue_f106.py`
  and `uv run python scripts/retry_embed_queue_f106.py`
- **Queue left:** `uv run python scripts/ingest_range_f106.py queue stats`
  prints counts by category + source. The queue page filters by
  category, source (icra/nse/bse/crisil...) and keyword search.
- **Blocked items:** if anything waits, open
  `http://127.0.0.1:8000/man-job-queue` (start it with
  `caffeinate -dimsu env NSE_MANUAL_QUEUE_PAGE=1 uv run python -m nse_rag.api`). Each card has
  plain steps. CRISIL never waits there — it goes in as title chunks.
- **Change the week:** just change `--start`/`--end` in Steps 1 and 2.
- **No fetching step needed:** the manifest already holds Jan 2020 to
  Dec 2026 metadata with URLs. Any week inside that range is ready to go.
- **Stop the server later:** ask the agent, or run in Terminal:
  `caffeinate -dimsu aws ec2 stop-instances --instance-ids i-0b93de5a61326db4b --region ap-south-1`
  Data stays on the EBS disks; the next Step 1 run spins it back up
  (inside Script 2, at upload time) with everything intact.
- **Something fails mid-run:** fix nothing by hand. Re-run the same Step 1
  command — it resumes where it stopped.
- **"Your IP changed" at spin-up:** read the small plan printed, then re-run
  with `CONFIRM_SG_APPLY=1 caffeinate -dimsu bash scripts/f106_1_spin_up.sh` (Script 2 calls
  Script 1 for you; this only matters on that rare day).
- **After fixing blocked cards:** re-run Step 1 once — it picks up the
  fixed files and uploads the rest.

## Script map

| # | Script | One-line job |
|---|--------|--------------|
| 2 | `caffeinate -dimsu scripts/f106_2_upload_week.sh --start/--end` | **Run this first:** local pipeline → spin-up (inside) → upload → verify |
| 3 | `caffeinate -dimsu scripts/f106_3_demo.sh --start/--end` | 5 questions + open /ui |
| 1 | `caffeinate -dimsu scripts/f106_1_spin_up.sh` | Standalone spin-up (Script 2 calls it for you; use alone only for demo-only days) |

