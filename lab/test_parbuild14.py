"""Comprehensive unittest suite for Chapter 14 companion laboratory (D14)."""
import ast
import copy
import csv
import io
import json
import unittest
from contextlib import redirect_stdout
from fractions import Fraction as F
from pathlib import Path

import oracle14
import parbuild14
import repair14
import transfer14

LAB_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = LAB_DIR.parents[0] / 'evidence'


class TestCoreD14(unittest.TestCase):
    def setUp(self):
        self.data = parbuild14.load()

    def test_01_answer_key_exact_match(self):
        op = parbuild14.opening_state(self.data)
        oa = parbuild14.option_a(self.data, fee_capitalised=False)
        oa_cap = parbuild14.option_a(self.data, fee_capitalised=True)
        ob = parbuild14.option_b(self.data)
        ia = parbuild14.interim_amortisation_ledgers(self.data)
        br = parbuild14.forward_branches(self.data)

        expected_rows = {
            'opening': (
                0, 0, op['principal_cash'],
                op['d14_par']['collateral'], op['d14_par']['ratio'],
                op['d14_cost']['collateral'], op['d14_cost']['ratio'], 0,
            ),
            'option_a_expense_fee': (
                oa['purchased_face'], oa['principal_cash_spent'], oa['residual_principal_cash'],
                oa['d14_par']['collateral'], oa['d14_par']['ratio'],
                oa['d14_cost']['collateral'], oa['d14_cost']['ratio'], oa['economic_principal_pnl'],
            ),
            'option_a_capitalised_fee': (
                oa_cap['purchased_face'], oa_cap['principal_cash_spent'], oa_cap['residual_principal_cash'],
                oa_cap['d14_par']['collateral'], oa_cap['d14_par']['ratio'],
                oa_cap['d14_cost']['collateral'], oa_cap['d14_cost']['ratio'], oa_cap['economic_principal_pnl'],
            ),
            'option_b_42_lots': (
                ob['purchased_face'], ob['clean_cash_spent'], ob['residual_principal_cash'],
                ob['d14_par']['collateral'], ob['d14_par']['ratio'],
                ob['d14_cost']['collateral'], ob['d14_cost']['ratio'], 0,
            ),
            'option_a_interim_amort_t7': (
                ia['deliverable_face'], ia['settlement_clean_cash'], ia['residual_principal_cash'],
                ia['final_d14_par_collateral'], ia['timeline'][-1]['contractual_oc_ledger']['d14_par']['ratio'],
                ia['final_d14_cost_collateral'], ia['timeline'][-1]['contractual_oc_ledger']['d14_cost']['ratio'], 0,
            ),
            'branch_1_full_performance': (
                10_000_000, 9_500_000, 10_500_000,
                br['branch_1_full_performance']['d14_par']['collateral'],
                br['branch_1_full_performance']['d14_par']['ratio'],
                br['branch_1_full_performance']['d14_cost_at_maturity']['collateral'],
                br['branch_1_full_performance']['d14_cost_at_maturity']['ratio'],
                br['branch_1_full_performance']['principal_gain_vs_cost'],
            ),
            'branch_2_reprice_82': (
                10_000_000, 9_500_000, 500_000,
                br['branch_2_reprice_82']['d14_par']['collateral'],
                br['branch_2_reprice_82']['d14_par']['ratio'],
                br['branch_2_reprice_82']['d14_cost']['collateral'],
                br['branch_2_reprice_82']['d14_cost']['ratio'],
                br['branch_2_reprice_82']['mtm_economic_pnl'],
            ),
            'branch_3_default_45_rec': (
                10_000_000, 9_500_000, 5_000_000,
                br['branch_3_default_45_rec']['post_recovery_collateral'],
                br['branch_3_default_45_rec']['post_recovery_oc']['ratio'],
                br['branch_3_default_45_rec']['post_recovery_collateral'],
                br['branch_3_default_45_rec']['post_recovery_oc']['ratio'],
                br['branch_3_default_45_rec']['principal_loss_vs_cost'],
            ),
        }

        with (EVIDENCE_DIR / 'd14-key.csv').open(newline='') as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), len(expected_rows))
        for r in rows:
            sc = r['scenario']
            exp = expected_rows[sc]
            got = (
                int(r['purchased_face']), int(r['clean_cash_spent']), int(r['residual_principal_cash']),
                int(r['d14_par_collateral']), r['d14_par_oc_ratio'],
                int(r['d14_cost_collateral']), r['d14_cost_oc_ratio'], int(r['economic_pnl']),
            )
            self.assertEqual(got, exp, f'Mismatch on {sc}')

        with (LAB_DIR / 'd14' / 'blank.csv').open(newline='') as f:
            blank_rows = list(csv.DictReader(f))
        self.assertEqual([r['scenario'] for r in blank_rows], [r['scenario'] for r in rows])
        for r in blank_rows:
            for k, v in r.items():
                if k != 'scenario':
                    self.assertEqual(v, '')

    def test_02_opening_state(self):
        op = parbuild14.opening_state(self.data)
        self.assertEqual(op['existing_loans_par'], 90_000_000)
        self.assertEqual(op['principal_cash'], 10_000_000)
        self.assertEqual(op['covered_debt'], 90_000_000)
        self.assertEqual(op['equity'], 10_000_000)
        self.assertEqual(op['d14_par']['ratio'], '10/9')
        self.assertEqual(op['d14_par']['ratio_pct'], '111.11%')
        self.assertEqual(op['d14_par']['cushion'], 1_000_000)
        self.assertTrue(op['d14_par']['pass_oc'])

    def test_03_option_a_expense_vs_capitalised_fee(self):
        oa = parbuild14.option_a(self.data, fee_capitalised=False)
        self.assertEqual(oa['lots'], 40)
        self.assertEqual(oa['clean_cash_spent'], 9_500_000)
        self.assertEqual(oa['residual_principal_cash'], 500_000)
        self.assertEqual(oa['accrued_interest_from_interest_account'], 125_000)
        self.assertEqual(oa['expense_account_outflow'], 3_500)
        self.assertEqual(oa['d14_par']['collateral'], 100_500_000)
        self.assertEqual(oa['d14_par']['ratio'], '67/60')
        self.assertEqual(oa['d14_par']['ratio_pct'], '111.67%')
        self.assertEqual(oa['d14_cost']['collateral'], 100_000_000)
        self.assertEqual(oa['d14_cost']['ratio'], '10/9')
        self.assertEqual(oa['d14_cost']['ratio_pct'], '111.11%')

        oa_cap = parbuild14.option_a(self.data, fee_capitalised=True)
        self.assertEqual(oa_cap['principal_cash_spent'], 9_503_500)
        self.assertEqual(oa_cap['residual_principal_cash'], 496_500)
        self.assertEqual(oa_cap['expense_account_outflow'], 0)
        self.assertEqual(oa_cap['d14_par']['collateral'], 100_496_500)
        self.assertEqual(oa_cap['d14_cost']['collateral'], 99_996_500)
        self.assertEqual(oa_cap['d14_cost_capitalised_basis']['collateral'], 100_000_000)
        self.assertEqual(oa_cap['economic_principal_pnl'], -3_500)

    def test_04_option_b_lots_and_disallowed_continuous(self):
        ob = parbuild14.option_b(self.data)
        self.assertEqual(ob['lots'], 42)
        self.assertEqual(ob['lot_clean_cost'], 237_500)
        self.assertEqual(ob['purchased_face'], 10_500_000)
        self.assertEqual(ob['clean_cash_spent'], 9_975_000)
        self.assertEqual(ob['residual_principal_cash'], 25_000)
        self.assertEqual(ob['d14_par']['collateral'], 100_525_000)
        self.assertEqual(ob['d14_par']['ratio'], '4021/3600')
        self.assertEqual(ob['d14_cost']['collateral'], 100_000_000)
        # 43 lots would breach the 10,000,000 cash cap
        self.assertGreater(43 * ob['lot_clean_cost'], 10_000_000)
        self.assertFalse(ob['disallowed_continuous']['allowed'])
        self.assertEqual(ob['disallowed_continuous']['continuous_face_exact'], '200000000/19')
        self.assertEqual(ob['disallowed_continuous']['continuous_face_cents'], '10526315.79')

    def test_05_interim_amortisation_four_parallel_ledgers(self):
        ia = parbuild14.interim_amortisation_ledgers(self.data)
        self.assertEqual(ia['deliverable_face'], 9_000_000)
        self.assertEqual(ia['deliverable_lots'], 36)
        self.assertEqual(ia['settlement_clean_cash'], 8_550_000)
        self.assertEqual(ia['residual_principal_cash'], 1_450_000)
        self.assertEqual(ia['final_d14_par_collateral'], 100_450_000)
        self.assertEqual(ia['final_par_gain'], 450_000)
        self.assertEqual(ia['par_gain_reduction_from_amort'], 50_000)
        self.assertEqual(ia['final_d14_cost_collateral'], 100_000_000)

        t0, t1, t2 = ia['timeline']
        # All 4 ledgers present on all 3 dates
        for snap in (t0, t1, t2):
            for key in ('cash_ledger', 'nominal_par_ledger', 'market_economic_ledger', 'contractual_oc_ledger'):
                self.assertIn(key, snap)
            self.assertEqual(snap['contractual_oc_ledger']['d14_cost']['collateral'], 100_000_000)
            self.assertEqual(snap['market_economic_ledger']['total_economic_value'], 100_000_000)

        # Trade date vs Ex-amort date vs Settlement date continuity
        self.assertEqual(t0['cash_ledger']['cleared_principal_cash'], 10_000_000)
        self.assertEqual(t0['cash_ledger']['pending_settlement_payable'], -9_500_000)
        self.assertEqual(t1['cash_ledger']['cleared_principal_cash'], 10_000_000)
        self.assertEqual(t1['cash_ledger']['pending_settlement_payable'], -8_550_000)
        self.assertEqual(t2['cash_ledger']['cleared_principal_cash'], 1_450_000)
        self.assertEqual(t2['cash_ledger']['pending_settlement_payable'], 0)
        self.assertEqual(t1['contractual_oc_ledger']['d14_par']['collateral'], 100_450_000)
        self.assertEqual(t2['contractual_oc_ledger']['d14_par']['collateral'], 100_450_000)
        self.assertEqual(t2['cash_ledger']['interest_account_cash_delta'], -125_000)
        self.assertEqual(t2['cash_ledger']['expense_account_cash_delta'], -3_500)

    def test_06_forward_branches_and_breakeven_pd(self):
        br = parbuild14.forward_branches(self.data)
        b1 = br['branch_1_full_performance']
        b2 = br['branch_2_reprice_82']
        b3 = br['branch_3_default_45_rec']

        self.assertEqual(b1['principal_gain_vs_cost'], 500_000)
        self.assertEqual(b1['d14_par']['ratio'], '67/60')
        self.assertEqual(b1['d14_cost_at_maturity']['ratio'], '67/60')

        self.assertEqual(b2['mtm_economic_pnl'], -1_300_000)
        self.assertEqual(b2['portfolio_mv_plus_cash'], 98_700_000)
        self.assertEqual(b2['mv_to_debt_pct'], '109.67%')
        self.assertEqual(b2['d14_par']['ratio_pct'], '111.67%')

        self.assertEqual(b3['default_month'], 18)
        self.assertEqual(b3['recovery_lag_months'], 12)
        self.assertEqual(b3['recovery_arrival_month'], 30)
        self.assertEqual(b3['recovery_proceeds'], 4_500_000)
        self.assertEqual(b3['principal_loss_vs_cost'], -5_000_000)
        self.assertEqual(b3['post_recovery_collateral'], 95_000_000)
        self.assertEqual(b3['post_recovery_oc']['ratio'], '19/18')
        self.assertFalse(b3['post_recovery_oc']['pass_oc'])

        be = b3['breakeven_pd']
        self.assertEqual(be['simple_exact'], '1/11')
        self.assertEqual(be['simple_pct'], '9.0909%')
        self.assertEqual(be['lost_coupon_during_lag'], 750_000)
        self.assertEqual(be['coupon_adjusted_exact'], '2/25')
        self.assertEqual(be['coupon_adjusted_pct'], '8.0000%')
        self.assertEqual(be['coupon_and_discount_adjusted_exact'], '14/181')
        self.assertTrue(
            F(be['simple_exact']) > F(be['coupon_adjusted_exact']) > F(be['coupon_and_discount_adjusted_exact'])
        )

    def test_07_discount_cliff_sweep_70_to_102(self):
        sw = parbuild14.discount_cliff_sweep(self.data, 70, 102, 8500)
        rows = {r['price']: r for r in sw['rows']}
        self.assertEqual(len(rows), 33)
        # All prices < 85 are Discount Obligations -> zero par build
        for p in range(70, 85):
            self.assertTrue(rows[p]['is_discount_obligation'])
            self.assertEqual(rows[p]['cliff_collateral'], 100_000_000)
            self.assertEqual(rows[p]['cliff_par_build'], 0)
        # Exact cliff jump at 84 -> 85
        self.assertEqual(sw['cliff_jump']['cliff_jump_usd'], 1_500_000)
        self.assertFalse(rows[85]['is_discount_obligation'])
        self.assertEqual(rows[85]['cliff_collateral'], 101_500_000)
        self.assertEqual(rows[85]['cliff_oc_pct'], '112.78%')
        # Monotonic decrease from 85 to 102
        for p in range(85, 102):
            self.assertEqual(rows[p]['cliff_collateral'] - rows[p + 1]['cliff_collateral'], 100_000)
        # Premium erosion at 101 and 102 under BOTH cliff rule and D14-Cost
        self.assertEqual(rows[101]['cliff_par_build'], -100_000)
        self.assertEqual(rows[102]['cliff_par_build'], -200_000)
        self.assertEqual(rows[101]['d14_cost_par_build'], -100_000)
        self.assertEqual(rows[102]['d14_cost_par_build'], -200_000)
        self.assertEqual(rows[101]['cash_shortfall_10m'], 100_000)
        self.assertEqual(rows[102]['cash_capped_lots'], 39)

    def test_08_sqlite_reconciliation_no_double_counting(self):
        sql_rows = parbuild14.sqlite_reconcile(self.data)
        self.assertEqual(len(sql_rows), 3)
        by_date = {r['as_of_date']: r for r in sql_rows}
        self.assertEqual(by_date['2027-04-05']['d14_par_collateral'], 100_500_000)
        self.assertEqual(by_date['2027-04-09']['d14_par_collateral'], 100_450_000)
        self.assertEqual(by_date['2027-04-12']['d14_par_collateral'], 100_450_000)
        self.assertEqual(by_date['2027-04-09']['pending_face'], 9_000_000)
        self.assertEqual(by_date['2027-04-09']['pending_payable'], 8_550_000)
        self.assertEqual(by_date['2027-04-12']['pending_face'], 0)
        self.assertEqual(by_date['2027-04-12']['settled_loans_par'], 99_000_000)
        self.assertEqual(by_date['2027-04-12']['cleared_principal_cash'], 1_450_000)
        for r in sql_rows:
            self.assertEqual(r['d14_cost_collateral'], 100_000_000)
            self.assertTrue(r['double_count_free'])

    def test_09_input_validation_and_error_guards(self):
        # Currency guard
        offers, sched = copy.deepcopy(self.data)
        offers[0]['currency'] = 'GBP'
        with self.assertRaisesRegex(ValueError, 'USD'):
            parbuild14.validate(offers, sched)

        # Balance sheet mismatch guard
        offers, sched = copy.deepcopy(self.data)
        offers[0]['face'] = '91000000'
        with self.assertRaisesRegex(ValueError, 'balance'):
            parbuild14.validate(offers, sched)

        # Whole-lot increment guard
        offers, sched = copy.deepcopy(self.data)
        offers[2]['face'] = '10100000'
        with self.assertRaisesRegex(ValueError, 'lot_size'):
            parbuild14.validate(offers, sched)

        # Schedule chronology guard
        offers, sched = copy.deepcopy(self.data)
        sched[1]['date'] = '2027-04-15'
        with self.assertRaisesRegex(ValueError, 'chronology'):
            parbuild14.validate(offers, sched)

        # Non-integer / boolean / negative guards
        for bad in (-1, True, '95.0', '', '10_000'):
            with self.assertRaises(ValueError):
                parbuild14.whole_int(bad)

    def test_10_order_independence(self):
        offers, sched = self.data
        reversed_data = (list(reversed(offers)), list(reversed(sched)))
        self.assertEqual(parbuild14.run_all(self.data), parbuild14.run_all(reversed_data))


class TestOracleIndependence(unittest.TestCase):
    def test_11_oracle_does_not_import_parbuild14(self):
        src = (LAB_DIR / 'oracle14.py').read_text()
        tree = ast.parse(src)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split('.')[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split('.')[0])
        self.assertNotIn('parbuild14', imported)

    def test_12_engine_matches_independent_oracle_everywhere(self):
        data = parbuild14.load()
        op_o, oa_o, oa_cap_o, ob_o, ia_o, br_o, sw_o = oracle14.verify_invariants()

        op = parbuild14.opening_state(data)
        self.assertEqual(F(op['d14_par']['ratio']), op_o['oc_ratio'])

        oa = parbuild14.option_a(data, False)
        self.assertEqual(oa['d14_par']['collateral'], oa_o['d14_par'])
        self.assertEqual(F(oa['d14_par']['ratio']), oa_o['d14_par_oc'])
        self.assertEqual(oa['d14_cost']['collateral'], oa_o['d14_cost_clean'])

        oa_cap = parbuild14.option_a(data, True)
        self.assertEqual(oa_cap['d14_par']['collateral'], oa_cap_o['d14_par'])
        self.assertEqual(oa_cap['d14_cost']['collateral'], oa_cap_o['d14_cost_clean'])

        ob = parbuild14.option_b(data)
        self.assertEqual(ob['lots'], ob_o['lots'])
        self.assertEqual(ob['purchased_face'], ob_o['face'])
        self.assertEqual(ob['clean_cash_spent'], ob_o['clean_cash'])
        self.assertEqual(ob['residual_principal_cash'], ob_o['residual_cash'])
        self.assertEqual(F(ob['d14_par']['ratio']), ob_o['d14_par_oc'])
        self.assertEqual(F(ob['disallowed_continuous']['continuous_face_exact']), ob_o['continuous_face'])

        ia = parbuild14.interim_amortisation_ledgers(data)
        self.assertEqual(ia['final_d14_par_collateral'], ia_o['final_d14_par'])
        for e_snap, o_snap in zip(ia['timeline'], ia_o['timeline']):
            self.assertEqual(e_snap['date'], o_snap['date'])
            self.assertEqual(e_snap['cash_ledger']['net_committed_principal_cash'], o_snap['net_cash'])
            self.assertEqual(e_snap['contractual_oc_ledger']['d14_par']['collateral'], o_snap['d14_par'])
            self.assertEqual(e_snap['contractual_oc_ledger']['d14_cost']['collateral'], o_snap['d14_cost'])

        br = parbuild14.forward_branches(data)
        b3 = br['branch_3_default_45_rec']
        self.assertEqual(F(b3['breakeven_pd']['simple_exact']), br_o['pd_simple'])
        self.assertEqual(F(b3['breakeven_pd']['coupon_adjusted_exact']), br_o['pd_coupon'])
        self.assertEqual(F(b3['breakeven_pd']['coupon_and_discount_adjusted_exact']), br_o['pd_full'])

        sw = parbuild14.discount_cliff_sweep(data, 70, 102, 8500)
        for row in sw['rows']:
            p = row['price']
            self.assertEqual(row['is_discount_obligation'], sw_o[p]['is_discount'])
            self.assertEqual(row['cliff_collateral'], sw_o[p]['cliff_coll'])
            self.assertEqual(F(row['cliff_oc_ratio']), sw_o[p]['cliff_oc'])
            self.assertEqual(row['d14_cost_collateral'], sw_o[p]['d14_cost_coll'])


class TestRepairAndTransfer(unittest.TestCase):
    def test_13_planted_defect_and_guided_repair(self):
        data = parbuild14.load()
        brk = repair14.broken_double_count(data)
        self.assertEqual(brk['false_collateral'], 101_500_000)
        self.assertEqual(brk['false_oc']['ratio'], '203/180')
        self.assertEqual(brk['false_oc']['ratio_pct'], '112.78%')

        rep = repair14.guided_repair(data)
        self.assertEqual(rep['deliverable_face'], 9_000_000)
        self.assertEqual(rep['repaired_payable'], 8_550_000)
        self.assertEqual(rep['net_principal_cash'], 1_450_000)
        self.assertEqual(rep['repaired_d14_par'], 100_450_000)
        self.assertEqual(rep['repaired_d14_cost'], 100_000_000)
        self.assertEqual(rep['overstatement_removed'], 1_050_000)
        self.assertEqual(rep['sql_broken_collateral'], 101_500_000)
        self.assertEqual(rep['sql_repaired_collateral'], 100_450_000)

    def test_14_transfer_aldergate_gbp_cliff_and_buyer_credit(self):
        bc = transfer14.assess_aldergate(8200, 1_000_000, 'buyer_credit')
        pr = transfer14.assess_aldergate(8200, 1_000_000, 'par_reduction')
        above = transfer14.assess_aldergate(8800, 0, 'buyer_credit')

        self.assertEqual(bc['currency'], 'GBP')
        self.assertEqual(bc['discount_cliff_bp'], 8750)
        self.assertTrue(bc['is_discount_obligation'])
        self.assertEqual(bc['pre_amortisation']['gross_par_collateral'], 89_440_000)
        self.assertEqual(bc['pre_amortisation']['contractual_collateral'], 88_000_000)

        # Buyer credit preserves full £180,000 discount on £1m amortisation
        self.assertEqual(bc['post_interim_amortisation']['settlement_cash'], 5_560_000)
        self.assertEqual(bc['post_interim_amortisation']['residual_cash'], 2_440_000)
        self.assertEqual(bc['post_interim_amortisation']['realised_discount_cash'], 180_000)
        self.assertEqual(bc['post_interim_amortisation']['contractual_collateral'], 88_180_000)
        self.assertEqual(bc['post_interim_amortisation']['contractual_oc']['ratio'], '4409/4000')

        # Par reduction forfeits the £180,000 discount to seller
        self.assertEqual(pr['post_interim_amortisation']['settlement_cash'], 5_740_000)
        self.assertEqual(pr['post_interim_amortisation']['residual_cash'], 2_260_000)
        self.assertEqual(pr['post_interim_amortisation']['contractual_collateral'], 88_000_000)
        self.assertEqual(
            bc['post_interim_amortisation']['contractual_collateral']
            - pr['post_interim_amortisation']['contractual_collateral'],
            180_000,
        )

        # Quote above 87.50% cliff gets par recognition
        self.assertFalse(above['is_discount_obligation'])
        self.assertEqual(above['pre_amortisation']['contractual_collateral'], 88_960_000)
        self.assertEqual(bc['breakeven_pd_simple']['exact'], '18/55')

        with self.assertRaises(ValueError):
            transfer14.assess_aldergate(8200, 1_000_000, 'invalid_rule')

    def test_15_property_d14_cost_conservation_across_prices(self):
        # Property: for every price P in [70..100] and face <= open_cash, D14-Cost == 100,000,000
        sw = parbuild14.discount_cliff_sweep(parbuild14.load(), 70, 100, 8500)
        for row in sw['rows']:
            self.assertEqual(row['d14_cost_collateral'], 100_000_000)
            self.assertEqual(row['d14_cost_par_build'], 0)

    def test_16_notebook_executes_cleanly(self):
        nb = json.loads((LAB_DIR / 'parbuild14.ipynb').read_text())
        env = {}
        buf = io.StringIO()
        with redirect_stdout(buf):
            for cell in nb['cells']:
                if cell['cell_type'] == 'code':
                    exec(''.join(cell['source']), env)
        out = buf.getvalue()
        self.assertIn('oracle_and_transfer_agree', out)
        self.assertIn('100450000', out)
        self.assertIn('10526315.79', out)


if __name__ == '__main__':
    unittest.main()
