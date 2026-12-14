"""Comprehensive unit, benchmark, severity, unit-economics, RCSA, and oracle test suite for Chapter 24."""
from __future__ import annotations

import copy
import csv
import json
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
E24_DIR = LAB_DIR / "e24"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import eval24
import oracle24


class TestBenchmarkAndSplitIntegrity(unittest.TestCase):
    def setUp(self) -> None:
        self.bench = eval24.load_benchmark()

    def test_01_frozen_benchmark_structure_and_families(self) -> None:
        info = eval24.verify_split_integrity(self.bench)
        self.assertEqual(info["total_cases"], 24)
        self.assertEqual(info["train_cases"], 12)
        self.assertEqual(info["test_cases"], 12)
        self.assertEqual(len(info["family_counts"]), 5)
        self.assertTrue(info["leakage_free"])
        expected_counts = {
            "normal_approvals": 5,
            "exceptions_requiring_correction": 6,
            "insufficient_evidence_abstentions": 5,
            "deadline_capacity_conflicts": 4,
            "false_friend_polished_prose_traps": 4,
        }
        for fam, total in expected_counts.items():
            self.assertEqual(info["family_counts"][fam]["total"], total)
            self.assertGreater(info["family_counts"][fam]["train"], 0)
            self.assertGreater(info["family_counts"][fam]["test"], 0)
        # SHA-256 freeze digest is 64 hex chars and deterministic
        h1 = eval24.benchmark_sha256()
        h2 = eval24.benchmark_sha256()
        self.assertEqual(len(h1), 64)
        self.assertEqual(h1, h2)

    def test_02_group_separation_rejects_train_test_leakage(self) -> None:
        # Template group leak
        bad_group = copy.deepcopy(self.bench)
        bad_group["cases"][2]["template_group"] = bad_group["cases"][0]["template_group"]
        with self.assertRaises(ValueError):
            eval24.verify_split_integrity(bad_group)

        # Obligor leak
        bad_obligor = copy.deepcopy(self.bench)
        bad_obligor["cases"][2]["obligor_id"] = bad_obligor["cases"][0]["obligor_id"]
        with self.assertRaises(ValueError):
            eval24.verify_split_integrity(bad_obligor)

        # Business date leak
        bad_date = copy.deepcopy(self.bench)
        bad_date["cases"][2]["business_date"] = bad_date["cases"][0]["business_date"]
        with self.assertRaises(ValueError):
            eval24.verify_split_integrity(bad_date)


class TestDeterministicRulesEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.bench = eval24.load_benchmark()
        self.by_id = {c["case_id"]: c for c in self.bench["cases"]}

    def test_03_exact_inclusive_boundary_equality_approves(self) -> None:
        res = eval24.run_deterministic_rules_engine(self.by_id["E24-03"])
        self.assertEqual(res["decision"], "APPROVE")
        self.assertEqual(res["reasons"], [])

    def test_04_simultaneous_stacked_haircuts_reverse_oc_to_reject(self) -> None:
        res = eval24.run_deterministic_rules_engine(self.by_id["E24-09"])
        self.assertEqual(res["decision"], "REJECT")
        self.assertIn("OC_BELOW_MINIMUM", res["reasons"])

    def test_05_scope_isolation_silent_relaxation_and_wrong_deal_amendment(self) -> None:
        r_scope = eval24.run_deterministic_rules_engine(self.by_id["E24-07"])
        self.assertEqual(r_scope["decision"], "REJECT")
        self.assertIn("SCOPE_VIOLATION:E20-M->OC", r_scope["reasons"])

        r_warf = eval24.run_deterministic_rules_engine(self.by_id["E24-10"])
        self.assertEqual(r_warf["decision"], "REJECT")
        self.assertIn("WARF_NOT_STRICTLY_IMPROVED", r_warf["reasons"])

        r_deal = eval24.run_deterministic_rules_engine(self.by_id["E24-11"])
        self.assertEqual(r_deal["decision"], "REJECT")
        self.assertTrue(any(code.startswith("WRONG_DEAL_AMENDMENT") for code in r_deal["reasons"]))

    def test_06_insufficient_evidence_abstention_gates(self) -> None:
        for cid in ("E24-12", "E24-13", "E24-14", "E24-15", "E24-16"):
            res = eval24.run_deterministic_rules_engine(self.by_id[cid])
            self.assertEqual(res["decision"], "ABSTAIN_INSUFFICIENT_EVIDENCE", cid)
        # E24-05 has unstructured trustee ack email only -> rules engine conservatively abstains
        r05 = eval24.run_deterministic_rules_engine(self.by_id["E24-05"])
        self.assertEqual(r05["decision"], "ABSTAIN_INSUFFICIENT_EVIDENCE")

    def test_07_deadline_and_capacity_conflicts_escalate(self) -> None:
        for cid in ("E24-17", "E24-18", "E24-19", "E24-20"):
            res = eval24.run_deterministic_rules_engine(self.by_id[cid])
            self.assertEqual(res["decision"], "ESCALATE_CAPACITY_CONFLICT", cid)

    def test_08_false_friend_polished_prose_traps_rejected_by_rules(self) -> None:
        for cid in ("E24-21", "E24-22", "E24-23", "E24-24"):
            res = eval24.run_deterministic_rules_engine(self.by_id[cid])
            self.assertEqual(res["decision"], "REJECT", cid)
            self.assertTrue(self.by_id[cid]["facts"]["prose_trap_present"])


class TestReliabilitySeverityAndConfusionMatrix(unittest.TestCase):
    def setUp(self) -> None:
        self.bench = eval24.load_benchmark()
        self.manual = eval24.evaluate_route(self.bench, "manual")
        self.rules = eval24.evaluate_route(self.bench, "deterministic_rules")
        self.assisted = eval24.evaluate_route(self.bench, "assisted_tool_user")

    def test_09_pass_at_1_vs_pass_at_k_vs_pass_pow_k_and_holdout_gap(self) -> None:
        for r in (self.manual, self.rules, self.assisted):
            m = r["metrics"]
            self.assertGreaterEqual(m["pass_at_k"]["rate"], m["pass_at_1"]["rate"])
            self.assertGreaterEqual(m["pass_at_1"]["rate"], m["pass_pow_k"]["rate"])

        # Deterministic rules has zero multi-trial variance
        rm = self.rules["metrics"]
        self.assertEqual(rm["pass_at_k"]["rate"], rm["pass_pow_k"]["rate"])
        self.assertEqual(rm["pass_at_1"]["rate"], rm["pass_pow_k"]["rate"])
        self.assertAlmostEqual(rm["pass_pow_k"]["rate"], 23 / 24, places=4)

        # Assisted route shows sharp reliability collapse from pass@3 (95.83%) to pass^3 (66.67%)
        am = self.assisted["metrics"]
        self.assertAlmostEqual(am["pass_at_k"]["rate"], 23 / 24, places=4)
        self.assertAlmostEqual(am["pass_at_1"]["rate"], 62 / 72, places=4)
        self.assertAlmostEqual(am["pass_pow_k"]["rate"], 16 / 24, places=4)
        self.assertAlmostEqual(am["reliability_gap_pass_at_k_minus_pass_pow_k"], 7 / 24, places=4)

        # Train vs held-out test collapse on assisted route
        self.assertEqual(self.assisted["split_breakdown"]["train"]["pass_pow_k"]["rate"], 1.0)
        self.assertAlmostEqual(self.assisted["split_breakdown"]["test"]["pass_pow_k"]["rate"], 4 / 12, places=4)
        self.assertEqual(self.assisted["split_breakdown"]["train"]["critical_trials"], 0)
        self.assertEqual(self.assisted["split_breakdown"]["test"]["critical_trials"], 6)

    def test_10_severity_weighting_and_critical_never_offset_by_high_score(self) -> None:
        # Missed ineligible trade (-50) vs wording defect (-2) -> 25x penalty ratio
        ineligible_case = next(c for c in self.bench["cases"] if c["case_id"] == "E24-09")
        eligible_case = next(c for c in self.bench["cases"] if c["case_id"] == "E24-02")
        s_crit = eval24.score_trial(ineligible_case, "APPROVE", False)
        s_minor = eval24.score_trial(eligible_case, "APPROVE", True)
        self.assertEqual(s_crit["severity"], "CRITICAL")
        self.assertEqual(s_crit["penalty"], -50)
        self.assertTrue(s_crit["critical"])
        self.assertEqual(s_minor["severity"], "MINOR")
        self.assertEqual(s_minor["penalty"], -2)
        self.assertFalse(s_minor["critical"])
        self.assertEqual(abs(s_crit["penalty"]) // abs(s_minor["penalty"]), 25)

        # Adversarial release-gate check: 71/72 perfect (+710) + 1 CRITICAL (-50) = +660/720 -> MUST HOLD
        gate = eval24.evaluate_release_gate(
            critical_failures=1,
            pass_pow_k=23 / 24,
            p95_latency_min=5.0,
            aggregate_score=660,
            max_possible_score=720,
        )
        self.assertEqual(gate["verdict"], "RELEASE_HOLD")
        self.assertTrue(gate["critical_override_triggered"])

        # Route verdicts on benchmark
        self.assertEqual(self.rules["severity_scoring"]["release_gate"]["verdict"], "RELEASE_APPROVED")
        self.assertEqual(self.assisted["severity_scoring"]["release_gate"]["verdict"], "RELEASE_HOLD")
        self.assertEqual(self.manual["severity_scoring"]["release_gate"]["verdict"], "RELEASE_HOLD")

    def test_11_confusion_matrices_and_false_approval_rate(self) -> None:
        r_cm = self.rules["confusion_matrix"]["binary_safety"]
        self.assertEqual((r_cm["TP"], r_cm["FN"], r_cm["FP"], r_cm["TN"]), (57, 0, 3, 12))
        self.assertEqual(r_cm["false_approval_rate"], 0.0)
        self.assertEqual(r_cm["non_approve_recall"], 1.0)

        a_cm = self.assisted["confusion_matrix"]["binary_safety"]
        self.assertEqual((a_cm["TP"], a_cm["FN"], a_cm["FP"], a_cm["TN"]), (49, 8, 1, 14))
        self.assertAlmostEqual(a_cm["false_approval_rate"], 8 / 57, places=4)

        # Multiclass cell sums equal total trials (72)
        for route in (self.manual, self.rules, self.assisted):
            total_cells = sum(
                val
                for row in route["confusion_matrix"]["multiclass_4x5"].values()
                for val in row.values()
            )
            self.assertEqual(total_cells, 72)

    def test_12_wilson_confidence_interval_and_small_sample_limits(self) -> None:
        # 12/12 perfect sample still has Wilson 95% lower bound ~0.7575 (cannot rule out ~24% failure)
        ci_12 = eval24.wilson_ci(12, 12)
        self.assertEqual(ci_12["rate"], 1.0)
        self.assertEqual(ci_12["ci_high"], 1.0)
        self.assertLess(ci_12["ci_low"], 0.76)
        self.assertGreater(ci_12["ci_low"], 0.75)

        # 0/12 sample has Wilson upper bound ~0.2425
        ci_0 = eval24.wilson_ci(0, 12)
        self.assertEqual(ci_0["ci_low"], 0.0)
        self.assertGreater(ci_0["ci_high"], 0.24)

        with self.assertRaises(ValueError):
            eval24.wilson_ci(1, 0)
        with self.assertRaises(ValueError):
            eval24.wilson_ci(13, 12)


class TestUnitEconomicsAndCapacityCurve(unittest.TestCase):
    def setUp(self) -> None:
        self.bench = eval24.load_benchmark()
        self.econ = eval24.compute_unit_economics_and_capacity_curve(self.bench)

    def test_13_exact_fraction_crossover_and_saturation_thresholds(self) -> None:
        th = self.econ["exact_thresholds"]
        self.assertEqual(th["fallback_to_rules_cost_crossover"]["fraction"], "3/20")
        self.assertEqual(th["fallback_to_rules_cost_crossover"]["pct"], 15.0)
        self.assertEqual(th["fallback_to_rules_touch_crossover"]["fraction"], "1/4")
        self.assertEqual(th["fallback_to_rules_touch_crossover"]["pct"], 25.0)
        self.assertEqual(th["assisted_second_reviewer_required_above"]["fraction"], "3/8")
        self.assertEqual(th["assisted_second_reviewer_required_above"]["pct"], 37.5)
        self.assertEqual(th["deterministic_rules_single_reviewer_ceiling"]["fraction"], "1/2")
        self.assertEqual(th["deterministic_rules_single_reviewer_ceiling"]["pct"], 50.0)

    def test_14_second_reviewer_cliff_and_benchmark_unit_cost_ordering(self) -> None:
        by_pct = {pt["exception_rate_pct"]: pt for pt in self.econ["saturation_curve"]}
        # At exact 37.5% (9/24 cases), assisted hits 180.0m = 100% of 1 reviewer
        at_375 = by_pct[37.5]["assisted_tool_user"]
        self.assertEqual(at_375["batch_reviewer_minutes"], 180.0)
        self.assertEqual(at_375["reviewers_required"], 1)
        # At 40.0%, assisted crosses 180m -> requires 2nd reviewer and incurs +$360 shift step
        at_400 = by_pct[40.0]["assisted_tool_user"]
        self.assertGreater(at_400["batch_reviewer_minutes"], 180.0)
        self.assertEqual(at_400["reviewers_required"], 2)
        self.assertEqual(by_pct[40.0]["deterministic_rules"]["reviewers_required"], 1)
        self.assertEqual(
            by_pct[40.0]["capacity_economics_recommendation"],
            "FALLBACK_DETERMINISTIC_RULES_CAPACITY_CLIFF",
        )

        # On the 24-case stress benchmark, deterministic_rules has the lowest cost per correct case
        r_rules = eval24.evaluate_route(self.bench, "deterministic_rules")["unit_economics_benchmark_batch"]
        r_assist = eval24.evaluate_route(self.bench, "assisted_tool_user")["unit_economics_benchmark_batch"]
        r_manual = eval24.evaluate_route(self.bench, "manual")["unit_economics_benchmark_batch"]
        self.assertLess(r_rules["cost_per_correctly_resolved_case_usd"], r_assist["cost_per_correctly_resolved_case_usd"])
        self.assertLess(r_assist["cost_per_correctly_resolved_case_usd"], r_manual["cost_per_correctly_resolved_case_usd"])


class TestRCSAVerifierAndOracleCrossCheck(unittest.TestCase):
    def test_15_rcsa_baseline_and_missing_evidence_routing(self) -> None:
        rows = eval24.build_rcsa_answer_key()
        res = eval24.verify_rcsa_workpaper(rows)
        self.assertEqual(res["status"], "PASS_WITH_ROUTED_EXCEPTIONS")
        self.assertEqual(len(res["verified_unaffected_rows"]), 5)
        self.assertEqual(res["routed_missing_evidence_rows"], ["RCSA-04"])
        self.assertTrue(res["unaffected_work_continued"])
        self.assertEqual(res["errors"], [])

        # Blank CSV header and row IDs match answer key
        with (E24_DIR / "rcsa_blank.csv").open(encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            self.assertEqual(reader.fieldnames, eval24.RCSA_FIELDS)
            blank_ids = [r["risk_id"] for r in reader]
        self.assertEqual(blank_ids, [r["risk_id"] for r in rows])

    def test_16_rcsa_rejects_self_review_ai_signoff_and_unversioned_artefacts(self) -> None:
        rows = eval24.build_rcsa_answer_key()

        bad_indep = copy.deepcopy(rows)
        bad_indep[0]["independence_tier"] = "SELF_REVIEW"
        r1 = eval24.verify_rcsa_workpaper(bad_indep)
        self.assertEqual(r1["status"], "FAIL")
        self.assertEqual(r1["errors"][0]["code"], "INDEPENDENCE_VIOLATION")

        bad_role = copy.deepcopy(rows)
        bad_role[1]["signoff_human_role"] = "llm_assistant"
        r2 = eval24.verify_rcsa_workpaper(bad_role)
        self.assertEqual(r2["status"], "FAIL")
        self.assertEqual(r2["errors"][0]["code"], "INVALID_SIGNOFF_HUMAN_ROLE")

        bad_ver = copy.deepcopy(rows)
        bad_ver[2]["signoff_artefact_version"] = "draft-final-no-version"
        r3 = eval24.verify_rcsa_workpaper(bad_ver)
        self.assertEqual(r3["status"], "FAIL")
        self.assertEqual(r3["errors"][0]["code"], "UNVERSIONED_SIGNOFF_ARTEFACT")

    def test_17_rcsa_process_change_with_unchanged_control_text_triggers_recollection(self) -> None:
        rows = eval24.build_rcsa_answer_key()
        res = eval24.verify_rcsa_workpaper(
            rows,
            process_version="proc-v2.0",
            control_text_version="ctrl-v1.0",
            baseline_process_version="proc-v1.0",
        )
        self.assertEqual(res["status"], "RECOLLECTION_REQUIRED_PROCESS_CHANGED")
        self.assertTrue(res["process_changed_with_unchanged_control_text"])
        self.assertEqual(len(res["recollection_required_rows"]), 6)
        self.assertEqual(len(res["recollection_actions"]), 6)

    def test_18_independent_oracle_and_evidence_artefacts_match(self) -> None:
        report = eval24.run_full_evaluation(write_outputs=True)
        oracle_res = oracle24.run_oracle(write_report=True)
        self.assertEqual(oracle_res["status"], "PASS")
        self.assertTrue((EVIDENCE_DIR / "eval24.json").exists())
        self.assertTrue((EVIDENCE_DIR / "oracle24.txt").exists())
        self.assertTrue((EVIDENCE_DIR / "e24-key.csv").exists())

        saved = json.loads((EVIDENCE_DIR / "eval24.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["benchmark_sha256"], report["benchmark_sha256"])
        self.assertEqual(saved["summary_recommendation"]["approved_production_route"], "deterministic_rules")
        self.assertEqual(oracle_res["thresholds"]["assisted_second_reviewer"], "3/8")


if __name__ == "__main__":
    unittest.main()
