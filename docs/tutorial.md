# Tutorial — Run, Upload, and Clear the Manual Queue

One place for the whole weekly pipeline. Simple English, copy-paste only.
You never check files by eye — the agent reviews anything uncertain itself.
Your only hands-on job is the manual queue (Section 2), and even that is
mostly copy-paste.

**Ground rules**

- Open Terminal in the repo first: `cd ~/repo/nse-rag`
- Every long command starts with `caffeinate -dimsu` — that stops the Mac
  sleeping mid-run. Keep Terminal open while it runs.
- You pick dates (`--start` / `--end`). The manifest already holds
  Jan 2020 – Dec 2026 metadata + links. **There is no fetching step.**
- Safe to stop and re-run any command: finished work is skipped, never
  done twice. If something fails mid-run, fix nothing by hand — re-run
  the same command and it resumes.
- Local PAIL must be **up** for the filter/embed parts (Gemma filter,
  vector making). If PAIL goes down mid-run, bring it back and re-run
  the same command.

---

## 1. Run an upload (one command does everything)

```bash
caffeinate -dimsu bash scripts/f106_2_upload_week.sh --start 2026-12-07 --end 2026-12-13
```

Use the same dates everywhere below. What it does, in order:

1. Backs up the manifest, reads that week's rows from it.
2. Metadata filter (Gemma on local PAIL) → agent review of unsure rows.
3. CRISIL title chunks (CRISIL has no public files — title + date only).
4. Loads any files you put in `data/manual-inbox/` (Section 2).
5. Downloads the rest from their official links, checks file content,
   agent review of unsure content.
6. Cuts chunks, makes vectors locally (768-dim, local PAIL model).
7. Spins up the cloud **only now** (Script 1 inside), uploads, verifies
   the point count, then auto-retries waiting items and uploads anything
   recovered (details in Section 3).

Done looks like: `UPLOAD DONE for 2026-12-07..2026-12-13.`
Full report: `eval/f106-ingest-audit.md` (kept / dropped / waiting).

The cloud machine bills money while it runs, so order matters: local
work first (free), cloud last. To stop the cloud when done:

```bash
caffeinate -dimsu aws ec2 stop-instances --instance-ids i-0b93de5a61326db4b --region ap-south-1
```

Disks keep all data; the next upload spins it back up intact.

**Script map**

| Script | Job |
|---|---|
| `caffeinate -dimsu bash scripts/f106_2_upload_week.sh --start/--end` | **Run this.** Whole pipeline + upload + verify + retries |
| `caffeinate -dimsu bash scripts/f106_1_spin_up.sh` | Spin up cloud only (Script 2 calls it for you; use alone only for demo-only days) |
| `caffeinate -dimsu bash scripts/f106_3_demo.sh --start/--end` | 5 questions + open the demo page (Section 4) |

- **"Your IP changed" at spin-up:** read the small plan printed, then
  re-run: `CONFIRM_SG_APPLY=1 caffeinate -dimsu bash scripts/f106_1_spin_up.sh`
- **Quick status any time:**
  `uv run python scripts/ingest_range_f106.py status`
- **Queue counts:** `uv run python scripts/ingest_range_f106.py queue stats`

---

## 2. Manual queue — start it, use it, clear it

Some downloads fail (site blocks robots, link died). Those wait in the
manual queue — one card per item on a page that only exists on this Mac.

**Start the page** (keep this Terminal open):

```bash
caffeinate -dimsu env NSE_MANUAL_QUEUE_PAGE=1 uv run python -m nse_rag.api
```

Open http://127.0.0.1:8000/man-job-queue

Each card shows: what went wrong, numbered steps, the source link, and a
copy-paste retry command. Filters at the top: category, status, source
(icra / nse / bse / sebi…), and keyword search. Press `/` to jump to search.

**Refreshing the page updates itself:** every load loads your inbox files
(see below) and removes jobs whose link is broken beyond use (truncated
links like `nseindia.in/-`). Removed jobs never come back.

### Clear a card — pick ONE way

**Way A — folder (normal way).** In your browser, open the card's source
link, download the file (save page as PDF/HTML if the site only shows a
page), and save it into the repo folder with the **job id from the card**:

```text
data/manual-inbox/man-5d71499fe782.pdf     (or .html for a web page)
```

Then just **refresh the queue page**. The file gets the same checks as a
normal download (real PDF? right size? right document?), the document is
marked downloaded, the card completes, and the file moves to
`data/manual-inbox/done/`. A file that fails checks stays in the folder
and the card stays — the reason is in the server Terminal log.
Browser-saved PDFs load fine even if their text layer is garbled.

**Way B — file picker (last resort only).** If a file can't be matched to
its job by folder, use the small picker at the bottom of that one card:
**Choose File → Load this file**. Same checks run; a bad file is rejected
with a plain-English reason.

**Way C — remove it.** If the link is dead/corrupt, or the file is over
the 50 MB size limit (those can never load), click **Remove** on the
card. Terminal equivalent:

```bash
uv run python scripts/ingest_range_f106.py queue remove <job_id>
```

Removed means gone for good — re-running the upload will not recreate it.

**Good to know**

- CRISIL never appears in this queue. CRISIL items go in as title chunks
  (company + rating + date); titles without a company/rating are dropped.
- `Mark done` on a card is only a screen tick for yourself. It does not
  touch the real queue — use Remove (Way C) for that.
- Nothing here deletes real data. Anything removed means "this link can
  never work", and the manifest row stays.

---

## 3. Retry, then re-upload after clearing the queue

The upload command (Section 1) already does this automatically after the
first upload: it retries waiting downloads slowly and safely (browser
cookies, 3.75s apart + jitter), retries waiting vector-making (needs
PAIL up), then uploads anything recovered. Skip that with `SKIP_RETRIES=1`.

To run the retries by hand, anytime:

```bash
# downloads that failed / were blocked (slow on purpose)
caffeinate -dimsu uv run python scripts/retry_download_queue_f106.py
# vector-making failures (PAIL must be up first)
uv run python scripts/retry_embed_queue_f106.py
```

**After clearing the queue** (folder, picker, or Remove — any mix),
re-run the upload once with the same dates:

```bash
caffeinate -dimsu bash scripts/f106_2_upload_week.sh --start 2026-12-07 --end 2026-12-13
```

It picks up exactly what changed: your manual files are already marked
downloaded (step 4 of Section 1 checks them again, harmlessly), recovered
downloads come in, chunks/vectors are made for anything new, and only the
new points upload. Removed jobs stay removed. Check the result in
`eval/f106-ingest-audit.md` and with `queue stats`.

---

## 4. Demo the cloud app

```bash
caffeinate -dimsu bash scripts/f106_3_demo.sh --start 2026-12-07 --end 2026-12-13
```

It makes 5 questions from **that week's new documents** (each one
test-asked first, so all 5 are known to get an answer), then opens
`https://15.207.74.20/ui`. Paste the token once in the token box — the
page remembers it on this device and hides the box when a token is
saved (click the `Token Saved` pill to change or clear it). Then paste
each question, read the answer, click a source link to confirm it opens
the real document. Questions are saved in `eval/f106-demo-questions.md`.

The page looks exactly like `templates/rag-ui-template.html`. Its
**Try:** chips are real verified questions, and **Load Sample Response**
shows a sample answer instantly (no token needed) so you can see the
layout. Script 1 now also copies the page to the server every spin-up,
so the server always serves the repo version.

---

## Appendix — older docs not merged here (and why)

- `docs/tutorial-001-nse-rag.md` — the first proof-of-concept (old Chroma
  index, OpenAI embeddings, GPT-4.1-mini). Superseded by Sections 1–4.
- `docs/026-f106-user-demo.md` — first F10.6 demo guide. Its merge gate is
  done and its old steps are covered, updated, by Sections 2–4 above.
- `docs/tutorial-026-three-script-upload.md` — merged into Sections 1, 3
  and 4 above.
- `docs/crisil-browser-discovery.md` — old attempt to fetch CRISIL files.
  CRISIL now uses title chunks only (Section 2), so no browser fetching.
- `docs/bse-annual-reports.md` — one-time harvest status report, not a
  how-to for this pipeline.
