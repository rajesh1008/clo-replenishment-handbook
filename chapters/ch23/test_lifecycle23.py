"""Comprehensive unit, state-machine, idempotency, recovery, and oracle test suite for Chapter 23."""
from __future__ import annotations

import csv
import json
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
T23_DIR = LAB_DIR / "t23"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import lifecycle23
import oracle23


def _ev(
    event_id: str,
    event_time_utc: str,
    order_id: str,
    action: str,
    *,
    settlement_day: str = "T+0",
    borrower: str = "Synthetic Test TLB",
    sector: str = "Energy",
    par_usd: int = 2_000_000,
    price_bp: int = 9800,
    coupon_bp: int = 880,
    wal_years: F = F("3.50"),
    approval_id: str = "",
    approval_expires_utc: str = "",
    idempotency_key: str = "",
    actor: str = "pm_desk",
    notes: str = "synthetic test event",
) -> dict:
    return {
        "event_id": event_id,
        "event_time_utc": event_time_utc,
        "settlement_day": settlement_day,
        "order_id": order_id,
        "borrower": borrower,
        "sector": sector,
        "par_usd": par_usd,
        "price_bp": price_bp,
        "coupon_bp": coupon_bp,
        "wal_years": wal_years,
        "action": action,
        "approval_id": approval_id,
        "approval_expires_utc": approval_expires_utc,
        "idempotency_key": idempotency_key,
        "actor": actor,
        "notes": notes,
    }


class TestT23FixturesAndValidation(unittest.TestCase):
    def test_01_events_and_blank_worksheet_alignment(self):
        events = lifecycle23.load_events()
        self.assertEqual(len(events), 26)
        with (T23_DIR / "blank.csv").open(encoding="utf-8", newline="") as f:
            blank_rows = list(csv.DictReader(f))
        self.assertEqual(len(blank_rows), 26)
        self.assertEqual([r["event_id"] for r in blank_rows], [e["event_id"] for e in events])
        self.assertEqual([r["order_id"] for r in blank_rows], [e["order_id"] for e in events])
        self.assertEqual([r["action"] for r in blank_rows], [e["action"] for e in events])
        # Verify answer columns in blank.csv are empty
        for r in blank_rows:
            self.assertEqual(r["outcome"], "")
            self.assertEqual(r["order_state_after"], "")
            self.assertEqual(r["proforma_oc_pct"], "")

    def test_02_strict_input_parsers_and_monotonic_clock(self):
        with self.assertRaises(ValueError):
            lifecycle23.parse_utc("2027-06-07T09:00:00")  # missing Z
        with self.assertRaises(ValueError):
            lifecycle23.parse_pos_int(0, "par_usd")
        with self.assertRaises(ValueError):
            lifecycle23.parse_pos_int(True, "par_usd")
        with self.assertRaises(ValueError):
            lifecycle23.parse_pos_fraction("-1.0", "wal_years")
        with self.assertRaises(ValueError):
            lifecycle23.parse_pos_fraction("NaN", "wal_years")
        with self.assertRaises(ValueError):
            lifecycle23.purchase_cost_usd(1_000_001, 9555)  # fractional dollar

        # Monotonic timestamp enforcement
        eng = lifecycle23.TradeLifecycleEngine()
        eng.apply_event(_ev("S01", "2027-06-07T10:00:00Z", "SYN-1", "DRAFT_ORDER"))
        with self.assertRaises(ValueError):
            eng.apply_event(_ev("S02", "2027-06-07T09:59:59Z", "SYN-2", "DRAFT_ORDER"))


class TestT23StateMachineAndAuthoritySeparation(unittest.TestCase):
    def test_03_hypothetical_draft_zero_side_effects_and_no_direct_commit(self):
        eng = lifecycle23.TradeLifecycleEngine()
        base_hash = lifecycle23.hash_holdings(eng.actual_holdings)
        r1 = eng.apply_event(_ev("S01", "2027-06-07T09:10:00Z", "SYN-A", "DRAFT_ORDER"))
        self.assertEqual(r1["outcome"], "APPLIED")
        self.assertEqual(r1["order_state_after"], lifecycle23.HYPOTHETICAL_DRAFT)
        self.assertEqual(eng.free_cash_usd, lifecycle23.INITIAL_PRINCIPAL_CASH_USD)
        self.assertEqual(eng.reserved_cash_usd, 0)
        self.assertEqual(len(eng.pending_holdings), 0)
        self.assertEqual(lifecycle23.hash_holdings(eng.actual_holdings), base_hash)

        # Attempting to bypass committee approval must be rejected
        r2 = eng.apply_event(
            _ev(
                "S02",
                "2027-06-07T09:15:00Z",
                "SYN-A",
                "COMMIT_ORDER",
                approval_id="FAKE",
                idempotency_key="IDEM-BYPASS",
                actor="execution_gateway",
            )
        )
        self.assertEqual(r2["outcome"], "REJECTED")
        self.assertEqual(r2["reason_code"], "ILLEGAL_TRANSITION:MISSING_COMMITTEE_APPROVAL")
        self.assertEqual(eng.orders["SYN-A"].state, lifecycle23.HYPOTHETICAL_DRAFT)
        self.assertEqual(eng.reserved_cash_usd, 0)

    def test_04_unauthorized_approver_and_unauthorized_settler_rejected(self):
        eng = lifecycle23.TradeLifecycleEngine()
        eng.apply_event(_ev("S01", "2027-06-07T09:10:00Z", "SYN-A", "DRAFT_ORDER"))

        # PM desk cannot self-approve
        r_bad_apr = eng.apply_event(
            _ev(
                "S02",
                "2027-06-07T09:20:00Z",
                "SYN-A",
                "APPROVE_ORDER",
                approval_id="APR-1",
                approval_expires_utc="2027-06-10T17:00:00Z",
                actor="pm_desk",
            )
        )
        self.assertEqual(r_bad_apr["outcome"], "REJECTED")
        self.assertEqual(r_bad_apr["reason_code"], "UNAUTHORIZED_APPROVER")

        # Committee approves, gateway commits
        eng.apply_event(
            _ev(
                "S03",
                "2027-06-07T09:25:00Z",
                "SYN-A",
                "APPROVE_ORDER",
                approval_id="APR-1",
                approval_expires_utc="2027-06-10T17:00:00Z",
                actor="investment_committee",
            )
        )
        eng.apply_event(
            _ev(
                "S04",
                "2027-06-07T09:30:00Z",
                "SYN-A",
                "COMMIT_ORDER",
                approval_id="APR-1",
                idempotency_key="IDEM-SYN-1",
                actor="execution_gateway",
            )
        )

        # PM desk cannot confirm trustee settlement
        r_bad_set = eng.apply_event(
            _ev("S05", "2027-06-08T10:00:00Z", "SYN-A", "SETTLE_ORDER", actor="pm_desk")
        )
        self.assertEqual(r_bad_set["outcome"], "REJECTED")
        self.assertEqual(r_bad_set["reason_code"], "UNAUTHORIZED_SETTLEMENT_CONFIRMER")
        self.assertNotIn("SYN-A", eng.actual_holdings)

    def test_05_clean_linear_path_draft_approve_commit_settle(self):
        eng = lifecycle23.TradeLifecycleEngine()
        eng.apply_event(_ev("S01", "2027-06-07T09:10:00Z", "SYN-A", "DRAFT_ORDER", par_usd=4_000_000, price_bp=9500))
        eng.apply_event(
            _ev(
                "S02",
                "2027-06-07T09:20:00Z",
                "SYN-A",
                "APPROVE_ORDER",
                approval_id="APR-1",
                approval_expires_utc="2027-06-10T17:00:00Z",
                actor="investment_committee",
            )
        )
        r_com = eng.apply_event(
            _ev(
                "S03",
                "2027-06-07T09:30:00Z",
                "SYN-A",
                "COMMIT_ORDER",
                approval_id="APR-1",
                idempotency_key="IDEM-1",
                actor="execution_gateway",
            )
        )
        self.assertEqual(r_com["order_state_after"], lifecycle23.COMMITTED_PENDING)
        self.assertTrue(r_com["actual_holdings_unchanged"])
        self.assertEqual(eng.free_cash_usd, 9_200_000)
        self.assertEqual(eng.reserved_cash_usd, 3_800_000)
        self.assertIn("SYN-A", eng.pending_holdings)
        self.assertNotIn("SYN-A", eng.actual_holdings)

        r_set = eng.apply_event(
            _ev("S04", "2027-06-10T15:00:00Z", "SYN-A", "SETTLE_ORDER", actor="haven_trustee")
        )
        self.assertEqual(r_set["order_state_after"], lifecycle23.SETTLED_ACTUAL)
        self.assertFalse(r_set["actual_holdings_unchanged"])
        self.assertEqual(eng.free_cash_usd, 9_200_000)
        self.assertEqual(eng.reserved_cash_usd, 0)
        self.assertEqual(eng.settled_outflow_usd, 3_800_000)
        self.assertIn("SYN-A", eng.actual_holdings)
        self.assertNotIn("SYN-A", eng.pending_holdings)

    def test_06_cancel_draft_and_cancel_approved_and_block_cancel_after_commit(self):
        eng = lifecycle23.TradeLifecycleEngine()
        # Cancel from draft
        eng.apply_event(_ev("S01", "2027-06-07T09:10:00Z", "SYN-D", "DRAFT_ORDER"))
        r_c1 = eng.apply_event(_ev("S02", "2027-06-07T09:15:00Z", "SYN-D", "CANCEL_ORDER"))
        self.assertEqual(r_c1["outcome"], "APPLIED")
        self.assertEqual(r_c1["order_state_after"], lifecycle23.CANCELLED)

        # Cancel from approved
        eng.apply_event(_ev("S03", "2027-06-07T09:20:00Z", "SYN-E", "DRAFT_ORDER"))
        eng.apply_event(
            _ev(
                "S04",
                "2027-06-07T09:25:00Z",
                "SYN-E",
                "APPROVE_ORDER",
                approval_id="APR-E",
                approval_expires_utc="2027-06-10T17:00:00Z",
                actor="investment_committee",
            )
        )
        r_c2 = eng.apply_event(_ev("S05", "2027-06-07T09:30:00Z", "SYN-E", "CANCEL_ORDER"))
        self.assertEqual(r_c2["outcome"], "APPLIED")
        self.assertEqual(r_c2["order_state_after"], lifecycle23.CANCELLED)

        # Cannot cancel after COMMITTED_PENDING
        eng.apply_event(_ev("S06", "2027-06-07T09:35:00Z", "SYN-F", "DRAFT_ORDER"))
        eng.apply_event(
            _ev(
                "S07",
                "2027-06-07T09:40:00Z",
                "SYN-F",
                "APPROVE_ORDER",
                approval_id="APR-F",
                approval_expires_utc="2027-06-10T17:00:00Z",
                actor="investment_committee",
            )
        )
        eng.apply_event(
            _ev(
                "S08",
                "2027-06-07T09:45:00Z",
                "SYN-F",
                "COMMIT_ORDER",
                approval_id="APR-F",
                idempotency_key="IDEM-F",
                actor="execution_gateway",
            )
        )
        r_c3 = eng.apply_event(_ev("S09", "2027-06-07T09:50:00Z", "SYN-F", "CANCEL_ORDER"))
        self.assertEqual(r_c3["outcome"], "REJECTED")
        self.assertEqual(r_c3["reason_code"], "ILLEGAL_TRANSITION:COMMITTED_PENDING->CANCELLED")

    def test_07_terminal_states_are_immutable(self):
        eng = lifecycle23.TradeLifecycleEngine()
        eng.apply_event(_ev("S01", "2027-06-07T09:10:00Z", "SYN-T", "DRAFT_ORDER"))
        eng.apply_event(
            _ev(
                "S02",
                "2027-06-07T09:20:00Z",
                "SYN-T",
                "APPROVE_ORDER",
                approval_id="APR-T",
                approval_expires_utc="2027-06-10T17:00:00Z",
                actor="investment_committee",
            )
        )
        eng.apply_event(
            _ev(
                "S03",
                "2027-06-07T09:30:00Z",
                "SYN-T",
                "COMMIT_ORDER",
                approval_id="APR-T",
                idempotency_key="IDEM-T",
                actor="execution_gateway",
            )
        )
        eng.apply_event(_ev("S04", "2027-06-08T10:00:00Z", "SYN-T", "SETTLE_ORDER", actor="haven_trustee"))

        # Cannot fail, cancel, approve, or commit a SETTLED_ACTUAL order
        r_fail = eng.apply_event(
            _ev("S05", "2027-06-08T11:00:00Z", "SYN-T", "FAIL_SETTLEMENT", actor="haven_trustee")
        )
        self.assertEqual(r_fail["outcome"], "REJECTED")
        self.assertEqual(eng.orders["SYN-T"].state, lifecycle23.SETTLED_ACTUAL)

        r_can = eng.apply_event(_ev("S06", "2027-06-08T11:05:00Z", "SYN-T", "CANCEL_ORDER"))
        self.assertEqual(r_can["outcome"], "REJECTED")
        self.assertEqual(eng.orders["SYN-T"].state, lifecycle23.SETTLED_ACTUAL)


class TestT23IdempotencyAndLostAckRecovery(unittest.TestCase):
    def test_08_lost_ack_recovery_same_key_deduplicated_multiple_retries(self):
        eng = lifecycle23.TradeLifecycleEngine()
        eng.apply_event(_ev("S01", "2027-06-07T09:10:00Z", "SYN-R", "DRAFT_ORDER", par_usd=3_000_000, price_bp=9800))
        eng.apply_event(
            _ev(
                "S02",
                "2027-06-07T09:20:00Z",
                "SYN-R",
                "APPROVE_ORDER",
                approval_id="APR-R",
                approval_expires_utc="2027-06-10T17:00:00Z",
                actor="investment_committee",
            )
        )
        r_lost = eng.apply_event(
            _ev(
                "S03",
                "2027-06-07T09:30:00Z",
                "SYN-R",
                "COMMIT_LOST_ACK",
                approval_id="APR-R",
                idempotency_key="IDEM-R-001",
                actor="execution_gateway",
            )
        )
        self.assertEqual(r_lost["order_state_after"], lifecycle23.LOST_ACK_RECOVERY)
        self.assertEqual(eng.reserved_cash_usd, 2_940_000)
        self.assertEqual(eng.free_cash_usd, 10_060_000)

        # Retry 3 times with identical idempotency key (both RETRY_COMMIT_SAME_KEY and COMMIT_ORDER)
        for idx, act in enumerate(["RETRY_COMMIT_SAME_KEY", "RETRY_COMMIT_SAME_KEY", "COMMIT_ORDER"], start=4):
            r_dup = eng.apply_event(
                _ev(
                    f"S0{idx}",
                    f"2027-06-07T09:3{idx}:00Z",
                    "SYN-R",
                    act,
                    approval_id="APR-R",
                    idempotency_key="IDEM-R-001",
                    actor="execution_gateway",
                )
            )
            self.assertEqual(r_dup["outcome"], "DEDUPED_REPLAY")
            self.assertEqual(r_dup["reason_code"], "IDEMPOTENT_REPLAY_DEDUPED")
            self.assertEqual(eng.reserved_cash_usd, 2_940_000)
            self.assertEqual(eng.free_cash_usd, 10_060_000)
            self.assertEqual(len(eng.pending_holdings), 1)

        self.assertEqual(eng.idempotency_ledger["IDEM-R-001"]["deduped_replays"], 3)

        # Confirm lost ACK transitions cleanly to COMMITTED_PENDING without extra reserve
        r_conf = eng.apply_event(
            _ev(
                "S07",
                "2027-06-07T09:40:00Z",
                "SYN-R",
                "CONFIRM_LOST_ACK",
                idempotency_key="IDEM-R-001",
                actor="haven_trustee",
            )
        )
        self.assertEqual(r_conf["outcome"], "APPLIED")
        self.assertEqual(r_conf["order_state_after"], lifecycle23.COMMITTED_PENDING)
        self.assertEqual(eng.reserved_cash_usd, 2_940_000)

    def test_09_lost_ack_blocks_conflicting_key_and_supports_clean_void(self):
        eng = lifecycle23.TradeLifecycleEngine()
        eng.apply_event(_ev("S01", "2027-06-07T09:10:00Z", "SYN-V", "DRAFT_ORDER", par_usd=2_000_000, price_bp=9500))
        eng.apply_event(
            _ev(
                "S02",
                "2027-06-07T09:20:00Z",
                "SYN-V",
                "APPROVE_ORDER",
                approval_id="APR-V",
                approval_expires_utc="2027-06-10T17:00:00Z",
                actor="investment_committee",
            )
        )
        eng.apply_event(
            _ev(
                "S03",
                "2027-06-07T09:30:00Z",
                "SYN-V",
                "COMMIT_LOST_ACK",
                approval_id="APR-V",
                idempotency_key="IDEM-V-ORIG",
                actor="execution_gateway",
            )
        )

        # Different idempotency key on same order MUST be blocked
        r_new_key = eng.apply_event(
            _ev(
                "S04",
                "2027-06-07T09:31:00Z",
                "SYN-V",
                "COMMIT_ORDER",
                approval_id="APR-V",
                idempotency_key="IDEM-V-NEW-BAD",
                actor="execution_gateway",
            )
        )
        self.assertEqual(r_new_key["outcome"], "REJECTED")
        self.assertEqual(r_new_key["reason_code"], "DUPLICATE_COMMIT_NEW_KEY_BLOCKED")
        self.assertEqual(eng.reserved_cash_usd, 1_900_000)

        # Cannot settle directly from LOST_ACK_RECOVERY before confirmation
        r_set = eng.apply_event(
            _ev("S05", "2027-06-07T09:32:00Z", "SYN-V", "SETTLE_ORDER", actor="haven_trustee")
        )
        self.assertEqual(r_set["outcome"], "REJECTED")
        self.assertEqual(r_set["reason_code"], "ILLEGAL_TRANSITION:LOST_ACK_RECOVERY->SETTLED_ACTUAL")

        # Gateway proves unexecuted -> VOID_LOST_ACK releases reserve cleanly
        r_void = eng.apply_event(
            _ev(
                "S06",
                "2027-06-07T09:35:00Z",
                "SYN-V",
                "VOID_LOST_ACK",
                idempotency_key="IDEM-V-ORIG",
                actor="haven_trustee",
            )
        )
        self.assertEqual(r_void["outcome"], "APPLIED")
        self.assertEqual(r_void["order_state_after"], lifecycle23.CANCELLED)
        self.assertEqual(eng.reserved_cash_usd, 0)
        self.assertEqual(eng.free_cash_usd, lifecycle23.INITIAL_PRINCIPAL_CASH_USD)
        self.assertEqual(len(eng.pending_holdings), 0)

    def test_10_cross_order_idempotency_key_collision_rejected(self):
        eng = lifecycle23.TradeLifecycleEngine()
        for idx, oid in enumerate(["SYN-1", "SYN-2"], start=1):
            t_draft = f"2027-06-07T09:0{idx * 2 - 1}:00Z"
            t_approve = f"2027-06-07T09:0{idx * 2}:00Z"
            eng.apply_event(_ev(f"D{idx}", t_draft, oid, "DRAFT_ORDER"))
            eng.apply_event(
                _ev(
                    f"A{idx}",
                    t_approve,
                    oid,
                    "APPROVE_ORDER",
                    approval_id=f"APR-{idx}",
                    approval_expires_utc="2027-06-10T17:00:00Z",
                    actor="investment_committee",
                )
            )
        eng.apply_event(
            _ev(
                "C1",
                "2027-06-07T09:20:00Z",
                "SYN-1",
                "COMMIT_ORDER",
                approval_id="APR-1",
                idempotency_key="SHARED-KEY",
                actor="execution_gateway",
            )
        )
        r_col = eng.apply_event(
            _ev(
                "C2",
                "2027-06-07T09:21:00Z",
                "SYN-2",
                "COMMIT_ORDER",
                approval_id="APR-2",
                idempotency_key="SHARED-KEY",
                actor="execution_gateway",
            )
        )
        self.assertEqual(r_col["outcome"], "REJECTED")
        self.assertEqual(r_col["reason_code"], "IDEMPOTENCY_KEY_COLLISION")
        self.assertEqual(eng.orders["SYN-2"].state, lifecycle23.COMMITTEE_APPROVED)


class TestT23AcceptanceChallengeAndComplianceGating(unittest.TestCase):
    def test_11_acceptance_challenge_f23b_t5_failure_leaves_actual_untouched(self):
        packet = lifecycle23.run_all()
        trace_by_id = {t["event_id"]: t for t in packet["trace"]}
        e20 = trace_by_id["E20"]
        e21 = trace_by_id["E21"]
        e22 = trace_by_id["E22"]

        # E21: F23-B fails on T+5
        self.assertEqual(e21["order_id"], "F23-B")
        self.assertEqual(e21["action"], "FAIL_SETTLEMENT")
        self.assertEqual(e21["settlement_day"], "T+5")
        self.assertEqual(e21["outcome"], "APPLIED")
        self.assertEqual(e21["order_state_after"], lifecycle23.FAILED_SETTLEMENT)

        # Actual holdings MUST NOT update silently
        self.assertTrue(e21["actual_holdings_unchanged"])
        self.assertEqual(e21["actual_holdings_hash"], e20["actual_holdings_hash"])
        self.assertEqual(e21["actual_metrics"]["loan_par_usd"], 93_000_000)
        self.assertEqual(e21["actual_metrics"]["loan_count"], 8)
        self.assertNotIn("F23-B", [h["facility_id"] for h in packet["final"]["actual_holdings"]])

        # Liquidity cleanly unlocked (+4,800,000)
        self.assertEqual(e21["liquidity"]["free_cash_usd"], 6_260_000)
        self.assertEqual(e21["liquidity"]["reserved_cash_usd"], 0)

        # All 4 dependent compliance ratios recalculated cleanly
        br = e21["recalculation_bridge"]
        self.assertEqual(br["proforma_oc_before_pct"], "110.5111")
        self.assertEqual(br["proforma_oc_after_pct"], "110.2889")
        self.assertEqual(br["proforma_ic_before_pct"], "132.8067")
        self.assertEqual(br["proforma_ic_after_pct"], "128.0067")
        self.assertEqual(br["proforma_wal_before_yrs"], "3.8041")
        self.assertEqual(br["proforma_wal_after_yrs"], "3.7505")
        self.assertEqual(br["proforma_healthcare_before_pct"], "19.1032")
        self.assertEqual(br["proforma_healthcare_after_pct"], "14.1044")
        # Denominator shrinkage causes Logistics max sector % to tick UP cleanly
        self.assertEqual(br["proforma_max_sector_after_pct"], "19.1416")
        self.assertEqual(e21["proforma_metrics"]["sector_cap"]["max_sector"], "Logistics")

        # Prior approval APR-2305 (F23-E) auto-expired on epoch bump 0 -> 1
        self.assertEqual(e21["compliance_epoch"], 1)
        self.assertEqual(e21["auto_expired_orders"], ["F23-E"])
        self.assertEqual(packet["orders"]["F23-E"]["state"], lifecycle23.EXPIRED)
        self.assertEqual(
            packet["orders"]["F23-E"]["expiry_reason"],
            "AUTO_EXPIRED_MATERIAL_SETTLEMENT_FAILURE",
        )

        # E22: Attempted reuse of stale approval APR-2305 is REJECTED
        self.assertEqual(e22["outcome"], "REJECTED")
        self.assertEqual(e22["reason_code"], "APPROVAL_EXPIRED_REQUIRES_REAPPROVAL")
        self.assertEqual(e22["order_state_after"], lifecycle23.EXPIRED)

    def test_12_wall_clock_ttl_approval_expiry_blocks_commit(self):
        packet = lifecycle23.run_all()
        e16 = [t for t in packet["trace"] if t["event_id"] == "E16"][0]
        self.assertEqual(e16["order_id"], "F23-G")
        self.assertEqual(e16["outcome"], "REJECTED")
        self.assertEqual(e16["reason_code"], "APPROVAL_TTL_EXPIRED")
        self.assertEqual(e16["order_state_after"], lifecycle23.EXPIRED)
        self.assertTrue(e16["actual_holdings_unchanged"])

    def test_13_sector_cap_and_liquidity_breach_blocked_at_approval(self):
        eng = lifecycle23.TradeLifecycleEngine()
        # Industrials baseline is 17m / 99m (17.17%). Adding 4m @ 100% -> 21m / 99m = 21.21% > 20%!
        eng.apply_event(
            _ev(
                "S01",
                "2027-06-07T09:10:00Z",
                "SYN-CAP",
                "DRAFT_ORDER",
                sector="Industrials",
                par_usd=4_000_000,
                price_bp=10000,
            )
        )
        r_cap = eng.apply_event(
            _ev(
                "S02",
                "2027-06-07T09:15:00Z",
                "SYN-CAP",
                "APPROVE_ORDER",
                approval_id="APR-CAP",
                approval_expires_utc="2027-06-10T17:00:00Z",
                actor="investment_committee",
            )
        )
        self.assertEqual(r_cap["outcome"], "REJECTED")
        self.assertEqual(r_cap["reason_code"], "COMPLIANCE_BREACH_ON_APPROVAL")

        # Insufficient free cash (> 13m) blocked
        eng.apply_event(
            _ev(
                "S03",
                "2027-06-07T09:20:00Z",
                "SYN-BIG",
                "DRAFT_ORDER",
                sector="Energy",
                par_usd=14_000_000,
                price_bp=10000,
            )
        )
        r_liq = eng.apply_event(
            _ev(
                "S04",
                "2027-06-07T09:25:00Z",
                "SYN-BIG",
                "APPROVE_ORDER",
                approval_id="APR-BIG",
                approval_expires_utc="2027-06-10T17:00:00Z",
                actor="investment_committee",
            )
        )
        self.assertEqual(r_liq["outcome"], "REJECTED")
        self.assertEqual(r_liq["reason_code"], "INSUFFICIENT_FREE_LIQUIDITY")

    def test_14_immaterial_settlement_failure_preserves_open_approvals(self):
        eng = lifecycle23.TradeLifecycleEngine()
        # Small trade below 1,000,000 materiality threshold
        eng.apply_event(_ev("S01", "2027-06-07T09:10:00Z", "SYN-SMALL", "DRAFT_ORDER", par_usd=500_000, price_bp=10000))
        eng.apply_event(
            _ev(
                "S02",
                "2027-06-07T09:15:00Z",
                "SYN-SMALL",
                "APPROVE_ORDER",
                approval_id="APR-SM",
                approval_expires_utc="2027-06-10T17:00:00Z",
                actor="investment_committee",
            )
        )
        eng.apply_event(
            _ev(
                "S03",
                "2027-06-07T09:20:00Z",
                "SYN-SMALL",
                "COMMIT_ORDER",
                approval_id="APR-SM",
                idempotency_key="IDEM-SM",
                actor="execution_gateway",
            )
        )
        # Concurrent approved ticket
        eng.apply_event(_ev("S04", "2027-06-07T09:25:00Z", "SYN-OTHER", "DRAFT_ORDER", par_usd=1_000_000, price_bp=10000))
        eng.apply_event(
            _ev(
                "S05",
                "2027-06-07T09:30:00Z",
                "SYN-OTHER",
                "APPROVE_ORDER",
                approval_id="APR-OTH",
                approval_expires_utc="2027-06-10T17:00:00Z",
                actor="investment_committee",
            )
        )
        # Fail the immaterial ticket -> epoch stays 0, SYN-OTHER stays COMMITTEE_APPROVED
        r_fail = eng.apply_event(
            _ev("S06", "2027-06-08T10:00:00Z", "SYN-SMALL", "FAIL_SETTLEMENT", actor="haven_trustee")
        )
        self.assertFalse(r_fail["material_failure"])
        self.assertEqual(r_fail["auto_expired_orders"], [])
        self.assertEqual(eng.compliance_epoch, 0)
        self.assertEqual(eng.orders["SYN-OTHER"].state, lifecycle23.COMMITTEE_APPROVED)
        self.assertEqual(eng.free_cash_usd, lifecycle23.INITIAL_PRINCIPAL_CASH_USD)

    def test_15_fresh_reapproval_after_failure_commits_and_settles_cleanly(self):
        packet = lifecycle23.run_all()
        self.assertEqual(packet["orders"]["F23-F"]["approval_epoch"], 1)
        self.assertEqual(packet["orders"]["F23-F"]["state"], lifecycle23.SETTLED_ACTUAL)
        self.assertEqual(packet["summary"]["final_actual_loan_count"], 9)
        self.assertEqual(packet["summary"]["final_pending_loan_count"], 0)
        self.assertEqual(packet["summary"]["final_free_cash_usd"], 2_380_000)
        self.assertEqual(packet["summary"]["final_reserved_cash_usd"], 0)
        self.assertEqual(packet["summary"]["final_settled_outflow_usd"], 10_620_000)
        self.assertEqual(
            packet["summary"]["final_free_cash_usd"]
            + packet["summary"]["final_reserved_cash_usd"]
            + packet["summary"]["final_settled_outflow_usd"],
            lifecycle23.INITIAL_PRINCIPAL_CASH_USD,
        )


class TestT23OracleAndEvidenceParity(unittest.TestCase):
    def test_16_oracle_exhaustive_transition_matrix_and_idempotency_checks(self):
        mat = oracle23.verify_transition_matrix()
        self.assertEqual(mat["total_pairs"], 64)
        self.assertEqual(mat["allowed"], 12)
        self.assertEqual(mat["denied"], 52)
        # Verify oracle's allowed edges match lifecycle23.ALLOWED_TRANSITIONS exactly
        eng_edges = {
            (src, dst)
            for src, dsts in lifecycle23.ALLOWED_TRANSITIONS.items()
            for dst in dsts
        }
        self.assertEqual(eng_edges, oracle23.LEGAL_EDGES)

        idem = oracle23.verify_idempotency_invariants()
        self.assertEqual(idem["retries_deduped"], 5)
        self.assertTrue(idem["conflict_blocked"])

    def test_17_independent_oracle_matches_engine_on_all_26_events(self):
        eng_packet = lifecycle23.run_all()
        ora_packet = oracle23.oracle_replay_events()

        self.assertEqual(len(eng_packet["trace"]), len(ora_packet["rows"]))
        self.assertEqual(eng_packet["summary"]["final_order_states"], ora_packet["final_states"])
        self.assertEqual(eng_packet["summary"]["final_compliance_epoch"], ora_packet["final_epoch"])
        self.assertEqual(eng_packet["summary"]["final_free_cash_usd"], ora_packet["final_free_cash"])

        for eng_r, ora_r in zip(eng_packet["trace"], ora_packet["rows"]):
            self.assertEqual(eng_r["event_id"], ora_r["event_id"])
            self.assertEqual(eng_r["outcome"], ora_r["outcome"])
            self.assertEqual(eng_r["order_state_after"], ora_r["state_after"])
            self.assertEqual(eng_r["actual_metrics"]["loan_par_usd"], ora_r["actual_par"])
            self.assertEqual(eng_r["liquidity"]["free_cash_usd"], ora_r["free_cash"])
            self.assertEqual(eng_r["liquidity"]["reserved_cash_usd"], ora_r["reserved_cash"])
            self.assertEqual(eng_r["proforma_metrics"]["oc"]["pct"], ora_r["pf_oc_pct"])
            self.assertEqual(eng_r["proforma_metrics"]["ic"]["pct"], ora_r["pf_ic_pct"])
            self.assertEqual(eng_r["proforma_metrics"]["wal"]["years"], ora_r["pf_wal_yrs"])
            self.assertEqual(eng_r["proforma_metrics"]["sector_cap"]["max_pct"], ora_r["pf_max_sec_pct"])
            self.assertEqual(eng_r["compliance_epoch"], ora_r["epoch"])

    def test_18_saved_evidence_files_exist_and_match_deterministic_outputs(self):
        json_path = EVIDENCE_DIR / "lifecycle23.json"
        csv_path = EVIDENCE_DIR / "t23-key.csv"
        txt_path = EVIDENCE_DIR / "oracle23.txt"

        self.assertTrue(json_path.exists(), "evidence/lifecycle23.json missing")
        self.assertTrue(csv_path.exists(), "evidence/t23-key.csv missing")
        self.assertTrue(txt_path.exists(), "evidence/oracle23.txt missing")

        saved_json = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(saved_json, lifecycle23.run_all())

        saved_oracle = txt_path.read_text(encoding="utf-8")
        self.assertEqual(saved_oracle, oracle23.run_oracle_report())

        with csv_path.open(encoding="utf-8", newline="") as f:
            key_rows = list(csv.DictReader(f))
        self.assertEqual(len(key_rows), 26)
        for kr, tr in zip(key_rows, saved_json["trace"]):
            self.assertEqual(kr["event_id"], tr["event_id"])
            self.assertEqual(kr["outcome"], tr["outcome"])
            self.assertEqual(kr["order_state_after"], tr["order_state_after"])
            self.assertEqual(kr["proforma_oc_pct"], tr["proforma_metrics"]["oc"]["pct"])
            self.assertEqual(kr["proforma_ic_pct"], tr["proforma_metrics"]["ic"]["pct"])
            self.assertEqual(kr["proforma_wal_yrs"], tr["proforma_metrics"]["wal"]["years"])
            self.assertEqual(kr["proforma_max_sector_pct"], tr["proforma_metrics"]["sector_cap"]["max_pct"])
            self.assertEqual(int(kr["compliance_epoch"]), tr["compliance_epoch"])


if __name__ == "__main__":
    unittest.main()
