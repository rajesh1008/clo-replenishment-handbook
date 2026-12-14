"""Comprehensive unittest suite (>=12 tests) for Chapter 19 trustee reconciliation lab."""
import ast
import copy
import csv
import json
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import oracle19
import reconcile19


class TestR19FixturesAndValidation(unittest.TestCase):
    def test_01_load_fixtures_and_schema(self):
        trustee, blotter = reconcile19.load_tapes()
        self.assertEqual(len(trustee), 11)
        self.assertEqual(len(blotter), 10)
        self.assertEqual({r["as_of_date"] for r in trustee}, {"2027-05-10T12:00:00Z"})
        self.assertEqual({r["as_of_date"] for r in blotter}, {"2027-05-10T12:00:00Z"})
        self.assertEqual({r["basis"] for r in trustee}, {"settlement_date"})
        self.assertEqual({r["basis"] for r in blotter}, {"trade_date"})
        self.assertEqual(sum(r["carrying_value_usd"] for r in trustee), 101_000_000)
        self.assertEqual(sum(r["carrying_value_usd"] for r in blotter), 103_280_000)

    def test_02_as_of_date_mismatch_rejected(self):
        trustee, blotter = reconcile19.load_tapes()
        stale_trustee = copy.deepcopy(trustee)
        for r in stale_trustee:
            r["as_of_date"] = "2027-05-09T12:00:00Z"
        with self.assertRaisesRegex(ValueError, "as_of_date mismatch"):
            reconcile19.reconcile(stale_trustee, blotter)

    def test_03_input_validation_duplicates_and_dates(self):
        trustee, blotter = reconcile19.load_tapes()
        # Duplicate facility_id on trustee tape
        dup_t = copy.deepcopy(trustee)
        dup_t.append(copy.deepcopy(dup_t[0]))
        with self.assertRaisesRegex(ValueError, "duplicate trustee facility_id"):
            reconcile19.validate_tapes(dup_t, blotter)

        # Future settlement date on trustee settlement-date tape
        bad_settle = copy.deepcopy(trustee)
        bad_settle[0]["settlement_date"] = "2027-05-15"
        with self.assertRaisesRegex(ValueError, "settlement-date violation"):
            reconcile19.validate_tapes(bad_settle, blotter)

        # Unsettled purchase on blotter with settlement_date <= as_of_date
        bad_buy = copy.deepcopy(blotter)
        for r in bad_buy:
            if r["facility_id"] == "FAC-109":
                r["settlement_date"] = "2027-05-10"
        with self.assertRaisesRegex(ValueError, "must settle after"):
            reconcile19.validate_tapes(trustee, bad_buy)

        # Haircut arithmetic mismatch on trustee tape
        bad_haircut = copy.deepcopy(trustee)
        for r in bad_haircut:
            if r["facility_id"] == "FAC-107":
                r["carrying_value_usd"] = 7_000_000  # inconsistent with 4000 bp haircut
        with self.assertRaisesRegex(ValueError, "carry mismatch"):
            reconcile19.validate_tapes(bad_haircut, blotter)


class TestR19SQLiteReconciliation(unittest.TestCase):
    def test_04_sqlite_full_outer_join_retains_all_12_keys(self):
        trustee, blotter = reconcile19.load_tapes()
        sql_res = reconcile19.build_sqlite_reconciliation(trustee, blotter)
        self.assertEqual(sql_res["total_distinct_keys"], 12)
        self.assertEqual(sql_res["presence_counts"], {"BOTH": 9, "TRUSTEE_ONLY": 2, "BLOTTER_ONLY": 1})
        by_id = {r["facility_id"]: r for r in sql_res["full_outer_rows"]}
        self.assertEqual(by_id["FAC-109"]["join_presence"], "BLOTTER_ONLY")
        self.assertEqual(by_id["CASH-INT"]["join_presence"], "TRUSTEE_ONLY")
        self.assertEqual(by_id["CASH-RES"]["join_presence"], "TRUSTEE_ONLY")
        self.assertEqual(by_id["FAC-108"]["join_presence"], "BOTH")
        self.assertEqual(by_id["FAC-108"]["carrying_diff_usd"], -6_000_000)

    def test_05_sqlite_left_preserving_union_matches_full_outer_join(self):
        trustee, blotter = reconcile19.load_tapes()
        sql_res = reconcile19.build_sqlite_reconciliation(trustee, blotter)
        self.assertTrue(sql_res["queries_identical"])
        self.assertEqual(sql_res["full_outer_rows"], sql_res["left_preserving_rows"])

    def test_06_sqlite_inner_join_proves_silent_row_loss(self):
        trustee, blotter = reconcile19.load_tapes()
        sql_res = reconcile19.build_sqlite_reconciliation(trustee, blotter)
        self.assertEqual(sql_res["inner_join_count"], 9)
        self.assertEqual(sql_res["inner_join_dropped_ids"], ["CASH-INT", "CASH-RES", "FAC-109"])


class TestR19VarianceDecompositionAndOC(unittest.TestCase):
    def test_07_exact_five_bucket_variance_decomposition(self):
        res = reconcile19.reconcile()
        self.assertEqual(res["status"], "RECONCILED")
        self.assertFalse(res["escalate"])
        vd = res["variance_decomposition"]
        self.assertEqual(vd["total_raw_variance_usd"], 2_280_000)
        self.assertEqual(vd["1_unsettled_purchase_timing"]["loan_par_usd"], 8_000_000)
        self.assertEqual(vd["1_unsettled_purchase_timing"]["cash_payable_usd"], -7_600_000)
        self.assertEqual(vd["1_unsettled_purchase_timing"]["net_usd"], 400_000)
        self.assertEqual(vd["2_unsettled_sale_timing"]["loan_par_usd"], -6_000_000)
        self.assertEqual(vd["2_unsettled_sale_timing"]["cash_receivable_usd"], 5_880_000)
        self.assertEqual(vd["2_unsettled_sale_timing"]["net_usd"], -120_000)
        self.assertEqual(vd["3_cash_definition_difference"]["interest_cash_usd"], -1_500_000)
        self.assertEqual(vd["3_cash_definition_difference"]["reserved_cash_usd"], -500_000)
        self.assertEqual(vd["3_cash_definition_difference"]["net_usd"], -2_000_000)
        self.assertEqual(vd["4_defaulted_carrying_value_difference"]["net_usd"], 4_000_000)
        self.assertEqual(vd["total_explained_usd"], 2_280_000)
        self.assertEqual(vd["5_unexplained_residual"]["net_usd"], 0)
        self.assertEqual(vd["5_unexplained_residual"]["gross_abs_usd"], 0)
        self.assertEqual(vd["5_unexplained_residual"]["line_breaks"], [])

    def test_08_subledger_conservation_all_zero_residuals(self):
        res = reconcile19.reconcile()
        sb = res["subledger_bridges"]
        self.assertEqual(sb["loan_carrying"]["raw_variance_usd"], 6_000_000)
        self.assertEqual(sb["loan_carrying"]["explained_usd"], 6_000_000)
        self.assertEqual(sb["loan_carrying"]["net_residual_usd"], 0)
        self.assertTrue(sb["loan_carrying"]["reconciled"])

        self.assertEqual(sb["loan_par"]["raw_variance_usd"], 2_000_000)
        self.assertEqual(sb["loan_par"]["explained_usd"], 2_000_000)
        self.assertEqual(sb["loan_par"]["net_residual_usd"], 0)
        self.assertTrue(sb["loan_par"]["reconciled"])

        self.assertEqual(sb["cash"]["raw_variance_usd"], -3_720_000)
        self.assertEqual(sb["cash"]["explained_usd"], -3_720_000)
        self.assertEqual(sb["cash"]["net_residual_usd"], 0)
        self.assertTrue(sb["cash"]["reconciled"])

    def test_09_defaulted_asset_40_pct_haircut_vs_par(self):
        res = reconcile19.reconcile()
        loom = next(r for r in res["line_items"] if r["facility_id"] == "FAC-107")
        self.assertEqual(loom["trustee_par_usd"], 10_000_000)
        self.assertEqual(loom["trustee_carrying_usd"], 6_000_000)
        self.assertEqual(loom["blotter_par_usd"], 10_000_000)
        self.assertEqual(loom["blotter_carrying_usd"], 10_000_000)
        self.assertEqual(loom["raw_par_diff_usd"], 0)
        self.assertEqual(loom["raw_carrying_diff_usd"], 4_000_000)
        self.assertEqual(loom["explained_carrying_usd"], 4_000_000)
        self.assertEqual(loom["residual_carrying_usd"], 0)
        self.assertTrue(loom["reconciled"])

    def test_10_cash_definition_separation_principal_interest_reserved(self):
        res = reconcile19.reconcile()
        tot = res["totals"]
        self.assertEqual(tot["trustee_principal_cash_usd"], 12_000_000)
        self.assertEqual(tot["trustee_interest_cash_usd"], 1_500_000)
        self.assertEqual(tot["trustee_reserved_cash_usd"], 500_000)
        self.assertEqual(tot["trustee_total_bank_cash_usd"], 14_000_000)
        self.assertEqual(tot["blotter_projected_principal_cash_usd"], 10_280_000)
        # Principal cash bridge: 12,000,000 + 5,880,000 - 7,600,000 = 10,280,000
        cprin = next(r for r in res["line_items"] if r["facility_id"] == "CASH-PRIN")
        self.assertEqual(cprin["raw_carrying_diff_usd"], -1_720_000)
        self.assertEqual(cprin["explained_carrying_usd"], -1_720_000)
        self.assertEqual(cprin["residual_carrying_usd"], 0)

    def test_11_exact_fraction_oc_views_and_boundary(self):
        res = reconcile19.reconcile()
        oc = res["oc_views"]
        # Settlement-date eligible OC: exact 110.00% inclusive PASS
        self.assertEqual(F(oc["settlement_date_eligible"]["oc_ratio_fraction"]), F(11, 10))
        self.assertEqual(oc["settlement_date_eligible"]["margin_usd"], 0)
        self.assertEqual(oc["settlement_date_eligible"]["status"], "PASS")
        # Trade-date reconciled (par on Linden @ 95): 99,280,000 / 90,000,000 = 1241/1125 PASS
        self.assertEqual(F(oc["trade_date_par_reconciled"]["oc_ratio_fraction"]), F(1241, 1125))
        self.assertEqual(oc["trade_date_par_reconciled"]["margin_usd"], 280_000)
        self.assertEqual(oc["trade_date_par_reconciled"]["status"], "PASS")
        # Trade-date reconciled (cost on Linden @ 95): 98,880,000 / 90,000,000 = 412/375 FAIL
        self.assertEqual(F(oc["trade_date_cost_reconciled"]["oc_ratio_fraction"]), F(412, 375))
        self.assertEqual(oc["trade_date_cost_reconciled"]["margin_usd"], -120_000)
        self.assertEqual(oc["trade_date_cost_reconciled"]["status"], "FAIL")
        # Unreconciled naive views expose distortion
        self.assertEqual(F(oc["naive_blotter_unreconciled"]["oc_ratio_fraction"]), F(1291, 1125))
        self.assertEqual(F(oc["naive_trustee_all_cash"]["oc_ratio_fraction"]), F(101, 90))


class TestR19EscalationAndResiduals(unittest.TestCase):
    def test_12_escalation_on_nonzero_net_residual_missing_wire(self):
        escs = reconcile19.run_escalation_scenarios()
        res = escs["missing_cash_wire"]
        self.assertEqual(res["status"], "ESCALATE")
        self.assertTrue(res["escalate"])
        r5 = res["variance_decomposition"]["5_unexplained_residual"]
        self.assertEqual(r5["net_usd"], 75_000)
        self.assertEqual(r5["gross_abs_usd"], 75_000)
        self.assertEqual(len(r5["line_breaks"]), 1)
        self.assertEqual(r5["line_breaks"][0]["facility_id"], "CASH-PRIN")

    def test_13_escalation_on_unrecorded_paydown_zero_net_total(self):
        escs = reconcile19.run_escalation_scenarios()
        res = escs["unrecorded_paydown"]
        self.assertEqual(res["status"], "ESCALATE")
        self.assertTrue(res["escalate"])
        r5 = res["variance_decomposition"]["5_unexplained_residual"]
        # Total net residual is 0, but loan (+250k) and cash (-250k) subledgers break!
        self.assertEqual(r5["net_usd"], 0)
        self.assertEqual(r5["gross_abs_usd"], 500_000)
        self.assertEqual(res["subledger_bridges"]["loan_carrying"]["net_residual_usd"], 250_000)
        self.assertEqual(res["subledger_bridges"]["cash"]["net_residual_usd"], -250_000)
        self.assertEqual({b["facility_id"] for b in r5["line_breaks"]}, {"FAC-101", "CASH-PRIN"})

    def test_14_escalation_on_offsetting_same_ledger_errors(self):
        escs = reconcile19.run_escalation_scenarios()
        res = escs["offsetting_loan_errors"]
        self.assertEqual(res["status"], "ESCALATE")
        self.assertTrue(res["escalate"])
        r5 = res["variance_decomposition"]["5_unexplained_residual"]
        # Both total net residual and loan net residual are 0, yet gross_abs = 1,000,000 -> MUST ESCALATE!
        self.assertEqual(r5["net_usd"], 0)
        self.assertEqual(res["subledger_bridges"]["loan_carrying"]["net_residual_usd"], 0)
        self.assertFalse(res["subledger_bridges"]["loan_carrying"]["reconciled"])
        self.assertEqual(r5["gross_abs_usd"], 1_000_000)
        self.assertEqual({b["facility_id"] for b in r5["line_breaks"]}, {"FAC-101", "FAC-102"})


class TestR19OracleAndEvidenceConsistency(unittest.TestCase):
    def test_15_independent_oracle19_matches_reconcile19_and_no_import(self):
        # Verify oracle19.py never imports reconcile19
        tree = ast.parse((LAB_DIR / "oracle19.py").read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        self.assertNotIn("reconcile19", imported)

        o = oracle19.verify()
        r = reconcile19.reconcile()
        vd = r["variance_decomposition"]
        self.assertEqual(o["t_raw_total"], F(r["totals"]["trustee_raw_total_usd"]))
        self.assertEqual(o["b_raw_total"], F(r["totals"]["blotter_raw_total_usd"]))
        self.assertEqual(o["raw_total_variance"], F(vd["total_raw_variance_usd"]))
        self.assertEqual(o["bucket_1_purchase"], F(vd["1_unsettled_purchase_timing"]["net_usd"]))
        self.assertEqual(o["bucket_2_sale"], F(vd["2_unsettled_sale_timing"]["net_usd"]))
        self.assertEqual(o["bucket_3_cash_def"], F(vd["3_cash_definition_difference"]["net_usd"]))
        self.assertEqual(o["bucket_4_default"], F(vd["4_defaulted_carrying_value_difference"]["net_usd"]))
        self.assertEqual(o["net_residual"], F(vd["5_unexplained_residual"]["net_usd"]))
        self.assertEqual(o["gross_abs_residual"], F(vd["5_unexplained_residual"]["gross_abs_usd"]))
        self.assertEqual(o["oc_settle"], F(r["oc_views"]["settlement_date_eligible"]["oc_ratio_fraction"]))
        self.assertEqual(o["oc_trade_par"], F(r["oc_views"]["trade_date_par_reconciled"]["oc_ratio_fraction"]))
        self.assertEqual(o["oc_trade_cost"], F(r["oc_views"]["trade_date_cost_reconciled"]["oc_ratio_fraction"]))

    def test_16_evidence_artifacts_and_blank_worksheet_aligned(self):
        ev_json = json.loads((EVIDENCE_DIR / "reconcile19.json").read_text())
        live = reconcile19.reconcile()
        self.assertEqual(ev_json["baseline"], live)

        ev_oracle = (EVIDENCE_DIR / "oracle19.txt").read_text()
        self.assertEqual(ev_oracle, oracle19.format_report(oracle19.verify()))

        with (LAB_DIR / "r19" / "blank.csv").open(newline="") as f:
            blank_rows = list(csv.DictReader(f))
        with (EVIDENCE_DIR / "r19-key.csv").open(newline="") as f:
            key_rows = list(csv.DictReader(f))

        self.assertEqual([r["item"] for r in blank_rows], [r["item"] for r in key_rows])
        self.assertEqual(len(key_rows), 20)
        # Blank worksheet must have empty answer cells
        for r in blank_rows:
            for k, v in r.items():
                if k != "item":
                    self.assertEqual(v, "")


if __name__ == "__main__":
    unittest.main()
