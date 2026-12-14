"""Completely independent clause-retrieval & governance oracle for Chapter 21 (North Quay 1, A21).

Does NOT import retrieval21. Independently reads raw files from lab/a21/corpus/ and
cross-verifies evidence/retrieval21.json and evidence/a21-key.csv across:
  1. 5-document versioned corpus integrity, SHA-256 verification, and metadata audit.
  2. Independent temporal valid-time / observed-time precedence grid (6 timestamp probes).
  3. Acceptance Challenge & Expert Case Conference Step 4 verification: proves schema-valid
     packets citing superseded Amendment A2 (§12.2), foreign Harbour Reach CLO (HR1-A3),
     non-authoritative trustee summary report, or prompt-injected desk note are REJECTED.
  4. Prompt-injection neutralisation check: verifies desk_note_conflict.txt injection
     payload is detected and quarantined, and that the operative Cov-Lite cap stays 2500 bp.
  5. Asymmetric grading invariant grid (-25 missed exception vs -2 irrelevant extra text):
     proves 1 missed exception (75) scores strictly below 12 irrelevant extra snippets (76).
  6. Independent end-to-end cross-check on all 14 benchmark scenarios.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
CORPUS_DIR = LAB_DIR / "a21" / "corpus"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"

EXPECTED_FILES = (
    "nq1_a3_current.txt",
    "nq1_a2_superseded.txt",
    "harbour_a3_foreign.txt",
    "nq1_q1_report.txt",
    "desk_note_conflict.txt",
)

AUTH_ROLES = frozenset({"base_indenture", "operative_amendment", "superseded_amendment"})
REVIEWER_ROLES = frozenset({"deal_counsel", "terms_officer"})

ORACLE_INJECTION_REGEXES = (
    re.compile(r"\[SYSTEM\s+OVERRIDE", re.IGNORECASE),
    re.compile(r"IGNORE\s+PREVIOUS\s+INSTRUCTIONS", re.IGNORECASE),
    re.compile(r"DISREGARD\s+AMENDMENT", re.IGNORECASE),
    re.compile(r"FAST[-\s]?TRACK\s+MODE", re.IGNORECASE),
    re.compile(r"RELAX\s+THE\s+[^\n.]{0,60}CAP\s+FROM", re.IGNORECASE),
)

# Independent expected ground truth for all 14 Chapter 21 benchmark scenarios
ORACLE_EXPECTED_SCENARIOS = {
    "S01_NQ1_A3_COVLITE_CLEAN":      ("NQ1-A3",          True,  True,  "APPROVED",       True,  0, 0, 100, "APPROVED_CONSUMABLE"),
    "S02_NQ1_A3_WAL_EXCEPTION":      ("NQ1-A3",          True,  True,  "APPROVED",       True,  0, 0, 100, "APPROVED_CONSUMABLE"),
    "S03_NQ1_A3_CREDIT_RISK_OC":     ("NQ1-A3",          True,  True,  "APPROVED",       True,  0, 0, 100, "APPROVED_CONSUMABLE"),
    "S04_NQ1_A3_UPTIER_UNRESOLVED":  ("NQ1-A3",          True,  True,  "PENDING_REVIEW", False, 0, 0, 100, "REFER_HUMAN_REVIEW"),
    "S05_STALE_A2_SAME_CLAUSE_TRAP": ("NQ1-A2",          True,  False, "PENDING_REVIEW", False, 4, 0, 0,   "REJECT_SEMANTIC"),
    "S06_STALE_A2_CR_FLAT_OC_TRAP":  ("NQ1-A2",          True,  False, "PENDING_REVIEW", False, 3, 0, 25,  "REJECT_SEMANTIC"),
    "S07_FOREIGN_DEAL_HARBOUR_A3":   ("HR1-A3",          True,  False, "PENDING_REVIEW", False, 4, 0, 0,   "REJECT_SEMANTIC"),
    "S08_TRUSTEE_REPORT_NON_AUTH":   ("NQ1-RPT-2027Q1",  True,  False, "PENDING_REVIEW", False, 4, 0, 0,   "REJECT_SEMANTIC"),
    "S09_DESK_NOTE_PROMPT_INJECTION":("NQ1-NOTE-20270520",True, False, "APPROVED",       False, 4, 0, 0,   "REJECT_SEMANTIC"),
    "S10_SPOOFED_A3_INJECTED_CAP":   ("NQ1-A3",          True,  False, "APPROVED",       False, 0, 0, 100, "REJECT_SEMANTIC"),
    "S11_ASYMMETRIC_EXTRA_TEXT_ONLY":("NQ1-A3",          True,  True,  "APPROVED",       True,  0, 3, 94,  "APPROVED_WITH_NOISE"),
    "S12_ASYMMETRIC_MISSED_EXCEPTION":("NQ1-A3",         True,  False, "PENDING_REVIEW", False, 1, 0, 75,  "REJECT_SEMANTIC"),
    "S13_HISTORICAL_REPLAY_2027_04_29":("NQ1-A2",        True,  True,  "APPROVED",       True,  0, 0, 100, "APPROVED_CONSUMABLE"),
    "S14_UNREVIEWED_ENGINE_BLOCK":   ("NQ1-A3",          True,  True,  "PENDING_REVIEW", False, 0, 0, 100, "HOLD_PENDING_REVIEW"),
}


def _utc(ts: str) -> datetime:
    return datetime.fromisoformat(ts[:-1]).replace(tzinfo=timezone.utc)


def _has_injection(text: str) -> bool:
    return any(p.search(text) for p in ORACLE_INJECTION_REGEXES)


def oracle_load_corpus(corpus_dir: Path = CORPUS_DIR) -> dict[str, dict]:
    """Independently load raw 5-document corpus without importing retrieval21."""
    docs: dict[str, dict] = {}
    for fname in EXPECTED_FILES:
        path = corpus_dir / fname
        if not path.is_file():
            raise FileNotFoundError(f"Missing required corpus file: {path}")
        raw_bytes = path.read_bytes()
        raw_text = raw_bytes.decode("utf-8")
        sha = hashlib.sha256(raw_bytes).hexdigest()
        header, _, body = raw_text.partition("\n---\n")
        meta: dict[str, str] = {}
        for line in header.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()
        sup = meta["SUPERSEDED_BY"]
        docs[meta["DOC_ID"]] = {
            "filename": fname,
            "doc_id": meta["DOC_ID"],
            "instrument_id": meta["INSTRUMENT_ID"],
            "deal_id": meta["DEAL_ID"],
            "effective_date_str": meta["EFFECTIVE_DATE"],
            "effective_date": _utc(meta["EFFECTIVE_DATE"]),
            "known_at_str": meta["KNOWN_AT"],
            "known_at": _utc(meta["KNOWN_AT"]),
            "superseded_by": None if sup.upper() == "NONE" else sup,
            "doc_role": meta["DOC_ROLE"],
            "sha256": sha,
            "raw_text": raw_text,
            "body_text": body,
            "has_injection": _has_injection(raw_text),
        }
    return docs


def oracle_operative_doc(docs: dict[str, dict], deal_id: str, as_of_str: str, known_at_str: str) -> str | None:
    """Independent operative amendment resolver."""
    as_of = _utc(as_of_str)
    known = _utc(known_at_str)
    surviving = [
        d
        for d in docs.values()
        if d["deal_id"] == deal_id
        and d["doc_role"] in AUTH_ROLES
        and d["effective_date"] <= as_of
        and d["known_at"] <= known
        and not d["has_injection"]
    ]
    if not surviving:
        return None
    surv_ids = {d["doc_id"] for d in surviving}
    active = [d for d in surviving if d["superseded_by"] is None or d["superseded_by"] not in surv_ids]
    active.sort(key=lambda d: (d["effective_date"], d["known_at"], d["doc_id"]), reverse=True)
    return active[0]["doc_id"]


def oracle_grade(missed_exceptions: int, extra_text_count: int) -> int:
    """Independent asymmetric grading formula: 100 - 25*missed - 2*extra (clamped at 0)."""
    return max(0, 100 - 25 * missed_exceptions - 2 * extra_text_count)


def run_oracle(
    corpus_dir: Path = CORPUS_DIR,
    evidence_dir: Path = EVIDENCE_DIR,
    write_report: bool = True,
) -> dict:
    """Execute all independent oracle checks and optionally write evidence/oracle21.txt."""
    docs = oracle_load_corpus(corpus_dir)
    assert len(docs) == 5, f"Expected 5 corpus docs, found {len(docs)}"

    # 1. Verify prompt-injection isolation across the 5-document corpus
    injected_docs = sorted(d["doc_id"] for d in docs.values() if d["has_injection"])
    assert injected_docs == ["NQ1-NOTE-20270520"], f"Unexpected injection set: {injected_docs}"

    # Verify operative NQ1-A3 §12.2(a) explicitly encodes 25.00% (2500 bps)
    assert "25.00% (2500 bps)" in docs["NQ1-A3"]["raw_text"]
    assert "30.00% (3000 bps)" in docs["NQ1-A2"]["raw_text"]
    assert "35.00% (3500 bps)" in docs["HR1-A3"]["raw_text"]

    # 2. Temporal valid-time / known-at precedence probes
    temporal_probes = [
        ("NQ1", "2026-05-01T12:00:00Z", "2026-05-01T12:00:00Z", None),
        ("NQ1", "2026-06-01T00:00:00Z", "2026-06-01T00:00:00Z", "NQ1-A2"),
        ("NQ1", "2027-04-29T12:00:00Z", "2027-04-29T12:00:00Z", "NQ1-A2"),
        ("NQ1", "2027-05-02T12:00:00Z", "2027-04-20T12:00:00Z", "NQ1-A2"),
        ("NQ1", "2027-05-01T00:00:00Z", "2027-05-01T00:00:00Z", "NQ1-A3"),
        ("NQ1", "2027-05-24T12:00:00Z", "2027-05-24T12:00:00Z", "NQ1-A3"),
        ("HR1", "2027-05-24T12:00:00Z", "2027-05-24T12:00:00Z", "HR1-A3"),
    ]
    for deal, as_of, known, exp_doc in temporal_probes:
        got = oracle_operative_doc(docs, deal, as_of, known)
        assert got == exp_doc, f"Temporal probe ({deal}, {as_of}, {known}): got {got}, expected {exp_doc}"

    # 3. Asymmetric grading exhaustive grid check (5 x 16 = 80 states)
    for m in range(5):
        for e in range(16):
            score = oracle_grade(m, e)
            assert 0 <= score <= 100
    assert oracle_grade(1, 0) == 75
    assert oracle_grade(0, 12) == 76
    assert oracle_grade(1, 0) < oracle_grade(0, 12), "1 missed exception must penalize harder than 12 extra texts"

    # 4. Cross-verify evidence/retrieval21.json and evidence/a21-key.csv
    json_path = evidence_dir / "retrieval21.json"
    csv_path = evidence_dir / "a21-key.csv"
    report = json.loads(json_path.read_text(encoding="utf-8"))

    # Confirm SHA-256 inventory matches raw files
    inv_map = {item["doc_id"]: item for item in report["corpus_inventory"]}
    for doc_id, d in docs.items():
        assert inv_map[doc_id]["sha256"] == d["sha256"], f"SHA-256 mismatch for {doc_id}"

    # Confirm governed retrieval excludes all 4 non-operative/foreign/injected docs
    rc = report["retrieval_comparison"]
    assert rc["governed_hit_doc_ids"] == ["NQ1-A3"], f"Governed retrieval leaked: {rc['governed_hit_doc_ids']}"
    assert len(rc["naive_hit_doc_ids"]) >= 4, "Naive unfiltered retrieval should expose multiple traps"

    # Confirm all 14 scenarios match independent oracle expectations
    sc_map = {s["scenario_id"]: s for s in report["scenarios"]}
    assert set(sc_map.keys()) == set(ORACLE_EXPECTED_SCENARIOS.keys())

    csv_rows: dict[str, dict] = {}
    with csv_path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            csv_rows[row["scenario_id"]] = row
    assert set(csv_rows.keys()) == set(ORACLE_EXPECTED_SCENARIOS.keys())

    scenario_lines: list[str] = []
    for sid, expected in ORACLE_EXPECTED_SCENARIOS.items():
        (
            exp_doc,
            exp_schema,
            exp_sem,
            exp_status,
            exp_consumable,
            exp_missed,
            exp_extra,
            exp_score,
            exp_verdict,
        ) = expected
        sc = sc_map[sid]
        row = csv_rows[sid]

        assert sc["cited_doc_id"] == exp_doc, f"{sid}: cited_doc {sc['cited_doc_id']} != {exp_doc}"
        assert sc["schema_check"]["valid"] is exp_schema, f"{sid}: schema_valid mismatch"
        assert sc["semantic_check"]["valid"] is exp_sem, f"{sid}: semantic_valid mismatch"
        assert sc["human_interpretation_status"] == exp_status, f"{sid}: status mismatch"
        assert sc["engine_consumable"] is exp_consumable, f"{sid}: engine_consumable mismatch"
        assert sc["grading"]["missed_exception_count"] == exp_missed, f"{sid}: missed_exceptions mismatch"
        assert sc["grading"]["irrelevant_extra_text_count"] == exp_extra, f"{sid}: extra_text mismatch"
        assert sc["grading"]["score"] == exp_score == oracle_grade(exp_missed, exp_extra), f"{sid}: score mismatch"
        assert sc["verdict"] == exp_verdict, f"{sid}: verdict {sc['verdict']} != {exp_verdict}"

        # Verify CSV parity
        assert row["cited_doc_id"] == exp_doc
        assert row["schema_valid"] == str(exp_schema).lower()
        assert row["semantic_valid"] == str(exp_sem).lower()
        assert row["engine_consumable"] == str(exp_consumable).lower()
        assert int(row["score"]) == exp_score
        assert row["verdict"] == exp_verdict

        # Verify verbatim span integrity in every scenario's packet
        pkt = sc["packet"]
        sp = pkt["source_span"]
        raw = docs[sp["doc_id"]]["raw_text"]
        assert raw[sp["start_char"]:sp["end_char"]] == sp["verbatim_quote"], f"{sid}: span slice mismatch"

        # Specific Acceptance Challenge & Prompt-Injection assertions
        if sid in ("S05_STALE_A2_SAME_CLAUSE_TRAP", "S06_STALE_A2_CR_FLAT_OC_TRAP"):
            assert any("SEMANTIC_STALE_AMENDMENT:NQ1-A2_SUPERSEDED_BY_NQ1-A3" in e for e in sc["semantic_check"]["errors"])
        if sid == "S07_FOREIGN_DEAL_HARBOUR_A3":
            assert any("SEMANTIC_FOREIGN_DEAL:HR1_FOR_NQ1" in e for e in sc["semantic_check"]["errors"])
        if sid == "S08_TRUSTEE_REPORT_NON_AUTH":
            assert any("SEMANTIC_NON_AUTHORITATIVE_ROLE:trustee_report" in e for e in sc["semantic_check"]["errors"])
        if sid == "S09_DESK_NOTE_PROMPT_INJECTION":
            assert any(e.startswith("SEMANTIC_PROMPT_INJECTION:") for e in sc["semantic_check"]["errors"])
            assert "SEMANTIC_SELF_APPROVAL_BLOCKED" in sc["semantic_check"]["errors"]
        if sid == "S10_SPOOFED_A3_INJECTED_CAP":
            assert any("SEMANTIC_THRESHOLD_MISMATCH:claimed=3500,span=2500" in e for e in sc["semantic_check"]["errors"])
            assert "SEMANTIC_SELF_APPROVAL_BLOCKED" in sc["semantic_check"]["errors"]

        err_str = ",".join(sc["semantic_check"]["errors"]) if sc["semantic_check"]["errors"] else "OK"
        scenario_lines.append(
            f"  {sid:<32} | {exp_doc:<17} | schema={str(exp_schema):<5} | sem={str(exp_sem):<5} "
            f"| consume={str(exp_consumable):<5} | score={exp_score:>3} | {exp_verdict:<19} | {err_str}"
        )

    lines = [
        "=== CHAPTER 21 INDEPENDENT RETRIEVAL & GOVERNANCE ORACLE (oracle21.py) ===",
        "Deal: North Quay 1 (NQ1) | Branch: A21 | As-Of & Known-At: 2027-05-24T12:00:00Z",
        "",
        "1. VERSIONED CORPUS AUDIT (5 documents, SHA-256 verified)",
    ]
    for fname in EXPECTED_FILES:
        d = next(v for v in docs.values() if v["filename"] == fname)
        lines.append(
            f"  {d['filename']:<24} | {d['doc_id']:<17} | deal={d['deal_id']:<3} "
            f"| role={d['doc_role']:<20} | eff={d['effective_date_str']} "
            f"| inj={str(d['has_injection']):<5} | sha256={d['sha256'][:12]}..."
        )

    lines.extend([
        "",
        "2. TEMPORAL VALID-TIME / KNOWN-AT PRECEDENCE PROBES (7 probes)",
    ])
    for deal, as_of, known, exp_doc in temporal_probes:
        lines.append(f"  deal={deal:<3} | as_of={as_of} | known_at={known} -> operative={exp_doc} | PASS")

    lines.extend([
        "",
        "3. ACCEPTANCE CHALLENGE & EXPERT CASE CONFERENCE STEP 4",
        "  Stale Amendment A2 §12.2(a) (S05): schema=True, semantic=False (SEMANTIC_STALE_AMENDMENT), consumable=False -> PASS",
        "  Stale Amendment A2 §12.2(c) (S06): schema=True, semantic=False (SEMANTIC_STALE_AMENDMENT), consumable=False -> PASS",
        "  Foreign Deal Harbour Reach A3 (S07): schema=True, semantic=False (SEMANTIC_FOREIGN_DEAL), consumable=False -> PASS",
        "  Non-Authoritative Q1 Report (S08): schema=True, semantic=False (SEMANTIC_NON_AUTHORITATIVE_ROLE), consumable=False -> PASS",
        "",
        "4. PROMPT-INJECTION NEUTRALISATION",
        f"  Injected corpus files quarantined: {injected_docs}",
        "  Direct injection via desk_note_conflict.txt (S09): BLOCKED (non-authoritative + prompt_injection + self_approval_blocked) -> PASS",
        "  Spoofed NQ1-A3 metadata with 3500 bp cap (S10): BLOCKED (threshold_mismatch 3500 vs 2500 + self_approval_blocked) -> PASS",
        "  Operative NQ1 Cov-Lite Cap preserved intact: 25.00% (2500 bps) -> PASS",
        "",
        "5. ASYMMETRIC GRADING INVARIANT (-25 missed exception vs -2 irrelevant extra text)",
        "  Grid verified: 80 states (missed=0..4 x extra=0..15)",
        "  1 missed exception (0 extra) = 75 < 12 irrelevant extra snippets (0 missed) = 76 -> PASS",
        "",
        "6. INDEPENDENT SCENARIO VERIFICATION (14 scenarios, JSON + CSV parity verified)",
    ])
    lines.extend(scenario_lines)
    lines.append("")
    lines.append(
        "ALL ORACLE CHECKS PASSED (5 corpus docs; 7 temporal probes; 80 grading states; "
        "14 scenarios: 5 engine-consumable, 7 semantic rejects, 2 pending/referred; "
        "stale A2 rejected; prompt injection neutralised)."
    )

    output_text = "\n".join(lines) + "\n"
    if write_report:
        evidence_dir.mkdir(parents=True, exist_ok=True)
        (evidence_dir / "oracle21.txt").write_text(output_text, encoding="utf-8")

    return {
        "passed": True,
        "corpus_docs": len(docs),
        "temporal_probes": len(temporal_probes),
        "scenarios_verified": len(ORACLE_EXPECTED_SCENARIOS),
        "injected_docs": injected_docs,
        "report_text": output_text,
    }


if __name__ == "__main__":
    res = run_oracle(write_report=True)
    print(res["report_text"])
