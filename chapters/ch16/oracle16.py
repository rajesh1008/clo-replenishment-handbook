"""Completely independent Python oracle for Chapter 16 candidate universe freeze (C16).

Does NOT import candidates16. Reads lab/c16/raw_quotes.csv and lab/c16/relationships.csv
directly and independently verifies:
  1. Accepted frozen choice set (facilities, dealers, obligor groups, par, lots, clean cost)
  2. Rejected duplicates (superseded matching-price duplicate & blocked conflicting-price duplicate)
  3. Rejected stale / expired quotes (including exact exclusive boundary expires_utc == freeze_utc)
  4. Rejected withdrawn / no-longer-offered facilities (and superseded prior firm quotes)
  5. Rejected invalid lot sizes (non-multiples of USD 250,000)
  6. Referred unmapped borrower offers (never silently dropped)
  7. Quote and facility conservation laws & independent SHA-256 frozen choice-set hash
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
from collections import defaultdict
from fractions import Fraction as F
from pathlib import Path
from typing import Any

FREEZE_UTC = "2027-04-19T12:00:00Z"
LOT_USD = 250_000
DEAL_ID = "NQ1"
BRANCH = "C16"
CURRENCY = "USD"


def _fmt_usd(val: F) -> str:
    cents = val * 100
    assert cents.denominator == 1, f"expected exact cents, got {val}"
    dollars, rem = divmod(cents.numerator, 100)
    return f"{dollars}.{rem:02d}"


def run_oracle(
    data_dir: str | Path | None = None,
    freeze_utc: str = FREEZE_UTC,
    lot_usd: int = LOT_USD,
    price_tol_bp: int = 0,
) -> dict[str, Any]:
    root = Path(data_dir) if data_dir is not None else Path(__file__).resolve().parent / "c16"
    with (root / "raw_quotes.csv").open(newline="", encoding="utf-8") as f:
        raw_rows = list(csv.DictReader(f))
    with (root / "relationships.csv").open(newline="", encoding="utf-8") as f:
        rel_rows = list(csv.DictReader(f))

    rels = {r["borrower_id"]: r for r in rel_rows}

    outcomes: dict[str, tuple[str, str]] = {}
    by_dealer: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)

    for row in raw_rows:
        if row["known_utc"] > freeze_utc:
            outcomes[row["quote_id"]] = ("REJECT", "REJECT_FUTURE_KNOWN")
        else:
            by_dealer[(row["facility_id"], row["dealer_id"])].append(row)

    live_by_facility: dict[str, list[dict[str, str]]] = defaultdict(list)
    for (fid, did), rows in by_dealer.items():
        rows_sorted = sorted(rows, key=lambda r: (r["quoted_utc"], r["known_utc"], r["quote_id"]), reverse=True)
        newest = rows_sorted[0]
        if newest["status"] == "WITHDRAWN":
            for r in rows_sorted:
                outcomes[r["quote_id"]] = ("REJECT", "REJECT_WITHDRAWN")
            continue
        for old in rows_sorted[1:]:
            outcomes[old["quote_id"]] = ("REJECT", "REJECT_DEALER_SUPERSEDED")

        par = int(newest["offered_par_usd"])
        min_lot = int(newest["min_lot_usd"])
        if newest["verified"] != "Y":
            outcomes[newest["quote_id"]] = ("REJECT", "REJECT_UNVERIFIED")
        elif newest["currency"] != CURRENCY:
            outcomes[newest["quote_id"]] = ("REJECT", "REJECT_WRONG_CURRENCY")
        elif newest["expires_utc"] <= freeze_utc:
            outcomes[newest["quote_id"]] = ("REJECT", "REJECT_STALE_EXPIRED")
        elif par <= 0 or par % lot_usd != 0 or min_lot != lot_usd or par < min_lot:
            outcomes[newest["quote_id"]] = ("REJECT", "REJECT_INVALID_LOT_SIZE")
        else:
            live_by_facility[fid].append(newest)

    survivors: list[dict[str, str]] = []
    for fid, quotes in sorted(live_by_facility.items()):
        if len(quotes) == 1:
            survivors.append(quotes[0])
            continue
        prices = [int(q["clean_price_bp"]) for q in quotes]
        if max(prices) - min(prices) > price_tol_bp:
            for q in quotes:
                outcomes[q["quote_id"]] = ("REJECT", "REJECT_DUPLICATE_PRICE_CONFLICT")
        else:
            # Freshest verified quote: highest quoted_utc, then highest known_utc, then lowest quote_id
            best = min(
                quotes,
                key=lambda q: (
                    tuple(-ord(c) for c in q["quoted_utc"]),
                    tuple(-ord(c) for c in q["known_utc"]),
                    q["quote_id"],
                ),
            )
            survivors.append(best)
            for q in quotes:
                if q["quote_id"] != best["quote_id"]:
                    outcomes[q["quote_id"]] = ("REJECT", "REJECT_DUPLICATE_SUPERSEDED")

    accepted = []
    referred = []
    for q in survivors:
        rel = rels.get(q["borrower_id"])
        rel_ok = (
            rel is not None
            and rel["mapping_status"] == "VERIFIED"
            and rel["verified_utc"] <= freeze_utc
            and rel["obligor_group_id"].strip() != ""
        )
        if not rel_ok:
            outcomes[q["quote_id"]] = ("REFER", "REFER_UNMAPPED_OBLIGOR")
            referred.append(q)
        else:
            outcomes[q["quote_id"]] = ("ACCEPT", "ACCEPT")
            par = int(q["offered_par_usd"])
            price_bp = int(q["clean_price_bp"])
            cost = F(par * price_bp, 10_000)
            accepted.append(
                {
                    "facility_id": q["facility_id"],
                    "quote_id": q["quote_id"],
                    "dealer_id": q["dealer_id"],
                    "borrower_id": q["borrower_id"],
                    "obligor_group_id": rel["obligor_group_id"],
                    "sector": rel["sector"],
                    "currency": q["currency"],
                    "offered_par_usd": par,
                    "lots": par // lot_usd,
                    "clean_price_bp": price_bp,
                    "spread_bp": int(q["spread_bp"]),
                    "clean_cost_usd": _fmt_usd(cost),
                    "quoted_utc": q["quoted_utc"],
                    "expires_utc": q["expires_utc"],
                }
            )

    accepted.sort(key=lambda x: x["facility_id"])
    referred.sort(key=lambda x: x["facility_id"])

    # Conservation assertions
    assert len(outcomes) == len(raw_rows), "Every raw quote must have exactly one disposition"
    acc_ids = {r["quote_id"] for r in accepted}
    ref_ids = {r["quote_id"] for r in referred}
    rej_rows = [r for r in raw_rows if outcomes[r["quote_id"]][0] == "REJECT"]
    assert len(acc_ids) + len(ref_ids) + len(rej_rows) == len(raw_rows), "Quote conservation failed"
    assert len({r["facility_id"] for r in accepted}) == len(accepted), "Duplicate facility leaked into accepted set"

    envelope = {
        "deal_id": DEAL_ID,
        "branch": BRANCH,
        "freeze_utc": freeze_utc,
        "lot_increment_usd": lot_usd,
        "required_currency": CURRENCY,
        "accepted": accepted,
    }
    raw_bytes = json.dumps(envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    frozen_hash = hashlib.sha256(raw_bytes).hexdigest()

    total_par = sum(r["offered_par_usd"] for r in accepted)
    total_lots = sum(r["lots"] for r in accepted)
    total_cost = sum((F(r["offered_par_usd"] * r["clean_price_bp"], 10_000) for r in accepted), F(0))
    wa_price_bp = (total_cost * 10_000 / total_par) if total_par else F(0)
    wa_spread_bp = F(sum(r["offered_par_usd"] * r["spread_bp"] for r in accepted), total_par) if total_par else F(0)

    rejected_duplicates = [
        (r["quote_id"], r["facility_id"], r["dealer_id"], int(r["clean_price_bp"]), outcomes[r["quote_id"]][1])
        for r in raw_rows
        if outcomes[r["quote_id"]][1] in {"REJECT_DUPLICATE_SUPERSEDED", "REJECT_DUPLICATE_PRICE_CONFLICT"}
    ]
    rejected_stale_withdrawn = [
        (r["quote_id"], r["facility_id"], r["dealer_id"], r["status"], r["expires_utc"], outcomes[r["quote_id"]][1])
        for r in raw_rows
        if outcomes[r["quote_id"]][1] in {"REJECT_STALE_EXPIRED", "REJECT_WITHDRAWN"}
    ]
    rejected_invalid_lot = [
        (r["quote_id"], r["facility_id"], int(r["offered_par_usd"]), outcomes[r["quote_id"]][1])
        for r in raw_rows
        if outcomes[r["quote_id"]][1] == "REJECT_INVALID_LOT_SIZE"
    ]

    return {
        "freeze_utc": freeze_utc,
        "total_raw_quotes": len(raw_rows),
        "outcomes": outcomes,
        "accepted": accepted,
        "referred": referred,
        "rejected_count": len(rej_rows),
        "rejected_duplicates": rejected_duplicates,
        "rejected_stale_withdrawn": rejected_stale_withdrawn,
        "rejected_invalid_lot": rejected_invalid_lot,
        "total_accepted_par_usd": total_par,
        "total_accepted_lots": total_lots,
        "total_accepted_clean_cost_usd": _fmt_usd(total_cost),
        "wa_clean_price_bp": str(wa_price_bp),
        "wa_spread_bp": str(wa_spread_bp),
        "frozen_choice_set_hash": frozen_hash,
    }


def format_report(oracle: dict[str, Any]) -> str:
    lines = [
        "=== CHAPTER 16 INDEPENDENT EXACT ORACLE (oracle16.py) ===",
        f"Branch: {BRANCH} ({DEAL_ID}) | Freeze cutoff: {oracle['freeze_utc']} | Lot increment: USD {LOT_USD:,}",
        "",
        "1. ACCEPTED FROZEN CHOICE SET",
    ]
    for r in oracle["accepted"]:
        lines.append(
            f"  {r['facility_id']} ({r['quote_id']}, {r['dealer_id']}) | borrower={r['borrower_id']} "
            f"group={r['obligor_group_id']} ({r['sector']}) | par={r['offered_par_usd']:,} ({r['lots']} lots) "
            f"| price={r['clean_price_bp']}bp | spread={r['spread_bp']}bp | clean_cost={r['clean_cost_usd']}"
        )
    lines.append(
        f"  TOTAL ACCEPTED: {len(oracle['accepted'])} facilities | par=USD {oracle['total_accepted_par_usd']:,} "
        f"({oracle['total_accepted_lots']} lots) | clean_cost=USD {oracle['total_accepted_clean_cost_usd']} "
        f"| WA_price={oracle['wa_clean_price_bp']}bp | WA_spread={oracle['wa_spread_bp']}bp"
    )
    lines.append("")
    lines.append("2. REJECTED DUPLICATES (SUPERSEDED & PRICE-CONFLICT BLOCKED)")
    for qid, fid, did, price_bp, reason in oracle["rejected_duplicates"]:
        lines.append(f"  {qid} | facility={fid} | dealer={did} | price={price_bp}bp | reason={reason}")
    lines.append("")
    lines.append("3. REJECTED STALE / EXPIRED & WITHDRAWN OFFERS")
    for qid, fid, did, status, exp, reason in oracle["rejected_stale_withdrawn"]:
        lines.append(f"  {qid} | facility={fid} | dealer={did} | status={status} | expires={exp} | reason={reason}")
    lines.append("")
    lines.append("4. REJECTED INVALID LOT SIZES")
    for qid, fid, par, reason in oracle["rejected_invalid_lot"]:
        lines.append(f"  {qid} | facility={fid} | offered_par={par:,} (rem={par % LOT_USD:,}) | reason={reason}")
    lines.append("")
    lines.append("5. REFERRED UNMAPPED OFFERS (NEVER SILENTLY DROPPED)")
    for r in oracle["referred"]:
        lines.append(
            f"  {r['quote_id']} | facility={r['facility_id']} | dealer={r['dealer_id']} "
            f"| borrower={r['borrower_id']} | par={int(r['offered_par_usd']):,} "
            f"| price={r['clean_price_bp']}bp | reason=REFER_UNMAPPED_OBLIGOR"
        )
    lines.append("")
    lines.append("6. CONSERVATION & CRYPTOGRAPHIC FREEZE HASH")
    lines.append(
        f"  Quote conservation: {len(oracle['accepted'])} accepted + {len(oracle['referred'])} referred "
        f"+ {oracle['rejected_count']} rejected == {oracle['total_raw_quotes']} raw quotes [PASS]"
    )
    lines.append(f"  Frozen choice-set SHA-256: {oracle['frozen_choice_set_hash']}")
    lines.append("")
    lines.append("ALL ORACLE CHECKS PASSED.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    oracle = run_oracle()
    report = format_report(oracle)

    # Hardcoded C16 expected invariant assertions
    assert [r["facility_id"] for r in oracle["accepted"]] == ["AL4", "BR6", "HK9", "KL5"]
    assert [r["quote_id"] for r in oracle["accepted"]] == ["Q16-01", "Q16-03", "Q16-11", "Q16-13"]
    assert [r["facility_id"] for r in oracle["referred"]] == ["JM1"]
    assert oracle["total_accepted_par_usd"] == 12_500_000
    assert oracle["total_accepted_lots"] == 50
    assert oracle["total_accepted_clean_cost_usd"] == "12345625.00"
    assert oracle["rejected_count"] == 8

    # Cross-check against evidence/candidates16.json if present
    ev_json = Path(__file__).resolve().parent.parent / "evidence" / "candidates16.json"
    if ev_json.exists():
        ev = json.loads(ev_json.read_text(encoding="utf-8"))
        assert ev["frozen_choice_set_hash"] == oracle["frozen_choice_set_hash"], "Frozen hash mismatch vs candidates16.json"
        ev_pairs = {r["quote_id"]: (r["disposition"], r["reason_code"]) for r in ev["all_quotes"]}
        assert ev_pairs == oracle["outcomes"], "Quote-level disposition mismatch vs candidates16.json"

    if "--write-evidence" in args:
        out_path = Path(__file__).resolve().parent.parent / "evidence" / "oracle16.txt"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(report, encoding="utf-8")

    print(report, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
