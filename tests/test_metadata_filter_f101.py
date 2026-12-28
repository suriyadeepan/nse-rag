"""F10.1 deterministic + Gemma-adapter tests (offline, credential-free)."""

from nse_rag.metadata_filter import (
    DROP,
    GEMMA,
    IDENTITY_REVIEW,
    KEEP,
    CompanyIndex,
    decide,
    normalize_company_name,
    supersession_pairs,
)
from nse_rag.reg30_classifier import StubClassifier, classify_record
from nse_rag.schema import DocType, DocumentMetadata, SourceSystem
from nse_rag.triage import TriageConfig
from nse_rag.universe import parse_universe_rows

ROWS = [
    {"isin": "INE002A01018", "symbol": "RELIANCE", "bse_scrip": "500325", "company_name": "Reliance Industries Limited"},
    {"isin": "INE009A01021", "symbol": "LT", "bse_scrip": "", "company_name": "Larsen & Toubro Limited"},
]
U = parse_universe_rows(ROWS)
IDX = CompanyIndex(U)
CFG = TriageConfig(
    noise_categories=("loss of share certificates", "newspaper advertisement", "trading window"),
    materiality_keywords=("acquisition", "bagging", "order", "merger"),
)
NSE = "https://nsearchives.nseindia.in/announcements/file.pdf"
SEBI = "https://www.sebi.gov.in/enforcement/orders/x_1.html"


def rec(**kw):
    base = {"doc_id": "d1", "doc_type": DocType.REG30_EVENT, "source_system": SourceSystem.NSE,
            "title": "Acquisition of stake", "filing_date": "2026-12-22", "symbol": "RELIANCE",
            "isin": "INE002A01018", "company_name": "Reliance Industries Limited",
            "source_url": NSE, "tier": None}
    base.update(kw)
    return DocumentMetadata(**base)


def test_name_normalization_ltd_variants():
    assert normalize_company_name("Foo Bar Private Limited") == "foo bar"
    assert normalize_company_name("Foo Bar Ltd") == "foo bar"
    assert normalize_company_name("Larsen & Toubro Ltd.") == "larsen and toubro"


def test_tier1_transcript_hard_keep():
    d = decide(rec(doc_type=DocType.TRANSCRIPT, title="Earnings call transcript"), U, IDX, CFG)
    assert d.bucket == KEEP


def test_tier1_loss_share_certificates_real_title_drops():
    d = decide(rec(title="Loss of Share Certificates"), U, IDX, CFG)
    assert d.bucket == DROP and d.reason.startswith("noise:")


def test_tier1_generic_title_is_gemma_not_keep():
    d = decide(rec(title="General Updates"), U, IDX, CFG)
    assert d.bucket == GEMMA
    d2 = decide(rec(title="Outcome of Board Meeting"), U, IDX, CFG)
    assert d2.bucket == GEMMA


def test_tier1_material_specific_title_keeps():
    assert decide(rec(title="Acquisition of stake in X"), U, IDX, CFG).bucket == KEEP
    assert decide(rec(title="Bagging/Receiving of orders/contracts"), U, IDX, CFG).bucket == KEEP


def test_tier1_outside_universe_drops():
    d = decide(rec(isin="INE999A01019", symbol="NOPE"), U, IDX, CFG)
    assert d.bucket == DROP and d.reason == "outside_universe"


def test_tier1_zip_url_drops():
    d = decide(rec(source_url="https://nsearchives.nseindia.in/x.zip", url_kind="zip"), U, IDX, CFG)
    assert d.bucket == DROP and d.reason == "non_pdf_url"


def test_tier1_investor_presentation_meeting_notice_is_gemma():
    d = decide(rec(doc_type=DocType.INVESTOR_PRESENTATION, title="Intimation of meeting"), U, IDX, CFG)
    assert d.bucket == GEMMA
    d2 = decide(rec(doc_type=DocType.INVESTOR_PRESENTATION, title="Investor presentation Q3"), U, IDX, CFG)
    assert d2.bucket == KEEP


def test_tier2_name_match_ltd_variant_keeps():
    r = rec(doc_type=DocType.CREDIT_RATING, tier="tier2", source_system=SourceSystem.CRISIL,
            title="Reliance Industries Ltd:Rating reaffirmed", company_name=None, isin=None, symbol=None,
            source_url="https://www.crisilratings.com/x.pdf")
    d = decide(r, U, IDX, CFG)
    assert d.bucket == KEEP and d.isin == "INE002A01018" and d.symbol == "RELIANCE"


def test_tier2_unmatched_issuer_is_identity_review_not_drop():
    r = rec(doc_type=DocType.CREDIT_RATING, tier="tier2", source_system=SourceSystem.CRISIL,
            title="Popular Wheelers India Private Limited:Rating migrated", company_name=None, isin=None, symbol=None,
            source_url="https://www.crisilratings.com/x.pdf")
    d = decide(r, U, IDX, CFG)
    assert d.bucket == IDENTITY_REVIEW and d.reason == "identity_unresolved"


def test_tier2_inc_boilerplate_drops():
    r = rec(doc_type=DocType.CREDIT_RATING, tier="tier2", title="Issuer Not Cooperating", source_url="https://www.crisilratings.com/x.pdf")
    assert decide(r, U, IDX, CFG).bucket == DROP


def test_tier3_sebi_order_keeps():
    r = rec(doc_type=DocType.SEBI_ORDER, tier="tier3", source_system=SourceSystem.SEBI,
            title="Final Order in the matter of X", isin=None, symbol=None, source_url=SEBI)
    assert decide(r, U, IDX, CFG).bucket == KEEP


def test_tier3_supersession_draft_final_pair():
    draft = rec(doc_id="draft1", doc_type=DocType.IPO_OFFER_DOC, tier="tier3", source_system=SourceSystem.SEBI,
                title="Acme Limited - DRHP Draft Prospectus", company_name=None, isin=None, symbol=None, source_url=SEBI)
    final = rec(doc_id="final1", doc_type=DocType.IPO_OFFER_DOC, tier="tier3", source_system=SourceSystem.SEBI,
                title="Acme Limited - Red Herring Prospectus", company_name=None, isin=None, symbol=None, source_url=SEBI)
    other = rec(doc_id="other1", doc_type=DocType.IPO_OFFER_DOC, tier="tier3", source_system=SourceSystem.SEBI,
                title="Beta Limited - DRHP", company_name=None, isin=None, symbol=None, source_url=SEBI)
    assert supersession_pairs([draft, final, other]) == {"draft1": "final1"}


def test_tier3_unknown_goes_gemma_not_drop():
    r = rec(doc_type=DocType.UNKNOWN, tier="tier3", source_system=SourceSystem.SEBI,
            title="Something new", isin=None, symbol=None, source_url=SEBI)
    assert decide(r, U, IDX, CFG).bucket == GEMMA


def test_gemma_failure_fails_closed_to_review():
    def boom(inp):
        raise RuntimeError("pail down")
    out = classify_record(rec(), {}, StubClassifier(boom))
    assert out.decision.value == "REVIEW"


def test_gemma_low_confidence_becomes_review():
    from nse_rag.reg30_classifier import (
        Reg30Category,
        Reg30Decision,
        Reg30Materiality,
        Reg30Output,
    )
    stub = StubClassifier(lambda inp: Reg30Output(decision=Reg30Decision.KEEP, category=Reg30Category.OTHER,
                                                  materiality=Reg30Materiality.LOW, reason="weak", confidence=0.2))
    out = classify_record(rec(), {}, stub)
    assert out.decision.value == "REVIEW"


def test_tier1_resignation_and_credit_rating_go_to_gemma():
    assert decide(rec(title="Resignation of Director/KMP/SMP"), U, IDX, CFG).bucket == GEMMA
    assert decide(rec(title="Credit Rating"), U, IDX, CFG).bucket == GEMMA
