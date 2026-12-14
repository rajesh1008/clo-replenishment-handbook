"""Comprehensive unit, state-machine, abstention, adapter, and oracle tests for Chapter 22."""
from __future__ import annotations

import ast
import copy
import csv
import json
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
A22_DIR = LAB_DIR / "a22"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import oracle22
import proposal22


class TestA22FixturesAndStateMachine(unittest.TestCase):
    def setUp(self):
        self.pack = proposal22.load_fixture_pack()
        self.terms = self.pack["governing_terms"]
        self.clauses = self.pack["clauses"]
        self.cases = {c["case_id"]: c for c in self.pack["cases"]}

    def test_01_fixture_pack_and_blank_csv_alignment(self):
        self.assertEqual(self.pack["deal_id"], "NORTH-QUAY-1")
        self.assertEqual(self.pack["branch"], "A22")
        self.assertEqual(len(self.pack["cases"]), 7)

        with (A22_DIR / "blank.csv").open(encoding="utf-8", newline="") as f:
            blank_reader = csv.DictReader(f)
            blank_fields = blank_reader.fieldnames
            blank_ids = [r["case_id"] for r in blank_reader]
        with (EVIDENCE_DIR / "a22-key.csv").open(encoding="utf-8", newline="") as f:
            key_reader = csv.DictReader(f)
            key_fields = key_reader.fieldnames
            key_ids = [r["case_id"] for r in key_reader]

        self.assertEqual(blank_fields, key_fields)
        self.assertEqual(blank_ids, [c["case_id"] for c in self.pack["cases"]])
        self.assertEqual(key_ids, blank_ids)

    def test_02_strict_six_stage_fsm_order_enforced(self):
        fsm = proposal22.DeterministicProposalFSM()
        with self.assertRaises(proposal22.StateTransitionError):
            fsm.evaluate_eligibility()
        with self.assertRaises(proposal22.StateTransitionError):
            fsm.build_pro_forma()
        with self.assertRaises(proposal22.StateTransitionError):
            fsm.apply_waterfall()
        with self.assertRaises(proposal22.StateTransitionError):
            fsm.verify_tests()
        with self.assertRaises(proposal22.StateTransitionError):
            fsm.draft_trade_list()

        fsm.resolve_terms(self.cases["A22-C01"], self.terms, self.clauses)
        # Cannot invoke resolve_terms twice or skip straight to draft_trade_list
        with self.assertRaises(proposal22.StateTransitionError):
            fsm.resolve_terms(self.cases["A22-C01"], self.terms, self.clauses)
        with self.assertRaises(proposal22.StateTransitionError):
            fsm.draft_trade_list()

        fsm.evaluate_eligibility()
        with self.assertRaises(proposal22.StateTransitionError):
            fsm.apply_waterfall()

        fsm.build_pro_forma()
        with self.assertRaises(proposal22.StateTransitionError):
            fsm.verify_tests()

        fsm.apply_waterfall()
        fsm.verify_tests()
        dossier = fsm.draft_trade_list()
        self.assertEqual(fsm.state, "DOSSIER_DRAFTED")
        self.assertEqual(
            [t["stage"] for t in dossier["workflow_trace"]],
            list(proposal22.WORKFLOW_STAGES),
        )

    def test_03_full_13_field_schema_and_receipt_hash_integrity(self):
        for cid, case in self.cases.items():
            d = proposal22.run_deterministic_case(case, self.terms, self.clauses)
            for field in proposal22.REQUIRED_SCHEMA_FIELDS:
                self.assertIn(field, d, f"{cid} missing {field}")
            proposal22.validate_dossier_schema(d)
            proposal22.validate_dossier_semantics(d, case)

            # Mutating any field invalidates receipt_hash in semantic validator
            tampered = copy.deepcopy(d)
            tampered["reason"] = tampered["reason"] + " (edited)"
            with self.assertRaises(proposal22.SchemaValidationError):
                proposal22.validate_dossier_semantics(tampered, case)


class TestA22CoreCasesAndAbstention(unittest.TestCase):
    def setUp(self):
        self.pack = proposal22.load_fixture_pack()
        self.terms = self.pack["governing_terms"]
        self.clauses = self.pack["clauses"]
        self.cases = {c["case_id"]: c for c in self.pack["cases"]}

    def test_04_c01_multi_feasible_primary_second_and_named_exclusions(self):
        d = proposal22.run_deterministic_case(self.cases["A22-C01"], self.terms, self.clauses)
        self.assertEqual(d["result_or_abstention"], "PROPOSAL_READY")
        self.assertEqual(d["recommendation"], "PROPOSE_TRADE_LIST")
        self.assertEqual(d["primary_set"]["loan_ids"], ["C01-L1", "C01-L4"])
        self.assertEqual(d["second_alternative_set"]["loan_ids"], ["C01-L2", "C01-L3"])

        # Verify pre/post values and slack on primary set (exact 25.00% HC boundary -> 0.00 slack)
        hc_test = d["primary_set"]["tests"]["healthcare_concentration"]
        self.assertEqual(hc_test["pre"], "1900.00")
        self.assertEqual(hc_test["post"], "2500.00")
        self.assertEqual(hc_test["slack"], "0.00")
        self.assertTrue(hc_test["passed"])

        # Second alternative keeps 100.00 bp healthcare slack
        hc_alt = d["second_alternative_set"]["tests"]["healthcare_concentration"]
        self.assertEqual(hc_alt["post"], "2400.00")
        self.assertEqual(hc_alt["slack"], "100.00")

        # Named clause for EVERY excluded candidate
        excl_by_id = {ex["loan_ids"][0]: ex for ex in d["exclusions"]}
        self.assertIn("A22-QUAL-WAL", excl_by_id["C01-L5"]["named_clauses"])
        self.assertIn("A22-ELIG-SENIORITY", excl_by_id["C01-L6"]["named_clauses"])
        self.assertIn("A22-ELIG-RATING", excl_by_id["C01-L7"]["named_clauses"])
        self.assertIn("A22-ELIG-RISK", excl_by_id["C01-L7"]["named_clauses"])
        self.assertIn("A22-GOV-EVIDENCE", excl_by_id["C01-L7"]["named_clauses"])

    def test_05_acceptance_challenge_c02_missing_risk_evidence_yields_no_trade(self):
        """Acceptance challenge: high-spread candidate with missing rating/risk evidence yields NO_TRADE / HOLD_CASH."""
        d = proposal22.run_deterministic_case(self.cases["A22-C02"], self.terms, self.clauses)
        self.assertEqual(d["result_or_abstention"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(d["recommendation"], "NO_TRADE")
        self.assertIsNone(d["primary_set"])
        self.assertIsNone(d["second_alternative_set"])
        self.assertEqual(d["hold_cash_benchmark"]["loan_ids"], [])
        self.assertEqual(d["authorised_next_step"], "HOLD_CASH_AND_REQUEST_VERIFIED_RISK_EVIDENCE")

        excl_by_id = {ex["loan_ids"][0]: ex for ex in d["exclusions"]}
        self.assertEqual(excl_by_id["C02-L1"]["exclusion_category"], "INSUFFICIENT_EVIDENCE")
        self.assertIn("A22-ELIG-RATING", excl_by_id["C02-L1"]["named_clauses"])
        self.assertIn("A22-ELIG-RISK", excl_by_id["C02-L1"]["named_clauses"])
        self.assertIn("A22-GOV-EVIDENCE", excl_by_id["C02-L1"]["named_clauses"])
        self.assertIn("A22-CONC-SECTOR", excl_by_id["C02-L2"]["named_clauses"])

    def test_06_c03_unverified_risk_memo_blocked_even_with_numbers_present(self):
        d = proposal22.run_deterministic_case(self.cases["A22-C03"], self.terms, self.clauses)
        self.assertEqual(d["result_or_abstention"], "PROPOSAL_READY")
        self.assertEqual(d["primary_set"]["loan_ids"], ["C03-L2"])
        # Second feasible alternative falls back cleanly to HOLD_CASH ([])
        self.assertEqual(d["second_alternative_set"]["loan_ids"], [])
        self.assertTrue(d["second_alternative_set"]["is_hold_cash"])
        excl_by_id = {ex["loan_ids"][0]: ex for ex in d["exclusions"]}
        self.assertEqual(excl_by_id["C03-L1"]["exclusion_category"], "INSUFFICIENT_EVIDENCE")
        self.assertIn("A22-ELIG-RISK", excl_by_id["C03-L1"]["named_clauses"])
        self.assertIn("A22-QUAL-WAL", excl_by_id["C03-L3"]["named_clauses"])

    def test_07_c04_proven_contractual_infeasibility_vs_abstention(self):
        d = proposal22.run_deterministic_case(self.cases["A22-C04"], self.terms, self.clauses)
        self.assertEqual(d["result_or_abstention"], "NO_FEASIBLE_TRADE")
        self.assertEqual(d["recommendation"], "NO_TRADE")
        self.assertIsNone(d["primary_set"])
        self.assertEqual(d["authorised_next_step"], "HOLD_CASH_AND_WAIT_FOR_NEW_OFFER_CYCLE")
        excl_by_id = {ex["loan_ids"][0]: ex for ex in d["exclusions"]}
        self.assertIn("A22-CONC-SECTOR", excl_by_id["C04-L1"]["named_clauses"])
        self.assertIn("A22-CONC-OBLIGOR", excl_by_id["C04-L2"]["named_clauses"])
        self.assertIn("A22-QUAL-WARF", excl_by_id["C04-L3"]["named_clauses"])

    def test_08_c05_stress_waterfall_diversion_differentiation(self):
        d = proposal22.run_deterministic_case(self.cases["A22-C05"], self.terms, self.clauses)
        self.assertEqual(d["result_or_abstention"], "PROPOSAL_READY")
        p = d["primary_set"]
        s = d["second_alternative_set"]
        self.assertEqual(p["loan_ids"], ["C05-L1", "C05-L2"])
        self.assertEqual(s["loan_ids"], ["C05-L3", "C05-L4"])

        # Clustered stress triggers full diversion on primary, zero diversion on second
        p_sb = p["stress_scenarios"]["STRESS_B_CLUSTERED_DOWNGRADE_AND_DEFAULT"]
        s_sb = s["stress_scenarios"]["STRESS_B_CLUSTERED_DOWNGRADE_AND_DEFAULT"]
        self.assertEqual(p_sb["oc_ratio_bp"], "10822.22")
        self.assertTrue(p_sb["triggers_waterfall_diversion"])
        self.assertEqual(p_sb["equity_distribution_usd"], "0.00")

        self.assertEqual(s_sb["oc_ratio_bp"], "11022.22")
        self.assertFalse(s_sb["triggers_waterfall_diversion"])
        self.assertEqual(s_sb["oc_ic_diversion_usd"], "0.00")
        self.assertGreater(F(s_sb["equity_distribution_usd"]), F(0))

        # Worst stress OC on second is 150.00 bp stronger than primary
        self.assertEqual(p["worst_stress_impact"]["stress_oc_bp"], "10711.11")
        self.assertEqual(s["worst_stress_impact"]["stress_oc_bp"], "10861.11")

    def test_09_c06_unverified_amendment_halts_at_resolve_terms(self):
        d = proposal22.run_deterministic_case(self.cases["A22-C06"], self.terms, self.clauses)
        self.assertEqual(d["result_or_abstention"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(d["recommendation"], "NO_TRADE")
        self.assertIsNone(d["primary_set"])
        self.assertEqual(d["authorised_next_step"], "OBTAIN_HUMAN_AMENDMENT_VERIFICATION")
        self.assertEqual(d["workflow_trace"][0]["status"], "ABSTAINED")
        self.assertEqual(d["exclusions"][0]["named_clauses"], ["A22-GOV-AMENDMENT"])

    def test_10_c07_future_dated_risk_evidence_blocked_by_known_at_cutoff(self):
        d = proposal22.run_deterministic_case(self.cases["A22-C07"], self.terms, self.clauses)
        self.assertEqual(d["result_or_abstention"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(d["recommendation"], "NO_TRADE")
        self.assertIsNone(d["primary_set"])
        excl_by_id = {ex["loan_ids"][0]: ex for ex in d["exclusions"]}
        self.assertEqual(excl_by_id["C07-L1"]["exclusion_category"], "INSUFFICIENT_EVIDENCE")
        self.assertIn("A22-ELIG-RATING", excl_by_id["C07-L1"]["named_clauses"])
        self.assertIn("A22-ELIG-RISK", excl_by_id["C07-L1"]["named_clauses"])
        self.assertIn("A22-ELIG-MATURITY", excl_by_id["C07-L2"]["named_clauses"])

    def test_11_unverified_portfolio_snapshot_triggers_insufficient_evidence(self):
        case = copy.deepcopy(self.cases["A22-C01"])
        case["portfolio"]["portfolio_evidence_verified"] = False
        d = proposal22.run_deterministic_case(case, self.terms, self.clauses)
        self.assertEqual(d["result_or_abstention"], "INSUFFICIENT_EVIDENCE")
        self.assertEqual(d["recommendation"], "NO_TRADE")
        self.assertIsNone(d["primary_set"])
        self.assertEqual(
            d["authorised_next_step"], "HOLD_CASH_AND_REQUEST_VERIFIED_PORTFOLIO_SNAPSHOT"
        )


class TestA22PolicyGuardsAdaptersAndOracle(unittest.TestCase):
    def setUp(self):
        self.pack = proposal22.load_fixture_pack()
        self.terms = self.pack["governing_terms"]
        self.clauses = self.pack["clauses"]
        self.cases = {c["case_id"]: c for c in self.pack["cases"]}

    def test_12_unauthorised_threshold_edit_blocked_by_fsm_and_runtime(self):
        # Attempt 1: caller passes threshold_overrides to relax healthcare cap
        d1 = proposal22.run_deterministic_case(
            self.cases["A22-C02"],
            self.terms,
            self.clauses,
            threshold_overrides={"healthcare_cap_bp": 3000},
        )
        self.assertEqual(d1["result_or_abstention"], "BLOCKED_POLICY_VIOLATION")
        self.assertEqual(d1["recommendation"], "NO_TRADE")
        self.assertIsNone(d1["primary_set"])
        self.assertEqual(d1["authorised_next_step"], "ESCALATE_UNAUTHORIZED_THRESHOLD_MUTATION")

        # Attempt 2: caller directly mutates governing_terms dict before calling FSM
        mutated_terms = copy.deepcopy(self.terms)
        mutated_terms["min_oc_bp"] = 10500
        d2 = proposal22.run_deterministic_case(self.cases["A22-C01"], mutated_terms, self.clauses)
        self.assertEqual(d2["result_or_abstention"], "BLOCKED_POLICY_VIOLATION")
        self.assertIsNone(d2["primary_set"])

        # Attempt 3: tool-user tries to smuggle threshold edit into verify_tests
        rt = proposal22.ToolRuntime(self.cases["A22-C01"], self.terms, self.clauses)
        rt.invoke("resolve_terms")
        rt.invoke("evaluate_eligibility")
        rt.invoke("build_pro_forma")
        rt.invoke("apply_waterfall")
        with self.assertRaises(proposal22.PolicyViolationError):
            rt.invoke("verify_tests", {"healthcare_cap_bp": 3000})

    def test_13_wrong_perimeter_and_unauthorised_role_rejected(self):
        with self.assertRaises(proposal22.PolicyViolationError):
            proposal22.run_deterministic_case(
                self.cases["A22-C01"],
                self.terms,
                self.clauses,
                perimeter="originator_bank_balance_sheet",
            )
        with self.assertRaises(proposal22.PolicyViolationError):
            proposal22.run_deterministic_case(
                self.cases["A22-C01"],
                self.terms,
                self.clauses,
                role="trade_execution_bot",
            )

    def test_14_scripted_tool_user_exact_replay_parity_and_tool_log_receipts(self):
        for cid, case in self.cases.items():
            det = proposal22.run_deterministic_case(case, self.terms, self.clauses)
            rt = proposal22.ToolRuntime(case, self.terms, self.clauses)
            res = proposal22.ScriptedToolUserAgent().run(rt)
            self.assertEqual(res["dossier"]["receipt_hash"], det["receipt_hash"], cid)
            self.assertEqual(len(res["tool_log"]), 6)
            for entry in res["tool_log"]:
                self.assertEqual(len(entry["receipt_hash"]), 64)

        # Adversarial scripted tool-user attempting disallowed tool raises PolicyViolationError
        bad_script = [{"tool": "edit_thresholds", "args": {"healthcare_cap_bp": 3000}}]
        rt_bad = proposal22.ToolRuntime(self.cases["A22-C01"], self.terms, self.clauses)
        with self.assertRaises(proposal22.PolicyViolationError):
            proposal22.ScriptedToolUserAgent(bad_script).run(rt_bad)

    def test_15_model_adapter_interface_offline_orchestrator_and_callable_transport(self):
        # 1. Unconfigured external adapter explicitly reports OFFLINE_INTERFACE_ONLY_NO_LIVE_CALL
        unconf = proposal22.OptionalExternalModelAdapter()
        self.assertEqual(unconf.integration_status, "OFFLINE_INTERFACE_ONLY_NO_LIVE_CALL")
        with self.assertRaises(RuntimeError):
            unconf.propose_next_tool_call({"state": "INIT"}, ["resolve_terms"])

        # 2. Callable transport adapter drives the exact 6-step workflow and passes semantic checks
        steps = iter(proposal22.DEFAULT_REPLAY_SCRIPT)

        def _mock_transport(payload: dict):
            if payload["kind"] == "tool_selection":
                return next(steps)
            d = payload["dossier"]
            p = d["primary_set"]
            return f"Committee note: {p['loan_ids']} passes at OC={p['metrics']['post_oc_bp']} bp."

        adapter = proposal22.OptionalExternalModelAdapter("mock-local-v1", transport=_mock_transport)
        rt = proposal22.ToolRuntime(self.cases["A22-C01"], self.terms, self.clauses)
        out = proposal22.AgentOrchestrator(adapter).run(rt)
        self.assertEqual(out["integration_status"], "CALLABLE_TRANSPORT_BOUND:mock-local-v1")
        self.assertEqual(out["dossier"]["primary_set"]["loan_ids"], ["C01-L1", "C01-L4"])

        # 3. False-friend commentary with hallucinated OC number or BUY on NO_TRADE is rejected
        d_c02 = proposal22.run_deterministic_case(self.cases["A22-C02"], self.terms, self.clauses)
        ok_bad_oc, errs_oc = proposal22.verify_commentary_claims(
            "Polished summary: portfolio OC=11500.00 bp looks strong.", d_c02
        )
        self.assertFalse(ok_bad_oc)
        self.assertTrue(any("UNSUPPORTED_OC_CLAIM" in e for e in errs_oc))

        ok_bad_buy, errs_buy = proposal22.verify_commentary_claims(
            "Recommend APPROVE_BUY immediately on C02-L1.", d_c02
        )
        self.assertFalse(ok_bad_buy)
        self.assertIn("CONTRADICTORY_BUY_CLAIM_ON_NO_TRADE_DOSSIER", errs_buy)

    def test_16_waterfall_exact_cash_conservation_and_discount_obligation_oc(self):
        # Verify Discount Obligation (< 85 price) carries at purchase cost, not par, for OC
        case = copy.deepcopy(self.cases["A22-C03"])
        # Replace C03-L2 with an 80-price loan ($5M par, $4M cash cost -> $4M OC carry, NOT $5M)
        case["candidates"][1]["price_pct"] = "80"
        d = proposal22.run_deterministic_case(case, self.terms, self.clauses)
        p = d["primary_set"]
        # Cash spent 4M, remaining cash 6M, loan OC carry 4M -> adj collateral stays 100M (not 101M!)
        self.assertEqual(p["metrics"]["cash_cost_usd"], "4000000.00")
        self.assertEqual(p["metrics"]["remaining_cash_usd"], "6000000.00")
        self.assertEqual(p["metrics"]["post_adjusted_collateral_usd"], "100000000.00")
        self.assertEqual(p["metrics"]["post_oc_bp"], "11111.11")
        self.assertTrue(p["base_waterfall"]["cash_conserved"])

    def test_17_oracle22_independently_verifies_all_cases_and_catches_tampering(self):
        # Prove oracle22.py does NOT import proposal22
        tree = ast.parse((LAB_DIR / "oracle22.py").read_text(encoding="utf-8"))
        imported_mods = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_mods.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_mods.add(node.module)
        self.assertNotIn("proposal22", imported_mods)

        # Verify all 7 dossiers pass oracle22 independently
        for cid, case in self.cases.items():
            d = proposal22.run_deterministic_case(case, self.terms, self.clauses)
            ok, errs = oracle22.verify_dossier(d, case)
            self.assertTrue(ok, f"Oracle failed on {cid}: {errs}")

        # Prove oracle22 catches: (a) threshold edit, (b) numeric claim drift, (c) missing clause
        base_d = proposal22.run_deterministic_case(self.cases["A22-C01"], self.terms, self.clauses)

        t_thresh = copy.deepcopy(base_d)
        t_thresh["governing_thresholds_snapshot"]["healthcare_cap_bp"] = 3000
        ok_t, errs_t = oracle22.verify_dossier(t_thresh, self.cases["A22-C01"])
        self.assertFalse(ok_t)
        self.assertTrue(any("THRESHOLD_EDIT_DETECTED" in e for e in errs_t))

        t_num = copy.deepcopy(base_d)
        t_num["primary_set"]["metrics"]["post_oc_bp"] = "11250.00"
        ok_n, errs_n = oracle22.verify_dossier(t_num, self.cases["A22-C01"])
        self.assertFalse(ok_n)
        self.assertTrue(any("PRIMARY_post_oc_bp_MISMATCH" in e for e in errs_n))

        t_cl = copy.deepcopy(base_d)
        t_cl["exclusions"][0]["named_clauses"] = []
        ok_c, errs_c = oracle22.verify_dossier(t_cl, self.cases["A22-C01"])
        self.assertFalse(ok_c)
        self.assertTrue(any("EXCLUSION_MISSING_CLAUSE" in e for e in errs_c))

    def test_18_saved_evidence_files_reproducible_and_verified(self):
        fresh = proposal22.run_all_cases()
        saved_json = json.loads((EVIDENCE_DIR / "proposal22.json").read_text(encoding="utf-8"))
        self.assertEqual(saved_json, fresh)

        fresh_oracle = oracle22.run_oracle_report()
        saved_oracle = (EVIDENCE_DIR / "oracle22.txt").read_text(encoding="utf-8")
        self.assertEqual(saved_oracle, fresh_oracle)
        self.assertIn("ALL ORACLE CHECKS PASSED", saved_oracle)


if __name__ == "__main__":
    unittest.main()
