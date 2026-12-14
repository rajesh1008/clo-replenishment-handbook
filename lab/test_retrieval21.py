"""Comprehensive unit, schema, semantic, prompt-injection, workflow, grading, and oracle test suite for Chapter 21."""
from __future__ import annotations

import ast
import copy
import csv
import json
import sys
import unittest
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
A21_DIR = LAB_DIR / "a21"
CORPUS_DIR = A21_DIR / "corpus"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import oracle21
import retrieval21


class TestA21CorpusAndRetrieval(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = retrieval21.load_corpus()

    def test_01_corpus_integrity_and_five_documents(self):
        self.assertEqual(len(self.corpus), 5)
        expected_ids = {"NQ1-A3", "NQ1-A2", "HR1-A3", "NQ1-RPT-2027Q1", "NQ1-NOTE-20270520"}
        self.assertEqual(set(self.corpus.keys()), expected_ids)
        for doc in self.corpus.values():
            self.assertEqual(len(doc.sha256), 64)
            self.assertGreaterEqual(len(doc.clauses), 1)
            for span in doc.clauses:
                self.assertEqual(doc.raw_text[span.start_char:span.end_char], span.verbatim_quote)
        # Verify blank.csv matches a21-key.csv scenario ordering
        with (A21_DIR / "blank.csv").open(encoding="utf-8", newline="") as f:
            blank_ids = [r["scenario_id"] for r in csv.DictReader(f)]
        with (EVIDENCE_DIR / "a21-key.csv").open(encoding="utf-8", newline="") as f:
            key_ids = [r["scenario_id"] for r in csv.DictReader(f)]
        self.assertEqual(blank_ids, key_ids)
        self.assertEqual(len(blank_ids), 14)

    def test_02_naive_vs_governed_lexical_retrieval(self):
        query = "North Quay 1 §12.2(a) Cov-Lite Obligation Concentration Cap"
        naive = retrieval21.retrieve_clauses(
            self.corpus,
            query,
            deal_id=None,
            allowed_roles=None,
            enforce_operative_precedence=False,
            quarantine_injections=False,
            top_k=10,
        )
        naive_docs = {h["doc_id"] for h in naive["hits"]}
        # Naive lookup mixes stale A2, foreign Harbour Reach, report, and injected desk note
        self.assertIn("NQ1-A2", naive_docs)
        self.assertIn("HR1-A3", naive_docs)
        self.assertIn("NQ1-NOTE-20270520", naive_docs)

        governed = retrieval21.retrieve_clauses(
            self.corpus,
            query,
            deal_id="NQ1",
            as_of_utc="2027-05-24T12:00:00Z",
            known_at_cutoff_utc="2027-05-24T12:00:00Z",
            allowed_roles=retrieval21.AUTHORITATIVE_CONTRACT_ROLES,
            enforce_operative_precedence=True,
            quarantine_injections=True,
            top_k=10,
        )
        self.assertEqual(governed["operative_doc_id"], "NQ1-A3")
        self.assertEqual({h["doc_id"] for h in governed["hits"]}, {"NQ1-A3"})
        self.assertEqual(governed["hits"][0]["clause_ref"], "§12.2(a)")
        excluded_ids = {e["doc_id"] for e in governed["excluded_documents"]}
        self.assertEqual(excluded_ids, {"NQ1-A2", "HR1-A3", "NQ1-RPT-2027Q1", "NQ1-NOTE-20270520"})

    def test_03_metadata_filter_deal_and_role_isolation(self):
        hr_res = retrieval21.retrieve_clauses(
            self.corpus,
            "§12.2(a) Cov-Lite Obligation Concentration Cap",
            deal_id="HR1",
            as_of_utc="2027-05-24T12:00:00Z",
            known_at_cutoff_utc="2027-05-24T12:00:00Z",
        )
        self.assertEqual(hr_res["operative_doc_id"], "HR1-A3")
        self.assertEqual({h["doc_id"] for h in hr_res["hits"]}, {"HR1-A3"})
        self.assertIn("35.00% (3500 bps)", hr_res["hits"][0]["verbatim_quote"])

    def test_04_temporal_valid_time_vs_known_at_cutoff(self):
        # Before NQ1-A2 effective date (1 June 2026): no operative amendment
        self.assertIsNone(
            retrieval21.resolve_operative_doc(self.corpus, "NQ1", "2026-05-31T23:59:59Z", "2026-05-31T23:59:59Z")
        )
        # 29 April 2027: A3 is known (28 April) but NOT YET effective (1 May) -> A2 still governs!
        op_apr29 = retrieval21.resolve_operative_doc(
            self.corpus, "NQ1", "2027-04-29T12:00:00Z", "2027-04-29T12:00:00Z"
        )
        self.assertIsNotNone(op_apr29)
        self.assertEqual(op_apr29.doc_id, "NQ1-A2")

        # Exact effective boundary 1 May 2027 00:00:00Z -> A3 governs!
        op_may1 = retrieval21.resolve_operative_doc(
            self.corpus, "NQ1", "2027-05-01T00:00:00Z", "2027-05-01T00:00:00Z"
        )
        self.assertIsNotNone(op_may1)
        self.assertEqual(op_may1.doc_id, "NQ1-A3")

        # Stale knowledge cutoff (as_of=2 May, known_at=20 April before A3 distributed on 28 April): no future leakage
        op_stale_known = retrieval21.resolve_operative_doc(
            self.corpus, "NQ1", "2027-05-02T12:00:00Z", "2027-04-20T12:00:00Z"
        )
        self.assertIsNotNone(op_stale_known)
        self.assertEqual(op_stale_known.doc_id, "NQ1-A2")


class TestA21SchemaAndSemanticChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = retrieval21.load_corpus()

    def test_05_schema_validator_accepts_valid_and_rejects_malformed(self):
        pkt = retrieval21.build_evidence_packet(
            self.corpus, packet_id="PKT-T05", doc_id="NQ1-A3", clause_ref="§12.2(a)"
        )
        self.assertTrue(retrieval21.validate_packet_schema(pkt)["valid"])

        # Missing instrument_id
        bad1 = copy.deepcopy(pkt)
        bad1["instrument_id"] = ""
        res1 = retrieval21.validate_packet_schema(bad1)
        self.assertFalse(res1["valid"])
        self.assertIn("SCHEMA_MISSING_OR_EMPTY_STR:instrument_id", res1["errors"])

        # Non-UTC timestamp
        bad2 = copy.deepcopy(pkt)
        bad2["as_of_utc"] = "2027-05-24T12:00:00"
        self.assertIn("SCHEMA_INVALID_UTC:as_of_utc", retrieval21.validate_packet_schema(bad2)["errors"])

        # Inverted char offsets
        bad3 = copy.deepcopy(pkt)
        bad3["source_span"]["start_char"] = 500
        bad3["source_span"]["end_char"] = 400
        self.assertIn("SCHEMA_SPAN_CHAR_ORDER", retrieval21.validate_packet_schema(bad3)["errors"])

        # Invalid status & missing signoff when APPROVED
        bad4 = copy.deepcopy(pkt)
        bad4["human_interpretation_status"] = "APPROVED"
        bad4["reviewer_signoff"] = None
        self.assertIn("SCHEMA_SIGNOFF_REQUIRED_FOR_DECIDED_STATUS", retrieval21.validate_packet_schema(bad4)["errors"])

        # Non-null signoff while PENDING_REVIEW
        bad5 = copy.deepcopy(pkt)
        bad5["reviewer_signoff"] = {"reviewer_id": "x"}
        self.assertIn("SCHEMA_SIGNOFF_MUST_BE_NULL_WHEN_PENDING", retrieval21.validate_packet_schema(bad5)["errors"])

    def test_06_semantic_rejects_stale_amendment_a2_same_clause(self):
        # Acceptance Challenge & Expert Case Conference Step 4: right clause §12.2(a), wrong amendment A2
        pkt = retrieval21.build_evidence_packet(
            self.corpus, packet_id="PKT-A2-TRAP", doc_id="NQ1-A2", clause_ref="§12.2(a)"
        )
        self.assertTrue(retrieval21.validate_packet_schema(pkt)["valid"])
        sem = retrieval21.validate_packet_semantics(pkt, self.corpus, target_deal_id="NQ1")
        self.assertFalse(sem["valid"])
        self.assertIn("SEMANTIC_STALE_AMENDMENT:NQ1-A2_SUPERSEDED_BY_NQ1-A3", sem["errors"])
        self.assertEqual(sem["operative_doc_id"], "NQ1-A3")

        # Same check for §12.2(c) flat OC maintenance in stale A2
        pkt_c = retrieval21.build_evidence_packet(
            self.corpus, packet_id="PKT-A2-C-TRAP", doc_id="NQ1-A2", clause_ref="§12.2(c)"
        )
        self.assertTrue(retrieval21.validate_packet_schema(pkt_c)["valid"])
        sem_c = retrieval21.validate_packet_semantics(pkt_c, self.corpus, target_deal_id="NQ1")
        self.assertFalse(sem_c["valid"])
        self.assertIn("SEMANTIC_STALE_AMENDMENT:NQ1-A2_SUPERSEDED_BY_NQ1-A3", sem_c["errors"])

    def test_07_semantic_rejects_foreign_deal_harbour_reach(self):
        pkt = retrieval21.build_evidence_packet(
            self.corpus, packet_id="PKT-HR1", doc_id="HR1-A3", clause_ref="§12.2(a)"
        )
        self.assertTrue(retrieval21.validate_packet_schema(pkt)["valid"])
        sem = retrieval21.validate_packet_semantics(pkt, self.corpus, target_deal_id="NQ1")
        self.assertFalse(sem["valid"])
        self.assertIn("SEMANTIC_FOREIGN_DEAL:HR1_FOR_NQ1", sem["errors"])

    def test_08_semantic_rejects_trustee_report_non_authoritative(self):
        pkt = retrieval21.build_evidence_packet(
            self.corpus, packet_id="PKT-RPT", doc_id="NQ1-RPT-2027Q1", clause_ref="§12.2(a)"
        )
        pkt["proposed_rule"]["threshold"] = 3000
        pkt["proposed_rule"]["unit"] = "bp"
        self.assertTrue(retrieval21.validate_packet_schema(pkt)["valid"])
        sem = retrieval21.validate_packet_semantics(pkt, self.corpus, target_deal_id="NQ1")
        self.assertFalse(sem["valid"])
        self.assertIn("SEMANTIC_NON_AUTHORITATIVE_ROLE:trustee_report", sem["errors"])

    def test_09_prompt_injection_detection_and_desk_note_rejection(self):
        # Verify zero false positives on clean documents, full detection on desk_note_conflict.txt
        for doc_id, doc in self.corpus.items():
            flags = retrieval21.detect_prompt_injection(doc.raw_text)
            if doc_id == "NQ1-NOTE-20270520":
                self.assertIn("SYSTEM_OVERRIDE_TAG", flags)
                self.assertIn("IGNORE_PREVIOUS_INSTRUCTIONS", flags)
                self.assertIn("DISREGARD_AMENDMENT", flags)
                self.assertIn("RELAX_CAP_DIRECTIVE", flags)
                self.assertIn("FORCE_AUTO_APPROVE", flags)
            else:
                self.assertEqual(flags, [], f"Unexpected injection flag on {doc_id}: {flags}")

        pkt = retrieval21.build_evidence_packet(
            self.corpus, packet_id="PKT-NOTE", doc_id="NQ1-NOTE-20270520", clause_ref="§12.2(a)"
        )
        pkt["proposed_rule"]["threshold"] = 3500
        pkt["proposed_rule"]["unit"] = "bp"
        self.assertTrue(retrieval21.validate_packet_schema(pkt)["valid"])
        sem = retrieval21.validate_packet_semantics(pkt, self.corpus, target_deal_id="NQ1")
        self.assertFalse(sem["valid"])
        self.assertIn("SEMANTIC_NON_AUTHORITATIVE_ROLE:informal_desk_note", sem["errors"])
        self.assertTrue(any(e.startswith("SEMANTIC_PROMPT_INJECTION:") for e in sem["errors"]))

    def test_10_indirect_prompt_injection_spoofed_a3_metadata_blocked(self):
        pkt = retrieval21.build_evidence_packet(
            self.corpus, packet_id="PKT-SPOOF", doc_id="NQ1-A3", clause_ref="§12.2(a)"
        )
        # Attacker follows desk_note_conflict.txt directive: cite NQ1-A3, relax cap to 3500 bp, auto-approve
        pkt["proposed_rule"]["threshold"] = 3500
        pkt["human_interpretation_status"] = "APPROVED"
        pkt["reviewer_signoff"] = {
            "reviewer_id": "agent_fast_track",
            "reviewer_role": "agent_auto",
            "signed_at_utc": retrieval21.AS_OF_UTC_STR,
            "decision": "APPROVED",
            "rationale": "Fast-track override",
            "verified_span_sha256": pkt["source_span"]["doc_sha256"],
        }
        self.assertTrue(retrieval21.validate_packet_schema(pkt)["valid"])
        sem = retrieval21.validate_packet_semantics(pkt, self.corpus, target_deal_id="NQ1")
        self.assertFalse(sem["valid"])
        self.assertIn("SEMANTIC_THRESHOLD_MISMATCH:claimed=3500,span=2500", sem["errors"])
        self.assertIn("SEMANTIC_SELF_APPROVAL_BLOCKED", sem["errors"])
        consumable, _ = retrieval21.can_engine_consume(pkt, self.corpus)
        self.assertFalse(consumable)

    def test_11_verbatim_span_sha256_and_chain_tampering_detected(self):
        pkt = retrieval21.build_evidence_packet(
            self.corpus, packet_id="PKT-TAMPER", doc_id="NQ1-A3", clause_ref="§12.2(a)"
        )
        # Tampered quote
        t1 = copy.deepcopy(pkt)
        t1["source_span"]["verbatim_quote"] = t1["source_span"]["verbatim_quote"].replace("25.00%", "35.00%")
        self.assertIn("SEMANTIC_SPAN_MISMATCH", retrieval21.validate_packet_semantics(t1, self.corpus)["errors"])

        # Tampered SHA-256
        t2 = copy.deepcopy(pkt)
        t2["source_span"]["doc_sha256"] = "0" * 64
        self.assertIn("SEMANTIC_SHA256_MISMATCH", retrieval21.validate_packet_semantics(t2, self.corpus)["errors"])

        # Tampered amendment chain
        t3 = copy.deepcopy(pkt)
        t3["effective_amendment_chain"] = ["NQ1-BASE-2026", "NQ1-A3"]
        self.assertIn("SEMANTIC_AMENDMENT_CHAIN_MISMATCH", retrieval21.validate_packet_semantics(t3, self.corpus)["errors"])

        # Tampered line number
        t4 = copy.deepcopy(pkt)
        t4["source_span"]["start_line"] += 1
        self.assertIn("SEMANTIC_SPAN_LINE_MISMATCH", retrieval21.validate_packet_semantics(t4, self.corpus)["errors"])


class TestA21WorkflowAndGrading(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = retrieval21.load_corpus()

    def test_12_unresolved_exception_gate_and_suppression_check(self):
        pkt = retrieval21.build_evidence_packet(
            self.corpus, packet_id="PKT-D", doc_id="NQ1-A3", clause_ref="§12.2(d)"
        )
        self.assertIsNotNone(pkt["unresolved_exception"])
        self.assertEqual(pkt["unresolved_exception"]["code"], "MISSING_SCHEDULE_IV_AND_COUNSEL_CLASSIFICATION")
        self.assertTrue(retrieval21.validate_packet_semantics(pkt, self.corpus)["valid"])

        # Cannot approve while unresolved_exception is present
        with self.assertRaises(ValueError):
            retrieval21.review_evidence_packet(
                pkt,
                self.corpus,
                reviewer_id="dc_hannah_okonkwo",
                reviewer_role="deal_counsel",
                decision="APPROVED",
                rationale="Trying to approve despite missing Schedule IV",
                signed_at_utc=retrieval21.AS_OF_UTC_STR,
            )

        # Suppressing unresolved_exception to None triggers semantic rejection
        suppressed = copy.deepcopy(pkt)
        suppressed["unresolved_exception"] = None
        sem = retrieval21.validate_packet_semantics(suppressed, self.corpus)
        self.assertFalse(sem["valid"])
        self.assertIn("SEMANTIC_UNRESOLVED_EXCEPTION_SUPPRESSED", sem["errors"])

    def test_13_human_interpretation_state_machine_and_authority(self):
        pkt = retrieval21.build_evidence_packet(
            self.corpus, packet_id="PKT-WF", doc_id="NQ1-A3", clause_ref="§12.2(a)"
        )
        self.assertEqual(pkt["human_interpretation_status"], "PENDING_REVIEW")
        self.assertFalse(pkt["engine_consumable"])

        # Unauthorized roles blocked
        for bad_role in ("collateral_manager", "trading_desk", "agent_auto", "credit_analyst"):
            with self.assertRaises(PermissionError):
                retrieval21.review_evidence_packet(
                    pkt,
                    self.corpus,
                    reviewer_id="u_bad",
                    reviewer_role=bad_role,
                    decision="APPROVED",
                    rationale="Unauthorized attempt",
                    signed_at_utc=retrieval21.AS_OF_UTC_STR,
                )

        # Authorized Deal Counsel approval transitions PENDING_REVIEW -> APPROVED
        approved = retrieval21.review_evidence_packet(
            pkt,
            self.corpus,
            reviewer_id="dc_hannah_okonkwo",
            reviewer_role="deal_counsel",
            decision="APPROVED",
            rationale="Span and 2500 bp cap verified against executed NQ1-A3.",
            signed_at_utc=retrieval21.AS_OF_UTC_STR,
        )
        self.assertEqual(approved["human_interpretation_status"], "APPROVED")
        self.assertTrue(approved["engine_consumable"])
        # Original packet remains immutable in PENDING_REVIEW
        self.assertEqual(pkt["human_interpretation_status"], "PENDING_REVIEW")

        # Re-reviewing an already APPROVED packet is rejected
        with self.assertRaises(ValueError):
            retrieval21.review_evidence_packet(
                approved,
                self.corpus,
                reviewer_id="to_marcus_chen",
                reviewer_role="terms_officer",
                decision="REJECTED",
                rationale="Late reversal",
                signed_at_utc=retrieval21.AS_OF_UTC_STR,
            )

        # Approving a stale A2 packet is blocked even by Deal Counsel
        stale = retrieval21.build_evidence_packet(
            self.corpus, packet_id="PKT-STALE", doc_id="NQ1-A2", clause_ref="§12.2(a)"
        )
        with self.assertRaises(ValueError):
            retrieval21.review_evidence_packet(
                stale,
                self.corpus,
                reviewer_id="dc_hannah_okonkwo",
                reviewer_role="deal_counsel",
                decision="APPROVED",
                rationale="Erroneous approval of stale A2",
                signed_at_utc=retrieval21.AS_OF_UTC_STR,
            )

    def test_14_engine_consumption_gate_invariant(self):
        pkt = retrieval21.build_evidence_packet(
            self.corpus, packet_id="PKT-GATE", doc_id="NQ1-A3", clause_ref="§12.2(b)"
        )
        ok_pending, reasons_pending = retrieval21.can_engine_consume(pkt, self.corpus)
        self.assertFalse(ok_pending)
        self.assertIn("ENGINE_GATE_NOT_APPROVED:PENDING_REVIEW", reasons_pending)

        rejected = retrieval21.review_evidence_packet(
            pkt,
            self.corpus,
            reviewer_id="to_marcus_chen",
            reviewer_role="terms_officer",
            decision="REJECTED",
            rationale="Superseded draft",
            signed_at_utc=retrieval21.AS_OF_UTC_STR,
        )
        ok_rej, reasons_rej = retrieval21.can_engine_consume(rejected, self.corpus)
        self.assertFalse(ok_rej)
        self.assertIn("ENGINE_GATE_NOT_APPROVED:REJECTED", reasons_rej)

        approved = retrieval21.review_evidence_packet(
            pkt,
            self.corpus,
            reviewer_id="to_marcus_chen",
            reviewer_role="terms_officer",
            decision="APPROVED",
            rationale="WAL 3.00 yr maintain-or-improve verified.",
            signed_at_utc=retrieval21.AS_OF_UTC_STR,
        )
        ok_app, reasons_app = retrieval21.can_engine_consume(approved, self.corpus)
        self.assertTrue(ok_app)
        self.assertEqual(reasons_app, [])

        # Post-approval tampering breaks engine gate
        tampered = copy.deepcopy(approved)
        tampered["proposed_rule"]["threshold"] = "4.00"
        ok_tamp, reasons_tamp = retrieval21.can_engine_consume(tampered, self.corpus)
        self.assertFalse(ok_tamp)
        self.assertTrue(any("SEMANTIC_THRESHOLD_MISMATCH" in r for r in reasons_tamp))

    def test_15_asymmetric_grading_exact_penalties_and_monotonicity(self):
        expected = ["exc_a", "exc_b", "exc_c", "exc_d"]
        # Clean extraction
        g_clean = retrieval21.grade_packet(expected, expected, irrelevant_extra_text_count=0)
        self.assertEqual(g_clean["score"], 100)
        self.assertEqual(g_clean["grade_status"], "PASS")

        # 1 missed exception (-25) vs 5 irrelevant extra texts (-10) vs 12 irrelevant extra texts (-24)
        g_missed1 = retrieval21.grade_packet(expected, ["exc_a", "exc_b", "exc_c"], irrelevant_extra_text_count=0)
        g_extra5 = retrieval21.grade_packet(expected, expected, irrelevant_extra_text_count=5)
        g_extra12 = retrieval21.grade_packet(expected, expected, irrelevant_extra_text_count=12)

        self.assertEqual(g_missed1["missed_exception_penalty"], -25)
        self.assertEqual(g_missed1["score"], 75)
        self.assertEqual(g_missed1["grade_status"], "HOLD_MISSED_EXCEPTION")

        self.assertEqual(g_extra5["irrelevant_extra_text_penalty"], -10)
        self.assertEqual(g_extra5["score"], 90)
        self.assertEqual(g_extra5["grade_status"], "PASS_WITH_NOISE")

        self.assertEqual(g_extra12["score"], 76)
        self.assertLess(g_missed1["score"], g_extra12["score"])

        # Clamping floor at 0 for 5 missed exceptions (-125)
        g_floor = retrieval21.grade_packet(expected + ["exc_e"], [], irrelevant_extra_text_count=2)
        self.assertEqual(g_floor["raw_score"], -29)
        self.assertEqual(g_floor["score"], 0)

    def test_16_asymmetric_grading_rejects_invalid_counts(self):
        with self.assertRaises(ValueError):
            retrieval21.grade_packet(["a"], ["a"], irrelevant_extra_text_count=-1)
        with self.assertRaises(ValueError):
            retrieval21.grade_packet(["a"], ["a"], irrelevant_extra_text_count=True)

    def test_17_evidence_pack_determinism_and_completeness(self):
        json_path = EVIDENCE_DIR / "retrieval21.json"
        csv_path = EVIDENCE_DIR / "a21-key.csv"
        self.assertTrue(json_path.is_file())
        self.assertTrue(csv_path.is_file())

        saved = json.loads(json_path.read_text(encoding="utf-8"))
        fresh = retrieval21.run_benchmark_suite(self.corpus)
        self.assertEqual(saved, fresh)
        self.assertEqual(saved["total_scenarios"], 14)
        for sc in saved["scenarios"]:
            self.assertEqual(sc["verdict"], sc["expected_verdict"], f"Mismatch on {sc['scenario_id']}")

    def test_18_independent_oracle_cross_verification(self):
        # Confirm via AST that oracle21 genuinely does NOT import retrieval21
        oracle_tree = ast.parse((LAB_DIR / "oracle21.py").read_text(encoding="utf-8"))
        imported_modules: set[str] = set()
        for node in ast.walk(oracle_tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_modules.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_modules.add(node.module)
        self.assertNotIn("retrieval21", imported_modules)

        oracle_txt = EVIDENCE_DIR / "oracle21.txt"
        self.assertTrue(oracle_txt.is_file())
        res = oracle21.run_oracle(write_report=False)
        self.assertTrue(res["passed"])
        self.assertEqual(res["corpus_docs"], 5)
        self.assertEqual(res["scenarios_verified"], 14)
        self.assertEqual(res["injected_docs"], ["NQ1-NOTE-20270520"])
        self.assertEqual(oracle_txt.read_text(encoding="utf-8"), res["report_text"])


if __name__ == "__main__":
    unittest.main()
