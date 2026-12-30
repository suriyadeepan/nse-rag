"""F09.4 Reg 30 materiality classifier (A016.1-A016.3).

Metadata-only: inputs come from the manifest row + stored ``raw_meta_json``
(never a PDF fetch). Runtime is the operator's local PAIL server via its MCP
``llm_infer`` tool (tutorial Step 4 pattern in
``~/repo/pail/docs/tutorial-llm-document-classification.md``), model
``gemma-4-e4b-it-ud-q4_k_xl`` by default. Every failure path - transport
error, malformed JSON, invalid enum/confidence, low confidence, thin
evidence - fails closed to REVIEW (R003), never DROP.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from nse_rag.manifest import Manifest
from nse_rag.schema import DocType, DocumentMetadata, IngestStatus
from nse_rag.triage import TriageConfig, map_doc_type

DEFAULT_PAIL_URL = "https://pail.tailed2f78.ts.net/mcp"
DEFAULT_PAIL_MODEL = "gemma-4-e4b-it-ud-q4_k_xl"
DEFAULT_CONFIDENCE_THRESHOLD = 0.60
MAX_VOICE_SUMMARY_CHARS = 2000


class Reg30Decision(StrEnum):
    KEEP = "KEEP"
    DROP = "DROP"
    REVIEW = "REVIEW"


class Reg30Materiality(StrEnum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class Reg30Category(StrEnum):
    MATERIAL_ORDER_WIN = "material_order_win"
    MNA_DEAL = "mna_deal"
    LEADERSHIP_EXIT = "leadership_exit"
    CAPEX_COMMISSIONING = "capex_commissioning"
    CREDIT_RATING_ACTION = "credit_rating_action"
    REGULATORY_ENFORCEMENT = "regulatory_enforcement"
    ROUTINE_ADMIN = "routine_admin"
    TRADING_WINDOW = "trading_window"
    NEWSPAPER_ADVERTISEMENT = "newspaper_advertisement"
    ESOP_ROUTINE = "esop_routine"
    COMPLIANCE_CERTIFICATE = "compliance_certificate"
    BALLOT_OR_MEETING = "ballot_or_meeting"
    ROUTINE_APPOINTMENT = "routine_appointment"
    GENERIC_PRESS_RELEASE = "generic_press_release"
    OTHER = "other"
    UNCERTAIN = "uncertain"


class Reg30Output(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Reg30Decision
    category: Reg30Category
    materiality: Reg30Materiality
    reason: str = Field(min_length=1, max_length=500)
    confidence: float = Field(ge=0.0, le=1.0)


@dataclass(frozen=True)
class ClassifierInput:
    doc_id: str
    title: str
    category: str | None
    description: str | None
    voice_summary: str | None
    symbol: str | None
    company_name: str | None
    filing_date: str | None
    evidence_fields: tuple[str, ...]
    input_sha256: str
    sufficient: bool
    tier: str | None = None
    doc_type: str | None = None


def _clean(value: Any) -> str | None:
    text = " ".join(str(value).split()).strip() if value is not None else ""
    return text or None


def build_classifier_input(rec: DocumentMetadata, raw_meta: dict) -> ClassifierInput:
    """Build the metadata-only prompt input (R002) + provenance hash (R005)."""
    fields: dict[str, str | None] = {}
    fields["title"] = rec.title
    fields["category"] = _clean(rec.category) or _clean(raw_meta.get("attchmntText"))
    desc = _clean(raw_meta.get("desc"))
    fields["description"] = desc if desc and desc != fields["title"] else None
    voice = _clean(raw_meta.get("voiceSummary"))
    fields["voice_summary"] = voice[:MAX_VOICE_SUMMARY_CHARS] if voice else None
    fields["symbol"] = rec.symbol or _clean(raw_meta.get("symbol"))
    fields["company_name"] = rec.company_name or _clean(raw_meta.get("sm_name"))
    fields["filing_date"] = rec.filing_date.isoformat() if rec.filing_date else None
    evidence = tuple(sorted(name for name, value in fields.items() if value))
    canonical = json.dumps(
        {name: fields[name] for name in evidence}, sort_keys=True, ensure_ascii=False
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    # Thin-evidence rule: a bare short title with no category/description text
    # cannot support a materiality call -> REVIEW without a model call (R002).
    sufficient = bool(
        fields["category"] or fields["voice_summary"] or len(rec.title.strip()) >= 10
    )
    return ClassifierInput(
        tier=rec.tier or "tier1",
        doc_type=rec.doc_type.value,
        doc_id=rec.doc_id,
        title=fields["title"],
        category=fields["category"],
        description=fields["description"],
        voice_summary=fields["voice_summary"],
        symbol=fields["symbol"],
        company_name=fields["company_name"],
        filing_date=fields["filing_date"],
        evidence_fields=evidence,
        input_sha256=digest,
        sufficient=sufficient,
    )


SYSTEM_PROMPT = (
    "You classify NSE Regulation 30 announcements by investor materiality. "
    "KEEP only financially significant events: major order wins/contracts with "
    "a stated value, mergers/acquisitions/demergers/slump sales with an "
    "external counterparty, resignations of CEO, CFO, MD or the statutory "
    "auditor ONLY, major capex or plant commissioning, credit-rating "
    "UPGRADES or DOWNGRADES (not reaffirmations or first assignments), "
    "material regulatory or forensic orders with a quantified large impact, "
    "buybacks, bonus issues, dividend declarations, preferential/rights "
    "issues, and acquisitions/disposals of named businesses or stakes. "
    "DROP everything else, including: resignations, retirements or "
    "appointments of any other director, KMP, SMP, company secretary or "
    "auditor-type person; routine tax/GST orders, penalties or demands "
    "without a stated large amount; rumour clarifications that deny the "
    "rumour; price/volume movement clarifications; reaffirmed or newly "
    "assigned credit ratings with no change; trading-window closures; "
    "newspaper ads; ESOP grants/schemes; Regulation 74(5) certificates; "
    "postal ballots and meeting notices/proceedings; schedule-only meeting "
    "intimations; generic press releases and product launches; internal or "
    "intra-group transactions (incorporating subsidiaries, investing in or "
    "transfers within wholly owned subsidiaries); routine allotments of "
    "CPs/NCDs and treasury issuance/redemption; office/address changes; "
    "share-certificate loss notices; corrigenda; and boilerplate updates. "
    "Choose REVIEW when the text is generic or truncated, no specific event "
    "or amount is named, or materiality genuinely cannot be established - "
    "do not guess KEEP from a generic title like 'General Updates', "
    "'Outcome of Board Meeting' or 'Resignation of Director/KMP/SMP' when "
    "the text does not say who/what or how much. Never invent facts not in "
    "the text. Reply with JSON only: "
    '{"decision": "KEEP|DROP|REVIEW", "category": "<snake_case category>", '
    '"materiality": "HIGH|MEDIUM|LOW", "reason": "<short evidence-based reason>", '
    '"confidence": 0.0-1.0}. Categories: material_order_win, mna_deal, '
    "leadership_exit, capex_commissioning, credit_rating_action, "
    "regulatory_enforcement, routine_admin, trading_window, "
    "newspaper_advertisement, esop_routine, compliance_certificate, "
    "ballot_or_meeting, routine_appointment, generic_press_release, other, "
    "uncertain."
)


TIER2_SYSTEM_PROMPT = (
    "You classify credit-rating rationale metadata by investor materiality. "
    "KEEP only real rating actions on a named issuer (upgrade, downgrade, "
    "revision, assignment with a stated rating). DROP issuer-not-cooperating "
    "boilerplate and pure admin notices. Choose REVIEW when the title is "
    "generic, truncated, or names no issuer/event. Never invent facts. "
    'Reply with JSON only: {"decision": "KEEP|DROP|REVIEW", '
    '"category": "<snake_case category>", "materiality": "HIGH|MEDIUM|LOW", '
    '"reason": "<short evidence-based reason>", "confidence": 0.0-1.0}. '
    "Categories: material_order_win, mna_deal, leadership_exit, "
    "capex_commissioning, credit_rating_action, regulatory_enforcement, "
    "routine_admin, trading_window, newspaper_advertisement, esop_routine, "
    "compliance_certificate, ballot_or_meeting, routine_appointment, "
    "generic_press_release, other, uncertain."
)
TIER3_SYSTEM_PROMPT = (
    "You classify SEBI/exchange Tier 3 document metadata by investor "
    "materiality. KEEP enforcement orders, circulars, buybacks and offer "
    "documents that name a party/issuer and a concrete action. DROP pure "
    "admin/listing notices with no action. Choose REVIEW when the title is "
    "generic or the action cannot be established from metadata alone. "
    "Never invent facts. "
    'Reply with JSON only: {"decision": "KEEP|DROP|REVIEW", '
    '"category": "<snake_case category>", "materiality": "HIGH|MEDIUM|LOW", '
    '"reason": "<short evidence-based reason>", "confidence": 0.0-1.0}. '
    "Categories: material_order_win, mna_deal, leadership_exit, "
    "capex_commissioning, credit_rating_action, regulatory_enforcement, "
    "routine_admin, trading_window, newspaper_advertisement, esop_routine, "
    "compliance_certificate, ballot_or_meeting, routine_appointment, "
    "generic_press_release, other, uncertain."
)


def build_prompt(inp: ClassifierInput) -> str:
    heading = "Classify this Regulation 30 announcement."
    if inp.tier == "tier2":
        heading = "Classify this Tier 2 credit-rating document."
    elif inp.tier == "tier3":
        heading = "Classify this Tier 3 SEBI/exchange document."
    lines = [
        heading,
        "",
        "<<<ANNOUNCEMENT>>>",
        "company: " + (inp.company_name or "unknown"),
        "symbol: " + (inp.symbol or "unknown"),
        "filing_date: " + (inp.filing_date or "unknown"),
        "title: " + inp.title,
    ]
    if inp.tier:
        lines.append("tier: " + inp.tier)
    if inp.doc_type:
        lines.append("doc_type: " + inp.doc_type)
    if inp.category:
        lines.append("category: " + inp.category)
    if inp.description:
        lines.append("description: " + inp.description)
    if inp.voice_summary:
        lines.append("summary: " + inp.voice_summary)
    lines.append("<<<END>>>")
    return "\n".join(lines)


class Reg30Classifier(Protocol):
    model_name: str

    def classify(self, inp: ClassifierInput) -> Reg30Output: ...


class StubClassifier:
    """Deterministic test double: callable maps ClassifierInput -> Reg30Output."""

    model_name = "stub"

    def __init__(self, fn: Callable[[ClassifierInput], Reg30Output]):
        self._fn = fn

    def classify(self, inp: ClassifierInput) -> Reg30Output:
        return self._fn(inp)


def _resolve_api_key(explicit: str | None) -> str:
    if explicit:
        return explicit
    env_key = os.environ.get("PAIL_API_KEY", "").strip()
    if env_key:
        return env_key
    key_file = Path(
        os.environ.get("PAIL_API_KEY_FILE") or (Path.home() / ".pail_api_key")
    )
    try:
        return key_file.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def unwrap_mcp_text(body_text: str) -> str:
    """Tutorial F02.1+ unwrap: parse ONLY the structured content field."""
    payload: Any = None
    for line in body_text.splitlines():
        if line.startswith("data:"):
            payload = json.loads(line[5:])
            break
    if payload is None:
        payload = json.loads(body_text)
    text = payload["result"]["content"][0]["text"]
    try:
        outer = json.loads(text)
    except json.JSONDecodeError, TypeError:
        return text
    if isinstance(outer, dict):
        if "choices" in outer:  # pre-F02.1 compat shim
            return outer["choices"][0]["message"].get("content") or ""
        if "content" in outer:  # F02.1+ llm_infer structured fields
            return outer.get("content") or ""
    return text  # other tools (e.g. model_list): plain text passthrough


class PailReg30Classifier:
    """PAIL MCP ``llm_infer`` client (tutorial Step 4 pattern, via httpx)."""

    def __init__(
        self,
        url: str | None = None,
        *,
        model: str | None = None,
        api_key: str | None = None,
        timeout: float | None = None,
        max_tokens: int = 512,
        client: httpx.Client | None = None,
        retry_sleep_s: float = 3.0,
    ) -> None:
        self.url = url or os.environ.get("REG30_PAIL_URL") or DEFAULT_PAIL_URL
        self.model_name = (
            model or os.environ.get("REG30_PAIL_MODEL") or DEFAULT_PAIL_MODEL
        )
        self._api_key = _resolve_api_key(api_key)
        env_timeout = os.environ.get("REG30_PAIL_TIMEOUT_S")
        self.timeout = timeout if timeout is not None else float(env_timeout or 300.0)
        self.max_tokens = max_tokens
        self._client = client
        self._retry_sleep_s = retry_sleep_s

    def _post(self, payload: dict) -> httpx.Response:
        headers = {
            "Authorization": "Bearer " + self._api_key,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._client is not None:
            return self._client.post(self.url, json=payload, headers=headers)
        # trust_env=False: macOS system proxy (127.0.0.1:8000) drops Tailscale
        # hosts; PAIL must connect direct (verified 2026-12-31).
        with httpx.Client(timeout=self.timeout, trust_env=False) as client:
            return client.post(self.url, json=payload, headers=headers)

    def call_tool(self, name: str, arguments: dict) -> str:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        last_error: Exception | None = None
        for attempt in range(2):  # tutorial: retry once (~5% dropped connections)
            try:
                response = self._post(payload)
                response.raise_for_status()
                return unwrap_mcp_text(response.text)
            except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
                last_error = exc
                if attempt == 0:
                    time.sleep(self._retry_sleep_s)
        raise RuntimeError("pail_call_failed") from last_error

    def list_models(self) -> str:
        return self.call_tool("model_list", {})

    def classify(self, inp: ClassifierInput) -> Reg30Output:
        content = self.call_tool(
            "llm_infer",
            {
                "model": self.model_name,
                "system": TIER2_SYSTEM_PROMPT if inp.tier == "tier2" else (TIER3_SYSTEM_PROMPT if inp.tier == "tier3" else SYSTEM_PROMPT),
                "prompt": build_prompt(inp),
                "temperature": 0.0,
                "max_tokens": self.max_tokens,
                "thinking": "off",
            },
        )
        return parse_output(content)


def parse_output(content: str) -> Reg30Output:
    """Strict schema validation (R003) with fence/substring-tolerant extraction.

    Extraction tolerates markdown fences or leading prose around the JSON
    object (observed live on PAIL, F09.4 smoke); the extracted object itself
    is still validated strictly (unknown keys/enums/confidence rejected).
    """
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.startswith("json"):
            text = text[4:].strip()
    candidates = [text]
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    last_error: Exception | None = None
    for candidate in candidates:
        try:
            return Reg30Output.model_validate(json.loads(candidate))
        except (json.JSONDecodeError, ValidationError) as exc:
            last_error = exc
    raise ValueError("invalid_model_output") from last_error


@dataclass(frozen=True)
class ClassificationOutcome:
    decision: Reg30Decision
    category: Reg30Category
    materiality: Reg30Materiality
    reason: str
    confidence: float | None
    model: str
    input_sha256: str
    evidence_fields: str


def classify_record(
    rec: DocumentMetadata,
    raw_meta: dict,
    classifier: Reg30Classifier,
    *,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> ClassificationOutcome:
    """One record -> auditable outcome; every failure fails closed to REVIEW."""
    inp = build_classifier_input(rec, raw_meta)
    evidence = ",".join(inp.evidence_fields)
    base = {
        "materiality": Reg30Materiality.LOW,
        "confidence": None,
        "model": classifier.model_name,
        "input_sha256": inp.input_sha256,
        "evidence_fields": evidence,
    }
    if not inp.sufficient:
        return ClassificationOutcome(
            Reg30Decision.REVIEW,
            Reg30Category.UNCERTAIN,
            reason="insufficient_evidence",
            **base,
        )
    try:
        output = classifier.classify(inp)
    except Exception:  # noqa: BLE001 - fail closed to REVIEW on any classifier error (R003)
        return ClassificationOutcome(
            Reg30Decision.REVIEW,
            Reg30Category.UNCERTAIN,
            reason="classifier_unavailable_or_invalid",
            **base,
        )
    decision = output.decision
    reason = output.reason
    if (
        decision is not Reg30Decision.REVIEW
        and output.confidence < confidence_threshold
    ):
        decision = Reg30Decision.REVIEW
        reason = "low_confidence: " + output.reason
    return ClassificationOutcome(
        decision,
        output.category,
        output.materiality,
        reason=reason,
        confidence=output.confidence,
        model=classifier.model_name,
        input_sha256=inp.input_sha256,
        evidence_fields=evidence,
    )


GENERIC_REG30_TITLES = frozenset({
    "updates", "general updates", "outcome of board meeting", "press release",
    "shareholders meeting", "disclosure under sebi takeover regulations",
})


def is_ambiguous_reg30(rec: DocumentMetadata, config: TriageConfig | None = None) -> bool:
    """True if deterministic rules did not hard-keep this row (F09.6).

    Ambiguous = the row queued via the materiality gray area (no explicit
    doc_type mapping) or its title is a known generic bucket. Explicitly
    mapped rows (e.g. a certificates-of-analysis category hit) are hard
    KEEPs and are never sent to PAIL under ambiguous-only selection.
    """
    title = " ".join((rec.title or "").casefold().split())
    if title in GENERIC_REG30_TITLES:
        return True
    if config is None:
        return True
    return map_doc_type(rec.category, rec.title, config) is None


def run_classification(
    manifest: Manifest,
    classifier: Reg30Classifier,
    *,
    limit: int | None = None,
    force: bool = False,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    ambiguous_only: bool = False,
    triage_config: TriageConfig | None = None,
    stats: dict | None = None,
    doc_ids: set[str] | None = None,
) -> dict[str, int]:
    """Classify queued reg30_event rows only (R001); idempotent/resumable.

    ambiguous_only (F09.6): skip deterministically hard-kept rows so only
    ambiguous Reg 30 metadata reaches PAIL. stats, if given, collects
    latency_ms_total/max and error counts without changing count keys.
    """
    counts: dict[str, int] = {}
    processed = 0
    for rec in manifest.records_by_status(IngestStatus.QUEUED_DOWNLOAD):
        if doc_ids is not None and rec.doc_id not in doc_ids:
            continue
        if rec.doc_type is not DocType.REG30_EVENT:
            continue
        if ambiguous_only and not is_ambiguous_reg30(rec, triage_config):
            counts["skipped_hard_keep"] = counts.get("skipped_hard_keep", 0) + 1
            continue
        raw_meta = manifest.raw_meta(rec.doc_id)
        inp = build_classifier_input(rec, raw_meta)
        latest = manifest.latest_classification(rec.doc_id)
        if (
            not force
            and latest is not None
            and latest["model"] == classifier.model_name
            and latest["input_sha256"] == inp.input_sha256
        ):
            counts["skipped_already_classified"] = (
                counts.get("skipped_already_classified", 0) + 1
            )
            continue
        started = time.perf_counter()
        outcome = classify_record(
            rec, raw_meta, classifier, confidence_threshold=confidence_threshold
        )
        if stats is not None:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            stats["latency_ms_total"] = stats.get("latency_ms_total", 0.0) + elapsed_ms
            stats["latency_ms_max"] = max(stats.get("latency_ms_max", 0.0), elapsed_ms)
            if outcome.reason.startswith("classifier_unavailable"):
                stats["errors"] = stats.get("errors", 0) + 1
        manifest.record_classification(
            rec.doc_id,
            decision=outcome.decision.value,
            category=outcome.category.value,
            materiality=outcome.materiality.value,
            reason=outcome.reason,
            confidence=outcome.confidence,
            model=outcome.model,
            input_sha256=outcome.input_sha256,
            evidence_fields=outcome.evidence_fields,
        )
        if outcome.decision is Reg30Decision.KEEP:
            status, prefix = IngestStatus.QUEUED_DOWNLOAD, "reg30_keep"
        elif outcome.decision is Reg30Decision.DROP:
            status, prefix = IngestStatus.SKIPPED_NOISE, "reg30_drop"
        else:
            status, prefix = IngestStatus.NEEDS_REVIEW, "reg30_review"
        manifest.mark_status(
            rec.doc_id, status, filter_reason=prefix + ":" + outcome.category.value
        )
        counts[outcome.decision.value.lower()] = (
            counts.get(outcome.decision.value.lower(), 0) + 1
        )
        processed += 1
        if limit is not None and processed >= limit:
            break
    return counts


def apply_disposition(manifest: Manifest, doc_id: str, action: str) -> IngestStatus:
    """Operator disposition for a needs_review row (A016.1): promote|drop."""
    row = manifest.get(doc_id)
    if row is None:
        raise KeyError("unknown doc_id: " + doc_id)
    if row["status"] != IngestStatus.NEEDS_REVIEW.value:
        raise ValueError("doc is not needs_review: " + doc_id)
    if action == "promote":
        status, reason = IngestStatus.QUEUED_DOWNLOAD, "reg30_review_promoted"
    elif action == "drop":
        status, reason = IngestStatus.SKIPPED_NOISE, "reg30_review_dropped"
    else:
        raise ValueError("action must be promote|drop")
    manifest.mark_status(doc_id, status, filter_reason=reason)
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="nse_rag.reg30_classifier", description="F09.4 Reg 30 classifier (PAIL)"
    )
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--ambiguous-only", action="store_true", help="F09.6: send only ambiguous Reg 30 rows to PAIL")
    parser.add_argument(
        "--confidence-threshold", type=float, default=DEFAULT_CONFIDENCE_THRESHOLD
    )
    parser.add_argument("--list-models", action="store_true")
    parser.add_argument("--disposition", choices=("promote", "drop"), default=None)
    parser.add_argument("--doc-id", default=None)
    parser.add_argument("--doc-ids", type=Path, default=None, help="F09.7: file with one doc_id per line; classify only these")
    args = parser.parse_args(argv)
    classifier = PailReg30Classifier()
    if args.list_models:
        print(classifier.list_models())
        return 0
    with Manifest(args.manifest) as manifest:
        if args.disposition:
            if not args.doc_id:
                parser.error("--doc-id is required with --disposition")
            status = apply_disposition(manifest, args.doc_id, args.disposition)
            print("disposition:", args.doc_id, "->", status.value)
            return 0
        doc_ids = None
        if args.doc_ids:
            doc_ids = {ln.strip() for ln in args.doc_ids.read_text().splitlines() if ln.strip() and not ln.startswith('#')}
        stats: dict = {}
        counts = run_classification(
            manifest,
            classifier,
            limit=args.limit,
            force=args.force,
            confidence_threshold=args.confidence_threshold,
            ambiguous_only=args.ambiguous_only,
            triage_config=TriageConfig.from_file(Path("config/tier1_filters.json")) if args.ambiguous_only else None,
            stats=stats,
            doc_ids=doc_ids,
        )
        if stats:
            print("classification stats:", stats)
    print("reg30 classification counts:", counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
