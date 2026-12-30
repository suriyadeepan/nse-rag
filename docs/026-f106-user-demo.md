# F10.6 — Your Demo Guide (simple English, copy-paste only)

You never check files by eye. You only: run 2 commands, follow web-page
steps for blocked items, paste 5 questions, say happy or not.
**We merge only after you say happy at Step 5.**

Spec: `docs/feat/F10.6-automated-weekly-ingestion.md`

## Step 1 — Start the local web page (manual-job queue lives here)

Run in Terminal:

```bash
cd ~/repo/nse-rag && uv run python -m nse_rag.api
```

Keep this Terminal open. Open in browser:

```text
http://127.0.0.1:8000/man-job-queue
```

This page works only on this Mac. Nothing is public.
At first it may show "No manual jobs waiting" — that is good, not a bug.

## Step 2 — Run one week of ingestion (one command)

Open a **second** Terminal tab and run:

```bash
cd ~/repo/nse-rag && uv run python scripts/ingest_range_f106.py --start 2026-12-14 --end 2026-12-20
```

What it does, in order: filter list → download files → check file content →
cut into chunks → make vectors (numbers) on this Mac → upload to AWS.
While it runs, check progress any time in the first Terminal tab:

```bash
cd ~/repo/nse-rag && uv run python scripts/ingest_range_f106.py status
```

Safe to stop and re-run: finished work is skipped, never done twice.
When it finishes it prints where the report is:
`eval/f106-ingest-audit.md` (counts: kept / dropped / waiting-for-you).

## Step 3 — Fix blocked items on the `/man-job-queue` page

Refresh `http://127.0.0.1:8000/man-job-queue`.
Each waiting item is one card with:

1. **What went wrong** — one simple-English line.
2. **Do this** — numbered steps (example: open link in Chrome, log in,
   copy text, save file — only for sites like CRISIL that block robots).
3. **Then run this** — one copy-paste command button.

Do the steps, paste-run the command, refresh the page.
Card gone = fixed. Repeat for every card until page says
**"No manual jobs waiting"**. Then re-run Step 2 command once —
it picks up everything you fixed and uploads the rest.

## Step 4 — (Agent does this) Verify upload

Agent checks AWS point count grew by exactly the report's number and old
data (12,208 points, F001 circulars) is unchanged. No action from you.

## Step 5 — Final demo: ask 5 questions on `/ui`  ← merge gate

Agent gives you 5 ready questions made from the **new** week's documents
(different types — not all "which company"). You:

1. Open the demo `/ui` link the agent sends (AWS page, token box on page).
2. Paste each question → read answer → check the source link opens the real document.
3. Tell agent: **happy** (merge) or what looked wrong (we fix, no merge).

Until you say happy: branch stays unmerged, AWS stays up, nothing is deleted.

## If something looks wrong

- Page does not open → Step 1 Terminal must stay open; re-run its command.
- Command says "scope required" → you missed `--start/--end`; copy Step 2 again.
- A card's steps fail → screenshot to agent; agent fixes the step text/code,
  you never debug alone.
- Unsure → stop and tell agent. Nothing deletes data automatically.
