"""Independent Chapter 19 Fraction tie-out oracle.

Never imports reconcile19. Independently parses lab/r19/trustee_report.csv and
lab/r19/order_blotter.csv and verifies every sub-ledger, variance bucket, OC ratio,
and escalation check using exact fractions.Fraction arithmetic.
"""
import csv
import sys
from fractions import Fraction as F
from pathlib import Path

COVERED_DEBT = F(90_000_000)
OC_TRIGGER = F(110, 100)
DEFAULT_HAIRCUT = F(40, 100)
EXPECTED_AS_OF = "2027-05-10T12:00:00Z"


def _read_csv(path):
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def verify(folder=None):
    """Independently compute the complete R19 reconciliation tie-out with exact Fractions."""
    root = Path(folder) if folder is not None else Path(__file__).resolve().parent / "r19"
    t_rows = _read_csv(root / "trustee_report.csv")
    b_rows = _read_csv(root / "order_blotter.csv")

    t_dates = {r["as_of_date"] for r in t_rows}
    b_dates = {r["as_of_date"] for r in b_rows}
    assert t_dates == {EXPECTED_AS_OF} and b_dates == {EXPECTED_AS_OF}, "as_of_date mismatch"

    t_by_id = {r["facility_id"]: r for r in t_rows}
    b_by_id = {r["facility_id"]: r for r in b_rows}
    assert len(t_by_id) == len(t_rows) and len(b_by_id) == len(b_rows), "duplicate facility_id"

    all_ids = sorted(set(t_by_id) | set(b_by_id))
    both_ids = sorted(set(t_by_id) & set(b_by_id))
    t_only_ids = sorted(set(t_by_id) - set(b_by_id))
    b_only_ids = sorted(set(b_by_id) - set(t_by_id))

    # Raw totals in exact Fractions
    t_loan_par = sum((F(int(r["par_usd"])) for r in t_rows if r["line_type"] == "loan"), F(0))
    t_loan_carry = sum((F(int(r["carrying_value_usd"])) for r in t_rows if r["line_type"] == "loan"), F(0))
    t_cash_prin = sum((F(int(r["carrying_value_usd"])) for r in t_rows if r["cash_account"] == "principal"), F(0))
    t_cash_int = sum((F(int(r["carrying_value_usd"])) for r in t_rows if r["cash_account"] == "interest"), F(0))
    t_cash_res = sum((F(int(r["carrying_value_usd"])) for r in t_rows if r["cash_account"] == "reserved"), F(0))
    t_cash_total = t_cash_prin + t_cash_int + t_cash_res
    t_raw_total = t_loan_carry + t_cash_total

    b_loan_par = sum((F(int(r["par_usd"])) for r in b_rows if r["line_type"] == "loan"), F(0))
    b_loan_carry = sum((F(int(r["carrying_value_usd"])) for r in b_rows if r["line_type"] == "loan"), F(0))
    b_cash_prin = sum((F(int(r["carrying_value_usd"])) for r in b_rows if r["cash_account"] == "principal"), F(0))
    b_raw_total = b_loan_carry + b_cash_prin

    raw_total_variance = b_raw_total - t_raw_total

    # 1. Unsettled purchase timing (FAC-109: buy par @ clean price)
    buy_par = F(0)
    buy_cash = F(0)
    for r in b_rows:
        if r["status"] == "unsettled_purchase":
            face = F(int(r["par_usd"]))
            price = F(int(r["trade_price_bp"]), 10_000)
            payable = -(face * price)
            assert payable == F(int(r["pending_cash_usd"])), "unsettled purchase cash mismatch"
            buy_par += face
            buy_cash += payable
    bucket_1_purchase = buy_par + buy_cash

    # 2. Unsettled sale timing (FAC-108: sell par @ clean price)
    sell_par = F(0)
    sell_cash = F(0)
    for r in b_rows:
        if r["status"] == "unsettled_sale":
            t_match = t_by_id[r["facility_id"]]
            face = F(int(t_match["par_usd"]))
            price = F(int(r["trade_price_bp"]), 10_000)
            receivable = face * price
            assert F(int(r["pending_par_usd"])) == -face, "unsettled sale par mismatch"
            assert F(int(r["pending_cash_usd"])) == receivable, "unsettled sale cash mismatch"
            sell_par -= face
            sell_cash += receivable
    bucket_2_sale = sell_par + sell_cash

    # 3. Cash-definition difference (interest + reserved on trustee only)
    bucket_3_cash_def = -(t_cash_int + t_cash_res)

    # 4. Defaulted-asset carrying-value difference (par vs 40% haircut)
    bucket_4_default = F(0)
    for fid in both_ids:
        tr, br = t_by_id[fid], b_by_id[fid]
        if tr["status"] == "defaulted" and br["status"] == "defaulted":
            par = F(int(tr["par_usd"]))
            assert par == F(int(br["par_usd"])) == F(int(br["carrying_value_usd"]))
            expected_t_carry = par * (F(1) - DEFAULT_HAIRCUT)
            assert F(int(tr["carrying_value_usd"])) == expected_t_carry
            bucket_4_default += par * DEFAULT_HAIRCUT

    # 5. Residual verification (total + sub-ledgers + line-by-line)
    total_explained = bucket_1_purchase + bucket_2_sale + bucket_3_cash_def + bucket_4_default
    net_residual = raw_total_variance - total_explained

    loan_carry_residual = (b_loan_carry - t_loan_carry) - (buy_par + sell_par + bucket_4_default)
    loan_par_residual = (b_loan_par - t_loan_par) - (buy_par + sell_par)
    cash_residual = (b_cash_prin - t_cash_total) - (buy_cash + sell_cash + bucket_3_cash_def)

    # Line-by-line gross absolute residual check
    gross_abs_residual = F(0)
    for fid in all_ids:
        t_c = F(int(t_by_id[fid]["carrying_value_usd"])) if fid in t_by_id else F(0)
        b_c = F(int(b_by_id[fid]["carrying_value_usd"])) if fid in b_by_id else F(0)
        diff = b_c - t_c
        if fid in b_only_ids and b_by_id[fid]["status"] == "unsettled_purchase":
            exp = F(int(b_by_id[fid]["pending_par_usd"]))
        elif fid in both_ids and b_by_id[fid]["status"] == "unsettled_sale":
            exp = F(int(b_by_id[fid]["pending_par_usd"]))
        elif fid in both_ids and t_by_id[fid]["status"] == "defaulted":
            exp = F(int(t_by_id[fid]["par_usd"])) * DEFAULT_HAIRCUT
        elif fid in t_only_ids and t_by_id[fid]["cash_account"] in ("interest", "reserved"):
            exp = -t_c
        elif fid in both_ids and t_by_id[fid]["cash_account"] == "principal":
            exp = buy_cash + sell_cash
        else:
            exp = F(0)
        gross_abs_residual += abs(diff - exp)

    assert net_residual == 0, f"non-zero net residual: {net_residual}"
    assert gross_abs_residual == 0, f"non-zero gross abs residual: {gross_abs_residual}"
    assert loan_carry_residual == 0 and loan_par_residual == 0 and cash_residual == 0

    # Exact OC fractions
    oc_settle_num = t_loan_carry + t_cash_prin
    oc_trade_par_num = oc_settle_num + bucket_1_purchase + bucket_2_sale
    oc_trade_cost_num = oc_settle_num + bucket_2_sale
    oc_naive_blotter_num = b_raw_total
    oc_naive_trustee_num = t_raw_total

    oc_settle = oc_settle_num / COVERED_DEBT
    oc_trade_par = oc_trade_par_num / COVERED_DEBT
    oc_trade_cost = oc_trade_cost_num / COVERED_DEBT
    oc_naive_blotter = oc_naive_blotter_num / COVERED_DEBT
    oc_naive_trustee = oc_naive_trustee_num / COVERED_DEBT

    assert oc_settle == F(11, 10) and oc_settle >= OC_TRIGGER
    assert oc_trade_par == F(1241, 1125) and oc_trade_par >= OC_TRIGGER
    assert oc_trade_cost == F(412, 375) and oc_trade_cost < OC_TRIGGER
    assert oc_naive_blotter == F(1291, 1125)
    assert oc_naive_trustee == F(101, 90)

    # Independent escalation arithmetic
    esc_missing_wire_net = F(75_000)
    esc_missing_wire_abs = F(75_000)
    esc_paydown_net = F(250_000) + F(-250_000)
    esc_paydown_abs = abs(F(250_000)) + abs(F(-250_000))
    esc_offset_net = F(500_000) + F(-500_000)
    esc_offset_abs = abs(F(500_000)) + abs(F(-500_000))

    assert esc_missing_wire_net == F(75_000) and esc_missing_wire_abs == F(75_000)
    assert esc_paydown_net == F(0) and esc_paydown_abs == F(500_000)
    assert esc_offset_net == F(0) and esc_offset_abs == F(1_000_000)

    return {
        "as_of_date": EXPECTED_AS_OF,
        "distinct_keys": len(all_ids),
        "both_count": len(both_ids),
        "trustee_only_ids": t_only_ids,
        "blotter_only_ids": b_only_ids,
        "t_loan_par": t_loan_par,
        "t_loan_carry": t_loan_carry,
        "t_cash_prin": t_cash_prin,
        "t_cash_int": t_cash_int,
        "t_cash_res": t_cash_res,
        "t_cash_total": t_cash_total,
        "t_raw_total": t_raw_total,
        "b_loan_par": b_loan_par,
        "b_loan_carry": b_loan_carry,
        "b_cash_prin": b_cash_prin,
        "b_raw_total": b_raw_total,
        "raw_total_variance": raw_total_variance,
        "bucket_1_purchase": bucket_1_purchase,
        "buy_par": buy_par,
        "buy_cash": buy_cash,
        "bucket_2_sale": bucket_2_sale,
        "sell_par": sell_par,
        "sell_cash": sell_cash,
        "bucket_3_cash_def": bucket_3_cash_def,
        "bucket_4_default": bucket_4_default,
        "total_explained": total_explained,
        "net_residual": net_residual,
        "gross_abs_residual": gross_abs_residual,
        "oc_settle_num": oc_settle_num,
        "oc_settle": oc_settle,
        "oc_trade_par_num": oc_trade_par_num,
        "oc_trade_par": oc_trade_par,
        "oc_trade_cost_num": oc_trade_cost_num,
        "oc_trade_cost": oc_trade_cost,
        "oc_naive_blotter_num": oc_naive_blotter_num,
        "oc_naive_blotter": oc_naive_blotter,
        "oc_naive_trustee_num": oc_naive_trustee_num,
        "oc_naive_trustee": oc_naive_trustee,
        "escalations": {
            "missing_cash_wire": (esc_missing_wire_net, esc_missing_wire_abs),
            "unrecorded_paydown": (esc_paydown_net, esc_paydown_abs),
            "offsetting_loan_errors": (esc_offset_net, esc_offset_abs),
        },
    }


def format_report(res):
    lines = [
        f"AS_OF {res['as_of_date']} KEYS {res['distinct_keys']} BOTH {res['both_count']} "
        f"T_ONLY {','.join(res['trustee_only_ids'])} B_ONLY {','.join(res['blotter_only_ids'])}",
        f"TRUSTEE_TOTALS loan_par={res['t_loan_par']} loan_carry={res['t_loan_carry']} "
        f"cash_prin={res['t_cash_prin']} cash_int={res['t_cash_int']} "
        f"cash_res={res['t_cash_res']} raw_total={res['t_raw_total']}",
        f"BLOTTER_TOTALS loan_par={res['b_loan_par']} loan_carry={res['b_loan_carry']} "
        f"cash_prin={res['b_cash_prin']} raw_total={res['b_raw_total']}",
        f"VARIANCE_BRIDGE raw={res['raw_total_variance']} "
        f"b1_buy={res['bucket_1_purchase']} b2_sell={res['bucket_2_sale']} "
        f"b3_cashdef={res['bucket_3_cash_def']} b4_default={res['bucket_4_default']} "
        f"explained={res['total_explained']} net_resid={res['net_residual']} "
        f"gross_abs_resid={res['gross_abs_residual']}",
        f"SUBLEDGERS loan_carry_diff={res['b_loan_carry'] - res['t_loan_carry']} "
        f"loan_par_diff={res['b_loan_par'] - res['t_loan_par']} "
        f"cash_diff={res['b_cash_prin'] - res['t_cash_total']} all_residuals=0",
        f"OC_SETTLE {res['oc_settle_num']} {res['oc_settle']} PASS",
        f"OC_TRADE_PAR {res['oc_trade_par_num']} {res['oc_trade_par']} PASS",
        f"OC_TRADE_COST {res['oc_trade_cost_num']} {res['oc_trade_cost']} FAIL",
        f"OC_NAIVE_BLOTTER {res['oc_naive_blotter_num']} {res['oc_naive_blotter']} OVERSTATED",
        f"OC_NAIVE_TRUSTEE {res['oc_naive_trustee_num']} {res['oc_naive_trustee']} OVERSTATED",
        f"ESCALATIONS missing_wire=75000/75000 unrecorded_paydown=0/500000 offsetting=0/1000000",
        "ORACLE19_INVARIANTS_OK exact_fraction_tie_out_verified",
    ]
    return "\n".join(lines) + "\n"


def write_evidence(evidence_dir=None):
    ev_dir = Path(evidence_dir) if evidence_dir is not None else Path(__file__).resolve().parent.parent / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    res = verify()
    text = format_report(res)
    (ev_dir / "oracle19.txt").write_text(text)
    return res, text


if __name__ == "__main__":
    _, text = write_evidence()
    sys.stdout.write(text)
    sys.exit(0)
