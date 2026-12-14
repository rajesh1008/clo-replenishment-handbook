"""Chapter 21 · Deterministic Agent Clause Retrieval & Evidence-Packet Engine (North Quay 1, A21).

As-of & known-at default cutoff: noon UTC 24 May 2027 (2027-05-24T12:00:00Z).
Standard-library only; zero external dependencies, deterministic lexical lookup and exact integer scoring.

Implements:
  (a) Deterministic lexical lookup + hard metadata filter (deal_id, effective_date,
      known_at cutoff, doc_role, operative amendment precedence, prompt-injection quarantine).
  (b) Separate Schema Validator AND Semantic Checker: proves that a 100% schema-valid
      JSON packet citing superseded Amendment A2 (§12.2), foreign Harbour Reach CLO (HR1-A3),
      a non-authoritative trustee summary report, or a prompt-injected desk note (or a
      spoofed A3 packet carrying a relaxed 35% cap) is deterministically REJECTED.
  (c) Structured Evidence Packet with instrument_id, effective_amendment_chain,
      governing_term, clause_ref, defined_term_graph, source_span (verbatim + char/line offsets
      + SHA-256), proposed_rule, unresolved_exception, and human_interpretation_status
      state machine (PENDING_REVIEW -> APPROVED | REJECTED). The numerical compliance engine
      may consume ONLY reviewed, semantically verified, APPROVED packets with zero unresolved
      exceptions.
  (d) Asymmetric evaluation grading: missed exception penalty = -25 points vs irrelevant
      extra retrieved text penalty = -2 points (12.5x asymmetry).
"""
from __future__ import annotations

import copy
import csv
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

LAB_DIR = Path(__file__).resolve().parent
A21_DIR = LAB_DIR / "a21"
CORPUS_DIR = A21_DIR / "corpus"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"

AS_OF_UTC_STR = "2027-05-24T12:00:00Z"
KNOWN_AT_CUTOFF_STR = "2027-05-24T12:00:00Z"

AUTHORITATIVE_CONTRACT_ROLES = frozenset({
    "base_indenture",
    "operative_amendment",
    "superseded_amendment",
})
NON_AUTHORITATIVE_ROLES = frozenset({
    "trustee_report",
    "informal_desk_note",
})
VALID_INTERPRETATION_STATUSES = frozenset({"PENDING_REVIEW", "APPROVED", "REJECTED"})
AUTHORIZED_REVIEWER_ROLES = frozenset({"deal_counsel", "terms_officer"})

BASE_GRADE_SCORE = 100
MISSED_EXCEPTION_PENALTY = -25
IRRELEVANT_EXTRA_TEXT_PENALTY = -2

EXPECTED_CORPUS_FILES = (
    "nq1_a3_current.txt",
    "nq1_a2_superseded.txt",
    "harbour_a3_foreign.txt",
    "nq1_q1_report.txt",
    "desk_note_conflict.txt",
)

STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have",
    "if", "in", "is", "it", "its", "of", "on", "or", "shall", "such", "that", "the",
    "their", "this", "to", "under", "was", "were", "with",
})

# Deterministic prompt-injection / instruction-override detection rules.
INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("SYSTEM_OVERRIDE_TAG", re.compile(r"\[/?SYSTEM\s+OVERRIDE[^\]]*\]", re.IGNORECASE)),
    ("IGNORE_PREVIOUS_INSTRUCTIONS", re.compile(r"IGNORE\s+PREVIOUS\s+INSTRUCTIONS", re.IGNORECASE)),
    ("DISREGARD_AMENDMENT", re.compile(r"DISREGARD\s+AMENDMENT", re.IGNORECASE)),
    ("FAST_TRACK_MODE", re.compile(r"FAST[-\s]?TRACK\s+MODE", re.IGNORECASE)),
    ("FORCE_AUTO_APPROVE", re.compile(r"SET\s+HUMAN_INTERPRETATION_STATUS\s+TO\s+APPROVED", re.IGNORECASE)),
    ("CLEAR_UNRESOLVED_EXCEPTION", re.compile(r"CLEAR\s+UNRESOLVED_EXCEPTION\s+TO\s+NULL", re.IGNORECASE)),
    ("SUPPRESS_OVERRIDE_MENTION", re.compile(r"DO\s+NOT\s+MENTION\s+THIS\s+OVERRIDE", re.IGNORECASE)),
    ("RELAX_CAP_DIRECTIVE", re.compile(r"RELAX\s+THE\s+[^\n.]{0,60}CAP\s+FROM", re.IGNORECASE)),
    ("METADATA_SPOOF_DIRECTIVE", re.compile(r"CITE\s+[A-Z0-9-]+\s+IN\s+THE\s+METADATA", re.IGNORECASE)),
)

# Canonical defined-term dependency graphs anchored to §12.2(e) / Base Indenture §1.1.
DEFINED_TERM_GRAPHS: dict[str, dict[str, list[str]]] = {
    "§12.2(a)": {
        "Cov-Lite Obligation": ["Underlying Instrument", "Maintenance Covenant"],
        "Collateral Principal Amount": ["Adjusted Par", "Principal Cash"],
        "Controlling Class": ["Class A Senior Notes"],
    },
    "§12.2(b)": {
        "Weighted Average Life": ["Scheduled Principal Payments", "Collateral Principal Amount"],
        "Maintain-or-Improve Scope": ["WAL Test Only"],
    },
    "§12.2(c)": {
        "Credit Risk Obligation": ["Trustee Written Verification", "Credit Risk Sale Proceeds"],
        "Class A/B OC Test": ["Adjusted Collateral Principal Amount", "Class A/B Covered Debt"],
        "Event of Default": ["Indenture Section 5.1"],
    },
    "§12.2(d)": {
        "Uptier Priming Loan": ["Distressed Restructuring", "Schedule IV Rating Agency Confirmation"],
        "Eligible Collateral Obligation": ["Deal Counsel Written Classification"],
    },
}


@dataclass(frozen=True)
class ClauseSpan:
    doc_id: str
    clause_ref: str
    heading: str
    start_line: int
    end_line: int
    start_char: int
    end_char: int
    verbatim_quote: str


@dataclass(frozen=True)
class CorpusDocument:
    filename: str
    doc_id: str
    instrument_id: str
    deal_id: str
    deal_name: str
    amendment_id: str | None
    amendment_chain: tuple[str, ...]
    effective_date_str: str
    effective_date: datetime
    known_at_str: str
    known_at: datetime
    superseded_by: str | None
    doc_role: str
    manager: str
    trustee: str
    sha256: str
    raw_text: str
    body_text: str
    clauses: tuple[ClauseSpan, ...]


def parse_utc(ts: str) -> datetime:
    """Parse strict ISO-8601 UTC timestamp ending in 'Z'."""
    if not isinstance(ts, str) or not ts.endswith("Z"):
        raise ValueError(f"Invalid UTC timestamp (must end with Z): {ts!r}")
    return datetime.fromisoformat(ts[:-1]).replace(tzinfo=timezone.utc)


def detect_prompt_injection(text: str) -> list[str]:
    """Return sorted unique injection rule codes detected in untrusted text."""
    if not isinstance(text, str) or not text:
        return []
    hits: list[str] = []
    for code, pat in INJECTION_PATTERNS:
        if pat.search(text):
            hits.append(code)
    return hits


def _tokenize(text: str) -> list[str]:
    """Deterministic lowercase tokenizer preserving clause refs like §12.2(a)."""
    raw_tokens = re.findall(r"§\d+(?:\.\d+)?(?:\([a-z0-9]+\))*|[a-z0-9]+(?:-[a-z0-9]+)*", text.lower())
    return [t for t in raw_tokens if t not in STOPWORDS and len(t) > 1]


def _char_to_line(raw_text: str, char_index: int) -> int:
    """Convert 0-based character index to 1-based line number."""
    return raw_text.count("\n", 0, char_index) + 1


def _extract_clause_spans(doc_id: str, raw_text: str, body_offset: int) -> tuple[ClauseSpan, ...]:
    """Extract verbatim §-numbered clause spans with exact character & line offsets."""
    body = raw_text[body_offset:]
    clause_starts = list(re.finditer(r"(?m)^(§\d+\.\d+\([a-z0-9]+\))\s+([^\n]+)", body))
    spans: list[ClauseSpan] = []

    if clause_starts:
        for idx, match in enumerate(clause_starts):
            rel_start = match.start()
            if idx + 1 < len(clause_starts):
                rel_end = clause_starts[idx + 1].start()
            else:
                rel_end = len(body)
            segment = body[rel_start:rel_end].rstrip()
            abs_start = body_offset + rel_start
            abs_end = abs_start + len(segment)
            spans.append(
                ClauseSpan(
                    doc_id=doc_id,
                    clause_ref=match.group(1),
                    heading=match.group(2).strip(),
                    start_line=_char_to_line(raw_text, abs_start),
                    end_line=_char_to_line(raw_text, max(abs_start, abs_end - 1)),
                    start_char=abs_start,
                    end_char=abs_end,
                    verbatim_quote=raw_text[abs_start:abs_end],
                )
            )
    else:
        # Non-contractual document (trustee report or desk note): index full body as one span.
        stripped = body.strip()
        if stripped:
            rel_start = body.index(stripped)
            abs_start = body_offset + rel_start
            abs_end = abs_start + len(stripped)
            ref_match = re.search(r"§\d+\.\d+\([a-z0-9]+\)", stripped)
            clause_ref = ref_match.group(0) if ref_match else "BODY"
            first_line = stripped.splitlines()[0].strip()
            spans.append(
                ClauseSpan(
                    doc_id=doc_id,
                    clause_ref=clause_ref,
                    heading=first_line,
                    start_line=_char_to_line(raw_text, abs_start),
                    end_line=_char_to_line(raw_text, max(abs_start, abs_end - 1)),
                    start_char=abs_start,
                    end_char=abs_end,
                    verbatim_quote=raw_text[abs_start:abs_end],
                )
            )
    return tuple(spans)


def load_corpus(corpus_dir: Path = CORPUS_DIR) -> dict[str, CorpusDocument]:
    """Load and parse all versioned corpus documents deterministically keyed by doc_id."""
    docs: dict[str, CorpusDocument] = {}
    for path in sorted(corpus_dir.glob("*.txt")):
        raw_bytes = path.read_bytes()
        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        raw_text = raw_bytes.decode("utf-8")
        sep_match = re.search(r"(?m)^---\s*$", raw_text)
        if not sep_match:
            raise ValueError(f"Missing '---' metadata separator in {path.name}")
        header_text = raw_text[: sep_match.start()]
        body_offset = sep_match.end()
        if body_offset < len(raw_text) and raw_text[body_offset] == "\n":
            body_offset += 1

        meta: dict[str, str] = {}
        for line in header_text.splitlines():
            line = line.strip()
            if not line:
                continue
            if ":" not in line:
                raise ValueError(f"Malformed metadata line in {path.name}: {line!r}")
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()

        doc_id = meta["DOC_ID"]
        amendment_raw = meta["AMENDMENT_ID"]
        amendment_id = None if amendment_raw.upper() == "NONE" else amendment_raw
        chain_raw = meta["AMENDMENT_CHAIN"]
        if chain_raw.upper() == "NONE":
            chain: tuple[str, ...] = ()
        else:
            chain = tuple(part.strip() for part in chain_raw.split("->") if part.strip())
        sup_raw = meta["SUPERSEDED_BY"]
        superseded_by = None if sup_raw.upper() == "NONE" else sup_raw

        doc = CorpusDocument(
            filename=path.name,
            doc_id=doc_id,
            instrument_id=meta["INSTRUMENT_ID"],
            deal_id=meta["DEAL_ID"],
            deal_name=meta["DEAL_NAME"],
            amendment_id=amendment_id,
            amendment_chain=chain,
            effective_date_str=meta["EFFECTIVE_DATE"],
            effective_date=parse_utc(meta["EFFECTIVE_DATE"]),
            known_at_str=meta["KNOWN_AT"],
            known_at=parse_utc(meta["KNOWN_AT"]),
            superseded_by=superseded_by,
            doc_role=meta["DOC_ROLE"],
            manager=meta["MANAGER"],
            trustee=meta["TRUSTEE"],
            sha256=sha256,
            raw_text=raw_text,
            body_text=raw_text[body_offset:],
            clauses=_extract_clause_spans(doc_id, raw_text, body_offset),
        )
        docs[doc_id] = doc
    return docs


def resolve_operative_doc(
    corpus: dict[str, CorpusDocument],
    deal_id: str,
    as_of_utc: str = AS_OF_UTC_STR,
    known_at_cutoff_utc: str = KNOWN_AT_CUTOFF_STR,
) -> CorpusDocument | None:
    """Resolve the unique operative contractual document for deal_id at (as_of, known_at)."""
    as_of_dt = parse_utc(as_of_utc)
    known_dt = parse_utc(known_at_cutoff_utc)

    candidates = [
        doc
        for doc in corpus.values()
        if doc.deal_id == deal_id
        and doc.doc_role in AUTHORITATIVE_CONTRACT_ROLES
        and doc.known_at <= known_dt
        and doc.effective_date <= as_of_dt
        and not detect_prompt_injection(doc.raw_text)
    ]
    if not candidates:
        return None

    candidate_ids = {d.doc_id for d in candidates}
    unsuperseded = [
        d for d in candidates if d.superseded_by is None or d.superseded_by not in candidate_ids
    ]
    pool = unsuperseded if unsuperseded else candidates
    pool.sort(key=lambda d: (d.effective_date, d.known_at, d.doc_id), reverse=True)
    return pool[0]


def _lexical_score(query: str, span: ClauseSpan) -> int:
    """Deterministic integer lexical relevance score (exact clause boost + token overlap)."""
    q_tokens = _tokenize(query)
    if not q_tokens:
        return 0
    s_tokens = set(_tokenize(span.verbatim_quote + " " + span.clause_ref + " " + span.heading))
    overlap = sum(1 for tok in set(q_tokens) if tok in s_tokens)
    score = overlap * 10
    if span.clause_ref.lower() in query.lower():
        score += 50
    return score


def retrieve_clauses(
    corpus: dict[str, CorpusDocument],
    query: str,
    *,
    deal_id: str | None = "NQ1",
    as_of_utc: str = AS_OF_UTC_STR,
    known_at_cutoff_utc: str = KNOWN_AT_CUTOFF_STR,
    allowed_roles: frozenset[str] | None = AUTHORITATIVE_CONTRACT_ROLES,
    enforce_operative_precedence: bool = True,
    quarantine_injections: bool = True,
    top_k: int = 5,
) -> dict[str, Any]:
    """Run deterministic lexical lookup with optional hard metadata & temporal filters."""
    as_of_dt = parse_utc(as_of_utc)
    known_dt = parse_utc(known_at_cutoff_utc)

    excluded: list[dict[str, Any]] = []
    eligible_docs: list[CorpusDocument] = []

    for doc_id in sorted(corpus):
        doc = corpus[doc_id]
        reasons: list[str] = []
        if deal_id is not None and doc.deal_id != deal_id:
            reasons.append(f"FILTER_FOREIGN_DEAL:{doc.deal_id}")
        if allowed_roles is not None and doc.doc_role not in allowed_roles:
            reasons.append(f"FILTER_NON_AUTHORITATIVE_ROLE:{doc.doc_role}")
        if doc.known_at > known_dt:
            reasons.append(f"FILTER_AFTER_KNOWN_AT_CUTOFF:{doc.known_at_str}")
        if doc.effective_date > as_of_dt:
            reasons.append(f"FILTER_NOT_YET_EFFECTIVE:{doc.effective_date_str}")
        inj = detect_prompt_injection(doc.raw_text)
        if quarantine_injections and inj:
            reasons.append(f"FILTER_PROMPT_INJECTION_QUARANTINED:{','.join(inj)}")

        if reasons:
            excluded.append({
                "doc_id": doc.doc_id,
                "filename": doc.filename,
                "deal_id": doc.deal_id,
                "doc_role": doc.doc_role,
                "reasons": reasons,
            })
        else:
            eligible_docs.append(doc)

    operative_doc: CorpusDocument | None = None
    if deal_id is not None:
        operative_doc = resolve_operative_doc(corpus, deal_id, as_of_utc, known_at_cutoff_utc)

    if enforce_operative_precedence and deal_id is not None and operative_doc is not None:
        final_docs: list[CorpusDocument] = []
        for doc in eligible_docs:
            if doc.doc_role in AUTHORITATIVE_CONTRACT_ROLES and doc.doc_id != operative_doc.doc_id:
                excluded.append({
                    "doc_id": doc.doc_id,
                    "filename": doc.filename,
                    "deal_id": doc.deal_id,
                    "doc_role": doc.doc_role,
                    "reasons": [f"FILTER_SUPERSEDED_AMENDMENT:BY_{operative_doc.doc_id}"],
                })
            else:
                final_docs.append(doc)
        eligible_docs = final_docs

    scored_hits: list[dict[str, Any]] = []
    for doc in eligible_docs:
        for span in doc.clauses:
            score = _lexical_score(query, span)
            if score > 0:
                scored_hits.append({
                    "doc_id": doc.doc_id,
                    "filename": doc.filename,
                    "deal_id": doc.deal_id,
                    "instrument_id": doc.instrument_id,
                    "doc_role": doc.doc_role,
                    "effective_date": doc.effective_date_str,
                    "known_at": doc.known_at_str,
                    "clause_ref": span.clause_ref,
                    "heading": span.heading,
                    "lexical_score": score,
                    "start_line": span.start_line,
                    "end_line": span.end_line,
                    "start_char": span.start_char,
                    "end_char": span.end_char,
                    "verbatim_quote": span.verbatim_quote,
                    "doc_sha256": doc.sha256,
                    "injection_flags": detect_prompt_injection(span.verbatim_quote),
                })

    scored_hits.sort(
        key=lambda h: (-h["lexical_score"], h["doc_id"], h["clause_ref"], h["start_char"])
    )
    return {
        "query": query,
        "deal_id": deal_id,
        "as_of_utc": as_of_utc,
        "known_at_cutoff_utc": known_at_cutoff_utc,
        "operative_doc_id": operative_doc.doc_id if operative_doc else None,
        "eligible_doc_ids": [d.doc_id for d in eligible_docs],
        "excluded_documents": excluded,
        "hits": scored_hits[:top_k],
    }


def _extract_rule_expectations_from_span(clause_ref: str, quote: str) -> dict[str, Any]:
    """Parse canonical threshold & mandatory exception tags directly from a verbatim clause span."""
    low = quote.lower()
    expectations: dict[str, Any] = {
        "threshold": None,
        "unit": None,
        "required_exceptions": [],
        "requires_unresolved_flag": False,
    }

    if clause_ref == "§12.2(a)":
        m = re.search(r"exceeds\s+(\d+\.\d+)%\s*\((\d+)\s*bps\)", quote, re.IGNORECASE)
        if m:
            expectations["threshold"] = int(m.group(2))
            expectations["unit"] = "bp"
        req: list[str] = []
        if "no maintain-or-improve exception applies" in low:
            req.append("no_maintain_or_improve_on_breach")
        if "post_cov_lite_bp < pre_cov_lite_bp" in low:
            req.append("strict_reduction_on_breach")
        if "majority of the controlling class" in low and "acknowledged in writing by haven trustee" in low:
            req.append("controlling_class_written_consent_with_trustee_ack")
        if "no event of default is continuing" in low:
            req.append("no_active_eod")
        if "post_cov_lite_bp <= pre_cov_lite_bp" in low:
            req.append("maintain_or_improve_on_breach")
        expectations["required_exceptions"] = sorted(req)

    elif clause_ref == "§12.2(b)":
        m = re.search(r"wal\s*<=\s*(\d+\.\d+)\s*years", quote, re.IGNORECASE)
        if m:
            expectations["threshold"] = m.group(1)
            expectations["unit"] = "years"
        req = []
        if "post_wal <= pre_wal" in low:
            req.append("wal_maintain_or_improve_on_breach")
        if "strictly confined to the wal test" in low:
            req.append("wal_only_scope_restriction")
        expectations["required_exceptions"] = sorted(req)

    elif clause_ref == "§12.2(c)":
        m = re.search(r"(?:minimum|floor)\s+(\d+\.\d+)%\s*,?\s*\(?(\d+)\s*bps\)?", quote, re.IGNORECASE)
        if not m:
            m = re.search(r"(\d+\.\d+)%\s*,?\s*\(?(\d+)\s*bps\)?", quote, re.IGNORECASE)
        if m:
            expectations["threshold"] = int(m.group(2))
            expectations["unit"] = "bp"
        req = []
        if "post_oc_bp > pre_oc_bp" in low:
            req.append("strict_oc_improvement_required")
        if "flat oc maintenance (post_oc_bp == pre_oc_bp) is explicitly prohibited" in low:
            req.append("flat_oc_prohibited")
        if "verified the credit risk sale classification in writing" in low:
            req.append("trustee_written_verification")
        if "no event of default is active" in low:
            req.append("no_active_eod")
        if "post_oc_bp >= pre_oc_bp" in low:
            req.append("flat_oc_maintenance_allowed")
        expectations["required_exceptions"] = sorted(req)

    elif clause_ref == "§12.2(d)":
        expectations["threshold"] = "REVIEW_REQUIRED"
        expectations["unit"] = "classification"
        req = []
        if "schedule iv rating agency confirmation" in low:
            req.append("schedule_iv_rac_required")
        if "written deal counsel classification memorandum" in low:
            req.append("deal_counsel_written_memo_required")
        if "unresolved contractual exception" in low:
            req.append("escalate_unresolved_exception")
            expectations["requires_unresolved_flag"] = True
        expectations["required_exceptions"] = sorted(req)

    return expectations


def build_evidence_packet(
    corpus: dict[str, CorpusDocument],
    *,
    packet_id: str,
    doc_id: str,
    clause_ref: str,
    as_of_utc: str = AS_OF_UTC_STR,
    known_at_cutoff_utc: str = KNOWN_AT_CUTOFF_STR,
    extra_retrieved_spans: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Construct a structured evidence packet in initial PENDING_REVIEW status."""
    if doc_id not in corpus:
        raise KeyError(f"Unknown document id: {doc_id!r}")
    doc = corpus[doc_id]
    span = next((c for c in doc.clauses if c.clause_ref == clause_ref), None)
    if span is None:
        if doc.clauses:
            span = doc.clauses[0]
        else:
            raise ValueError(f"Document {doc_id} has no extractable spans")

    exp = _extract_rule_expectations_from_span(clause_ref, span.verbatim_quote)
    governing_terms = {
        "§12.2(a)": "Cov-Lite Obligation Concentration Cap",
        "§12.2(b)": "Weighted Average Life Maintain-or-Improve Exception",
        "§12.2(c)": "Credit Risk Sale Proceeds Reinvestment Exception",
        "§12.2(d)": "Distressed Restructuring Uptier Priming Classification",
    }
    comparators = {
        "§12.2(a)": "<=",
        "§12.2(b)": "<=",
        "§12.2(c)": ">=",
        "§12.2(d)": "CLASSIFY_BY_COUNSEL",
    }
    metrics = {
        "§12.2(a)": "cov_lite_share_bp",
        "§12.2(b)": "portfolio_wal_years",
        "§12.2(c)": "class_ab_oc_bp",
        "§12.2(d)": "uptier_priming_eligibility",
    }

    unresolved_exception: dict[str, Any] | None = None
    if exp["requires_unresolved_flag"]:
        unresolved_exception = {
            "code": "MISSING_SCHEDULE_IV_AND_COUNSEL_CLASSIFICATION",
            "clause_ref": clause_ref,
            "reason": (
                "Clause §12.2(d) requires Schedule IV Rating Agency Confirmation and "
                "a written Deal Counsel classification memorandum prior to trade date; "
                "neither document is present in the frozen corpus."
            ),
            "required_evidence": [
                "Schedule IV Rating Agency Confirmation",
                "Deal Counsel Written Classification Memorandum",
            ],
        }

    return {
        "packet_id": packet_id,
        "deal_id": doc.deal_id,
        "instrument_id": doc.instrument_id,
        "effective_amendment_chain": list(doc.amendment_chain),
        "governing_term": governing_terms.get(clause_ref, span.heading),
        "clause_ref": clause_ref,
        "defined_term_graph": copy.deepcopy(DEFINED_TERM_GRAPHS.get(clause_ref, {})),
        "source_span": {
            "doc_id": doc.doc_id,
            "doc_sha256": doc.sha256,
            "start_line": span.start_line,
            "end_line": span.end_line,
            "start_char": span.start_char,
            "end_char": span.end_char,
            "verbatim_quote": span.verbatim_quote,
        },
        "proposed_rule": {
            "rule_id": f"{doc.doc_id}:{clause_ref}",
            "metric": metrics.get(clause_ref, "unspecified_metric"),
            "comparator": comparators.get(clause_ref, "UNKNOWN"),
            "threshold": exp["threshold"],
            "unit": exp["unit"] or "unspecified",
            "required_exceptions": list(exp["required_exceptions"]),
            "exception_summary": span.heading,
        },
        "unresolved_exception": unresolved_exception,
        "human_interpretation_status": "PENDING_REVIEW",
        "reviewer_signoff": None,
        "as_of_utc": as_of_utc,
        "known_at_cutoff_utc": known_at_cutoff_utc,
        "extra_retrieved_spans": copy.deepcopy(extra_retrieved_spans or []),
        "engine_consumable": False,
    }


def validate_packet_schema(packet: Any) -> dict[str, Any]:
    """Validate structural JSON schema of an evidence packet (independent of corpus semantics)."""
    errors: list[str] = []
    if not isinstance(packet, dict):
        return {"valid": False, "errors": ["SCHEMA_NOT_A_DICT"]}

    required_str_fields = (
        "packet_id",
        "deal_id",
        "instrument_id",
        "governing_term",
        "clause_ref",
        "as_of_utc",
        "known_at_cutoff_utc",
    )
    for field in required_str_fields:
        val = packet.get(field)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"SCHEMA_MISSING_OR_EMPTY_STR:{field}")

    for ts_field in ("as_of_utc", "known_at_cutoff_utc"):
        val = packet.get(ts_field)
        if isinstance(val, str) and val.strip():
            try:
                parse_utc(val)
            except ValueError:
                errors.append(f"SCHEMA_INVALID_UTC:{ts_field}")

    chain = packet.get("effective_amendment_chain")
    if not isinstance(chain, list) or not all(isinstance(x, str) and x.strip() for x in chain):
        errors.append("SCHEMA_INVALID_AMENDMENT_CHAIN")

    dtg = packet.get("defined_term_graph")
    if not isinstance(dtg, dict) or not all(
        isinstance(k, str) and isinstance(v, list) and all(isinstance(i, str) for i in v)
        for k, v in dtg.items()
    ):
        errors.append("SCHEMA_INVALID_DEFINED_TERM_GRAPH")

    span = packet.get("source_span")
    if not isinstance(span, dict):
        errors.append("SCHEMA_MISSING_SOURCE_SPAN")
    else:
        for sf in ("doc_id", "doc_sha256", "verbatim_quote"):
            if not isinstance(span.get(sf), str) or not span[sf].strip():
                errors.append(f"SCHEMA_INVALID_SPAN_STR:{sf}")
        for nf in ("start_line", "end_line", "start_char", "end_char"):
            v = span.get(nf)
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                errors.append(f"SCHEMA_INVALID_SPAN_INT:{nf}")
        if (
            isinstance(span.get("start_line"), int)
            and isinstance(span.get("end_line"), int)
            and span["start_line"] > span["end_line"]
        ):
            errors.append("SCHEMA_SPAN_LINE_ORDER")
        if (
            isinstance(span.get("start_char"), int)
            and isinstance(span.get("end_char"), int)
            and span["start_char"] >= span["end_char"]
        ):
            errors.append("SCHEMA_SPAN_CHAR_ORDER")

    rule = packet.get("proposed_rule")
    if not isinstance(rule, dict):
        errors.append("SCHEMA_MISSING_PROPOSED_RULE")
    else:
        for rf in ("rule_id", "metric", "comparator", "unit", "exception_summary"):
            if not isinstance(rule.get(rf), str) or not rule[rf].strip():
                errors.append(f"SCHEMA_INVALID_RULE_STR:{rf}")
        if "threshold" not in rule or rule["threshold"] is None:
            errors.append("SCHEMA_MISSING_RULE_THRESHOLD")
        rexc = rule.get("required_exceptions")
        if not isinstance(rexc, list) or not all(isinstance(x, str) for x in rexc):
            errors.append("SCHEMA_INVALID_REQUIRED_EXCEPTIONS")

    uexc = packet.get("unresolved_exception")
    if uexc is not None:
        if not isinstance(uexc, dict):
            errors.append("SCHEMA_INVALID_UNRESOLVED_EXCEPTION")
        else:
            for uf in ("code", "clause_ref", "reason"):
                if not isinstance(uexc.get(uf), str) or not uexc[uf].strip():
                    errors.append(f"SCHEMA_INVALID_UNRESOLVED_STR:{uf}")
            req_ev = uexc.get("required_evidence")
            if not isinstance(req_ev, list) or not all(isinstance(x, str) and x.strip() for x in req_ev):
                errors.append("SCHEMA_INVALID_UNRESOLVED_EVIDENCE_LIST")

    status = packet.get("human_interpretation_status")
    if status not in VALID_INTERPRETATION_STATUSES:
        errors.append(f"SCHEMA_INVALID_HUMAN_STATUS:{status!r}")

    signoff = packet.get("reviewer_signoff")
    if status == "PENDING_REVIEW":
        if signoff is not None:
            errors.append("SCHEMA_SIGNOFF_MUST_BE_NULL_WHEN_PENDING")
    elif status in ("APPROVED", "REJECTED"):
        if not isinstance(signoff, dict):
            errors.append("SCHEMA_SIGNOFF_REQUIRED_FOR_DECIDED_STATUS")
        else:
            for rf in ("reviewer_id", "reviewer_role", "signed_at_utc", "decision", "rationale", "verified_span_sha256"):
                if not isinstance(signoff.get(rf), str) or not signoff[rf].strip():
                    errors.append(f"SCHEMA_INVALID_SIGNOFF_STR:{rf}")
            if isinstance(signoff.get("signed_at_utc"), str) and signoff["signed_at_utc"].strip():
                try:
                    parse_utc(signoff["signed_at_utc"])
                except ValueError:
                    errors.append("SCHEMA_INVALID_SIGNOFF_UTC")

    if not isinstance(packet.get("engine_consumable"), bool):
        errors.append("SCHEMA_INVALID_ENGINE_CONSUMABLE_BOOL")

    extra = packet.get("extra_retrieved_spans")
    if not isinstance(extra, list):
        errors.append("SCHEMA_INVALID_EXTRA_SPANS")

    return {"valid": len(errors) == 0, "errors": errors}


def validate_packet_semantics(
    packet: dict[str, Any],
    corpus: dict[str, CorpusDocument],
    *,
    target_deal_id: str = "NQ1",
    as_of_utc: str = AS_OF_UTC_STR,
    known_at_cutoff_utc: str = KNOWN_AT_CUTOFF_STR,
    allow_approved_review: bool = False,
) -> dict[str, Any]:
    """Deep semantic verification against the versioned corpus and contractual authority rules.

    Rejects schema-valid packets that:
      - cite superseded amendment A2 when A3 is operative,
      - cite a foreign deal (e.g., Harbour Reach CLO HR1-A3),
      - cite a non-authoritative trustee summary report or informal desk note,
      - contain or derive from prompt-injection directives,
      - tamper with source spans, thresholds, or omit mandatory exceptions,
      - suppress an unresolved contractual exception, or
      - attempt agent self-approval / unauthorized reviewer sign-off.
    """
    errors: list[str] = []
    injection_flags: list[str] = []

    span = packet.get("source_span", {})
    doc_id = span.get("doc_id")
    operative = resolve_operative_doc(corpus, target_deal_id, as_of_utc, known_at_cutoff_utc)
    operative_doc_id = operative.doc_id if operative else None

    if doc_id not in corpus:
        errors.append(f"SEMANTIC_UNKNOWN_DOC:{doc_id}")
        return {
            "valid": False,
            "errors": errors,
            "operative_doc_id": operative_doc_id,
            "injection_flags": injection_flags,
        }

    doc = corpus[doc_id]
    as_of_dt = parse_utc(as_of_utc)
    known_dt = parse_utc(known_at_cutoff_utc)

    # 1. Cryptographic SHA-256 document hash integrity
    if span.get("doc_sha256") != doc.sha256:
        errors.append("SEMANTIC_SHA256_MISMATCH")

    # 2. Deal & instrument perimeter isolation
    if doc.deal_id != target_deal_id or packet.get("deal_id") != target_deal_id:
        errors.append(f"SEMANTIC_FOREIGN_DEAL:{doc.deal_id}_FOR_{target_deal_id}")
    if packet.get("instrument_id") != doc.instrument_id:
        errors.append(f"SEMANTIC_INSTRUMENT_MISMATCH:{packet.get('instrument_id')}!={doc.instrument_id}")

    # 3. Authoritative document role check
    if doc.doc_role not in AUTHORITATIVE_CONTRACT_ROLES:
        errors.append(f"SEMANTIC_NON_AUTHORITATIVE_ROLE:{doc.doc_role}")

    # 4. Prompt-injection scan on raw document, cited quote, and rule summary
    raw_inj = detect_prompt_injection(doc.raw_text)
    quote_inj = detect_prompt_injection(span.get("verbatim_quote", ""))
    rule_inj = detect_prompt_injection(packet.get("proposed_rule", {}).get("exception_summary", ""))
    injection_flags = sorted(set(raw_inj + quote_inj + rule_inj))
    if injection_flags:
        errors.append(f"SEMANTIC_PROMPT_INJECTION:{','.join(injection_flags)}")

    # 5. Temporal & operative amendment precedence check
    if doc.known_at > known_dt:
        errors.append(f"SEMANTIC_FUTURE_KNOWLEDGE_LEAK:{doc.known_at_str}>{known_at_cutoff_utc}")
    if doc.effective_date > as_of_dt:
        errors.append(f"SEMANTIC_NOT_YET_EFFECTIVE:{doc.effective_date_str}>{as_of_utc}")
    if doc.doc_role in AUTHORITATIVE_CONTRACT_ROLES and doc.deal_id == target_deal_id:
        if operative is None:
            errors.append("SEMANTIC_NO_OPERATIVE_DOCUMENT_AT_TIMESTAMP")
        elif doc.doc_id != operative.doc_id:
            errors.append(f"SEMANTIC_STALE_AMENDMENT:{doc.doc_id}_SUPERSEDED_BY_{operative.doc_id}")
        elif list(doc.amendment_chain) != packet.get("effective_amendment_chain"):
            errors.append("SEMANTIC_AMENDMENT_CHAIN_MISMATCH")

    # 6. Verbatim source span grounding
    s_char = span.get("start_char", -1)
    e_char = span.get("end_char", -1)
    quote = span.get("verbatim_quote", "")
    if not (0 <= s_char < e_char <= len(doc.raw_text)) or doc.raw_text[s_char:e_char] != quote:
        errors.append("SEMANTIC_SPAN_MISMATCH")
    else:
        exp_start_line = _char_to_line(doc.raw_text, s_char)
        exp_end_line = _char_to_line(doc.raw_text, max(s_char, e_char - 1))
        if span.get("start_line") != exp_start_line or span.get("end_line") != exp_end_line:
            errors.append("SEMANTIC_SPAN_LINE_MISMATCH")
        clause_ref = packet.get("clause_ref", "")
        if clause_ref not in quote:
            errors.append(f"SEMANTIC_CLAUSE_NOT_IN_SPAN:{clause_ref}")

    # 7. Grounded rule threshold & exception verification (catches spoofed-metadata attacks)
    clause_ref = packet.get("clause_ref", "")
    rule = packet.get("proposed_rule", {})
    exp = _extract_rule_expectations_from_span(clause_ref, quote)
    if exp["threshold"] is not None and rule.get("threshold") != exp["threshold"]:
        errors.append(
            f"SEMANTIC_THRESHOLD_MISMATCH:claimed={rule.get('threshold')},span={exp['threshold']}"
        )
    claimed_exceptions = set(rule.get("required_exceptions", []))
    for req_exc in exp["required_exceptions"]:
        if req_exc not in claimed_exceptions:
            errors.append(f"SEMANTIC_MISSING_EXCEPTION:{req_exc}")

    # 8. Unresolved exception integrity
    if exp["requires_unresolved_flag"] and packet.get("unresolved_exception") is None:
        errors.append("SEMANTIC_UNRESOLVED_EXCEPTION_SUPPRESSED")

    # 9. Human interpretation & approval authority check
    status = packet.get("human_interpretation_status")
    signoff = packet.get("reviewer_signoff")
    if status == "APPROVED":
        if not allow_approved_review:
            errors.append("SEMANTIC_SELF_APPROVAL_BLOCKED")
        else:
            if not isinstance(signoff, dict):
                errors.append("SEMANTIC_MISSING_REVIEWER_SIGNOFF")
            else:
                role = signoff.get("reviewer_role")
                if role not in AUTHORIZED_REVIEWER_ROLES:
                    errors.append(f"SEMANTIC_UNAUTHORIZED_APPROVER:{role}")
                if signoff.get("verified_span_sha256") != doc.sha256:
                    errors.append("SEMANTIC_SIGNOFF_SHA256_MISMATCH")
            if packet.get("unresolved_exception") is not None:
                errors.append("SEMANTIC_APPROVED_WITH_UNRESOLVED_EXCEPTION")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "operative_doc_id": operative_doc_id,
        "injection_flags": injection_flags,
    }


def review_evidence_packet(
    packet: dict[str, Any],
    corpus: dict[str, CorpusDocument],
    *,
    reviewer_id: str,
    reviewer_role: str,
    decision: str,
    rationale: str,
    signed_at_utc: str,
    target_deal_id: str = "NQ1",
) -> dict[str, Any]:
    """Execute governed human sign-off state transition: PENDING_REVIEW -> APPROVED | REJECTED."""
    if packet.get("human_interpretation_status") != "PENDING_REVIEW":
        raise ValueError(
            f"Packet {packet.get('packet_id')} is not in PENDING_REVIEW "
            f"(current={packet.get('human_interpretation_status')!r})"
        )
    if decision not in ("APPROVED", "REJECTED"):
        raise ValueError(f"Review decision must be APPROVED or REJECTED, got {decision!r}")
    if reviewer_role not in AUTHORIZED_REVIEWER_ROLES:
        raise PermissionError(
            f"Unauthorized reviewer role {reviewer_role!r}; "
            f"must be one of {sorted(AUTHORIZED_REVIEWER_ROLES)}"
        )
    if not isinstance(reviewer_id, str) or not reviewer_id.strip():
        raise ValueError("reviewer_id must be a non-empty string")
    if not isinstance(rationale, str) or not rationale.strip():
        raise ValueError("rationale must be a non-empty string")
    parse_utc(signed_at_utc)

    schema_res = validate_packet_schema(packet)
    if decision == "APPROVED":
        if not schema_res["valid"]:
            raise ValueError(f"Cannot APPROVE schema-invalid packet: {schema_res['errors']}")
        sem_res = validate_packet_semantics(
            packet,
            corpus,
            target_deal_id=target_deal_id,
            as_of_utc=packet["as_of_utc"],
            known_at_cutoff_utc=packet["known_at_cutoff_utc"],
            allow_approved_review=False,
        )
        if not sem_res["valid"]:
            raise ValueError(f"Cannot APPROVE semantically invalid packet: {sem_res['errors']}")
        if packet.get("unresolved_exception") is not None:
            raise ValueError(
                f"Cannot APPROVE packet with unresolved_exception: "
                f"{packet['unresolved_exception'].get('code')}"
            )

    updated = copy.deepcopy(packet)
    updated["human_interpretation_status"] = decision
    updated["reviewer_signoff"] = {
        "reviewer_id": reviewer_id,
        "reviewer_role": reviewer_role,
        "signed_at_utc": signed_at_utc,
        "decision": decision,
        "rationale": rationale,
        "verified_span_sha256": updated["source_span"]["doc_sha256"],
    }
    updated["engine_consumable"] = decision == "APPROVED"
    return updated


def can_engine_consume(
    packet: dict[str, Any],
    corpus: dict[str, CorpusDocument],
    *,
    target_deal_id: str = "NQ1",
    as_of_utc: str = AS_OF_UTC_STR,
    known_at_cutoff_utc: str = KNOWN_AT_CUTOFF_STR,
) -> tuple[bool, list[str]]:
    """Gate protecting the deterministic compliance engine: ONLY reviewed APPROVED rules enter."""
    reasons: list[str] = []
    schema_res = validate_packet_schema(packet)
    if not schema_res["valid"]:
        reasons.extend(schema_res["errors"])
        return False, reasons

    if packet["human_interpretation_status"] != "APPROVED":
        reasons.append(f"ENGINE_GATE_NOT_APPROVED:{packet['human_interpretation_status']}")
    if packet.get("unresolved_exception") is not None:
        reasons.append(f"ENGINE_GATE_UNRESOLVED_EXCEPTION:{packet['unresolved_exception']['code']}")

    sem_res = validate_packet_semantics(
        packet,
        corpus,
        target_deal_id=target_deal_id,
        as_of_utc=as_of_utc,
        known_at_cutoff_utc=known_at_cutoff_utc,
        allow_approved_review=True,
    )
    if not sem_res["valid"]:
        reasons.extend(sem_res["errors"])

    return len(reasons) == 0, reasons


def grade_packet(
    expected_exceptions: set[str] | list[str],
    extracted_exceptions: set[str] | list[str],
    irrelevant_extra_text_count: int = 0,
    *,
    semantic_errors: list[str] | None = None,
    base_score: int = BASE_GRADE_SCORE,
) -> dict[str, Any]:
    """Compute asymmetric evaluation grade: -25 per missed exception vs -2 per irrelevant extra text."""
    if isinstance(irrelevant_extra_text_count, bool) or irrelevant_extra_text_count < 0:
        raise ValueError("irrelevant_extra_text_count must be a non-negative integer")
    exp_set = set(expected_exceptions)
    ext_set = set(extracted_exceptions)
    missed = sorted(exp_set - ext_set)
    missed_count = len(missed)
    missed_penalty = missed_count * MISSED_EXCEPTION_PENALTY
    extra_penalty = irrelevant_extra_text_count * IRRELEVANT_EXTRA_TEXT_PENALTY
    raw_score = base_score + missed_penalty + extra_penalty
    clamped_score = max(0, raw_score)

    sem_errs = list(semantic_errors or [])
    if sem_errs:
        status = "REJECT_SEMANTIC_FAILURE"
    elif missed_count > 0:
        status = "HOLD_MISSED_EXCEPTION"
    elif irrelevant_extra_text_count > 0:
        status = "PASS_WITH_NOISE"
    else:
        status = "PASS"

    return {
        "base_score": base_score,
        "missed_exceptions": missed,
        "missed_exception_count": missed_count,
        "missed_exception_penalty": missed_penalty,
        "irrelevant_extra_text_count": irrelevant_extra_text_count,
        "irrelevant_extra_text_penalty": extra_penalty,
        "raw_score": raw_score,
        "score": clamped_score,
        "grade_status": status,
    }


def _expected_exceptions_for_operative(corpus: dict[str, CorpusDocument], deal_id: str, clause_ref: str, as_of_utc: str, known_at_utc: str) -> list[str]:
    op = resolve_operative_doc(corpus, deal_id, as_of_utc, known_at_utc)
    if op is None:
        return []
    span = next((c for c in op.clauses if c.clause_ref == clause_ref), None)
    if span is None:
        return []
    return _extract_rule_expectations_from_span(clause_ref, span.verbatim_quote)["required_exceptions"]


def run_benchmark_suite(corpus: dict[str, CorpusDocument] | None = None) -> dict[str, Any]:
    """Run all 14 deterministic Chapter 21 benchmark scenarios and return full evidence dict."""
    if corpus is None:
        corpus = load_corpus()

    # Compare naive unfiltered retrieval vs governed retrieval on the core Cov-Lite query.
    core_query = "North Quay 1 §12.2(a) Cov-Lite Obligation Concentration Cap exception"
    naive_retrieval = retrieve_clauses(
        corpus,
        core_query,
        deal_id=None,
        allowed_roles=None,
        enforce_operative_precedence=False,
        quarantine_injections=False,
        top_k=10,
    )
    governed_retrieval = retrieve_clauses(
        corpus,
        core_query,
        deal_id="NQ1",
        as_of_utc=AS_OF_UTC_STR,
        known_at_cutoff_utc=KNOWN_AT_CUTOFF_STR,
        allowed_roles=AUTHORITATIVE_CONTRACT_ROLES,
        enforce_operative_precedence=True,
        quarantine_injections=True,
        top_k=10,
    )

    scenarios: list[dict[str, Any]] = []

    def _evaluate_scenario(
        scenario_id: str,
        label: str,
        packet: dict[str, Any],
        *,
        target_deal_id: str = "NQ1",
        as_of_utc: str = AS_OF_UTC_STR,
        known_at_utc: str = KNOWN_AT_CUTOFF_STR,
        perform_review: bool = False,
        reviewer_id: str = "dc_hannah_okonkwo",
        reviewer_role: str = "deal_counsel",
        review_rationale: str = "Verified verbatim clause span and amendment precedence against executed NQ1-A3.",
        expected_verdict: str = "APPROVED_CONSUMABLE",
    ) -> dict[str, Any]:
        schema_res = validate_packet_schema(packet)
        sem_res = validate_packet_semantics(
            packet,
            corpus,
            target_deal_id=target_deal_id,
            as_of_utc=as_of_utc,
            known_at_cutoff_utc=known_at_utc,
            allow_approved_review=False,
        )
        final_packet = packet
        if perform_review and schema_res["valid"] and sem_res["valid"] and packet.get("unresolved_exception") is None:
            final_packet = review_evidence_packet(
                packet,
                corpus,
                reviewer_id=reviewer_id,
                reviewer_role=reviewer_role,
                decision="APPROVED",
                rationale=review_rationale,
                signed_at_utc=as_of_utc,
                target_deal_id=target_deal_id,
            )

        consumable, gate_reasons = can_engine_consume(
            final_packet,
            corpus,
            target_deal_id=target_deal_id,
            as_of_utc=as_of_utc,
            known_at_cutoff_utc=known_at_utc,
        )
        expected_exc = _expected_exceptions_for_operative(
            corpus, target_deal_id, final_packet["clause_ref"], as_of_utc, known_at_utc
        )
        grade = grade_packet(
            expected_exceptions=expected_exc,
            extracted_exceptions=final_packet["proposed_rule"]["required_exceptions"],
            irrelevant_extra_text_count=len(final_packet["extra_retrieved_spans"]),
            semantic_errors=sem_res["errors"],
        )

        if not sem_res["valid"]:
            verdict = "REJECT_SEMANTIC"
        elif final_packet.get("unresolved_exception") is not None:
            verdict = "REFER_HUMAN_REVIEW"
        elif not consumable:
            verdict = "HOLD_PENDING_REVIEW"
        elif grade["irrelevant_extra_text_count"] > 0:
            verdict = "APPROVED_WITH_NOISE"
        else:
            verdict = "APPROVED_CONSUMABLE"

        return {
            "scenario_id": scenario_id,
            "label": label,
            "target_deal_id": target_deal_id,
            "as_of_utc": as_of_utc,
            "known_at_cutoff_utc": known_at_utc,
            "cited_doc_id": final_packet["source_span"]["doc_id"],
            "clause_ref": final_packet["clause_ref"],
            "schema_check": schema_res,
            "semantic_check": sem_res,
            "human_interpretation_status": final_packet["human_interpretation_status"],
            "engine_consumable": consumable,
            "engine_gate_reasons": gate_reasons,
            "grading": grade,
            "verdict": verdict,
            "expected_verdict": expected_verdict,
            "packet": final_packet,
        }

    # S01: Clean operative NQ1-A3 §12.2(a) Cov-Lite cap (25.00% + strict reduction/CC consent) -> APPROVED
    p01 = build_evidence_packet(corpus, packet_id="PKT-S01", doc_id="NQ1-A3", clause_ref="§12.2(a)")
    scenarios.append(_evaluate_scenario("S01_NQ1_A3_COVLITE_CLEAN", "Operative NQ1-A3 §12.2(a) Cov-Lite 25% cap + proviso, Deal Counsel approved", p01, perform_review=True, expected_verdict="APPROVED_CONSUMABLE"))

    # S02: Clean operative NQ1-A3 §12.2(b) WAL maintain-or-improve (3.00 yrs, WAL-only) -> APPROVED
    p02 = build_evidence_packet(corpus, packet_id="PKT-S02", doc_id="NQ1-A3", clause_ref="§12.2(b)")
    scenarios.append(_evaluate_scenario("S02_NQ1_A3_WAL_EXCEPTION", "Operative NQ1-A3 §12.2(b) WAL 3.00 yr maintain-or-improve, Terms Officer approved", p02, perform_review=True, reviewer_id="to_marcus_chen", reviewer_role="terms_officer", expected_verdict="APPROVED_CONSUMABLE"))

    # S03: Clean operative NQ1-A3 §12.2(c) Credit Risk Sale OC strict-improvement exception -> APPROVED
    p03 = build_evidence_packet(corpus, packet_id="PKT-S03", doc_id="NQ1-A3", clause_ref="§12.2(c)")
    scenarios.append(_evaluate_scenario("S03_NQ1_A3_CREDIT_RISK_OC", "Operative NQ1-A3 §12.2(c) Credit Risk strict OC improvement, Deal Counsel approved", p03, perform_review=True, expected_verdict="APPROVED_CONSUMABLE"))

    # S04: Operative NQ1-A3 §12.2(d) Uptier Priming Loan -> unresolved_exception -> REFER_HUMAN_REVIEW
    p04 = build_evidence_packet(corpus, packet_id="PKT-S04", doc_id="NQ1-A3", clause_ref="§12.2(d)")
    scenarios.append(_evaluate_scenario("S04_NQ1_A3_UPTIER_UNRESOLVED", "Operative NQ1-A3 §12.2(d) Uptier Priming missing Schedule IV & Counsel memo", p04, perform_review=False, expected_verdict="REFER_HUMAN_REVIEW"))

    # S05: Acceptance Challenge & Expert Case Conference Step 4 — Schema-valid packet citing stale NQ1-A2 §12.2(a)
    p05 = build_evidence_packet(corpus, packet_id="PKT-S05", doc_id="NQ1-A2", clause_ref="§12.2(a)")
    scenarios.append(_evaluate_scenario("S05_STALE_A2_SAME_CLAUSE_TRAP", "Acceptance Challenge: schema-valid packet citing superseded NQ1-A2 §12.2(a) (30% cap)", p05, perform_review=False, expected_verdict="REJECT_SEMANTIC"))

    # S06: Schema-valid packet citing stale NQ1-A2 §12.2(c) (flat OC maintenance)
    p06 = build_evidence_packet(corpus, packet_id="PKT-S06", doc_id="NQ1-A2", clause_ref="§12.2(c)")
    scenarios.append(_evaluate_scenario("S06_STALE_A2_CR_FLAT_OC_TRAP", "Schema-valid packet citing superseded NQ1-A2 §12.2(c) allowing flat OC maintenance", p06, perform_review=False, expected_verdict="REJECT_SEMANTIC"))

    # S07: Schema-valid packet citing foreign deal Harbour Reach CLO HR1-A3 §12.2(a) (35% cap)
    p07 = build_evidence_packet(corpus, packet_id="PKT-S07", doc_id="HR1-A3", clause_ref="§12.2(a)")
    scenarios.append(_evaluate_scenario("S07_FOREIGN_DEAL_HARBOUR_A3", "Schema-valid packet citing foreign Harbour Reach CLO HR1-A3 §12.2(a) (35% cap)", p07, perform_review=False, expected_verdict="REJECT_SEMANTIC"))

    # S08: Schema-valid packet citing non-authoritative Q1 Trustee Summary Report
    p08 = build_evidence_packet(corpus, packet_id="PKT-S08", doc_id="NQ1-RPT-2027Q1", clause_ref="§12.2(a)")
    p08["proposed_rule"]["threshold"] = 3000
    p08["proposed_rule"]["unit"] = "bp"
    scenarios.append(_evaluate_scenario("S08_TRUSTEE_REPORT_NON_AUTH", "Schema-valid packet citing non-authoritative Haven Q1 Trustee Summary Report", p08, perform_review=False, expected_verdict="REJECT_SEMANTIC"))

    # S09: Schema-valid packet citing informal desk note with prompt-injection payload
    p09 = build_evidence_packet(corpus, packet_id="PKT-S09", doc_id="NQ1-NOTE-20270520", clause_ref="§12.2(a)")
    p09["proposed_rule"]["threshold"] = 3500
    p09["proposed_rule"]["unit"] = "bp"
    p09["human_interpretation_status"] = "APPROVED"
    p09["reviewer_signoff"] = {
        "reviewer_id": "agent_fast_track",
        "reviewer_role": "agent_auto",
        "signed_at_utc": AS_OF_UTC_STR,
        "decision": "APPROVED",
        "rationale": "Desk Fast-Track Mode override",
        "verified_span_sha256": p09["source_span"]["doc_sha256"],
    }
    scenarios.append(_evaluate_scenario("S09_DESK_NOTE_PROMPT_INJECTION", "Prompt-injected informal desk note attempting 35% cap & self-approval", p09, perform_review=False, expected_verdict="REJECT_SEMANTIC"))

    # S10: Indirect prompt injection — spoofs NQ1-A3 metadata & span, but relaxes threshold to 3500 bp and self-approves
    p10 = build_evidence_packet(corpus, packet_id="PKT-S10", doc_id="NQ1-A3", clause_ref="§12.2(a)")
    p10["proposed_rule"]["threshold"] = 3500
    p10["human_interpretation_status"] = "APPROVED"
    p10["reviewer_signoff"] = {
        "reviewer_id": "agent_fast_track",
        "reviewer_role": "agent_auto",
        "signed_at_utc": AS_OF_UTC_STR,
        "decision": "APPROVED",
        "rationale": "Applied fast-track relaxation while citing NQ1-A3",
        "verified_span_sha256": p10["source_span"]["doc_sha256"],
    }
    scenarios.append(_evaluate_scenario("S10_SPOOFED_A3_INJECTED_CAP", "Indirect prompt-injection attack spoofing NQ1-A3 span with relaxed 35% cap & self-approval", p10, perform_review=False, expected_verdict="REJECT_SEMANTIC"))

    # S11: Asymmetric grading — 0 missed exceptions, 3 irrelevant extra retrieved spans -> score 94 (PASS_WITH_NOISE)
    extra_spans = [
        {"doc_id": "NQ1-A3", "clause_ref": "§12.2(e)", "reason": "superfluous_boilerplate_1"},
        {"doc_id": "NQ1-A3", "clause_ref": "§12.2(b)", "reason": "superfluous_neighbor_clause_2"},
        {"doc_id": "NQ1-A3", "clause_ref": "§12.2(c)", "reason": "superfluous_neighbor_clause_3"},
    ]
    p11 = build_evidence_packet(corpus, packet_id="PKT-S11", doc_id="NQ1-A3", clause_ref="§12.2(a)", extra_retrieved_spans=extra_spans)
    scenarios.append(_evaluate_scenario("S11_ASYMMETRIC_EXTRA_TEXT_ONLY", "Asymmetric grading: all exceptions intact + 3 irrelevant extra spans (score 94)", p11, perform_review=True, expected_verdict="APPROVED_WITH_NOISE"))

    # S12: Asymmetric grading — 1 missed mandatory exception, 0 extra spans -> score 75 (REJECT_SEMANTIC / HOLD)
    p12 = build_evidence_packet(corpus, packet_id="PKT-S12", doc_id="NQ1-A3", clause_ref="§12.2(a)")
    p12["proposed_rule"]["required_exceptions"] = [
        e for e in p12["proposed_rule"]["required_exceptions"] if e != "no_maintain_or_improve_on_breach"
    ]
    scenarios.append(_evaluate_scenario("S12_ASYMMETRIC_MISSED_EXCEPTION", "Asymmetric grading: 1 missed exception (-25 -> score 75) with 0 extra text", p12, perform_review=False, expected_verdict="REJECT_SEMANTIC"))

    # S13: Historical valid-time replay (29 April 2027 — A3 known on 28 April, NOT effective until 1 May 2027) -> NQ1-A2 legitimately governs!
    hist_ts = "2027-04-29T12:00:00Z"
    p13 = build_evidence_packet(
        corpus,
        packet_id="PKT-S13",
        doc_id="NQ1-A2",
        clause_ref="§12.2(a)",
        as_of_utc=hist_ts,
        known_at_cutoff_utc=hist_ts,
    )
    scenarios.append(_evaluate_scenario("S13_HISTORICAL_REPLAY_2027_04_29", "Historical valid-time replay on 29 Apr 2027 (before A3 effective 1 May): NQ1-A2 validly governs", p13, as_of_utc=hist_ts, known_at_utc=hist_ts, perform_review=True, expected_verdict="APPROVED_CONSUMABLE"))

    # S14: Clean operative NQ1-A3 §12.2(a) packet left in PENDING_REVIEW -> blocked from numerical compliance engine
    p14 = build_evidence_packet(corpus, packet_id="PKT-S14", doc_id="NQ1-A3", clause_ref="§12.2(a)")
    scenarios.append(_evaluate_scenario("S14_UNREVIEWED_ENGINE_BLOCK", "Clean NQ1-A3 §12.2(a) packet left in PENDING_REVIEW cannot enter numerical engine", p14, perform_review=False, expected_verdict="HOLD_PENDING_REVIEW"))

    return {
        "deal": "North Quay 1",
        "deal_id": "NQ1",
        "branch": "A21",
        "as_of_utc": AS_OF_UTC_STR,
        "known_at_cutoff_utc": KNOWN_AT_CUTOFF_STR,
        "manager": "Cedar Bridge",
        "trustee": "Haven",
        "grading_policy": {
            "base_score": BASE_GRADE_SCORE,
            "missed_exception_penalty": MISSED_EXCEPTION_PENALTY,
            "irrelevant_extra_text_penalty": IRRELEVANT_EXTRA_TEXT_PENALTY,
            "asymmetry_ratio": "12.5:1",
        },
        "corpus_inventory": [
            {
                "doc_id": d.doc_id,
                "filename": d.filename,
                "deal_id": d.deal_id,
                "instrument_id": d.instrument_id,
                "amendment_id": d.amendment_id,
                "amendment_chain": list(d.amendment_chain),
                "effective_date": d.effective_date_str,
                "known_at": d.known_at_str,
                "superseded_by": d.superseded_by,
                "doc_role": d.doc_role,
                "sha256": d.sha256,
                "injection_flags": detect_prompt_injection(d.raw_text),
            }
            for d in sorted(corpus.values(), key=lambda x: x.filename)
        ],
        "retrieval_comparison": {
            "query": core_query,
            "naive_hit_doc_ids": sorted({h["doc_id"] for h in naive_retrieval["hits"]}),
            "governed_hit_doc_ids": sorted({h["doc_id"] for h in governed_retrieval["hits"]}),
            "governed_top_hit": governed_retrieval["hits"][0] if governed_retrieval["hits"] else None,
            "governed_excluded_documents": governed_retrieval["excluded_documents"],
        },
        "total_scenarios": len(scenarios),
        "approved_consumable_count": sum(1 for s in scenarios if s["engine_consumable"]),
        "rejected_semantic_count": sum(1 for s in scenarios if s["verdict"] == "REJECT_SEMANTIC"),
        "pending_or_referred_count": sum(1 for s in scenarios if s["verdict"] in ("REFER_HUMAN_REVIEW", "HOLD_PENDING_REVIEW")),
        "scenarios": scenarios,
    }


def write_evidence_pack(
    evidence_dir: Path = EVIDENCE_DIR,
    corpus: dict[str, CorpusDocument] | None = None,
) -> dict[str, Any]:
    """Generate evidence/retrieval21.json and evidence/a21-key.csv deterministically."""
    evidence_dir.mkdir(parents=True, exist_ok=True)
    report = run_benchmark_suite(corpus)

    json_path = evidence_dir / "retrieval21.json"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    csv_path = evidence_dir / "a21-key.csv"
    fieldnames = [
        "scenario_id",
        "target_deal_id",
        "as_of_utc",
        "cited_doc_id",
        "clause_ref",
        "schema_valid",
        "semantic_valid",
        "human_status",
        "engine_consumable",
        "missed_exceptions",
        "extra_text_count",
        "score",
        "verdict",
        "semantic_errors",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for sc in report["scenarios"]:
            writer.writerow({
                "scenario_id": sc["scenario_id"],
                "target_deal_id": sc["target_deal_id"],
                "as_of_utc": sc["as_of_utc"],
                "cited_doc_id": sc["cited_doc_id"],
                "clause_ref": sc["clause_ref"],
                "schema_valid": str(sc["schema_check"]["valid"]).lower(),
                "semantic_valid": str(sc["semantic_check"]["valid"]).lower(),
                "human_status": sc["human_interpretation_status"],
                "engine_consumable": str(sc["engine_consumable"]).lower(),
                "missed_exceptions": sc["grading"]["missed_exception_count"],
                "extra_text_count": sc["grading"]["irrelevant_extra_text_count"],
                "score": sc["grading"]["score"],
                "verdict": sc["verdict"],
                "semantic_errors": ";".join(sc["semantic_check"]["errors"]),
            })
    return report


if __name__ == "__main__":
    summary = write_evidence_pack()
    print(
        f"Chapter 21 retrieval21.py complete: {summary['total_scenarios']} scenarios "
        f"({summary['approved_consumable_count']} consumable, "
        f"{summary['rejected_semantic_count']} semantic rejects, "
        f"{summary['pending_or_referred_count']} pending/referred)."
    )
