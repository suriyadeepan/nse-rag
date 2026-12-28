"""F09.8 Tier 2/3 harvest: offline tests only (no network, no credentials)."""

from __future__ import annotations

from datetime import date

from nse_rag.manifest import Manifest
from nse_rag.schema import DocType, IngestStatus, SourceSystem
from nse_rag.tier23_harvest import (
    disposition_for,
    extract_links,
    jittered_delay,
    load_checkpoint,
    parse_annual_report_row,
    parse_offer_row,
    parse_rating_row,
    parse_sebi_row,
    run_windows,
    url_kind,
)

UNIVERSE = {"INE000A01019"}


def test_url_kind():
    assert url_kind("https://x/r.pdf?y=1") == "pdf"
    assert url_kind("https://x/a.zip") == "zip"
    assert url_kind("https://x/page.html") == "html"
    assert url_kind("https://x/download?id=3") == "unknown"
    assert url_kind(None) == "unknown"


def test_jitter_bounds():
    import random
    rng = random.Random(7)
    assert all(2.25 <= jittered_delay(2.5, rng=rng) <= 2.75 for _ in range(50))


def test_rating_parser_and_unlisted():
    listed = parse_rating_row({"title": "Acme AA reaffirmed", "isin": "INE000A01019", "date": "2026-01-05", "url": "https://x/r.pdf"}, "crisil")
    assert listed.doc_type is DocType.CREDIT_RATING and listed.tier == "tier2" and listed.url_kind == "pdf"
    assert disposition_for(listed, universe_isins=UNIVERSE) is None
    unlisted = parse_rating_row({"title": "Private Ltd BBB", "isin": "INE999Z01019", "date": "2026-01-05"}, "icra")
    assert disposition_for(unlisted, universe_isins=UNIVERSE) == (IngestStatus.SKIPPED_NOISE, "unlisted_entity")
    inc = parse_rating_row({"title": "Foo — Issuer Not Cooperating", "isin": "INE000A01019"}, "care")
    assert disposition_for(inc, universe_isins=UNIVERSE)[1] == "inc_boilerplate"


def test_annual_and_sebi_and_offer_parsers():
    ar = parse_annual_report_row({"title": "Acme Annual Report 2025", "isin": "INE000A01019", "date": "2025-09-01"})
    assert ar.doc_type is DocType.ANNUAL_REPORT and ar.tier == "tier2"
    brsr = parse_annual_report_row({"title": "Acme BRSR 2025", "isin": "INE000A01019"})
    assert brsr.doc_type is DocType.BRSR
    assert disposition_for(brsr, universe_isins=None)[1] == "standalone_brsr"
    order = parse_sebi_row({"title": "SEBI order in re Acme", "date": "2024-03-02", "url": "https://sebi.gov.in/o.html"}, kind="order")
    assert order.doc_type is DocType.SEBI_ORDER and order.filing_date == date(2024, 3, 2)
    rhp = parse_offer_row({"title": "Acme RHP", "url": "https://x/rhp.pdf"}, kind="rhp")
    assert rhp.doc_type is DocType.IPO_OFFER_DOC and rhp.url_kind == "pdf"
    qip = parse_offer_row({"title": "Acme QIP placement", "url": "https://x/q.zip"}, kind="qip", source_system=SourceSystem.BSE)
    assert qip.doc_type is DocType.SPECIAL_SITUATION and qip.url_kind == "zip"


def test_unknown_and_missing_date_are_review_not_drop():
    rec = parse_sebi_row({"title": "Mystery SEBI doc"}, kind="circular")
    rec = rec.model_copy(update={"doc_type": DocType.UNKNOWN})
    assert disposition_for(rec, universe_isins=None) == (IngestStatus.NEEDS_REVIEW, "unresolved:unmapped_doc_type")


def test_row_text_date_and_title():
    from nse_rag.tier23_harvest import parse_date_loose
    assert parse_date_loose("Acme placement 12/12/2026") == date(2026, 12, 12)
    links = extract_links('<table><tr><td>Acme QIP placement</td><td>12/12/2026</td><td><a href="/x.pdf">Download</a></td></tr></table>', "https://bse.example/")
    assert links[0]["row_text"] == "Acme QIP placement 12/12/2026"


def test_extract_links():
    links = extract_links('<a href="/r.pdf">Rating rationale</a><a href="https://x/p.html">Page</a>', "https://portal.example/list")
    assert links[0]["url"] == "https://portal.example/r.pdf"
    assert links[1]["text"] == "Page"


def test_run_windows_checkpoint_resume_and_idempotence(tmp_path):
    manifest = Manifest(tmp_path / "m.sqlite3")
    checkpoint = tmp_path / "ck.jsonl"
    calls = []

    def fetch(frm, to):
        calls.append((frm, to))
        rec = parse_rating_row({"title": f"Window {frm}", "isin": "INE000A01019", "date": frm.isoformat(), "url": f"https://x/{frm}.pdf"}, "crisil")
        return [rec], {rec.doc_id: {"title": "Window"}}, {}

    summary = run_windows(manifest, fetch, date(2026, 1, 1), date(2026, 1, 14), checkpoint=checkpoint)
    assert summary["windows_done"] == 2 and len(calls) == 2
    again = run_windows(manifest, fetch, date(2026, 1, 1), date(2026, 1, 14), checkpoint=checkpoint)
    assert again["windows_skipped"] == 2 and len(calls) == 2  # resumed, no refetch
    recs = manifest.records_by_status(IngestStatus.DISCOVERED)
    assert len(recs) == 2 and all(r.tier == "tier2" and r.url_kind == "pdf" for r in recs)
    manifest.close()


def test_run_windows_bisects_failing_window(tmp_path):
    manifest = Manifest(tmp_path / "m.sqlite3")
    checkpoint = tmp_path / "ck.jsonl"

    def fetch(frm, to):
        if (to - frm).days >= 3:
            raise RuntimeError("HTTP 503")
        rec = parse_sebi_row({"title": f"D {frm}", "date": frm.isoformat()}, kind="order")
        return [rec], {}, {}

    summary = run_windows(manifest, fetch, date(2026, 1, 1), date(2026, 1, 7), checkpoint=checkpoint)
    assert summary["bisected"] >= 1 and summary["windows_failed"] == 0
    assert len(load_checkpoint(checkpoint)) >= 1
    manifest.close()


def test_run_windows_bisects_capped_window(tmp_path):
    manifest = Manifest(tmp_path / "m.sqlite3")
    checkpoint = tmp_path / "ck.jsonl"
    warnings = []

    def fetch(frm, to):
        span = (to - frm).days + 1
        n = 2000 if span > 1 else 1
        recs = [parse_sebi_row({"title": f"C {frm} {i}", "date": frm.isoformat()}, kind="order") for i in range(n)]
        return recs, {}, {}

    run_windows(manifest, fetch, date(2026, 1, 1), date(2026, 1, 2), checkpoint=checkpoint, cap_warnings=warnings)
    assert warnings and warnings[0]["rows"] == 2000
    manifest.close()


def test_additive_schema_preserves_old_rows(tmp_path):
    path = tmp_path / "old.sqlite3"
    manifest = Manifest(path)
    rec = parse_rating_row({"title": "Acme AA", "isin": "INE000A01019", "date": "2026-01-05"}, "crisil")
    manifest.upsert_discovered([rec])
    row = manifest._conn.execute("SELECT tier, url_kind FROM documents WHERE doc_id=?", (rec.doc_id,)).fetchone()
    assert (row[0], row[1]) == ("tier2", "unknown")
    manifest.close()
    # reopen: migration is idempotent, row intact
    manifest2 = Manifest(path)
    assert manifest2.get(rec.doc_id)["tier"] == "tier2"
    manifest2.close()
