"""F10.1 deterministic three-tier metadata filtering.

Pure metadata rules (no network, no PDFs). Every row leaves with a bucket:
KEEP, DROP, REVIEW, IDENTITY_REVIEW or GEMMA (ambiguous -> PAIL Gemma).
Unknown is never silently KEEP or DROP.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

from nse_rag.schema import DocType, DocumentMetadata, IngestStatus
from nse_rag.triage import TriageConfig
from nse_rag.universe import EquityUniverse, UniverseEntry

KEEP = "KEEP"
DROP = "DROP"
REVIEW = "REVIEW"
IDENTITY_REVIEW = "IDENTITY_REVIEW"
GEMMA = "GEMMA"

GENERIC_TITLES = frozenset({
    "updates", "general updates", "press release", "outcome of board meeting",
    "disclosure under sebi takeover regulations", "shareholders meeting",
    "intimation of shareholders meeting", "analysts/institutional investor meet/con. call updates",
})

ALLOWED_HOST_SUFFIXES = (
    "nseindia.in", "bseindia.com", "sebi.gov.in", "crisilratings.com",
    "careratings.com", "indiaratings.co.in", "icra.in",
)

_SUFFIX_TOKENS = {"limited", "ltd", "private", "pvt", "llp", "llp.", "inc", "corp", "corporation", "company", "co"}
_PUNCT_RE = re.compile(r"[^a-z0-9 ]+")


def norm_text(text: str | None) -> str:
    return " ".join((text or "").casefold().split()).strip()


def normalize_company_name(name: str | None) -> str:
    """'Foo Bar Private Limited' -> 'foo bar'. Limited/Ltd variants match."""
    text = norm_text(name).replace("&", " and ")
    text = _PUNCT_RE.sub(" ", text)
    tokens = [t for t in text.split() if t not in _SUFFIX_TOKENS]
    return " ".join(tokens).strip()


class CompanyIndex:
    """Normalized company_name -> universe entry. Ambiguous names fail closed."""

    def __init__(self, universe: EquityUniverse):
        self._by_name: dict[str, UniverseEntry | None] = {}
        for entry in universe.entries:
            key = normalize_company_name(entry.company_name)
            if not key:
                continue
            if key in self._by_name and self._by_name[key].isin != entry.isin:
                self._by_name[key] = None
            else:
                self._by_name[key] = entry

    def match(self, name: str | None) -> UniverseEntry | None:
        return self._by_name.get(normalize_company_name(name))


def extract_issuer(rec: DocumentMetadata) -> str | None:
    """Issuer/company name from company_name field, else title prefix."""
    if rec.company_name:
        return rec.company_name
    title = rec.title or ""
    if rec.doc_type is DocType.CREDIT_RATING and ":" in title:
        return title.split(":", 1)[0].strip() or None
    if rec.tier == "tier3" and " - " in title:
        return title.split(" - ", 1)[0].strip() or None
    if rec.tier == "tier3" and "-" in title:
        return title.split("-", 1)[0].strip() or None
    return None


@dataclass(frozen=True)
class FilterDecision:
    bucket: str
    status: IngestStatus
    reason: str
    isin: str | None = None
    symbol: str | None = None


def _needle_hit(text: str, needles) -> str | None:
    haystack = norm_text(text)
    for needle in needles:
        if norm_text(str(needle)) in haystack:
            return str(needle)
    return None


def url_verdict(rec: DocumentMetadata) -> FilterDecision | None:
    """None = URL ok. Blocks .zip, missing URL, and unknown hosts."""
    url = (rec.source_url or "").strip()
    if rec.url_kind == "zip" or url.lower().split("?")[0].endswith(".zip"):
        return FilterDecision(DROP, IngestStatus.SKIPPED_NOISE, "non_pdf_url")
    if not url:
        return FilterDecision(REVIEW, IngestStatus.NEEDS_REVIEW, "missing_url")
    host = (urlparse(url).netloc or "").casefold()
    if host and not any(host.endswith(s) for s in ALLOWED_HOST_SUFFIXES):
        return FilterDecision(REVIEW, IngestStatus.NEEDS_REVIEW, "invalid_host:" + host)
    return None


def offer_stage(rec: DocumentMetadata) -> str:
    """Tier 3 IPO stage: 'final' wins over 'draft' for the same issuer."""
    blob = norm_text(rec.title + " " + (rec.category or ""))
    if "addendum" in blob or "drhp" in blob or "udrhp" in blob or "draft" in blob:
        return "draft"
    if "rhp" in blob or "red herring" in blob or "prospectus" in blob or "final" in blob:
        return "final"
    return "unknown"


def supersession_pairs(records: list[DocumentMetadata]) -> dict[str, str]:
    """Map draft doc_id -> final doc_id when same issuer has both stages."""
    finals: dict[str, str] = {}
    drafts: dict[str, str] = {}
    for rec in records:
        if rec.doc_type is not DocType.IPO_OFFER_DOC:
            continue
        key = normalize_company_name(extract_issuer(rec) or rec.title)
        stage = offer_stage(rec)
        if stage == "final" and key not in finals:
            finals[key] = rec.doc_id
        elif stage == "draft":
            drafts.setdefault(key, rec.doc_id)
    return {draft_id: finals[key] for key, draft_id in drafts.items() if key in finals}


def decide(rec: DocumentMetadata, universe: EquityUniverse, index: CompanyIndex, config: TriageConfig) -> FilterDecision:
    tier = rec.tier or "tier1"
    bad_url = url_verdict(rec)
    if bad_url is not None:
        # A .zip drop is final; missing/bad host is a safe REVIEW (never KEEP).
        return bad_url
    title = rec.title or ""
    blob = title + " " + (rec.category or "")

    if tier == "tier2":
        return _decide_tier2(rec, universe, index, blob)
    if tier == "tier3":
        return _decide_tier3(rec, blob)
    return _decide_tier1(rec, universe, config, blob)


def _decide_tier1(rec, universe, config, blob) -> FilterDecision:
    resolved = universe.resolve_isin(isin=rec.isin, symbol=rec.symbol)
    if not resolved:
        return FilterDecision(DROP, IngestStatus.SKIPPED_NOISE, "missing_isin")
    if not universe.contains_isin(resolved):
        return FilterDecision(DROP, IngestStatus.SKIPPED_NOISE, "outside_universe", isin=resolved)
    hit = _needle_hit(blob, config.noise_categories)
    if hit:
        return FilterDecision(DROP, IngestStatus.SKIPPED_NOISE, "noise:" + hit, isin=resolved)
    if rec.doc_type in (DocType.TRANSCRIPT, DocType.FINANCIAL_RESULT):
        return FilterDecision(KEEP, IngestStatus.QUEUED_DOWNLOAD, "hard_keep:" + rec.doc_type.value, isin=resolved)
    if rec.doc_type is DocType.INVESTOR_PRESENTATION:
        if "presentation" in norm_text(rec.title):
            return FilterDecision(KEEP, IngestStatus.QUEUED_DOWNLOAD, "hard_keep:investor_presentation", isin=resolved)
        return FilterDecision(GEMMA, IngestStatus.QUEUED_DOWNLOAD, "ambiguous:investor_presentation_title", isin=resolved)
    # reg30_event / unknown: generic -> Gemma; material title -> KEEP; else Gemma.
    ntitle = norm_text(rec.title)
    material = _needle_hit(rec.title, config.materiality_keywords)
    is_generic = ntitle in GENERIC_TITLES or ("update" in ntitle and not material)
    if is_generic:
        return FilterDecision(GEMMA, IngestStatus.QUEUED_DOWNLOAD, "ambiguous:generic_title", isin=resolved)
    if material:
        # Resignation / credit-rating titles need Gemma: only top exits and
        # rating changes are material (Reg 30 prompt), the rest are routine.
        leadership = ("chief executive", "chief financial", "managing director", "statutory auditor", " ceo", " cfo")
        if "resign" in ntitle and not any(w in ntitle for w in leadership):
            return FilterDecision(GEMMA, IngestStatus.QUEUED_DOWNLOAD, "ambiguous:resignation_title", isin=resolved)
        if "credit rating" in ntitle and "upgrad" not in ntitle and "downgrad" not in ntitle:
            return FilterDecision(GEMMA, IngestStatus.QUEUED_DOWNLOAD, "ambiguous:credit_rating_title", isin=resolved)
        return FilterDecision(KEEP, IngestStatus.QUEUED_DOWNLOAD, "hard_keep:material_title:" + material, isin=resolved)
    return FilterDecision(GEMMA, IngestStatus.QUEUED_DOWNLOAD, "ambiguous:unmapped_no_materiality", isin=resolved)


def _decide_tier2(rec, universe, index, blob) -> FilterDecision:
    if rec.doc_type is DocType.CREDIT_RATING and "issuer not cooperating" in norm_text(blob):
        return FilterDecision(DROP, IngestStatus.SKIPPED_NOISE, "inc_boilerplate")
    if rec.doc_type is DocType.ANNUAL_REPORT:
        return FilterDecision(KEEP, IngestStatus.QUEUED_DOWNLOAD, "hard_keep:annual_report")
    if rec.doc_type is not DocType.CREDIT_RATING:
        return FilterDecision(GEMMA, IngestStatus.QUEUED_DOWNLOAD, "ambiguous:tier2_type:" + rec.doc_type.value)
    # Credit rating: identity match first (ISIN/symbol, then improved name match).
    isin = universe.resolve_isin(isin=rec.isin, symbol=rec.symbol)
    entry = None
    if isin and universe.contains_isin(isin):
        entry = index.match(rec.company_name) or None
        return FilterDecision(KEEP, IngestStatus.QUEUED_DOWNLOAD, "tier2_identity_matched:isin", isin=isin, symbol=rec.symbol)
    entry = index.match(extract_issuer(rec))
    if entry is not None:
        return FilterDecision(KEEP, IngestStatus.QUEUED_DOWNLOAD, "tier2_identity_matched:name", isin=entry.isin, symbol=entry.symbol)
    # User rule 2026-12-29: unmatched issuer still goes to Gemma for a
    # relevance judgement. Reason keeps the identity_unresolved marker so
    # the audit can separate these from matched rows. Never DROP here.
    return FilterDecision(GEMMA, IngestStatus.QUEUED_DOWNLOAD, "ambiguous:identity_unresolved")


def _decide_tier3(rec, blob) -> FilterDecision:
    if rec.doc_type in (DocType.SEBI_ORDER, DocType.SEBI_CIRCULAR):
        return FilterDecision(KEEP, IngestStatus.QUEUED_DOWNLOAD, "hard_keep:" + rec.doc_type.value)
    if rec.doc_type is DocType.IPO_OFFER_DOC:
        stage = offer_stage(rec)
        if stage == "unknown":
            return FilterDecision(GEMMA, IngestStatus.QUEUED_DOWNLOAD, "ambiguous:tier3_offer_stage")
        return FilterDecision(KEEP, IngestStatus.QUEUED_DOWNLOAD, "tier3_offer:" + stage)
    if rec.doc_type is DocType.SPECIAL_SITUATION:
        if "buyback" in norm_text(blob):
            return FilterDecision(KEEP, IngestStatus.QUEUED_DOWNLOAD, "hard_keep:buyback")
        return FilterDecision(GEMMA, IngestStatus.QUEUED_DOWNLOAD, "ambiguous:tier3_special_situation")
    return FilterDecision(GEMMA, IngestStatus.QUEUED_DOWNLOAD, "ambiguous:tier3_unknown_type:" + rec.doc_type.value)
