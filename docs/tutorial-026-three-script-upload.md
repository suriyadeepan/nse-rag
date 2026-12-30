# Upload Any Week to the Cloud in 3 Scripts (F10.6)

Simple-English, copy-paste only. You pick the dates; the scripts do the rest.
You never check files by eye. Total work for you: run 3 commands, look at 5 answers.

## Before you start

- Open Terminal in the repo: `cd ~/repo/nse-rag`
- Pick your week (Monday to Sunday), for example `2026-12-07` to `2026-12-13`.
- Use the **same dates** in Steps 2 and 3.

## Step 1 — Spin up the cloud (run once per sitting)

```bash
bash scripts/f106_1_spin_up.sh
```

What it does: starts the EC2 server, makes sure the vector store (Qdrant)
and the demo app are running, saves a fresh login token on your Mac
(never shown), and checks everything answers. Safe to re-run any time.

- If it stops saying "Your IP changed": read the small plan it printed,
  then re-run with `CONFIRM_SG_APPLY=1 bash scripts/f106_1_spin_up.sh`.
- Done looks like: `SPIN-UP DONE.`

## Step 2 — Upload the week and verify

```bash
bash scripts/f106_2_upload_week.sh --start 2026-12-07 --end 2026-12-13
```

What it does, in order: backs up the manifest → reads that week's rows
from the manifest (metadata + URLs are already in there, Jan 2020 to
Dec 2026 — nothing new to fetch) → filters the week → makes CRISIL title
chunks → downloads files from their URLs → checks content → agent review
→ cuts chunks and vectors → uploads to the cloud → prints cloud counts
before and after.

- It can take a while (Gemma filter is the slow part). Keep the Mac awake;
  the script caffeinates itself. Progress shows in the Terminal.
- Safe to stop and re-run: finished work is skipped, never done twice.
- Done looks like: `UPLOAD DONE for 2026-12-07..2026-12-13.`
- Full report afterwards: `eval/f106-ingest-audit.md`
  (kept / dropped / waiting counts for the week).

## Step 3 — Demo it (optional, but recommended)

```bash
bash scripts/f106_3_demo.sh --start 2026-12-07 --end 2026-12-13
```

What it does: makes 5 questions from **that week's new documents** (each
one test-asked first, so all 5 are known to get an answer), then opens
the demo page `https://15.207.74.20/ui` in your browser.

You: paste the token once in the token box, paste each question, read the
answer, click a source link to confirm it opens the real document.
Say "happy" or tell the agent what looked wrong. Questions are also saved:
`eval/f106-demo-questions.md`

## Good to know

- **Blocked items:** if anything waits, open
  `http://127.0.0.1:8000/man-job-queue` (start it with
  `NSE_MANUAL_QUEUE_PAGE=1 uv run python -m nse_rag.api`). Each card has
  plain steps. CRISIL never waits there — it goes in as title chunks.
- **Change the week:** just change `--start`/`--end` in Steps 2 and 3.
  Step 1 stays the same.
- **No fetching step needed:** the manifest already holds Jan 2020 to
  Dec 2026 metadata with URLs. Any week inside that range is ready to go.
- **Stop the server later:** ask the agent, or run in Terminal:
  `aws ec2 stop-instances --instance-ids i-0b93de5a61326db4b --region ap-south-1`
  Data stays on the EBS disks; next Step 1 boots it back with everything intact.
- **Something fails mid-run:** fix nothing by hand. Re-run the same Step 2
  command — it resumes where it stopped.

## Script map

| # | Script | One-line job |
|---|--------|--------------|
| 1 | `scripts/f106_1_spin_up.sh` | Server up + token + checks |
| 2 | `scripts/f106_2_upload_week.sh --start/--end` | Week in, cloud count verified |
| 3 | `scripts/f106_3_demo.sh --start/--end` | 5 questions + open /ui |

## Amendment 2026-12-30 — spin EC2 up LAST, not first

Correct order (supersedes Steps 1–2 above):

1. **Local pipeline first** (no EC2 needed): `bash scripts/f106_2_upload_week.sh --start YYYY-MM-DD --end YYYY-MM-DD` — filter → CRISIL titles → download → content check → agent reviews (metadata + automatic muse-ember-1.1 middle-band read) → chunk/embed, all on this Mac.
2. Script 2 then **spins up EC2 automatically** (runs Script 1 for you), uploads, and verifies the cloud count.
3. **Demo last** (optional): `bash scripts/f106_3_demo.sh --start YYYY-MM-DD --end YYYY-MM-DD`

Why: EC2 costs money while idle and the local stages can take an hour+. Never pay for cloud time while Gemma/downloads crawl locally. Script 1 alone is still there if you only want spin-up (e.g. before a demo-only session).
