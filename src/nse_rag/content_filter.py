"""F10.3 content filtering: extraction, deterministic rules, Gemma windows.

Fail closed everywhere: extraction failure, weak evidence, malformed model
output or model error -> REVIEW. Deterministic DROP needs positive noise
evidence. Deterministic KEEP lane (A002=b): all checks must pass.
"""

from __future__ import annotations

import hashlib
import html as html_mod
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse

import pymupdf

KEEP = "content_keep"
DROP = "content_drop"
REVIEW = "content_review"
EXCLUDED_DUP = "excluded_dup"

CHROME_PHRASES = (
    "skip to main content", "accept all cookies", "cookie settings",
    "sign in to continue", "login / register", "subscribe to continue",
    "enable javascript", "browser not supported", "access denied",
    "verify you are human", "are you a robot", "captcha",
)
SUBSTANCE_WORDS = (
    "rating", "outlook", "affirms", "upgrades", "downgrades", "revises",
    "total income", "profit", "revenue", "order", "circular", "results",
    "issuer", "instrument", "stable", "negative", "positive",
)
MONEY_RE = re.compile(r"(₹|rs\.?|inr|crore|lakh|million|\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\b|\b\d+\.\d{2}\b)", re.IGNORECASE)
RATING_VERB_RE = re.compile(r"\b(affirm|upgrade|downgrade|revise|assign|withdraw|reaffirm)", re.IGNORECASE)
JUNK_SIGNATURES = ("share certificate", "loss of share", "advertisement", "public notice")
GENERIC_TOKENS = {"limited", "ltd", "private", "the", "and", "company", "india", "industries", "industry"}


@dataclass
class ExtractedText:
    text: str
    pages: int
    words: int
    error: str | None = None
    kind: str = "pdf"

    @property
    def empty(self) -> bool:
        return self.error is not None or self.words == 0


def extract_pdf(path: Path) -> ExtractedText:
    try:
        doc = pymupdf.open(path)
    except Exception:
        return ExtractedText("", 0, 0, error="extraction_failed", kind="pdf")
    try:
        pages = len(doc)
        text = "\n".join(page.get_text() for page in doc)
    except Exception:
        return ExtractedText("", pages if 'pages' in dir() else 0, 0, error="extraction_failed", kind="pdf")
    finally:
        doc.close()
    words = len(text.split())
    err = "image_only" if words == 0 and pages > 0 else None
    if words == 0 and pages == 0:
        err = "extraction_failed"
    return ExtractedText(text, pages, words, error=err, kind="pdf")


def html_to_text(raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace")
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return " ".join(html_mod.unescape(text).split())


def extract_html(path: Path) -> ExtractedText:
    try:
        text = html_to_text(Path(path).read_bytes())
    except Exception:
        return ExtractedText("", 1, 0, error="extraction_failed", kind="html")
    return ExtractedText(text, 1, len(text.split()), kind="html")


def extract(path: Path, kind: str) -> ExtractedText:
    return extract_html(path) if kind == "html" else extract_pdf(path)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", (text or "").casefold()).strip()


def _name_in_text(name: str | None, text_lower: str) -> bool:
    tokens = [t for t in _norm(name or "").split() if t not in GENERIC_TOKENS and len(t) >= 3]
    if not tokens:
        return False
    return all(t in text_lower for t in tokens[:3])


def _title_keywords_in_text(title: str | None, text_lower: str) -> bool:
    tokens = [t for t in _norm(title or "").split() if len(t) >= 4 and t not in GENERIC_TOKENS]
    if not tokens:
        return False
    hits = sum(1 for t in tokens[:8] if t in text_lower)
    return hits >= max(2, min(4, len(tokens[:8]) // 2))


def _chrome_hits(text_lower: str) -> int:
    return sum(1 for p in CHROME_PHRASES if p in text_lower)


def _has_substance(text_lower: str) -> bool:
    return any(w in text_lower for w in SUBSTANCE_WORDS)


def _repeated_line_ratio(text: str) -> float:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) < 5:
        return 0.0
    counts: dict[str, int] = {}
    for ln in lines:
        counts[ln] = counts.get(ln, 0) + 1
    return max(counts.values()) / len(lines)


def crisil_core_present(text: str, company_name: str | None) -> bool:
    low = text.casefold()
    return ("rating" in low and ("outlook" in low or "instrument" in low)
            and ("stable" in low or "negative" in low or "positive" in low or "crisil" in low)
            and _name_in_text(company_name, low))


@dataclass
class RuleOutcome:
    lane: str  # keep_lane | drop | review | gemma
    reason: str
    checks: dict = field(default_factory=dict)


def deterministic_rules(*, tier: str | None, doc_type: str, title: str | None,
                        company_name: str | None, source_url: str | None,
                        kind: str, ext: ExtractedText,
                        keep_lane_enabled: bool = True) -> RuleOutcome:
    text = ext.text
    low = text.casefold()
    host = (urlparse(source_url or "").hostname or "").casefold()
    checks: dict[str, object] = {"words": ext.words, "pages": ext.pages, "kind": kind, "host": host}

    if ext.error:
        return RuleOutcome("review", ext.error, checks)
    if ext.words < 20:
        return RuleOutcome("review", "near_zero_text", checks)

    # Positive noise evidence -> DROP.
    if _chrome_hits(low) >= 3 and not _has_substance(low):
        return RuleOutcome("drop", "boilerplate_chrome_only", {**checks, "chrome_hits": _chrome_hits(low)})
    if kind == "html" and ext.words < 300 and ("accept cookies" in low or "sign in to continue" in low or "verify you are human" in low):
        return RuleOutcome("drop", "login_cookie_wall", checks)
    if _repeated_line_ratio(text) > 0.35 and ext.words > 100:
        return RuleOutcome("drop", "repeated_boilerplate_only", checks)

    # SEBI thin landing HTML: REVIEW unless chrome proven (above).
    if host.endswith("sebi.gov.in") and kind == "html" and ext.words < 300:
        return RuleOutcome("review", "sebi_thin_landing", checks)

    if not keep_lane_enabled:
        return RuleOutcome("gemma", "keep_lane_disabled", checks)

    # --- A002 KEEP lane: every check must pass. ---
    if kind == "pdf" and doc_type == "financial_result":
        c = {
            "words_gt_2000": ext.words > 2000,
            "company_in_text": _name_in_text(company_name, low),
            "money_numbers": bool(MONEY_RE.search(text)),
            "result_words": ("total income" in low or "profit" in low),
            "no_junk_signature": not any(s in low for s in JUNK_SIGNATURES),
        }
        if all(c.values()):
            return RuleOutcome("keep_lane", "det_keep_financial_result", {**checks, **c})
        return RuleOutcome("gemma", "keep_lane_failed:" + ",".join(k for k, v in c.items() if not v), {**checks, **c})

    if kind == "html" and "indiaratings" in host:
        c = {
            "words_gt_1000": ext.words > 1000,
            "issuer_in_text": _name_in_text(company_name, low),
            "rating_verb": bool(RATING_VERB_RE.search(text)),
            "analyst_or_disclaimer": ("analyst" in low or "disclaimer" in low),
        }
        if all(c.values()):
            return RuleOutcome("keep_lane", "det_keep_indra_html", {**checks, **c})
        return RuleOutcome("gemma", "keep_lane_failed:" + ",".join(k for k, v in c.items() if not v), {**checks, **c})

    if kind == "pdf" and doc_type in ("credit_rating", "sebi_order", "sebi_circular"):
        c = {
            "words_gt_500": ext.words > 500,
            "title_keywords": _title_keywords_in_text(title, low),
            "company_ok": (not company_name) or _name_in_text(company_name, low),
            "rating_circular_words": ("rating" in low or "circular" in low or "order" in low),
        }
        if all(c.values()):
            return RuleOutcome("keep_lane", "det_keep_care_sebi_pdf", {**checks, **c})
        return RuleOutcome("gemma", "keep_lane_failed:" + ",".join(k for k, v in c.items() if not v), {**checks, **c})

    return RuleOutcome("gemma", "no_keep_lane_for_kind", checks)


def make_windows(text: str, max_chars: int = 6000, max_windows: int = 3) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    half = max_chars // 2
    wins = [text[:max_chars], text[len(text) // 2 - half: len(text) // 2 + half], text[-max_chars:]]
    return wins[:max_windows]


class ContentModel(Protocol):
    def infer(self, system: str, prompt: str) -> str: ...


class StubContentModel:
    def __init__(self, response: str = '{"decision":"KEEP","reason":"stub","confidence":0.9}'):
        self.response = response
        self.calls: list[str] = []

    def infer(self, system: str, prompt: str) -> str:
        self.calls.append(prompt)
        return self.response


class PailContentModel:
    def __init__(self, pail=None, model: str | None = None):
        if pail is None:
            from nse_rag.reg30_classifier import PailReg30Classifier
            pail = PailReg30Classifier(model=model)
        self._pail = pail
        self.model_name = model or getattr(pail, "model_name", "gemma-4-e4b-it-ud-q4_k_xl")

    def infer(self, system: str, prompt: str) -> str:
        return self._pail.call_tool("llm_infer", {
            "model": self.model_name, "system": system, "prompt": prompt,
            "temperature": 0.0, "max_tokens": 512, "thinking": "off",
        })


SYSTEM_PROMPT = (
    "You judge whether a downloaded financial document's TEXT is substantive "
    "and worth keeping for later chunking. Reply with ONLY one JSON object: "
    '{"decision":"KEEP|DROP|REVIEW","reason":"short reason","confidence":0.0-1.0}. '
    "KEEP only if the text is a real document about the named company/topic. "
    "DROP only for clear noise: boilerplate, menus, ads, empty templates, login walls. "
    "REVIEW if unsure, incomplete, or evidence is weak. Fail closed: unsure means REVIEW."
)


def build_prompt(*, tier, doc_type, title, company_name, kind, host, window_text, window_index, window_count) -> str:
    extra = ""
    if "crisil" in (host or ""):
        extra = ("NOTE: this is a CRISIL company factsheet. Expected shape is a rating "
                 "table (instrument, rating, outlook, amount) plus a one-line rationale "
                 "heading - there is NO long rationale body. Thinness alone is NOT a reason to DROP.\n")
    return (
        f"Tier: {tier or 'tier1'}\nDocument type: {doc_type}\nTitle: {title or ''}\n"
        f"Company: {company_name or ''}\nKind: {kind} (source host: {host or ''})\n"
        f"Text window {window_index + 1} of {window_count}:\n---\n{window_text}\n---\n{extra}"
        "Decide KEEP / DROP / REVIEW for this window's text."
    )


def parse_window_output(raw: str) -> dict:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.startswith("json"):
            text = text[4:].strip()
    start, end = text.find("{"), text.rfind("}")
    obj = json.loads(text[start:end + 1]) if start != -1 and end > start else json.loads(text)
    decision = str(obj.get("decision", "")).upper()
    if decision not in ("KEEP", "DROP", "REVIEW"):
        # model may reply bare KEEP/DROP/REVIEW words
        raise ValueError("invalid_decision")
    conf = obj.get("confidence")
    if conf is not None and not (isinstance(conf, (int, float)) and 0.0 <= float(conf) <= 1.0):
        raise ValueError("invalid_confidence")
    return {"decision": decision, "reason": str(obj.get("reason", ""))[:300], "confidence": conf}


def aggregate(window_decisions: list[str]) -> str:
    if not window_decisions or any(d == "REVIEW" for d in window_decisions):
        return "REVIEW"
    if all(d == "KEEP" for d in window_decisions):
        return "KEEP"
    if all(d == "DROP" for d in window_decisions):
        return "DROP"
    return "REVIEW"


@dataclass
class GemmaOutcome:
    decision: str
    reason: str
    windows: list
    latency_s: float
    model: str
    error: str | None = None


def classify_with_gemma(model: ContentModel, *, tier, doc_type, title, company_name,
                        source_url, kind, text, model_name: str = "gemma-4-e4b-it-ud-q4_k_xl") -> GemmaOutcome:
    host = (urlparse(source_url or "").hostname or "").casefold()
    wins = make_windows(text)
    results, errors = [], []
    t0 = time.monotonic()
    for i, w in enumerate(wins):
        prompt = build_prompt(tier=tier, doc_type=doc_type, title=title, company_name=company_name,
                              kind=kind, host=host, window_text=w, window_index=i, window_count=len(wins))
        try:
            raw = model.infer(SYSTEM_PROMPT, prompt)
            results.append(parse_window_output(raw))
        except Exception as exc:
            errors.append(type(exc).__name__)
            results.append({"decision": "REVIEW", "reason": f"model_error_or_malformed:{type(exc).__name__}", "confidence": None})
    latency = time.monotonic() - t0
    decision = {"KEEP": KEEP, "DROP": DROP, "REVIEW": REVIEW}[aggregate([r["decision"] for r in results])]
    reason = "; ".join(r["reason"] for r in results if r["reason"])[:500] or decision
    return GemmaOutcome(decision, reason, results, round(latency, 3), model_name,
                        error=";".join(errors) or None)


def input_sha(text: str, title: str | None) -> str:
    return hashlib.sha256(((title or "") + "\n" + text[:20000]).encode("utf-8", "replace")).hexdigest()


def estimated_chunks(words: int) -> int:
    return (words + 699) // 700 if words else 0
