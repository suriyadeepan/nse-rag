"""Persistent manual-action queue living in the same SQLite manifest DB (F10.6).

Agent-first rule: the agent disposes REVIEW/uncertain content itself. A job
here is only for things that truly need a human browser/login step. Each job
carries spoon-fed steps and a copy-paste retry command.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Self

STATUSES = ("PENDING", "IN_PROGRESS", "RESOLVED", "RETRY", "COMPLETED", "REMOVED")

# category -> (plain-English title, steps template)
CATEGORIES: dict[str, tuple[str, tuple[str, ...]]] = {
    "crisil_browser_import": (
        "This CRISIL page hides its text from robots. Your logged-in browser can see it.",
        (
            "Open the source link below in Chrome (stay logged in to CRISIL).",
            "Wait for the full factsheet/rationale text to finish loading.",
            "Save the page text with the import snippet in docs/crisil-browser-discovery.md.",
            "Run the retry command below.",
        ),
    ),
    "login_or_captcha": (
        "This site asked for a login or a captcha check. A robot cannot pass it.",
        (
            "Open the source link below in your browser.",
            "Log in / pass the captcha check yourself.",
            "Leave the finished page open, then run the retry command below.",
        ),
    ),
    "http_blocked": (
        "The site blocked or failed our download after retries.",
        (
            "Open the source link below in your browser to check it opens.",
            "Wait a few minutes (sites unblock on their own), then run the retry command below.",
            "Or download the file in your browser and save it as data/manual-inbox/{{job_id}}.pdf (use .html if the site gave a web page), then re-run the upload script - it loads the file for you.",
        ),
    ),
    "download_failed": (
        "Download failed. The saved copy is missing or unreadable.",
        (
            "Open the source link below in your browser to check it opens.",
            "Or download the file in your browser and save it as data/manual-inbox/{{job_id}}.pdf (use .html if the site gave a web page), then re-run the upload script - it loads the file for you.",
            "Run the retry command below.",
        ),
    ),
    "corrupt_or_wrong_pdf": (
        "The downloaded file is corrupt, empty, or is a different document than expected.",
        (
            "Open the source link below in your browser and confirm it is the right document.",
            "Run the retry command below to fetch a fresh copy.",
            "Or download the file in your browser and save it as data/manual-inbox/{{job_id}}.pdf (use .html if the site gave a web page), then re-run the upload script - it loads the file for you.",
        ),
    ),
    "thin_or_empty_html": (
        "The web page arrived almost empty (scripts only, no real text).",
        (
            "Open the source link below in Chrome and wait for the full text to load.",
            "Or download the file in your browser and save it as data/manual-inbox/{{job_id}}.pdf (use .html if the site gave a web page), then re-run the upload script - it loads the file for you.",
            "Run the retry command below.",
        ),
    ),
    "embed_failed": (
        "Turning this document into searchable numbers failed on the local machine.",
        (
            "Tell the agent: job {{job_id}} is ready to retry (no browser step needed).",
            "The agent runs the retry command below for you.",
        ),
    ),
    "upload_failed": (
        "Sending finished work to AWS failed. Nothing was lost locally.",
        (
            "Check the AWS app is up (agent spins it up), then run the retry command below.",
        ),
    ),
    "unsupported_source": (
        "We do not yet know how to fetch this kind of page automatically.",
        (
            "Open the source link below in your browser to confirm the document exists.",
            "Tell the agent what the page shows; agent adds a fetcher or a browser-import step.",
        ),
    ),
}

def job_source(doc_id: str | None, source_url: str | None = None) -> str:
    """Website/source label for filtering: doc_id prefix, else URL host."""
    prefix = (doc_id or "").split(":", 1)[0].strip().lower()
    if prefix and prefix not in ("http", "https"):
        return prefix
    url = (source_url or "").lower()
    for host in ("crisil", "icra", "care", "indiarating", "sebi", "bse", "nse"):
        if host in url:
            return host
    return "other"


Now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def ensure_table(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS manual_jobs (
            job_id TEXT PRIMARY KEY,
            doc_id TEXT NOT NULL,
            category TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING',
            title TEXT,
            company TEXT,
            filing_date TEXT,
            source_url TEXT,
            reason TEXT,
            steps_json TEXT,
            retry_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_manual_jobs_status ON manual_jobs(status)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_manual_jobs_doc ON manual_jobs(doc_id, category, status)")


def _retry_command(job_id: str) -> str:
    return f"uv run python scripts/ingest_range_f106.py queue retry {job_id}"


def steps_for(category: str, job_id: str, source_url: str | None) -> list[str]:
    title_steps = CATEGORIES.get(category, CATEGORIES["unsupported_source"])[1]
    return [s.replace("{{job_id}}", job_id) for s in title_steps]


class ManualQueue:
    def __init__(self, manifest_path: str | Path):
        self.path = Path(manifest_path)
        self._con = sqlite3.connect(str(self.path))
        self._con.row_factory = sqlite3.Row
        ensure_table(self._con)
        self._con.commit()

    def close(self) -> None:
        self._con.close()

    def __enter__(self) -> ManualQueue:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def create(self, *, doc_id: str, category: str, reason: str, title: str | None = None,
               company: str | None = None, filing_date: str | None = None,
               source_url: str | None = None) -> dict:
        """Idempotent: an open job for same doc+category is returned, not duplicated."""
        # A REMOVED job (corrupt URL) settles the doc+category for good:
        # return it instead of creating a fresh pending job every run.
        row = self._con.execute(
            "SELECT * FROM manual_jobs WHERE doc_id=? AND category=? AND status='REMOVED' ORDER BY created_at DESC LIMIT 1",
            (doc_id, category),
        ).fetchone()
        if row is not None:
            return self._to_dict(row)
        row = self._con.execute(
            "SELECT * FROM manual_jobs WHERE doc_id=? AND category=? AND status NOT IN ('COMPLETED') ORDER BY created_at DESC LIMIT 1",
            (doc_id, category),
        ).fetchone()
        if row is not None:
            return self._to_dict(row)
        job_id = "man-" + uuid.uuid4().hex[:12]
        now = Now()
        cat_title = CATEGORIES.get(category, CATEGORIES["unsupported_source"])[0]
        self._con.execute(
            "INSERT INTO manual_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (job_id, doc_id, category, "PENDING", title or cat_title, company, filing_date,
             source_url, reason, json.dumps(steps_for(category, job_id, source_url)), 0, now, now),
        )
        self._con.commit()
        return self.get(job_id)

    def get(self, job_id: str) -> dict | None:
        row = self._con.execute("SELECT * FROM manual_jobs WHERE job_id=?", (job_id,)).fetchone()
        return self._to_dict(row) if row is not None else None

    def list(self, status: str | None = None) -> list[dict]:
        if status:
            rows = self._con.execute(
                "SELECT * FROM manual_jobs WHERE status=? ORDER BY created_at, job_id", (status,)
            ).fetchall()
        else:
            rows = self._con.execute(
                "SELECT * FROM manual_jobs ORDER BY created_at, job_id"
            ).fetchall()
        return [self._to_dict(r) for r in rows]

    def set_status(self, job_id: str, status: str) -> dict | None:
        if status not in STATUSES:
            raise ValueError(f"bad status {status!r}; expected one of {STATUSES}")
        cur = self._con.execute(
            "UPDATE manual_jobs SET status=?, updated_at=? WHERE job_id=?", (status, Now(), job_id)
        )
        self._con.commit()
        return self.get(job_id) if cur.rowcount else None

    def resolve(self, job_id: str) -> dict | None:
        return self.set_status(job_id, "RESOLVED")

    def retry(self, job_id: str) -> dict | None:
        cur = self._con.execute(
            "UPDATE manual_jobs SET status='RETRY', retry_count=retry_count+1, updated_at=? WHERE job_id=?",
            (Now(), job_id),
        )
        self._con.commit()
        return self.get(job_id) if cur.rowcount else None

    def retag(self, job_id: str, category: str, reason: str | None = None) -> dict | None:
        """Move a job to its correct category (retry scripts re-tag before fetching)."""
        cur = self._con.execute(
            "UPDATE manual_jobs SET category=?, reason=COALESCE(?, reason),"
            " steps_json=?, retry_count=retry_count+1, updated_at=? WHERE job_id=?",
            (category, reason, json.dumps(steps_for(category, job_id, None)), Now(), job_id),
        )
        self._con.commit()
        return self.get(job_id) if cur.rowcount else None

    def retry_ready(self) -> list[dict]:
        rows = self._con.execute("SELECT job_id FROM manual_jobs WHERE status='RESOLVED'").fetchall()
        return [r for r in [self.retry(r["job_id"]) for r in rows] if r]

    def complete(self, job_id: str) -> dict | None:
        return self.set_status(job_id, "COMPLETED")

    def remove(self, job_id: str, why: str = "removed") -> dict | None:
        """Take a job out of the queue for good (e.g. corrupt source URL).

        REMOVED jobs never reappear: create() treats them as settled, and
        retry_ready() only resurrects RESOLVED jobs.
        """
        cur = self._con.execute(
            "UPDATE manual_jobs SET status='REMOVED', reason=?, updated_at=? WHERE job_id=?",
            (why, Now(), job_id),
        )
        self._con.commit()
        return self.get(job_id) if cur.rowcount else None

    def _to_dict(self, row: sqlite3.Row) -> dict:
        d = dict(row)
        d.pop("steps_json", None)
        # Steps recomputed live so improved wording reaches old jobs too.
        d["steps"] = steps_for(d.get("category") or "", d["job_id"], d.get("source_url"))
        d["retry_command"] = _retry_command(d["job_id"])
        d["source"] = job_source(d.get("doc_id"), d.get("source_url"))
        return d


# Categories whose jobs fetch a file from source_url (sweep/remove applies).
DOWNLOAD_CATEGORIES_FOR_SWEEP = (
    "download_failed", "http_blocked", "thin_or_empty_html",
    "login_or_captcha", "corrupt_or_wrong_pdf", "unsupported_source",
)


def is_corrupt_url(url: str | None) -> bool:
    """True when a source URL can never work (truncated harvest rows, e.g.
    'https://www.nseindia.in/-' left by the old harvester)."""
    if not url:
        return True
    from urllib.parse import urlparse

    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return True
    return parts.path.strip("/") in ("", "-")


def category_for_reason(reason: str | None, source_system: str | None = None) -> str:
    r = (reason or "").lower()
    src = (source_system or "").lower()
    if "crisil" in src:
        return "crisil_browser_import"
    if any(k in r for k in ("captcha", "login", "401", "403")):
        return "http_blocked" if "403" in r or "401" in r else "login_or_captcha"
    if "thin" in r or "empty" in r or "error_page" in r or "js" in r:
        return "thin_or_empty_html"
    if "identity" in r or "wrong_document" in r or "mismatch" in r or "corrupt" in r:
        return "corrupt_or_wrong_pdf"
    if "5xx" in r or "timeout" in r or "http" in r:
        return "http_blocked"
    if r:
        return "download_failed"
    return "unsupported_source"
