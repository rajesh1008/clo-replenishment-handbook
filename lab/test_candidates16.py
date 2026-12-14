"""Comprehensive unittest suite (>=12 unit/boundary/SQL/oracle tests) for Chapter 16 candidate freezer."""
from __future__ import annotations

import copy
import csv
import json
import sqlite3
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import candidates16
import oracle16


def _clone_fixtures():
    q, r = candidates16.load_fixtures()
    return copy.deepcopy(q), copy.deepcopy(r)


class TestC16FixturesAndCoreFreeze(unittest.TestCase):
    def test_01_load_fixtures_and_blank_sheet(self):
        raw_quotes, relationships = candidates16.load_fixtures()
        self.assertEqual(len(raw_quotes), 13)
        self.assertEqual(len(relationships), 9)
        self.assertEqual(tuple(raw_quotes[0].keys()), candidates16.RAW_QUOTE_COLUMNS)
        self.assertEqual(tuple(relationships[0].keys()), candidates16.RELATIONSHIP_COLUMNS)

        with (LAB_DIR / "c16" / "blank.csv").open(newline="", encoding="utf-8") as f:
            blank_rows = list(csv.DictReader(f))
        self.assertEqual(len(blank_rows), 13)
        self.assertEqual([r["quote_id"] for r in blank_rows], [r["quote_id"] for r in raw_quotes])
        for r in blank_rows:
            self.assertEqual(r["disposition"], "")
            self.assertEqual(r["reason_code"], "")
            self.assertEqual(r["clean_cost_usd"], "")

    def test_02_core_c16_accepted_choice_set(self):
        res = candidates16.freeze_universe()
        s = res["summary"]
        self.assertEqual(s["total_raw_quotes"], 13)
        self.assertEqual(s["accepted_quotes"], 4)
        self.assertEqual(s["referred_quotes"], 1)
        self.assertEqual(s["rejected_quotes"], 8)
        self.assertTrue(s["quote_conservation_ok"])
        self.assertTrue(s["facility_conservation_ok"])
        self.assertEqual(s["distinct_facilities"], 10)
        self.assertEqual(s["accepted_facilities"], ["AL4", "BR6", "HK9", "KL5"])
        self.assertEqual(s["referred_facilities"], ["JM1"])
        self.assertEqual(s["fully_rejected_facilities"], ["CR2", "DW8", "EV5", "FN3", "GR7"])

        self.assertEqual(s["accepted_total_par_usd"], 12_500_000)
        self.assertEqual(s["accepted_total_lots"], 50)
        self.assertEqual(s["accepted_total_clean_cost_usd"], "12345625.00")
        self.assertEqual(F(s["accepted_total_clean_cost_exact"]), F(12_345_625))
        self.assertEqual(F(s["accepted_wa_clean_price_bp_exact"]), F(98_765, 10))
        self.assertEqual(F(s["accepted_wa_spread_bp_exact"]), F(4_057, 10))

        by_fid = {r["facility_id"]: r for r in res["accepted"]}
        self.assertEqual(by_fid["AL4"]["clean_cost_usd"], "3940000.00")
        self.assertEqual(by_fid["BR6"]["clean_cost_usd"], "3465000.00")
        self.assertEqual(by_fid["HK9"]["clean_cost_usd"], "2701875.00")
        self.assertEqual(by_fid["KL5"]["clean_cost_usd"], "2238750.00")

    def test_03_duplicate_matching_price_keeps_freshest_verified(self):
        res = candidates16.freeze_universe()
        by_qid = {r["quote_id"]: r for r in res["all_quotes"]}
        self.assertEqual(by_qid["Q16-03"]["disposition"], "ACCEPT")
        self.assertEqual(by_qid["Q16-03"]["dealer_id"], "DLR_CREST")
        self.assertEqual(by_qid["Q16-02"]["disposition"], "REJECT")
        self.assertEqual(by_qid["Q16-02"]["reason_code"], "REJECT_DUPLICATE_SUPERSEDED")

        # Add an even fresher but UNVERIFIED quote for BR6; it must be rejected so Q16-03 still wins
        quotes, rels = _clone_fixtures()
        quotes.append(
            {
                "quote_id": "Q16-99",
                "facility_id": "BR6",
                "dealer_id": "DLR_UNVER",
                "borrower_id": "B32",
                "currency": "USD",
                "offered_par_usd": "3500000",
                "min_lot_usd": "250000",
                "clean_price_bp": "9900",
                "spread_bp": "390",
                "status": "FIRM",
                "verified": "N",
                "quoted_utc": "2027-04-19T11:59:00Z",
                "known_utc": "2027-04-19T11:59:30Z",
                "expires_utc": "2027-04-19T17:00:00Z",
            }
        )
        res2 = candidates16.freeze_universe(quotes, rels)
        by_qid2 = {r["quote_id"]: r for r in res2["all_quotes"]}
        self.assertEqual(by_qid2["Q16-99"]["reason_code"], "REJECT_UNVERIFIED")
        self.assertEqual(by_qid2["Q16-03"]["disposition"], "ACCEPT")
        self.assertEqual(res2["frozen_choice_set_hash"], res["frozen_choice_set_hash"])

    def test_04_duplicate_conflicting_prices_blocked(self):
        res = candidates16.freeze_universe()
        by_qid = {r["quote_id"]: r for r in res["all_quotes"]}
        self.assertEqual(by_qid["Q16-04"]["reason_code"], "REJECT_DUPLICATE_PRICE_CONFLICT")
        self.assertEqual(by_qid["Q16-05"]["reason_code"], "REJECT_DUPLICATE_PRICE_CONFLICT")
        self.assertNotIn("CR2", res["summary"]["accepted_facilities"])

        # Boundary test on price_conflict_tolerance_bp: 199bp still blocks (diff is 200bp); 200bp allows freshest Q16-05
        res_199 = candidates16.freeze_universe(price_conflict_tolerance_bp=199)
        self.assertNotIn("CR2", res_199["summary"]["accepted_facilities"])

        res_200 = candidates16.freeze_universe(price_conflict_tolerance_bp=200)
        self.assertIn("CR2", res_200["summary"]["accepted_facilities"])
        by_qid_200 = {r["quote_id"]: r for r in res_200["all_quotes"]}
        self.assertEqual(by_qid_200["Q16-05"]["disposition"], "ACCEPT")
        self.assertEqual(by_qid_200["Q16-04"]["reason_code"], "REJECT_DUPLICATE_SUPERSEDED")

    def test_05_exclusive_expiry_boundary(self):
        res = candidates16.freeze_universe()
        by_qid = {r["quote_id"]: r for r in res["all_quotes"]}
        # DW8 expires 11:30Z -> stale
        self.assertEqual(by_qid["Q16-06"]["reason_code"], "REJECT_STALE_EXPIRED")
        # EV5 expires exactly at 12:00:00Z -> strictly rejected under exclusive expiry!
        self.assertEqual(by_qid["Q16-07"]["reason_code"], "REJECT_STALE_EXPIRED")

        # Shift EV5 expiry by +1 second to 12:00:01Z -> MUST be accepted
        quotes, rels = _clone_fixtures()
        for q in quotes:
            if q["quote_id"] == "Q16-07":
                q["expires_utc"] = "2027-04-19T12:00:01Z"
        res_plus1 = candidates16.freeze_universe(quotes, rels)
        by_qid_p1 = {r["quote_id"]: r for r in res_plus1["all_quotes"]}
        self.assertEqual(by_qid_p1["Q16-07"]["disposition"], "ACCEPT")
        self.assertIn("EV5", res_plus1["summary"]["accepted_facilities"])

    def test_06_withdrawn_facility_and_point_in_time_replay(self):
        res = candidates16.freeze_universe()
        by_qid = {r["quote_id"]: r for r in res["all_quotes"]}
        self.assertEqual(by_qid["Q16-08"]["reason_code"], "REJECT_WITHDRAWN")
        self.assertEqual(by_qid["Q16-09"]["reason_code"], "REJECT_WITHDRAWN")

        # Replay at 11:30:00Z before withdrawal Q16-09 (known 11:41:00Z) arrives: Q16-08 was still live!
        res_early = candidates16.freeze_universe(freeze_utc="2027-04-19T11:30:00Z")
        by_qid_early = {r["quote_id"]: r for r in res_early["all_quotes"]}
        self.assertEqual(by_qid_early["Q16-09"]["reason_code"], "REJECT_FUTURE_KNOWN")
        self.assertEqual(by_qid_early["Q16-08"]["disposition"], "ACCEPT")

    def test_07_lot_size_boundaries(self):
        res = candidates16.freeze_universe()
        by_qid = {r["quote_id"]: r for r in res["all_quotes"]}
        self.assertEqual(by_qid["Q16-10"]["reason_code"], "REJECT_INVALID_LOT_SIZE")

        for par_str, min_lot_str, expected_reason in [
            ("250000", "250000", "ACCEPT"),
            ("3000000", "250000", "ACCEPT"),
            ("249999", "250000", "REJECT_INVALID_LOT_SIZE"),
            ("250001", "250000", "REJECT_INVALID_LOT_SIZE"),
            ("500000", "500000", "REJECT_INVALID_LOT_SIZE"),
        ]:
            quotes, rels = _clone_fixtures()
            for q in quotes:
                if q["quote_id"] == "Q16-10":
                    q["offered_par_usd"] = par_str
                    q["min_lot_usd"] = min_lot_str
            out = candidates16.freeze_universe(quotes, rels)
            row = next(r for r in out["all_quotes"] if r["quote_id"] == "Q16-10")
            self.assertEqual(row["reason_code"], expected_reason, f"failed for par={par_str}, min_lot={min_lot_str}")

    def test_08_missing_or_unverified_obligor_referred_never_dropped(self):
        res = candidates16.freeze_universe()
        self.assertEqual(len(res["referred"]), 1)
        jm1 = res["referred"][0]
        self.assertEqual(jm1["facility_id"], "JM1")
        self.assertEqual(jm1["borrower_id"], "B39")
        self.assertEqual(jm1["reason_code"], "REFER_UNMAPPED_OBLIGOR")
        self.assertEqual(jm1["offered_par_usd"], 3_250_000)

        # Test three additional unmapped/unverified variants for B39: blank group, PENDING status, future verified_utc
        for variant in [
            {"obligor_group_id": "", "mapping_status": "VERIFIED", "verified_utc": "2027-04-18T16:00:00Z"},
            {"obligor_group_id": "OG-JUNIPER", "mapping_status": "PENDING", "verified_utc": "2027-04-18T16:00:00Z"},
            {"obligor_group_id": "OG-JUNIPER", "mapping_status": "VERIFIED", "verified_utc": "2027-04-19T12:00:01Z"},
        ]:
            quotes, rels = _clone_fixtures()
            rels.append(
                {
                    "borrower_id": "B39",
                    "borrower_name": "Juniper Coldchain",
                    "obligor_group_id": variant["obligor_group_id"],
                    "obligor_group_name": "Juniper Group",
                    "sector": "Logistics",
                    "sponsor_id": "SP-THAMES",
                    "parent_entity": "Juniper HoldCo",
                    "mapping_status": variant["mapping_status"],
                    "verified_utc": variant["verified_utc"],
                }
            )
            out = candidates16.freeze_universe(quotes, rels)
            row = next(r for r in out["all_quotes"] if r["quote_id"] == "Q16-12")
            self.assertEqual(row["disposition"], "REFER")
            self.assertEqual(row["reason_code"], "REFER_UNMAPPED_OBLIGOR")

    def test_09_order_invariance_and_sha256_hash_sensitivity(self):
        quotes, rels = _clone_fixtures()
        res_base = candidates16.freeze_universe(quotes, rels)
        res_rev = candidates16.freeze_universe(list(reversed(quotes)), list(reversed(rels)))
        self.assertEqual(res_base["frozen_choice_set_hash"], res_rev["frozen_choice_set_hash"])
        self.assertEqual(res_base["audit_ledger_hash"], res_rev["audit_ledger_hash"])
        self.assertEqual(len(res_base["frozen_choice_set_hash"]), 64)

        # Adding a rejected stale quote leaves frozen_choice_set_hash unchanged but updates audit_ledger_hash
        quotes_noise = copy.deepcopy(quotes)
        quotes_noise.append(
            {
                "quote_id": "Q16-98",
                "facility_id": "ZZ9",
                "dealer_id": "DLR_NORTH",
                "borrower_id": "B31",
                "currency": "USD",
                "offered_par_usd": "1000000",
                "min_lot_usd": "250000",
                "clean_price_bp": "9900",
                "spread_bp": "400",
                "status": "FIRM",
                "verified": "Y",
                "quoted_utc": "2027-04-19T08:00:00Z",
                "known_utc": "2027-04-19T08:01:00Z",
                "expires_utc": "2027-04-19T10:00:00Z",
            }
        )
        res_noise = candidates16.freeze_universe(quotes_noise, rels)
        self.assertEqual(res_noise["frozen_choice_set_hash"], res_base["frozen_choice_set_hash"])
        self.assertNotEqual(res_noise["audit_ledger_hash"], res_base["audit_ledger_hash"])

        # Changing accepted AL4 price by 1 bp MUST change frozen_choice_set_hash
        quotes_price = copy.deepcopy(quotes)
        quotes_price[0]["clean_price_bp"] = "9851"
        res_price = candidates16.freeze_universe(quotes_price, rels)
        self.assertNotEqual(res_price["frozen_choice_set_hash"], res_base["frozen_choice_set_hash"])

    def test_10_future_known_quote_excluded_and_wrong_currency_rejected(self):
        quotes, rels = _clone_fixtures()
        base = candidates16.freeze_universe(quotes, rels)
        quotes.append(
            {
                "quote_id": "Q16-97",
                "facility_id": "FUT1",
                "dealer_id": "DLR_NORTH",
                "borrower_id": "B31",
                "currency": "USD",
                "offered_par_usd": "1000000",
                "min_lot_usd": "250000",
                "clean_price_bp": "9900",
                "spread_bp": "400",
                "status": "FIRM",
                "verified": "Y",
                "quoted_utc": "2027-04-19T12:00:00Z",
                "known_utc": "2027-04-19T12:00:01Z",
                "expires_utc": "2027-04-19T16:00:00Z",
            }
        )
        quotes.append(
            {
                "quote_id": "Q16-96",
                "facility_id": "EUR1",
                "dealer_id": "DLR_NORTH",
                "borrower_id": "B31",
                "currency": "EUR",
                "offered_par_usd": "1000000",
                "min_lot_usd": "250000",
                "clean_price_bp": "9900",
                "spread_bp": "400",
                "status": "FIRM",
                "verified": "Y",
                "quoted_utc": "2027-04-19T11:00:00Z",
                "known_utc": "2027-04-19T11:01:00Z",
                "expires_utc": "2027-04-19T16:00:00Z",
            }
        )
        out = candidates16.freeze_universe(quotes, rels)
        by_qid = {r["quote_id"]: r for r in out["all_quotes"]}
        self.assertEqual(by_qid["Q16-97"]["reason_code"], "REJECT_FUTURE_KNOWN")
        self.assertEqual(by_qid["Q16-96"]["reason_code"], "REJECT_WRONG_CURRENCY")
        self.assertEqual(out["frozen_choice_set_hash"], base["frozen_choice_set_hash"])

    def test_11_input_validation_errors(self):
        quotes, rels = _clone_fixtures()
        with self.assertRaises(ValueError):
            candidates16.parse_utc("2027-04-19 12:00:00Z")
        with self.assertRaises(ValueError):
            candidates16.parse_utc("2027-02-30T12:00:00Z")

        # Duplicate quote_id
        with self.assertRaises(ValueError):
            candidates16.freeze_universe(quotes + [copy.deepcopy(quotes[0])], rels)

        # Premature quote (quoted_utc > known_utc)
        bad_q = copy.deepcopy(quotes)
        bad_q[0]["quoted_utc"] = "2027-04-19T11:15:00Z"
        bad_q[0]["known_utc"] = "2027-04-19T11:10:00Z"
        with self.assertRaises(ValueError):
            candidates16.freeze_universe(bad_q, rels)

        # Invalid status
        bad_s = copy.deepcopy(quotes)
        bad_s[0]["status"] = "INDICATIVE"
        with self.assertRaises(ValueError):
            candidates16.freeze_universe(bad_s, rels)

        # Non-positive par
        bad_p = copy.deepcopy(quotes)
        bad_p[0]["offered_par_usd"] = "0"
        with self.assertRaises(ValueError):
            candidates16.freeze_universe(bad_p, rels)

    def test_12_obligor_group_affiliate_rollup(self):
        res = candidates16.freeze_universe()
        og_map = {g["obligor_group_id"]: g for g in res["obligor_group_summary"]}
        self.assertEqual(sorted(og_map.keys()), ["OG-ALDER", "OG-BRAMBLE", "OG-HERON"])
        self.assertEqual(og_map["OG-ALDER"]["facilities"], ["AL4", "KL5"])
        self.assertEqual(og_map["OG-ALDER"]["borrowers"], ["B31", "B40"])
        self.assertEqual(og_map["OG-ALDER"]["total_offered_par_usd"], 6_250_000)
        self.assertEqual(og_map["OG-ALDER"]["total_lots"], 25)
        self.assertEqual(og_map["OG-ALDER"]["total_clean_cost_usd"], "6178750.00")


class TestC16SQLiteAndOracle(unittest.TestCase):
    def test_13_sqlite_ddl_constraints_and_audit_parity(self):
        py_res = candidates16.freeze_universe()
        sql_res = candidates16.run_sqlite_audit()

        self.assertEqual(sql_res["frozen_count"], 4)
        self.assertEqual(sql_res["audit_count"], 13)

        py_pairs = [(r["quote_id"], r["disposition"], r["reason_code"], r["obligor_group_id"]) for r in py_res["all_quotes"]]
        sql_pairs = [(r["quote_id"], r["disposition"], r["reason_code"], r["obligor_group_id"]) for r in sql_res["audit_rows"]]
        self.assertEqual(sql_pairs, py_pairs)

        # Verify SQLite CHECK constraint rejects invalid status and premature timestamp
        conn = sqlite3.connect(":memory:")
        try:
            conn.executescript(candidates16.SCHEMA_DDL)
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO raw_quotes VALUES (
                        'BAD1','AL4','DLR_NORTH','B31','USD',1000000,250000,9800,400,
                        'BAD_STATUS','Y','2027-04-19T10:00:00Z','2027-04-19T10:01:00Z','2027-04-19T14:00:00Z'
                    )
                    """
                )
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO raw_quotes VALUES (
                        'BAD2','AL4','DLR_NORTH','B31','USD',1000000,250000,9800,400,
                        'FIRM','Y','2027-04-19T10:05:00Z','2027-04-19T10:01:00Z','2027-04-19T14:00:00Z'
                    )
                    """
                )
        finally:
            conn.close()

    def test_14_sqlite_parameterised_query_variants_and_injection_safety(self):
        # Verify parameterised query handles alternative tolerance (200bp) identically to Python
        py_200 = candidates16.freeze_universe(price_conflict_tolerance_bp=200)
        sql_200 = candidates16.run_sqlite_audit(price_conflict_tolerance_bp=200)
        self.assertEqual(sql_200["frozen_count"], 5)
        self.assertEqual(
            [(r["quote_id"], r["reason_code"]) for r in sql_200["audit_rows"]],
            [(r["quote_id"], r["reason_code"]) for r in py_200["all_quotes"]],
        )

        # Parameterised binding treats injection-like string as inert data, never SQL syntax
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        try:
            conn.executescript(candidates16.SCHEMA_DDL)
            quotes, rels = candidates16.load_fixtures()
            clean_q, clean_r = candidates16.validate_inputs(quotes, rels)
            conn.executemany(
                "INSERT INTO obligor_relationships VALUES (?,?,?,?,?,?,?,?,?)",
                [tuple(r[k] for k in candidates16.RELATIONSHIP_COLUMNS) for r in clean_r.values()],
            )
            conn.executemany(
                "INSERT INTO raw_quotes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [tuple(q[k] for k in candidates16.RAW_QUOTE_COLUMNS) for q in clean_q],
            )
            rows = conn.execute(
                candidates16.DEDUP_AUDIT_SQL,
                {
                    "freeze_utc": candidates16.FREEZE_UTC,
                    "lot_size": candidates16.LOT_INCREMENT_USD,
                    "required_currency": "USD' OR '1'='1",
                    "price_conflict_tol_bp": 0,
                },
            ).fetchall()
            # No quote matches literal currency "USD' OR '1'='1", proving bound parameter safety
            self.assertTrue(all(r["disposition"] != "ACCEPT" for r in rows))
        finally:
            conn.close()

    def test_15_independent_oracle_parity(self):
        py_res = candidates16.freeze_universe()
        orc = oracle16.run_oracle()
        self.assertEqual(orc["frozen_choice_set_hash"], py_res["frozen_choice_set_hash"])
        self.assertEqual([r["facility_id"] for r in orc["accepted"]], py_res["summary"]["accepted_facilities"])
        self.assertEqual([r["facility_id"] for r in orc["referred"]], py_res["summary"]["referred_facilities"])
        self.assertEqual(orc["total_accepted_par_usd"], py_res["summary"]["accepted_total_par_usd"])
        self.assertEqual(orc["total_accepted_clean_cost_usd"], py_res["summary"]["accepted_total_clean_cost_usd"])
        py_outcomes = {r["quote_id"]: (r["disposition"], r["reason_code"]) for r in py_res["all_quotes"]}
        self.assertEqual(orc["outcomes"], py_outcomes)

    def test_16_evidence_artifacts_exist_and_match(self):
        json_path = EVIDENCE_DIR / "candidates16.json"
        csv_path = EVIDENCE_DIR / "c16-key.csv"
        orc_path = EVIDENCE_DIR / "oracle16.txt"
        self.assertTrue(json_path.exists(), f"Missing {json_path}")
        self.assertTrue(csv_path.exists(), f"Missing {csv_path}")
        self.assertTrue(orc_path.exists(), f"Missing {orc_path}")

        live = candidates16.freeze_universe()
        saved = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["frozen_choice_set_hash"], live["frozen_choice_set_hash"])
        self.assertEqual(saved["audit_ledger_hash"], live["audit_ledger_hash"])
        self.assertTrue(saved["sqlite_audit"]["matches_python_freezer"])

        with csv_path.open(newline="", encoding="utf-8") as f:
            key_rows = list(csv.DictReader(f))
        self.assertEqual(len(key_rows), 13)
        self.assertEqual(
            [(r["quote_id"], r["disposition"], r["reason_code"]) for r in key_rows],
            [(r["quote_id"], r["disposition"], r["reason_code"]) for r in live["all_quotes"]],
        )

        orc_txt = orc_path.read_text(encoding="utf-8")
        self.assertIn(live["frozen_choice_set_hash"], orc_txt)
        self.assertIn("ALL ORACLE CHECKS PASSED.", orc_txt)


if __name__ == "__main__":
    unittest.main()
