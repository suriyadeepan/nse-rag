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
    parse_icra_fragment,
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


SEBI_FRAGMENT = """
<input type='hidden' name='totalpage' value=98 /><input type='hidden' name='nextValue' value='2'/>
<p>26 to 50 of 2447 records</p>
<tr role='row' class='odd'><td>Jun 08, 2015</td><td><a href='https://www.sebi.gov.in/enforcement/orders/jun-2015/in-the-matter-of-majestic-overseas-limited_29950.html' target="_blank" title="In the matter of Majestic Overseas Limited" class='points'>In the matter of Majestic Overseas Limited</a></td></tr>
<tr role='row' class='odd'><td>May 08, 2015</td><td><a href="https://www.sebi.gov.in/enforcement/orders/may-2015/acme_12345.html" title="Acme">Acme</a></td></tr>
"""


def test_sebi_fragment_parsing():
    from nse_rag.tier23_harvest import parse_sebi_listing_fragment, parse_sebi_order_row
    rows, total_pages, total_records = parse_sebi_listing_fragment(SEBI_FRAGMENT)
    assert len(rows) == 2 and total_pages == 98 and total_records == 2447
    rec = parse_sebi_order_row(rows[0], category_label="Orders of SAT")
    assert rec.doc_id == "sebi-order:29950"
    assert rec.doc_type is DocType.SEBI_ORDER and rec.tier == "tier3"
    assert rec.filing_date.isoformat() == "2015-06-08"
    assert rec.url_kind == "html" and rec.category == "Orders of SAT"
    assert rec.title == "In the matter of Majestic Overseas Limited"


def test_sebi_fragment_nested_pdf_link_row():
    # Live pattern (smid=6): anchor text contains <br/> + nested PDF <a>.
    from nse_rag.tier23_harvest import parse_sebi_listing_fragment
    frag = ("<tr><td>Nov 25, 2026</td><td><a href='https://www.sebi.gov.in/enforcement/orders/nov-2026/acme_105858.html' "
            "target=\"_blank\" title=\"Acme order\" class='points'>Acme order<br/>"
            "<a href='https://www.sebi.gov.in/sebi_data/attachdocs/1.pdf'>PDF</a></a></td></tr>")
    rows, _, _ = parse_sebi_listing_fragment(frag)
    assert len(rows) == 1 and rows[0]["link_text"].startswith("Acme order")


def test_sebi_fragment_empty():
    from nse_rag.tier23_harvest import parse_sebi_listing_fragment
    rows, tp, tr = parse_sebi_listing_fragment("<p>no rows</p>")
    assert rows == [] and tp is None and tr is None


def test_sebi_adapter_checkpoint_and_idempotence(tmp_path, monkeypatch):
    import sys
    from pathlib import Path as _P
    sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "scripts"))
    import harvest_tier23 as ht

    manifest = Manifest(tmp_path / "m.sqlite3")
    calls = {"n": 0}

    def fake_fetch(session, smid, page_index, *, sleep):
        calls["n"] += 1
        if page_index == 0:
            return SEBI_FRAGMENT
        return "<input type='hidden' name='totalpage' value=1 />"
    monkeypatch.setattr(ht, "sebi_fetch_page", lambda s_, smid, pg, *, sleep, date_from=None, date_to=None: fake_fetch(s_, smid, pg, sleep=sleep))
    monkeypatch.setattr(ht, "SEBI_CATEGORIES", {1: "Orders of SAT"})
    monkeypatch.setattr(ht, "SEBI_PRE_BACKUP", tmp_path / "bak-pre-sebi")
    ck = tmp_path / "ck"
    summary = ht.harvest_sebi_orders(None, manifest, set(), checkpoint_dir=ck, apply=True, sleep=lambda s: None, max_pages=1)
    assert summary["inserted"] == 2
    assert summary["categories"]["1"]["records"] == 2
    # rerun: checkpointed pages skipped, no refetch, no duplicates
    calls["n"] = 0
    summary2 = ht.harvest_sebi_orders(None, manifest, set(), checkpoint_dir=ck, apply=True, sleep=lambda s: None, max_pages=1)
    assert calls["n"] == 0 and summary2["inserted"] == 0
    recs = manifest.records_by_status(IngestStatus.DISCOVERED)
    assert len(recs) == 2 and all(r.doc_id.startswith("sebi-order:") for r in recs)
    manifest.close()


def test_sebi_adapter_date_from_filter(tmp_path, monkeypatch):
    import sys
    from pathlib import Path as _P
    sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "scripts"))
    import harvest_tier23 as ht

    manifest = Manifest(tmp_path / "m.sqlite3")
    monkeypatch.setattr(ht, "SEBI_CATEGORIES", {1: "Orders of SAT"})
    monkeypatch.setattr(ht, "SEBI_PRE_BACKUP", tmp_path / "bak")
    monkeypatch.setattr(ht, "sebi_fetch_page", lambda s_, smid, pg, *, sleep, date_from=None, date_to=None: SEBI_FRAGMENT)
    summary = ht.harvest_sebi_orders(None, manifest, set(), checkpoint_dir=tmp_path / "ck",
                                     apply=True, sleep=lambda s: None, max_pages=1,
                                     date_from=date(2022, 1, 1))
    # both fixture rows are from 2015 -> dropped, none inserted
    assert summary["inserted"] == 0
    assert summary["categories"]["1"]["dropped_pre_window"] == 2
    manifest.close()


def test_sebi_generic_listing_row_and_harvest(tmp_path, monkeypatch):
    import sys
    from pathlib import Path as _P
    sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "scripts"))
    import harvest_tier23 as ht

    from nse_rag.tier23_harvest import parse_sebi_listing_row

    frag = ("<tr><td>Dec 24, 2026</td><td><a href='https://www.sebi.gov.in/filings/public-issues/dec-2026/acme-prospectus_106491.html' "
            "title='Acme Prospectus'>Acme Prospectus</a></td></tr>")
    from nse_rag.tier23_harvest import parse_sebi_listing_fragment
    rows, _, _ = parse_sebi_listing_fragment(frag)
    rec = parse_sebi_listing_row(rows[0], kind="rhp", category_label="Red Herring Documents filed with ROC",
                                 doc_type=DocType.IPO_OFFER_DOC, source_system=SourceSystem.SEBI)
    assert rec.doc_id == "sebi-rhp:106491" and rec.filing_date.isoformat() == "2026-12-24"
    assert rec.doc_type is DocType.IPO_OFFER_DOC and rec.tier == "tier3"

    manifest = Manifest(tmp_path / "m.sqlite3")
    def _fake(s_, smid, pg, *, sleep, date_from=None, date_to=None, sid=2, ssid=9):
        return frag if pg == 0 else "<input type='hidden' name='totalpage' value=1 />"
    monkeypatch.setattr(ht, "sebi_fetch_page", _fake)
    cfg = {"sid": 3, "ssid": 15, "smid": 11, "label": "RHP", "kind": "rhp", "doc_type": DocType.IPO_OFFER_DOC}
    summary = ht.harvest_sebi_generic(None, manifest, set(), "sebi_rhp", cfg,
                                      date_from=date(2020, 1, 1), date_to=date(2026, 12, 28),
                                      checkpoint_dir=tmp_path / "ck", apply=True, sleep=lambda s: None)
    assert summary["records"] == 1 and summary["failed_pages"] == []
    assert manifest.get("sebi-rhp:106491")["doc_type"] == "ipo_offer_doc"
    manifest.close()


CRISIL_DOCS = {"docs": [
    {"heading": "Acme Limited:Rating reaffirmed", "companyName": "Acme Limited",
     "ratingDate": "Dec 24, 2026", "prId": "111", "ratingFileName": "x.html"},
    {"heading": "Tiny Pvt: Issuer not cooperating", "companyName": "Tiny Private",
     "ratingDate": "Nov 01, 2026", "prId": "112", "ratingFileName": "y.html"},
    {"heading": "Oldco: Rating withdrawn", "companyName": "Oldco Limited",
     "ratingDate": "Mar 03, 2019", "prId": "113", "ratingFileName": "z.html"},
], "numFound": 3}


def test_crisil_harvest_filtering_and_checkpoint(tmp_path, monkeypatch):
    import sys
    from pathlib import Path as _P
    sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "scripts"))
    import harvest_tier23 as ht

    manifest = Manifest(tmp_path / "m.sqlite3")
    calls = {"n": 0}

    def fake_fetch(session, start, limit, *, sleep):
        calls["n"] += 1
        return CRISIL_DOCS if start == 0 else {"docs": [], "numFound": 3}
    monkeypatch.setattr(ht, "crisil_fetch_page", fake_fetch)
    universe = {"isins": {"INE000A01019"}, "by_name": {"acme limited": ("ACME", "INE000A01019")}}
    ck = tmp_path / "ck"
    summary = ht.harvest_crisil(None, manifest, universe, date_from=date(2020, 1, 1),
                                checkpoint_dir=ck, apply=True, sleep=lambda s: None, limit=100)
    assert summary["dropped_pre_window"] == 1 and summary["inserted"] == 2
    assert summary["num_found"] == 3
    recs = {r.doc_id: r for r in manifest.records_by_status(IngestStatus.DISCOVERED)}
    assert "crisil:111" in recs and recs["crisil:111"].symbol == "ACME"
    assert recs["crisil:111"].source_url.endswith("prId=111")
    # INC row marked skipped_noise, never a clean keep
    noise = manifest.records_by_status(IngestStatus.SKIPPED_NOISE)
    assert [r.doc_id for r in noise] == ["crisil:112"]
    # resume: no refetch
    calls["n"] = 0
    ht.harvest_crisil(None, manifest, universe, date_from=date(2020, 1, 1),
                      checkpoint_dir=ck, apply=True, sleep=lambda s: None, limit=100)
    # p0 checkpointed; loop still probes p1 (empty stop is not checkpointed a page beyond numFound)
    assert calls["n"] <= 1
    manifest.close()


def _icra_row(rid, d, title, company, cid=9):
    return (f'<tr><td style="width:110px"> {d} </td>'
            f'<td><span class="ratingCategoryName"> Corporate Debt Rating </span></td>'
            f'<td><a class="linkBlue" href="/Rationale/ShowRationaleReport?Id={rid}">{title}</a></td>'
            f'<td><a href="/Rating/BankFacilities?CompanyId={cid}&CompanyName={company}">Lender-wise facilities</a></td>'
            f'<td><a href="/Rating/GetRationalReportFilePdf?Id={rid}" title="Download PDF">pdf</a></td></tr>')


def test_icra_fragment_parser():
    html = "<table><tbody>" + _icra_row(147825, "24 Dec 2026", "Aarti &amp; Sons Limited: Ratings upgraded", "Aarti International Limited") + "</tbody></table>"
    rows = parse_icra_fragment(html)
    assert len(rows) == 1
    row = rows[0]
    assert row["source_id"] == "147825" and row["date"] == "24 Dec 2026"
    assert row["title"] == "Aarti & Sons Limited: Ratings upgraded"
    assert row["company"] == "Aarti International Limited" and row["company_id"] == "9"
    assert row["pdf_url"].endswith("GetRationalReportFilePdf?Id=147825")
    assert parse_icra_fragment("") == [] and parse_icra_fragment("<tr><td>no links</td></tr>") == []


def test_icra_harvest_filtering_and_checkpoint(tmp_path, monkeypatch):
    import sys
    from pathlib import Path as _P
    sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "scripts"))
    import harvest_tier23 as ht

    manifest = Manifest(tmp_path / "m.sqlite3")
    esr = "".join([
        _icra_row(201, "05 Jan 2020", "Acme Limited: Rating reaffirmed", "Acme Limited"),
        _icra_row(202, "06 Jan 2020", "Tiny Private Limited: continues to remain under 'Issuer Not Cooperating' category", "Tiny Private Limited"),
        _icra_row(203, "07 Jan 2020", "Oldco Petroleum Limited: Rating assigned", "Oldco Petroleum Limited"),
    ])
    sf = _icra_row(301, "08 Jan 2020", "Tower Trust: Rating reaffirmed", "Tower Trust")
    calls = {"n": 0}

    def fake_fetch(session, page_no, list_type, frm, to, *, sleep, holder=None):
        calls["n"] += 1
        assert frm.year == 2020 and frm.day == 1 and to.year == 2020 and to.day >= 28
        if page_no > 1:
            return ""
        return esr if list_type == "IsESR" else sf
    monkeypatch.setattr(ht, "icra_fetch_page", fake_fetch)
    universe = {"isins": {"INE000A01019"}, "by_name": {"acme limited": ("ACME", "INE000A01019")}}
    ck = tmp_path / "ck"
    summary = ht.harvest_icra(None, manifest, universe, date_from=date(2020, 1, 1), date_to=date(2020, 12, 31),
                              checkpoint_dir=ck, apply=True, sleep=lambda s: None)
    # monthly windows: same 4 rows refetched each month -> 4 inserted, rest duplicates
    assert summary["records"] == 48 and summary["inserted"] == 4 and summary["failed_pages"] == []
    recs = {r.doc_id: r for r in manifest.records_by_status(IngestStatus.DISCOVERED)}
    assert recs["icra:201"].symbol == "ACME"
    assert recs["icra:201"].source_url.endswith("GetRationalReportFilePdf?Id=201")
    assert recs["icra:201"].doc_type == DocType.CREDIT_RATING
    assert [r.doc_id for r in manifest.records_by_status(IngestStatus.SKIPPED_NOISE)] == ["icra:202"]
    assert {r.doc_id for r in manifest.records_by_status(IngestStatus.NEEDS_REVIEW)} == {"icra:203", "icra:301"}
    # resume: checkpointed p1 pages are not refetched (only the empty terminal probe per type)
    calls["n"] = 0
    ht.harvest_icra(None, manifest, universe, date_from=date(2020, 1, 1), date_to=date(2020, 12, 31),
                    checkpoint_dir=ck, apply=True, sleep=lambda s: None)
    assert calls["n"] <= 24  # one terminal probe per monthly window per type, no p1 refetch
    manifest.close()


CARE_ITEMS = [
    {"companyId": "11", "companyDisplayId": "AAA==", "companyName": "Acme Limited",
     "latestPr": "Acme Limited", "latestPrDate": "2020-01-15T00:00:00.000Z",
     "latestPrPdfUrl": "/uploads/CompanyFiles/PR/202001150930_Acme%20Limited.pdf"},
    {"companyId": "12", "companyDisplayId": "BBB==", "companyName": "Oldco Petroleum Limited",
     "latestPr": "Oldco Petroleum Limited", "latestPrDate": "2020-01-20T00:00:00.000Z",
     "latestPrPdfUrl": "/uploads/CompanyFiles/PR/Oldco%20Petroleum%20Limited-01-20-2020.pdf"},
]


def test_care_latest_harvest_filtering_and_checkpoint(tmp_path, monkeypatch):
    import sys
    from pathlib import Path as _P
    sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "scripts"))
    import harvest_tier23 as ht

    manifest = Manifest(tmp_path / "m.sqlite3")
    calls = {"n": 0}

    def fake_fetch(session, frm, to, page, *, sleep, limit=50):
        calls["n"] += 1
        assert frm.day == 1 and to >= frm
        if frm.month == 1 and page == 1:
            return {"items": CARE_ITEMS, "pagination": {"page": 1, "limit": 50, "total": 2, "totalPages": 1}}
        return {"items": [], "pagination": {"page": page, "limit": 50, "total": 0, "totalPages": 1}}
    monkeypatch.setattr(ht, "care_fetch_page", fake_fetch)
    universe = {"isins": {"INE000A01019"}, "by_name": {"acme limited": ("ACME", "INE000A01019")}}
    ck = tmp_path / "ck"
    summary = ht.harvest_care_latest(None, manifest, universe, date_from=date(2020, 1, 1), date_to=date(2020, 2, 29),
                                     checkpoint_dir=ck, apply=True, sleep=lambda s: None)
    assert summary["records"] == 2 and summary["inserted"] == 2 and summary["failed_pages"] == []
    recs = {r.doc_id: r for r in manifest.records_by_status(IngestStatus.DISCOVERED)}
    assert next(iter(recs)).startswith("care:202001150930")
    acme = recs[next(iter(recs))]
    assert acme.symbol == "ACME"
    assert acme.source_url.endswith("202001150930_Acme%20Limited.pdf")
    assert {r.doc_id for r in manifest.records_by_status(IngestStatus.NEEDS_REVIEW)} == {
        "care:Oldco Petroleum Limited-01-20-2020"}
    # resume: checkpointed Jan p1 not refetched (Feb slice has no items; totalPages=1 stops it)
    calls["n"] = 0
    ht.harvest_care_latest(None, manifest, universe, date_from=date(2020, 1, 1), date_to=date(2020, 2, 29),
                           checkpoint_dir=ck, apply=True, sleep=lambda s: None)
    assert calls["n"] <= 2  # one terminal probe per monthly window, no data-page refetch
    manifest.close()


IND_RA_ITEMS = [
    {"pressReleaseID": 501, "issuerName": "Acme Limited", "pressReleaseTitle": "India Ratings Affirms Acme Limited",
     "effectiveDate": "2020-06-15T00:00:00", "industryName": "Manufacturing", "totalRowsCount": "2", "urlKey": "abc"},
    {"pressReleaseID": 502, "issuerName": "Tiny Private Limited",
     "pressReleaseTitle": "India Ratings Downgrades Tiny to IND BBB-; Issuer Not Cooperating",
     "effectiveDate": "2020-07-01T00:00:00", "industryName": "Trading", "totalRowsCount": "2", "urlKey": "def"},
]


def test_ind_ra_harvest_filtering_and_checkpoint(tmp_path, monkeypatch):
    import sys
    from pathlib import Path as _P
    sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "scripts"))
    import harvest_tier23 as ht

    manifest = Manifest(tmp_path / "m.sqlite3")
    calls = {"n": 0}

    def fake_fetch(session, year, page_no, *, sleep):
        calls["n"] += 1
        assert year == 2020
        return IND_RA_ITEMS if page_no == 1 else []
    monkeypatch.setattr(ht, "indra_fetch_page", fake_fetch)
    universe = {"isins": {"INE000A01019"}, "by_name": {"acme limited": ("ACME", "INE000A01019")}}
    ck = tmp_path / "ck"
    summary = ht.harvest_ind_ra(None, manifest, universe, date_from=date(2020, 1, 1), date_to=date(2020, 12, 31),
                                checkpoint_dir=ck, apply=True, sleep=lambda s: None)
    assert summary["records"] == 2 and summary["inserted"] == 2 and summary["failed_pages"] == []
    assert summary["years"]["2020"]["total"] == 2
    recs = {r.doc_id: r for r in manifest.records_by_status(IngestStatus.DISCOVERED)}
    assert recs["ind_ra:501"].symbol == "ACME"
    assert recs["ind_ra:501"].source_url.endswith("pressrelease/501")
    assert [r.doc_id for r in manifest.records_by_status(IngestStatus.SKIPPED_NOISE)] == ["ind_ra:502"]
    calls["n"] = 0
    ht.harvest_ind_ra(None, manifest, universe, date_from=date(2020, 1, 1), date_to=date(2020, 12, 31),
                      checkpoint_dir=ck, apply=True, sleep=lambda s: None)
    assert calls["n"] <= 1  # terminal empty page is checkpointed too; no data refetch
    manifest.close()


NSE_ANNUAL_ITEMS = [
    {"companyName": "Acme Limited", "fromYr": "2024", "toYr": "2025", "submission_type": "New",
     "broadcast_dttm": "26-MAY-2025 22:30:38", "disseminationDateTime": "26-MAY-2025 22:30:39",
     "fileName": "https://nsearchives.nseindia.in/annual_reports/AR_111_ACME_2024_2025.pdf", "attFileSize": "1 MB"},
    {"companyName": "Acme Limited", "fromYr": "2019", "toYr": "2020", "submission_type": "-",
     "broadcast_dttm": "01-JAN-2019 10:00:00", "disseminationDateTime": "-",
     "fileName": "https://nsearchives.nseindia.in/annual_reports/AR_099_ACME_2019_2020.pdf", "attFileSize": None},
    {"companyName": "Acme Limited", "fromYr": "2023", "toYr": "2024", "submission_type": "-",
     "broadcast_dttm": "-", "disseminationDateTime": "28-MAY-2024 08:00:06",
     "fileName": "https://nsearchives.nseindia.in/annual_reports/AR_100_ACME_2023_2024.pdf", "attFileSize": None},
]


def test_nse_annual_row_shape_live():
    rec = parse_annual_report_row({**NSE_ANNUAL_ITEMS[0], "symbol": "ACME", "isin": "INE000A01019"})
    assert rec.source_url.endswith("AR_111_ACME_2024_2025.pdf")
    assert rec.filing_date == date(2025, 5, 26)
    assert rec.symbol == "ACME" and rec.company_name == "Acme Limited"
    assert rec.title == "Annual Report 2024-2025"


def test_nse_annual_harvest_filtering_and_checkpoint(tmp_path, monkeypatch):
    import sys
    from pathlib import Path as _P
    sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "scripts"))
    import harvest_tier23 as ht

    manifest = Manifest(tmp_path / "m.sqlite3")
    calls = {"n": 0}

    def fake_fetch(session, symbol, *, sleep):
        calls["n"] += 1
        assert symbol == "ACME"
        return NSE_ANNUAL_ITEMS
    monkeypatch.setattr(ht, "nse_annual_fetch_page", fake_fetch)
    monkeypatch.setattr(ht, "nse_seed", lambda session: None)
    universe = {"isins": {"INE000A01019"}, "by_name": {"acme limited": ("ACME", "INE000A01019")}}
    ck = tmp_path / "ck"
    summary = ht.harvest_nse_annual(None, manifest, universe, date_from=date(2020, 1, 1), date_to=date(2026, 12, 28),
                                    checkpoint_dir=ck, apply=True, sleep=lambda s: None)
    assert summary["records"] == 2 and summary["inserted"] == 2 and summary["failed_pages"] == []
    assert summary["dropped_pre_window"] == 1
    recs = {r.doc_id: r for r in manifest.records_by_status(IngestStatus.DISCOVERED)}
    assert len(recs) == 2
    dated = next(r for r in recs.values() if r.filing_date == date(2025, 5, 26))
    assert dated.symbol == "ACME" and dated.isin == "INE000A01019"
    assert dated.source_url.endswith("AR_111_ACME_2024_2025.pdf")
    undated = next(r for r in recs.values() if r.doc_id != dated.doc_id)
    assert undated.filing_date == date(2024, 5, 28)  # disseminationDateTime fallback when broadcast is "-"
    calls["n"] = 0
    ht.harvest_nse_annual(None, manifest, universe, date_from=date(2020, 1, 1), date_to=date(2026, 12, 28),
                          checkpoint_dir=ck, apply=True, sleep=lambda s: None)
    assert calls["n"] == 0  # checkpointed symbol not refetched
    manifest.close()


BSE_ANNUAL_ITEMS = [
    {"Year": "2024-25", "PDFDownload": "https://www.bseindia.com/xml-data/corpfiling/AttachHis/AR_111.pdf"},
    {"Year": "2018-19", "PDFDownload": "https://www.bseindia.com/xml-data/corpfiling/AttachHis/AR_099.pdf"},
    {"Year": "2023-24", "PDFDownload": "---"},
]


def test_scrip_map_from_universe_csv(tmp_path, monkeypatch):
    import sys
    from pathlib import Path as _P
    sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "scripts"))
    import harvest_tier23 as ht

    csv_path = tmp_path / "u.csv"
    csv_path.write_text("# comment\nisin,symbol,bse_scrip,company_name\nINE002A01018,SBIN,500325,State Bank of India\nINE144J01027,20MICRONS,,20 Microns Limited\n")
    assert ht.load_scrip_map(csv_path) == {"SBIN": ("500325", "INE002A01018", "State Bank of India")}
    master = tmp_path / "master.csv"
    master.write_text("symbol,bse_scrip\n20MICRONS,538133\n")
    both = ht.load_scrip_map(csv_path, master)
    assert both["20MICRONS"][0] == "538133" and both["SBIN"][0] == "500325"


def test_bse_annual_harvest_filtering_and_checkpoint(tmp_path, monkeypatch):
    import sys
    from pathlib import Path as _P
    sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "scripts"))
    import harvest_tier23 as ht

    manifest = Manifest(tmp_path / "m.sqlite3")
    calls = {"n": 0}

    def fake_fetch(session, scrip, *, sleep):
        calls["n"] += 1
        assert scrip == "500325"
        return BSE_ANNUAL_ITEMS
    monkeypatch.setattr(ht, "bse_annual_fetch_page", fake_fetch)
    monkeypatch.setattr(ht, "bse_seed", lambda session: None)
    scrip_map = {"SBIN": ("500325", "INE002A01018", "State Bank of India")}
    ck = tmp_path / "ck"
    summary = ht.harvest_bse_annual(None, manifest, scrip_map, date_from=date(2020, 1, 1), date_to=date(2026, 12, 28),
                                    checkpoint_dir=ck, apply=True, sleep=lambda s: None)
    assert summary["records"] == 2 and summary["inserted"] == 2 and summary["failed_pages"] == []
    assert summary["dropped_pre_window"] == 1
    recs = manifest.records_by_status(IngestStatus.NEEDS_REVIEW)  # Year-only rows: no filing date -> review
    assert len(recs) == 2
    by_title = {r.title: r for r in recs}
    assert by_title["Annual Report 2024-25"].source_url.endswith("AR_111.pdf")
    assert by_title["Annual Report 2024-25"].symbol == "SBIN"
    assert by_title["Annual Report 2024-25"].isin == "INE002A01018"
    assert by_title["Annual Report 2023-24"].source_url is None  # "---" placeholder -> no URL
    calls["n"] = 0
    ht.harvest_bse_annual(None, manifest, scrip_map, date_from=date(2020, 1, 1), date_to=date(2026, 12, 28),
                          checkpoint_dir=ck, apply=True, sleep=lambda s: None)
    assert calls["n"] == 0  # checkpointed scrip not refetched
    manifest.close()


def _bse_listing_html(pdf_names):
    rows = "".join(
        f'<tr><td>Acme QIP filing {i}</td><td><a href="https://beta.bseindia.com/corporates/download/1/QIP/{n}">PDF</a></td></tr>'
        for i, n in enumerate(pdf_names))
    return ('<html><form method="post"><input type="hidden" name="__VIEWSTATE" value="vs1">'
            '<input type="hidden" name="__EVENTVALIDATION" value="ev1">'
            '<input name="Comp"><input type="submit" name="submit" value="Submit"></form>'
            f'<table>{rows}</table></html>')


class _FakeResp:
    def __init__(self, text, status_code=200):
        self.text = text
        self.status_code = status_code
        self.headers = {}

    def raise_for_status(self):
        pass

    def json(self):
        raise ValueError("not json")


class _FakeBseSession:
    """ASP.NET GridView fake: GET -> page 1; POST Page$N -> page N (clamped to last)."""

    def __init__(self, pages):
        self.pages = pages  # list of html strings, index 0 = page 1
        self.posts = 0
        self.headers = {}

    def get(self, url, timeout=30):
        return _FakeResp(self.pages[0])

    def post(self, url, data=None, headers=None, timeout=30):
        self.posts += 1
        assert data["__EVENTTARGET"] == "ctl00$ContentPlaceHolder1$gvData"
        assert data["__VIEWSTATE"] == "vs1" and data["Comp"] == "" and data["submit"] == "Submit"
        n = int(str(data["__EVENTARGUMENT"]).split("$")[1])
        return _FakeResp(self.pages[min(n, len(self.pages)) - 1])


def test_bse_listing_pagination_and_resume(tmp_path):
    import sys
    from pathlib import Path as _P
    sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "scripts"))
    import harvest_tier23 as ht

    manifest = Manifest(tmp_path / "m.sqlite3")
    p1 = _bse_listing_html(["a1.pdf", "a2.pdf"])
    p2 = _bse_listing_html(["b1.pdf"])
    session = _FakeBseSession([p1, p2])  # page 3+ clamps to page 2 -> crawl stops
    ck = tmp_path / "ck"
    summary = ht.harvest_bse_listing(session, manifest, "bse_qip", "https://beta.bseindia.com/corporates/qip.aspx",
                                     {"INE000A01019"}, checkpoint_dir=ck, apply=True, sleep=lambda s: None)
    assert summary["pages_done"] == 2 and summary["records"] == 3 and summary["inserted"] == 3
    assert summary["failed_pages"] == []
    recs = manifest.records_by_status(IngestStatus.NEEDS_REVIEW)  # undated listing rows
    assert len(recs) == 3
    assert all(r.source_url.startswith("https://beta.bseindia.com/corporates/download/1/QIP/") for r in recs)
    posts_before = session.posts
    again = ht.harvest_bse_listing(session, manifest, "bse_qip", "https://beta.bseindia.com/corporates/qip.aspx",
                                   {"INE000A01019"}, checkpoint_dir=ck, apply=True, sleep=lambda s: None)
    assert session.posts == posts_before  # checkpointed pages not refetched (only the page-1 GET seed)
    assert again["pages_done"] == 0 and again["records"] == 0  # terminal marker short-circuits the walk
    manifest.close()
