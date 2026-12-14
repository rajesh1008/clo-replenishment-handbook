"""Chapter 26 · Bad Trustee Data & Bitemporal Rating-Vintage Replay Engine (North Quay 1, branch D26).

June 2027 synthetic fixture (UTC timestamps, exact integer USD / basis-point / Fraction arithmetic,
standard-library Python only; zero floating-point drift).

Core acceptance challenge:
  Strictly separates three temporal axes on every rating record:
    1. rating_effective_time  (valid time: when the credit rating action takes effect)
    2. agency_receipt_time    (agency knowledge time: when the public agency feed is received)
    3. trustee_ingestion_time (trustee system time: when Haven Trustee ingests the feed)

Models a post-trade, pre-settlement CCC+ downgrade on Kestrel Packaging TLB (NQ1-TRADE-09,
Par USD 5,000,000, purchased at par on Trade Date T = 2027-06-01T10:00:00Z, settling on
Settlement Date T+6 = 2027-06-07T16:00:00Z):
  - Downgrade effective : 2027-06-03T18:00:00Z (T+2, after trade date, before settlement)
  - Agency receipt      : 2027-06-04T09:00:00Z (T+3, 15-hour effective-to-receipt lag)
  - Trustee ingestion   : 2027-06-07T09:00:00Z (T+6, 72-hour / 3-day trustee feed lag)
  - Settlement date     : 2027-06-07T16:00:00Z (T+6)
  - Determination date  : 2027-06-08T12:00:00Z (T+7)

Recomputes exact CCC Excess Haircut (lowest-Market-Value waterfall across the entire CCC basket,
HLEND §1.1 convention), Combined A+B OC Ratio, exact senior-paydown OC cure, and trade-date vs
settlement-date contractual restrictions (standard trade-date-locked indenture D26-SD-STD vs
strict settlement-date bring-down D26-SD-BRINGDOWN), while explicitly detecting look-ahead bias
whenever a replay mixes rating_effective_time with receipt/ingestion knowledge time.
"""
import csv
import json
from datetime import datetime, timezone
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
D26_DIR = LAB_DIR / "d26"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"

DEAL_NAME = "North Quay 1"
BRANCH_ID = "D26"
MANAGER_NAME = "Cedar Bridge"
TRUSTEE_NAME = "Haven"

BP_DENOM = 10_000

# North Quay 1 branch D26 capital structure and indenture parameters
CPA_USD = 100_000_000
OPENING_CASH_USD = 7_000_000
CLASS_A_DEBT_USD = 80_000_000
CLASS_B_DEBT_USD = 10_000_000
COVERED_DEBT_AB_USD = 90_000_000
EQUITY_PAR_USD = 10_000_000

CCC_CAP_BP = 750  # 7.50% of CPA = USD 7,500,000
OC_TRIGGER_BP = 11_000  # 110.00% inclusive minimum -> required ACPA = USD 99,000,000

# Canonical D26 timestamps (UTC)
TRADE_DATE_UTC = "2027-06-01T10:00:00Z"
DOWNGRADE_EFFECTIVE_UTC = "2027-06-03T18:00:00Z"
POST_EFF_PRE_REC_UTC = "2027-06-03T20:00:00Z"
AGENCY_RECEIPT_UTC = "2027-06-04T09:00:00Z"
FOLLOWON_EVAL_UTC = "2027-06-05T10:00:00Z"
TRUSTEE_INGESTION_UTC = "2027-06-07T09:00:00Z"
SETTLEMENT_DATE_UTC = "2027-06-07T16:00:00Z"
DETERMINATION_DATE_UTC = "2027-06-08T12:00:00Z"
MOODYS_FOLLOWON_RECEIPT_UTC = "2027-06-09T15:00:00Z"
RETRO_RESTATEMENT_KNOWLEDGE_UTC = "2027-06-15T12:00:00Z"

REQUIRED_VINTAGE_COLUMNS = (
    "vintage_id",
    "dataset_scope",
    "facility_id",
    "obligor",
    "position_role",
    "par_usd",
    "trade_date_utc",
    "settlement_date_utc",
    "rating_agency",
    "rating_band",
    "is_ccc",
    "market_value_bp",
    "rating_effective_time",
    "agency_receipt_time",
    "trustee_ingestion_time",
    "trustee_batch_id",
    "notes",
)

VALID_AGENCIES = ("SP", "MOODYS")
VALID_SCOPES = ("CORE_D26", "BACKDATE_STRESS")
VALID_ROLES = ("OPENING_SETTLED", "PENDING_TRADE", "FOLLOWON_CANDIDATE")
VALID_KNOWLEDGE_AXES = ("agency_receipt_time", "trustee_ingestion_time", "effective_time_UNSAFE")
VALID_AGENCY_RULES = ("LOWER_OF_SP_MOODYS", "SP_ONLY", "MOODYS_ONLY")
VALID_CLAUSE_REGIMES = (
    "D26-TD-STD",
    "D26-LAG-CHECK",
    "D26-LAG-GATE",
    "D26-SD-STD",
    "D26-SD-BRINGDOWN",
    "D26-DET-CURE",
)

CCC_RATINGS_BY_AGENCY = {
    "SP": frozenset({"CCC+", "CCC", "CCC-", "CC", "C", "D"}),
    "MOODYS": frozenset({"Caa1", "Caa2", "Caa3", "Ca", "C"}),
}

RATING_RANK = {
    # Lower integer = stronger credit quality
    "BB-": 1, "Ba3": 1,
    "B+": 2, "B1": 2,
    "B": 3, "B2": 3,
    "B-": 4, "B3": 4,
    "CCC+": 5, "Caa1": 5,
    "CCC": 6, "Caa2": 6,
    "CCC-": 7, "Caa3": 7,
    "CC": 8, "Ca": 8,
    "C": 9, "D": 10,
}

OPENING_FACILITY_IDS = ("NQ1-PERF-01", "NQ1-PERF-02", "NQ1-CCC-01", "NQ1-CCC-02")
TRADE1_FACILITY_ID = "NQ1-TRADE-09"
TRADE2_FACILITY_ID = "NQ1-TRADE-10"


def parse_nonneg_int(val, field: str) -> int:
    """Strictly parse a non-negative integer; reject booleans, floats, and negatives."""
    if isinstance(val, bool):
        raise ValueError(f"{field}: boolean not permitted where integer required")
    if isinstance(val, int):
        if val < 0:
            raise ValueError(f"{field}: negative integer {val} not permitted")
        return val
    if isinstance(val, str):
        s = val.strip()
        if not s or not s.isascii() or not s.isdecimal():
            raise ValueError(f"{field}: invalid non-negative integer string {val!r}")
        return int(s)
    raise ValueError(f"{field}: unsupported type {type(val).__name__}")


def parse_bool(val, field: str) -> bool:
    """Strictly parse boolean ('true'/'false' or bool)."""
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        s = val.strip().lower()
        if s == "true":
            return True
        if s == "false":
            return False
    raise ValueError(f"{field}: invalid boolean {val!r} (expected 'true' or 'false')")


def parse_utc(ts: str, field: str = "timestamp") -> datetime:
    """Strictly parse ISO-8601 UTC timestamp ending in 'Z'."""
    if not isinstance(ts, str) or not ts.endswith("Z"):
        raise ValueError(f"{field}: UTC timestamp must end with 'Z', got {ts!r}")
    try:
        dt = datetime.fromisoformat(ts[:-1] + "+00:00")
    except ValueError as exc:
        raise ValueError(f"{field}: malformed UTC timestamp {ts!r}") from exc
    if dt.tzinfo is None:
        raise ValueError(f"{field}: timezone missing on {ts!r}")
    return dt.astimezone(timezone.utc)


def fmt_pct(frac: F) -> str:
    """Format exact Fraction as percentage string with 2 decimal places (deterministic rounding)."""
    scaled = frac * F(10_000, 1)
    # Round half to even via exact integer arithmetic
    q, r = divmod(scaled.numerator, scaled.denominator)
    twice_r = 2 * r
    if twice_r > scaled.denominator or (twice_r == scaled.denominator and q % 2 == 1):
        q += 1
    whole, dec = divmod(q, 100)
    return f"{whole}.{dec:02d}%"


def load_vintages(
    path: Path | None = None,
    *,
    include_backdate_stress: bool = False,
) -> list[dict]:
    """Load and strictly validate bitemporal rating vintages from CSV.

    Enforces:
      - Required schema columns
      - Unique vintage_id
      - Consistent par_usd, obligor, position_role per facility_id
      - Rating-band consistency with is_ccc flag
      - Strict causal monotonicity:
            rating_effective_time <= agency_receipt_time <= trustee_ingestion_time
    """
    csv_path = path if path is not None else (D26_DIR / "vintages.csv")
    with csv_path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None or tuple(reader.fieldnames) != REQUIRED_VINTAGE_COLUMNS:
            raise ValueError(
                f"vintages.csv columns mismatch: got {reader.fieldnames}, expected {REQUIRED_VINTAGE_COLUMNS}"
            )
        raw_rows = list(reader)

    if not raw_rows:
        raise ValueError("vintages.csv is empty")

    seen_ids: set[str] = set()
    facility_meta: dict[str, tuple[str, str, int]] = {}
    parsed: list[dict] = []

    for row in raw_rows:
        vid = row["vintage_id"].strip()
        if not vid or vid in seen_ids:
            raise ValueError(f"Duplicate or empty vintage_id: {vid!r}")
        seen_ids.add(vid)

        scope = row["dataset_scope"].strip()
        if scope not in VALID_SCOPES:
            raise ValueError(f"{vid}: invalid dataset_scope {scope!r}")

        fid = row["facility_id"].strip()
        obligor = row["obligor"].strip()
        role = row["position_role"].strip()
        if role not in VALID_ROLES:
            raise ValueError(f"{vid}: invalid position_role {role!r}")

        par_usd = parse_nonneg_int(row["par_usd"], f"{vid}.par_usd")
        if par_usd == 0:
            raise ValueError(f"{vid}: par_usd must be positive")

        if fid in facility_meta:
            if facility_meta[fid] != (obligor, role, par_usd):
                raise ValueError(f"{vid}: inconsistent facility metadata for {fid}")
        else:
            facility_meta[fid] = (obligor, role, par_usd)

        trade_dt = parse_utc(row["trade_date_utc"].strip(), f"{vid}.trade_date_utc")
        settle_dt = parse_utc(row["settlement_date_utc"].strip(), f"{vid}.settlement_date_utc")
        if settle_dt < trade_dt:
            raise ValueError(f"{vid}: settlement_date_utc precedes trade_date_utc")

        agency = row["rating_agency"].strip()
        if agency not in VALID_AGENCIES:
            raise ValueError(f"{vid}: invalid rating_agency {agency!r}")

        band = row["rating_band"].strip()
        if band not in RATING_RANK:
            raise ValueError(f"{vid}: unrecognized rating_band {band!r}")

        is_ccc = parse_bool(row["is_ccc"], f"{vid}.is_ccc")
        expected_ccc = band in CCC_RATINGS_BY_AGENCY[agency]
        if is_ccc != expected_ccc:
            raise ValueError(
                f"{vid}: is_ccc={is_ccc} disagrees with agency {agency} rating {band!r}"
            )

        mv_bp = parse_nonneg_int(row["market_value_bp"], f"{vid}.market_value_bp")
        if mv_bp > BP_DENOM:
            raise ValueError(f"{vid}: market_value_bp {mv_bp} exceeds 10000 bp (par)")

        eff_dt = parse_utc(row["rating_effective_time"].strip(), f"{vid}.rating_effective_time")
        rec_dt = parse_utc(row["agency_receipt_time"].strip(), f"{vid}.agency_receipt_time")
        ing_dt = parse_utc(row["trustee_ingestion_time"].strip(), f"{vid}.trustee_ingestion_time")

        # Causal monotonicity invariant: effective <= agency_receipt <= trustee_ingestion
        if rec_dt < eff_dt:
            raise ValueError(
                f"{vid}: causal violation — agency_receipt_time ({row['agency_receipt_time']}) "
                f"precedes rating_effective_time ({row['rating_effective_time']})"
            )
        if ing_dt < rec_dt:
            raise ValueError(
                f"{vid}: causal violation — trustee_ingestion_time ({row['trustee_ingestion_time']}) "
                f"precedes agency_receipt_time ({row['agency_receipt_time']})"
            )

        rec = {
            "vintage_id": vid,
            "dataset_scope": scope,
            "facility_id": fid,
            "obligor": obligor,
            "position_role": role,
            "par_usd": par_usd,
            "trade_date_utc": row["trade_date_utc"].strip(),
            "settlement_date_utc": row["settlement_date_utc"].strip(),
            "rating_agency": agency,
            "rating_band": band,
            "rating_rank": RATING_RANK[band],
            "is_ccc": is_ccc,
            "market_value_bp": mv_bp,
            "rating_effective_time": row["rating_effective_time"].strip(),
            "agency_receipt_time": row["agency_receipt_time"].strip(),
            "trustee_ingestion_time": row["trustee_ingestion_time"].strip(),
            "effective_dt": eff_dt,
            "receipt_dt": rec_dt,
            "ingestion_dt": ing_dt,
            "effective_to_receipt_hours": int((rec_dt - eff_dt).total_seconds() // 3600),
            "trustee_lag_hours": int((ing_dt - rec_dt).total_seconds() // 3600),
            "trustee_batch_id": row["trustee_batch_id"].strip(),
            "notes": row["notes"].strip(),
        }
        if scope == "CORE_D26" or include_backdate_stress:
            parsed.append(rec)

    return parsed


def _latest_agency_vintage(
    rows: list[dict],
    facility_id: str,
    agency: str,
    valid_dt: datetime,
    knowledge_dt: datetime,
    knowledge_axis: str,
) -> dict | None:
    """Select the single controlling rating vintage for (facility_id, agency) under bitemporal cuts."""
    eligible: list[dict] = []
    for r in rows:
        if r["facility_id"] != facility_id or r["rating_agency"] != agency:
            continue
        if r["effective_dt"] > valid_dt:
            continue
        if knowledge_axis == "agency_receipt_time":
            if r["receipt_dt"] > knowledge_dt:
                continue
        elif knowledge_axis == "trustee_ingestion_time":
            if r["ingestion_dt"] > knowledge_dt:
                continue
        elif knowledge_axis == "effective_time_UNSAFE":
            # Deliberately omits receipt/ingestion knowledge gate to model look-ahead bias!
            pass
        else:
            raise ValueError(f"Unknown knowledge_axis: {knowledge_axis!r}")
        eligible.append(r)

    if not eligible:
        return None

    # Latest effective_time wins; if restated for the same effective_time, latest receipt_time wins
    eligible.sort(key=lambda x: (x["effective_dt"], x["receipt_dt"], x["vintage_id"]))
    return eligible[-1]


def detect_lookahead_bias(
    selected_vintages: list[dict],
    as_of_knowledge_time: str,
    expected_axis: str = "agency_receipt_time",
) -> dict:
    """Catch look-ahead bias whenever selected vintages were not yet received/ingested at knowledge time."""
    if expected_axis not in ("agency_receipt_time", "trustee_ingestion_time"):
        raise ValueError(f"expected_axis must be agency_receipt_time or trustee_ingestion_time, got {expected_axis!r}")
    knowledge_dt = parse_utc(as_of_knowledge_time, "as_of_knowledge_time")
    leaks: list[dict] = []
    max_leak_hours = 0

    for v in selected_vintages:
        gate_dt = v["receipt_dt"] if expected_axis == "agency_receipt_time" else v["ingestion_dt"]
        gate_str = v["agency_receipt_time"] if expected_axis == "agency_receipt_time" else v["trustee_ingestion_time"]
        if gate_dt > knowledge_dt:
            leak_secs = int((gate_dt - knowledge_dt).total_seconds())
            leak_hours = F(leak_secs, 3600)
            if leak_hours > max_leak_hours:
                max_leak_hours = leak_hours
            leaks.append(
                {
                    "vintage_id": v["vintage_id"],
                    "facility_id": v["facility_id"],
                    "rating_agency": v["rating_agency"],
                    "rating_band": v["rating_band"],
                    "rating_effective_time": v["rating_effective_time"],
                    "knowledge_gate_field": expected_axis,
                    "knowledge_gate_time": gate_str,
                    "as_of_knowledge_time": as_of_knowledge_time,
                    "lookahead_seconds": leak_secs,
                    "lookahead_hours_exact": str(leak_hours),
                }
            )

    return {
        "lookahead_bias": bool(leaks),
        "leaked_count": len(leaks),
        "max_lookahead_hours_exact": str(max_leak_hours),
        "leaked_vintages": leaks,
        "violation_codes": ["LOOKAHEAD_BIAS_EFFECTIVE_VS_RECEIPT"] if leaks else [],
    }


def resolve_portfolio_ratings(
    vintages: list[dict],
    facility_ids: tuple[str, ...] | list[str],
    as_of_valid_time: str,
    as_of_knowledge_time: str,
    *,
    knowledge_axis: str = "agency_receipt_time",
    agency_rule: str = "LOWER_OF_SP_MOODYS",
) -> dict:
    """Resolve point-in-time ratings for each facility under explicit bitemporal axes and agency rule."""
    if knowledge_axis not in VALID_KNOWLEDGE_AXES:
        raise ValueError(f"Invalid knowledge_axis: {knowledge_axis!r}")
    if agency_rule not in VALID_AGENCY_RULES:
        raise ValueError(f"Invalid agency_rule: {agency_rule!r}")

    valid_dt = parse_utc(as_of_valid_time, "as_of_valid_time")
    knowledge_dt = parse_utc(as_of_knowledge_time, "as_of_knowledge_time")

    agencies_to_check = (
        ("SP", "MOODYS")
        if agency_rule == "LOWER_OF_SP_MOODYS"
        else (("SP",) if agency_rule == "SP_ONLY" else ("MOODYS",))
    )

    positions: list[dict] = []
    selected_vintages: list[dict] = []

    for fid in facility_ids:
        agency_hits: dict[str, dict] = {}
        for ag in agencies_to_check:
            hit = _latest_agency_vintage(vintages, fid, ag, valid_dt, knowledge_dt, knowledge_axis)
            if hit is not None:
                agency_hits[ag] = hit
                selected_vintages.append(hit)
        if not agency_hits:
            raise ValueError(
                f"No rating vintage found for {fid} at valid={as_of_valid_time}, "
                f"knowledge={as_of_knowledge_time} ({knowledge_axis}, {agency_rule})"
            )

        # Controlling rating under LOWER_OF_SP_MOODYS: worst (highest rank) rating governs;
        # market value takes the conservative lowest MV across active controlling vintages.
        ordered = sorted(
            agency_hits.values(),
            key=lambda x: (-x["rating_rank"], x["market_value_bp"], x["rating_agency"]),
        )
        controlling = ordered[0]
        effective_mv_bp = min(v["market_value_bp"] for v in agency_hits.values())
        any_ccc = any(v["is_ccc"] for v in agency_hits.values())

        positions.append(
            {
                "facility_id": fid,
                "obligor": controlling["obligor"],
                "position_role": controlling["position_role"],
                "par_usd": controlling["par_usd"],
                "controlling_agency": controlling["rating_agency"],
                "controlling_vintage_id": controlling["vintage_id"],
                "controlling_rating": controlling["rating_band"],
                "is_ccc": any_ccc,
                "market_value_bp": effective_mv_bp,
                "sp_rating": agency_hits["SP"]["rating_band"] if "SP" in agency_hits else None,
                "sp_vintage_id": agency_hits["SP"]["vintage_id"] if "SP" in agency_hits else None,
                "moodys_rating": agency_hits["MOODYS"]["rating_band"] if "MOODYS" in agency_hits else None,
                "moodys_vintage_id": agency_hits["MOODYS"]["vintage_id"] if "MOODYS" in agency_hits else None,
            }
        )

    expected_gate = (
        "trustee_ingestion_time" if knowledge_axis == "trustee_ingestion_time" else "agency_receipt_time"
    )
    bias_report = detect_lookahead_bias(selected_vintages, as_of_knowledge_time, expected_axis=expected_gate)

    return {
        "as_of_valid_time": as_of_valid_time,
        "as_of_knowledge_time": as_of_knowledge_time,
        "knowledge_axis": knowledge_axis,
        "agency_rule": agency_rule,
        "positions": positions,
        "selected_vintage_ids": [v["vintage_id"] for v in selected_vintages],
        "lookahead_audit": bias_report,
    }


def compute_oc_cure_paydown(
    adjusted_collateral_usd: int,
    covered_debt_usd: int = COVERED_DEBT_AB_USD,
    oc_trigger_bp: int = OC_TRIGGER_BP,
    unit: int = 1,
) -> dict:
    """Compute exact minimum senior debt paydown x (in whole units) to cure OC >= trigger.

    Solves: adjusted_collateral_usd / (covered_debt_usd - x) >= oc_trigger_bp / 10_000
    i.e.,   10_000 * adjusted_collateral_usd >= oc_trigger_bp * (covered_debt_usd - x)
    i.e.,   oc_trigger_bp * x >= oc_trigger_bp * covered_debt_usd - 10_000 * adjusted_collateral_usd.
    """
    parse_nonneg_int(adjusted_collateral_usd, "adjusted_collateral_usd")
    parse_nonneg_int(covered_debt_usd, "covered_debt_usd")
    parse_nonneg_int(oc_trigger_bp, "oc_trigger_bp")
    parse_nonneg_int(unit, "unit")
    if unit == 0:
        raise ValueError("unit must be >= 1")

    shortfall_scaled = oc_trigger_bp * covered_debt_usd - BP_DENOM * adjusted_collateral_usd
    if shortfall_scaled <= 0:
        return {
            "cure_needed": False,
            "unit_usd": unit,
            "senior_paydown_usd": 0,
            "post_cure_debt_usd": covered_debt_usd,
            "post_cure_oc_exact": str(F(adjusted_collateral_usd, covered_debt_usd)),
            "post_cure_oc_pct": fmt_pct(F(adjusted_collateral_usd, covered_debt_usd)),
            "collateral_par_cure_usd": 0,
        }

    step = unit * oc_trigger_bp
    units_needed = (shortfall_scaled + step - 1) // step
    paydown_usd = units_needed * unit
    post_debt = covered_debt_usd - paydown_usd
    post_oc = F(adjusted_collateral_usd, post_debt)
    assert post_oc >= F(oc_trigger_bp, BP_DENOM)

    # Also verify paydown - unit fails (minimality proof)
    if paydown_usd >= unit:
        prev_oc = F(adjusted_collateral_usd, covered_debt_usd - (paydown_usd - unit))
        assert prev_oc < F(oc_trigger_bp, BP_DENOM)

    # Alternative collateral par-build cure (adding eligible par without debt reduction)
    coll_cure_f = F(shortfall_scaled, BP_DENOM)
    coll_cure_usd = (shortfall_scaled + BP_DENOM - 1) // BP_DENOM
    assert F(adjusted_collateral_usd + coll_cure_usd, covered_debt_usd) >= F(oc_trigger_bp, BP_DENOM)

    return {
        "cure_needed": True,
        "unit_usd": unit,
        "senior_paydown_usd": paydown_usd,
        "post_cure_debt_usd": post_debt,
        "post_cure_oc_exact": str(post_oc),
        "post_cure_oc_pct": fmt_pct(post_oc),
        "collateral_par_cure_usd": coll_cure_usd,
        "collateral_par_cure_exact": str(coll_cure_f),
    }


def compute_ccc_excess_and_oc(
    positions: list[dict],
    principal_cash_usd: int,
    *,
    covered_debt_usd: int = COVERED_DEBT_AB_USD,
    ccc_cap_bp: int = CCC_CAP_BP,
    oc_trigger_bp: int = OC_TRIGGER_BP,
) -> dict:
    """Compute exact CCC Excess Haircut (lowest-MV allocation) and Combined A+B OC Ratio."""
    parse_nonneg_int(principal_cash_usd, "principal_cash_usd")
    loans_par_usd = sum(p["par_usd"] for p in positions)
    cpa_usd = loans_par_usd + principal_cash_usd
    if cpa_usd == 0:
        raise ValueError("Collateral Principal Amount cannot be zero")

    ccc_cap_f = F(cpa_usd * ccc_cap_bp, BP_DENOM)
    if ccc_cap_f.denominator != 1:
        raise ValueError(f"Non-integer CCC cap USD: {ccc_cap_f}")
    ccc_cap_usd = int(ccc_cap_f.numerator)

    ccc_loans = [p for p in positions if p["is_ccc"]]
    ccc_par_usd = sum(p["par_usd"] for p in ccc_loans)
    ccc_share = F(ccc_par_usd, cpa_usd)
    ccc_excess_usd = max(0, ccc_par_usd - ccc_cap_usd)
    ccc_limit_pass = ccc_par_usd <= ccc_cap_usd

    # Standard CLO rule (HLEND §1.1): CCC Excess is composed of the CCC loans with the
    # LOWEST relative Market Values up to ccc_excess_usd.
    ccc_sorted = sorted(ccc_loans, key=lambda p: (p["market_value_bp"], p["facility_id"]))
    remaining_excess = ccc_excess_usd
    excess_allocations: list[dict] = []
    total_haircut_f = F(0, 1)

    for loan in ccc_sorted:
        alloc_par = min(loan["par_usd"], remaining_excess)
        remaining_excess -= alloc_par
        discount_rate = F(BP_DENOM - loan["market_value_bp"], BP_DENOM)
        haircut_f = F(alloc_par, 1) * discount_rate
        if haircut_f.denominator != 1:
            raise ValueError(f"Non-integer haircut on {loan['facility_id']}: {haircut_f}")
        haircut_usd = int(haircut_f.numerator)
        total_haircut_f += haircut_f
        excess_allocations.append(
            {
                "facility_id": loan["facility_id"],
                "obligor": loan["obligor"],
                "par_usd": loan["par_usd"],
                "market_value_bp": loan["market_value_bp"],
                "excess_par_allocated_usd": alloc_par,
                "par_kept_in_cap_usd": loan["par_usd"] - alloc_par,
                "haircut_usd": haircut_usd,
            }
        )

    assert remaining_excess == 0
    total_haircut_usd = int(total_haircut_f.numerator)

    # Diagnostic comparison: naive error of taking CCC excess solely from NQ1-TRADE-09
    # instead of sorting the entire CCC basket by lowest MV.
    naive_kestrel_haircut_usd = 0
    kestrel_rows = [p for p in ccc_loans if p["facility_id"] == TRADE1_FACILITY_ID]
    if ccc_excess_usd > 0 and kestrel_rows:
        kmv = kestrel_rows[0]["market_value_bp"]
        naive_f = F(min(ccc_excess_usd, kestrel_rows[0]["par_usd"]) * (BP_DENOM - kmv), BP_DENOM)
        naive_kestrel_haircut_usd = int(naive_f.numerator) if naive_f.denominator == 1 else int(naive_f)

    adjusted_collateral_usd = cpa_usd - total_haircut_usd
    oc_ratio = F(adjusted_collateral_usd, covered_debt_usd)
    oc_trigger = F(oc_trigger_bp, BP_DENOM)
    required_acpa_f = F(covered_debt_usd * oc_trigger_bp, BP_DENOM)
    assert required_acpa_f.denominator == 1
    required_acpa_usd = int(required_acpa_f.numerator)
    oc_pass = oc_ratio >= oc_trigger
    oc_cushion_usd = adjusted_collateral_usd - required_acpa_usd

    cure_exact = compute_oc_cure_paydown(adjusted_collateral_usd, covered_debt_usd, oc_trigger_bp, unit=1)
    cure_100k = compute_oc_cure_paydown(adjusted_collateral_usd, covered_debt_usd, oc_trigger_bp, unit=100_000)

    return {
        "loans_par_usd": loans_par_usd,
        "principal_cash_usd": principal_cash_usd,
        "cpa_usd": cpa_usd,
        "covered_debt_usd": covered_debt_usd,
        "ccc_cap_bp": ccc_cap_bp,
        "ccc_cap_usd": ccc_cap_usd,
        "ccc_par_usd": ccc_par_usd,
        "ccc_share_exact": str(ccc_share),
        "ccc_share_pct": fmt_pct(ccc_share),
        "ccc_limit_pass": ccc_limit_pass,
        "ccc_excess_usd": ccc_excess_usd,
        "ccc_haircut_usd": total_haircut_usd,
        "naive_single_loan_haircut_usd": naive_kestrel_haircut_usd,
        "lowest_mv_externality_usd": total_haircut_usd - naive_kestrel_haircut_usd,
        "ccc_excess_allocations": excess_allocations,
        "adjusted_collateral_usd": adjusted_collateral_usd,
        "required_acpa_usd": required_acpa_usd,
        "oc_trigger_bp": oc_trigger_bp,
        "oc_ratio_exact": str(oc_ratio),
        "oc_ratio_pct": fmt_pct(oc_ratio),
        "oc_pass": oc_pass,
        "oc_cushion_usd": oc_cushion_usd,
        "oc_cure_exact_usd1": cure_exact,
        "oc_cure_unit_100k": cure_100k,
    }


def evaluate_scenario(
    scenario_id: str,
    label: str,
    vintages: list[dict],
    *,
    as_of_valid_time: str,
    as_of_knowledge_time: str,
    knowledge_axis: str,
    clause_regime: str,
    include_trade1: bool = True,
    include_trade2: bool = False,
    agency_rule: str = "LOWER_OF_SP_MOODYS",
    allow_retrospective: bool = False,
) -> dict:
    """Evaluate a complete Chapter 26 bitemporal replay scenario and contractual restriction check."""
    if clause_regime not in VALID_CLAUSE_REGIMES:
        raise ValueError(f"Unknown clause_regime: {clause_regime!r}")

    facility_ids = list(OPENING_FACILITY_IDS)
    principal_cash = OPENING_CASH_USD
    if include_trade1:
        facility_ids.append(TRADE1_FACILITY_ID)
        principal_cash -= 5_000_000
    if include_trade2:
        facility_ids.append(TRADE2_FACILITY_ID)
        principal_cash -= 2_000_000

    resolved = resolve_portfolio_ratings(
        vintages,
        facility_ids,
        as_of_valid_time=as_of_valid_time,
        as_of_knowledge_time=as_of_knowledge_time,
        knowledge_axis=knowledge_axis,
        agency_rule=agency_rule,
    )

    # Under D26-SD-BRINGDOWN, if Trade 1 fails the >= B- rating bring-down at settlement,
    # settlement is HALTED and the USD 5,000,000 remains in principal cash!
    trade1_pos = next((p for p in resolved["positions"] if p["facility_id"] == TRADE1_FACILITY_ID), None)
    trade1_elig_pass = True if trade1_pos is None else (not trade1_pos["is_ccc"])

    effective_positions = resolved["positions"]
    effective_cash = principal_cash
    settlement_halted = False

    if clause_regime == "D26-SD-BRINGDOWN" and include_trade1 and not trade1_elig_pass:
        settlement_halted = True
        effective_positions = [p for p in resolved["positions"] if p["facility_id"] != TRADE1_FACILITY_ID]
        effective_cash = principal_cash + 5_000_000

    metrics = compute_ccc_excess_and_oc(effective_positions, effective_cash)
    raw_metrics = (
        metrics
        if not settlement_halted
        else compute_ccc_excess_and_oc(resolved["positions"], principal_cash)
    )

    # Also compute clean point-in-time agency reference to detect trustee lag divergence or look-ahead distortion
    clean_agency = resolve_portfolio_ratings(
        vintages,
        facility_ids,
        as_of_valid_time=as_of_valid_time,
        as_of_knowledge_time=as_of_knowledge_time,
        knowledge_axis="agency_receipt_time",
        agency_rule=agency_rule,
    )
    clean_agency_metrics = compute_ccc_excess_and_oc(clean_agency["positions"], principal_cash)

    lookahead = resolved["lookahead_audit"]["lookahead_bias"] and not allow_retrospective
    trustee_diverges_from_agency = (
        knowledge_axis == "trustee_ingestion_time"
        and (
            raw_metrics["ccc_par_usd"] != clean_agency_metrics["ccc_par_usd"]
            or raw_metrics["oc_ratio_exact"] != clean_agency_metrics["oc_ratio_exact"]
        )
    )

    # Contractual decision classification
    reason_codes: list[str] = []
    if lookahead:
        decision_status = "INVALID_LOOKAHEAD_BIAS"
        reason_codes.extend(resolved["lookahead_audit"]["violation_codes"])
    elif allow_retrospective:
        decision_status = "RETROSPECTIVE_RESTATEMENT_ONLY"
        reason_codes.append("AUTHORIZED_RETROSPECTIVE_RESTATEMENT")
    elif clause_regime == "D26-TD-STD":
        if trade1_elig_pass and metrics["ccc_limit_pass"] and metrics["oc_pass"]:
            decision_status = "TRADE_APPROVED_TD_COMPLIANT"
            reason_codes.append("D26_TD_ELIG_CCC_OC_PASS")
        else:
            decision_status = "TRADE_REJECTED_TD_BREACH"
            if not trade1_elig_pass:
                reason_codes.append("D26_TD_MIN_RATING_FAIL")
            if not metrics["ccc_limit_pass"]:
                reason_codes.append("D26_TD_CCC_CAP_BREACH")
            if not metrics["oc_pass"]:
                reason_codes.append("D26_TD_OC_BREACH")
    elif clause_regime == "D26-LAG-CHECK":
        if trustee_diverges_from_agency:
            decision_status = "STALE_TRUSTEE_FEED_DIVERGENCE"
            reason_codes.append("HAVEN_3DAY_LAG_MASKS_OC_BREACH")
        elif not metrics["oc_pass"]:
            decision_status = "AGENCY_KNOWN_OC_BREACH_ALERT"
            reason_codes.append("POST_TRADE_DOWNGRADE_OC_BREACH")
        else:
            decision_status = "NO_EVENT_KNOWN_YET"
            reason_codes.append("DOWNGRADE_NOT_YET_RECEIVED")
    elif clause_regime == "D26-LAG-GATE":
        if trustee_diverges_from_agency and metrics["oc_pass"] and not clean_agency_metrics["oc_pass"]:
            decision_status = "STALE_TRUSTEE_FALSE_PASS"
            reason_codes.append("STALE_TRUSTEE_APPROVES_BREACHING_FOLLOWON")
        elif not metrics["oc_pass"]:
            decision_status = "BLOCK_NEW_REINVESTMENT"
            reason_codes.append("AGENCY_PIT_BLOCKS_PAR_FOLLOWON_UNDER_OC_BREACH")
        else:
            decision_status = "FOLLOWON_APPROVED"
            reason_codes.append("FOLLOWON_COMPLIANT")
    elif clause_regime == "D26-SD-STD":
        # Trade-date-locked indenture: committed trade MUST settle; OC breach recognized post-settlement
        if not metrics["oc_pass"]:
            decision_status = "SETTLE_COMMITTED_OC_BREACH"
            reason_codes.append("D26_SD_TD_LOCKED_MUST_SETTLE")
            reason_codes.append("POST_SETTLEMENT_OC_BREACH_109PCT")
        else:
            decision_status = "SETTLE_COMMITTED_COMPLIANT"
            reason_codes.append("D26_SD_SETTLED_COMPLIANT")
    elif clause_regime == "D26-SD-BRINGDOWN":
        if settlement_halted:
            decision_status = "HALT_SETTLEMENT_BRINGDOWN_FAIL"
            reason_codes.append("D26_SD_BRINGDOWN_MIN_RATING_FAIL")
            reason_codes.append("CASH_RETAINED_OC_PRESERVED_111_11PCT")
        else:
            decision_status = "SETTLE_BRINGDOWN_PASS"
            reason_codes.append("D26_SD_BRINGDOWN_PASS")
    elif clause_regime == "D26-DET-CURE":
        if not metrics["oc_pass"]:
            decision_status = "OC_BREACH_CURE_REQUIRED"
            reason_codes.append("RECONCILED_AGENCY_AND_TRUSTEE_OC_BREACH")
            reason_codes.append(f"EXACT_SENIOR_PAYDOWN_USD_{metrics['oc_cure_exact_usd1']['senior_paydown_usd']}")
        else:
            decision_status = "DETERMINATION_COMPLIANT"
    else:
        raise ValueError(f"Unhandled clause_regime: {clause_regime}")

    # Quantify rating-feed distortion against clean point-in-time agency baseline (pre-halt apples-to-apples)
    distortion_vs_clean_agency = {
        "ccc_par_delta_usd": raw_metrics["ccc_par_usd"] - clean_agency_metrics["ccc_par_usd"],
        "ccc_excess_delta_usd": raw_metrics["ccc_excess_usd"] - clean_agency_metrics["ccc_excess_usd"],
        "ccc_haircut_delta_usd": raw_metrics["ccc_haircut_usd"] - clean_agency_metrics["ccc_haircut_usd"],
        "acpa_delta_usd": raw_metrics["adjusted_collateral_usd"] - clean_agency_metrics["adjusted_collateral_usd"],
        "oc_ratio_clean_agency_exact": clean_agency_metrics["oc_ratio_exact"],
        "oc_pass_clean_agency": clean_agency_metrics["oc_pass"],
        "trustee_diverges_from_agency": trustee_diverges_from_agency,
    }

    return {
        "scenario_id": scenario_id,
        "label": label,
        "valid_time_utc": as_of_valid_time,
        "knowledge_time_utc": as_of_knowledge_time,
        "knowledge_axis": knowledge_axis,
        "agency_rule": agency_rule,
        "clause_regime": clause_regime,
        "include_trade1": include_trade1,
        "include_trade2": include_trade2,
        "trade1_elig_pass": trade1_elig_pass,
        "settlement_halted": settlement_halted,
        "ccc_par_usd": metrics["ccc_par_usd"],
        "ccc_share_exact": metrics["ccc_share_exact"],
        "ccc_share_pct": metrics["ccc_share_pct"],
        "ccc_excess_usd": metrics["ccc_excess_usd"],
        "ccc_haircut_usd": metrics["ccc_haircut_usd"],
        "adjusted_collateral_usd": metrics["adjusted_collateral_usd"],
        "covered_debt_usd": metrics["covered_debt_usd"],
        "oc_ratio_exact": metrics["oc_ratio_exact"],
        "oc_ratio_pct": metrics["oc_ratio_pct"],
        "oc_pass": metrics["oc_pass"],
        "oc_cushion_usd": metrics["oc_cushion_usd"],
        "lookahead_bias": lookahead,
        "decision_status": decision_status,
        "reason_codes": reason_codes,
        "metrics": metrics,
        "lookahead_audit": resolved["lookahead_audit"],
        "distortion_vs_clean_agency": distortion_vs_clean_agency,
        "positions": effective_positions,
        "selected_vintage_ids": resolved["selected_vintage_ids"],
    }


BENCHMARK_SCENARIOS = (
    {
        "scenario_id": "S01_TD_PIT_AGENCY",
        "label": "Trade Date (1 Jun 10:00Z) — Point-in-Time Agency Feed (Kestrel B- eligible, OC 111.11% PASS)",
        "valid_time": TRADE_DATE_UTC,
        "knowledge_time": TRADE_DATE_UTC,
        "knowledge_axis": "agency_receipt_time",
        "clause_regime": "D26-TD-STD",
        "include_trade1": True,
        "include_trade2": False,
        "use_backdate_stress": False,
    },
    {
        "scenario_id": "S02_TD_PIT_TRUSTEE",
        "label": "Trade Date (1 Jun 10:00Z) — Point-in-Time Haven Trustee Feed (aligned with agency, OC 111.11% PASS)",
        "valid_time": TRADE_DATE_UTC,
        "knowledge_time": TRADE_DATE_UTC,
        "knowledge_axis": "trustee_ingestion_time",
        "clause_regime": "D26-TD-STD",
        "include_trade1": True,
        "include_trade2": False,
        "use_backdate_stress": False,
    },
    {
        "scenario_id": "S03_T2_POST_EFF_PIT_AGENCY",
        "label": "T+2 (3 Jun 20:00Z, 2h after effective, 13h before receipt) — Clean PIT Agency Replay (no leak, OC 111.11%)",
        "valid_time": POST_EFF_PRE_REC_UTC,
        "knowledge_time": POST_EFF_PRE_REC_UTC,
        "knowledge_axis": "agency_receipt_time",
        "clause_regime": "D26-LAG-CHECK",
        "include_trade1": True,
        "include_trade2": False,
        "use_backdate_stress": False,
    },
    {
        "scenario_id": "S04_T2_LOOKAHEAD_MIXED_TIME",
        "label": "T+2 (3 Jun 20:00Z) — UNSAFE effective-time-only replay mixes effective & receipt time -> LOOKAHEAD BIAS",
        "valid_time": POST_EFF_PRE_REC_UTC,
        "knowledge_time": POST_EFF_PRE_REC_UTC,
        "knowledge_axis": "effective_time_UNSAFE",
        "clause_regime": "D26-LAG-CHECK",
        "include_trade1": True,
        "include_trade2": False,
        "use_backdate_stress": False,
    },
    {
        "scenario_id": "S05_T3_AGENCY_RECEIPT",
        "label": "T+3 (4 Jun 12:00Z) — Agency Feed Received: Kestrel CCC+, USD 1.9m haircut, OC 109.00% BREACH",
        "valid_time": "2027-06-04T12:00:00Z",
        "knowledge_time": "2027-06-04T12:00:00Z",
        "knowledge_axis": "agency_receipt_time",
        "clause_regime": "D26-LAG-CHECK",
        "include_trade1": True,
        "include_trade2": False,
        "use_backdate_stress": False,
    },
    {
        "scenario_id": "S06_T3_TRUSTEE_STALE_LAG",
        "label": "T+3 (4 Jun 12:00Z) — Haven Trustee 3-Day Lag: still shows Kestrel B- & OC 111.11% PASS (DIVERGENCE)",
        "valid_time": "2027-06-04T12:00:00Z",
        "knowledge_time": "2027-06-04T12:00:00Z",
        "knowledge_axis": "trustee_ingestion_time",
        "clause_regime": "D26-LAG-CHECK",
        "include_trade1": True,
        "include_trade2": False,
        "use_backdate_stress": False,
    },
    {
        "scenario_id": "S07_T4_FOLLOWON_TRUSTEE_TRAP",
        "label": "T+4 (5 Jun 10:00Z) — Follow-On Orchid Purchase on Lagged Trustee Feed -> STALE_TRUSTEE_FALSE_PASS",
        "valid_time": FOLLOWON_EVAL_UTC,
        "knowledge_time": FOLLOWON_EVAL_UTC,
        "knowledge_axis": "trustee_ingestion_time",
        "clause_regime": "D26-LAG-GATE",
        "include_trade1": True,
        "include_trade2": True,
        "use_backdate_stress": False,
    },
    {
        "scenario_id": "S08_T4_FOLLOWON_AGENCY_BLOCK",
        "label": "T+4 (5 Jun 10:00Z) — Follow-On Orchid Purchase on Agency PIT Feed -> BLOCK_NEW_REINVESTMENT (OC 109.00%)",
        "valid_time": FOLLOWON_EVAL_UTC,
        "knowledge_time": FOLLOWON_EVAL_UTC,
        "knowledge_axis": "agency_receipt_time",
        "clause_regime": "D26-LAG-GATE",
        "include_trade1": True,
        "include_trade2": True,
        "use_backdate_stress": False,
    },
    {
        "scenario_id": "S09_T6_SETTLE_STD_INDENTURE",
        "label": "T+6 Settlement (7 Jun 16:00Z) — Standard Trade-Date-Locked Indenture (D26-SD-STD): Settle & Book OC 109.00%",
        "valid_time": SETTLEMENT_DATE_UTC,
        "knowledge_time": SETTLEMENT_DATE_UTC,
        "knowledge_axis": "trustee_ingestion_time",
        "clause_regime": "D26-SD-STD",
        "include_trade1": True,
        "include_trade2": False,
        "use_backdate_stress": False,
    },
    {
        "scenario_id": "S10_T6_SETTLE_BRINGDOWN_HALT",
        "label": "T+6 Settlement (7 Jun 16:00Z) — Strict Bring-Down Clause (D26-SD-BRINGDOWN): Halt Trade, Retain Cash, OC 111.11%",
        "valid_time": SETTLEMENT_DATE_UTC,
        "knowledge_time": SETTLEMENT_DATE_UTC,
        "knowledge_axis": "trustee_ingestion_time",
        "clause_regime": "D26-SD-BRINGDOWN",
        "include_trade1": True,
        "include_trade2": False,
        "use_backdate_stress": False,
    },
    {
        "scenario_id": "S11_T7_DET_RECONCILED_CURE",
        "label": "T+7 Determination (8 Jun 12:00Z) — Agency & Haven Converged: OC 109.00% BREACH, Exact Cure USD 818,182",
        "valid_time": DETERMINATION_DATE_UTC,
        "knowledge_time": DETERMINATION_DATE_UTC,
        "knowledge_axis": "trustee_ingestion_time",
        "clause_regime": "D26-DET-CURE",
        "include_trade1": True,
        "include_trade2": False,
        "use_backdate_stress": False,
    },
    {
        "scenario_id": "S12_RETRO_BACKDATE_LEAK_TRAP",
        "label": "Trade Date (1 Jun 10:00Z) w/ 10-Jun Backdated 31-May Correction — UNSAFE effective-only -> LOOKAHEAD BIAS",
        "valid_time": TRADE_DATE_UTC,
        "knowledge_time": TRADE_DATE_UTC,
        "knowledge_axis": "effective_time_UNSAFE",
        "clause_regime": "D26-TD-STD",
        "include_trade1": True,
        "include_trade2": False,
        "use_backdate_stress": True,
    },
)


def build_bitemporal_timeline(vintages_core: list[dict]) -> list[dict]:
    """Build chronological replay trace across June 2027 comparing all three temporal axes."""
    checkpoints = [
        ("2027-06-01T10:00:00Z", "T+0 Trade Date (Kestrel B- purchased at par)"),
        ("2027-06-03T12:00:00Z", "T+2 Noon (6h before downgrade effective)"),
        ("2027-06-03T20:00:00Z", "T+2 Evening (2h after effective, 13h before receipt — look-ahead trap)"),
        ("2027-06-04T09:00:00Z", "T+3 Agency Receipt (S&P CCC+ arrives; trustee lag starts)"),
        ("2027-06-05T10:00:00Z", "T+4 Mid-Lag Follow-On Window (25h into 72h trustee lag)"),
        ("2027-06-06T12:00:00Z", "T+5 Mid-Lag Weekend (51h into 72h trustee lag)"),
        ("2027-06-07T09:00:00Z", "T+6 Trustee Ingestion (72h / 3-day lag closes)"),
        ("2027-06-07T16:00:00Z", "T+6 Settlement Close (agency & trustee aligned)"),
        ("2027-06-08T12:00:00Z", "T+7 Monthly Determination Date"),
        ("2027-06-09T15:00:00Z", "T+8 Moody's Caa1 Receipt (agencies converge)"),
        ("2027-06-12T09:00:00Z", "T+11 Haven Ingests Moody's Caa1 (full convergence)"),
    ]
    fids = list(OPENING_FACILITY_IDS) + [TRADE1_FACILITY_ID]
    cash = OPENING_CASH_USD - 5_000_000
    timeline: list[dict] = []

    for ts, desc in checkpoints:
        ag = resolve_portfolio_ratings(vintages_core, fids, ts, ts, knowledge_axis="agency_receipt_time")
        tr = resolve_portfolio_ratings(vintages_core, fids, ts, ts, knowledge_axis="trustee_ingestion_time")
        un = resolve_portfolio_ratings(vintages_core, fids, ts, ts, knowledge_axis="effective_time_UNSAFE")

        ag_m = compute_ccc_excess_and_oc(ag["positions"], cash)
        tr_m = compute_ccc_excess_and_oc(tr["positions"], cash)
        un_m = compute_ccc_excess_and_oc(un["positions"], cash)

        timeline.append(
            {
                "timestamp_utc": ts,
                "checkpoint": desc,
                "agency_oc_exact": ag_m["oc_ratio_exact"],
                "agency_oc_pass": ag_m["oc_pass"],
                "agency_ccc_haircut_usd": ag_m["ccc_haircut_usd"],
                "trustee_oc_exact": tr_m["oc_ratio_exact"],
                "trustee_oc_pass": tr_m["oc_pass"],
                "trustee_ccc_haircut_usd": tr_m["ccc_haircut_usd"],
                "unsafe_effective_oc_exact": un_m["oc_ratio_exact"],
                "unsafe_lookahead_bias": un["lookahead_audit"]["lookahead_bias"],
                "trustee_lag_active": ag_m["oc_ratio_exact"] != tr_m["oc_ratio_exact"],
            }
        )
    return timeline


def build_split_agency_sensitivity(vintages_core: list[dict]) -> list[dict]:
    """Compare LOWER_OF_SP_MOODYS vs SP_ONLY vs MOODYS_ONLY across split-rating window (5, 9, 12 June)."""
    fids = list(OPENING_FACILITY_IDS) + [TRADE1_FACILITY_ID]
    cash = OPENING_CASH_USD - 5_000_000
    rows: list[dict] = []
    for ts, label in (
        ("2027-06-05T10:00:00Z", "Split Period (5 Jun: S&P CCC+, Moody's still B3)"),
        ("2027-06-09T18:00:00Z", "Agency Converged (9 Jun: S&P CCC+, Moody's Caa1 received)"),
        ("2027-06-12T12:00:00Z", "Trustee Converged (12 Jun: Haven ingested both S&P & Moody's)"),
    ):
        for axis in ("agency_receipt_time", "trustee_ingestion_time"):
            for rule in VALID_AGENCY_RULES:
                res = resolve_portfolio_ratings(vintages_core, fids, ts, ts, knowledge_axis=axis, agency_rule=rule)
                m = compute_ccc_excess_and_oc(res["positions"], cash)
                kestrel = next(p for p in res["positions"] if p["facility_id"] == TRADE1_FACILITY_ID)
                rows.append(
                    {
                        "timestamp_utc": ts,
                        "window": label,
                        "knowledge_axis": axis,
                        "agency_rule": rule,
                        "kestrel_rating": kestrel["controlling_rating"],
                        "kestrel_is_ccc": kestrel["is_ccc"],
                        "ccc_haircut_usd": m["ccc_haircut_usd"],
                        "oc_ratio_exact": m["oc_ratio_exact"],
                        "oc_pass": m["oc_pass"],
                    }
                )
    return rows


def build_backdate_restatement_comparison(vintages_with_backdate: list[dict]) -> dict:
    """Compare clean PIT vs unsafe look-ahead vs authorized retrospective restatement on 1 June Trade Date."""
    clean_pit = evaluate_scenario(
        "BACKDATE_CLEAN_PIT",
        "Trade Date 1 Jun with 10-Jun backdated row present — Clean PIT ignores unreceived future correction",
        vintages_with_backdate,
        as_of_valid_time=TRADE_DATE_UTC,
        as_of_knowledge_time=TRADE_DATE_UTC,
        knowledge_axis="agency_receipt_time",
        clause_regime="D26-TD-STD",
        include_trade1=True,
    )
    unsafe_leak = evaluate_scenario(
        "BACKDATE_UNSAFE_LEAK",
        "Trade Date 1 Jun with 10-Jun backdated row present — UNSAFE effective-only leaks 10-Jun correction (217h)",
        vintages_with_backdate,
        as_of_valid_time=TRADE_DATE_UTC,
        as_of_knowledge_time=TRADE_DATE_UTC,
        knowledge_axis="effective_time_UNSAFE",
        clause_regime="D26-TD-STD",
        include_trade1=True,
    )
    authorized_retro = evaluate_scenario(
        "BACKDATE_AUTHORIZED_RETRO",
        "Authorized Retrospective Restatement (valid=1 Jun, knowledge=15 Jun) — explicitly tagged retrospective",
        vintages_with_backdate,
        as_of_valid_time=TRADE_DATE_UTC,
        as_of_knowledge_time=RETRO_RESTATEMENT_KNOWLEDGE_UTC,
        knowledge_axis="agency_receipt_time",
        clause_regime="D26-TD-STD",
        include_trade1=True,
        allow_retrospective=True,
    )
    return {
        "clean_pit_1jun": {
            "oc_ratio_exact": clean_pit["oc_ratio_exact"],
            "oc_pass": clean_pit["oc_pass"],
            "ccc_haircut_usd": clean_pit["ccc_haircut_usd"],
            "lookahead_bias": clean_pit["lookahead_bias"],
            "decision_status": clean_pit["decision_status"],
        },
        "unsafe_effective_only_1jun": {
            "oc_ratio_exact": unsafe_leak["oc_ratio_exact"],
            "oc_pass": unsafe_leak["oc_pass"],
            "ccc_haircut_usd": unsafe_leak["ccc_haircut_usd"],
            "lookahead_bias": unsafe_leak["lookahead_bias"],
            "max_lookahead_hours_exact": unsafe_leak["lookahead_audit"]["max_lookahead_hours_exact"],
            "decision_status": unsafe_leak["decision_status"],
        },
        "authorized_retrospective_15jun": {
            "valid_time_utc": authorized_retro["valid_time_utc"],
            "knowledge_time_utc": authorized_retro["knowledge_time_utc"],
            "oc_ratio_exact": authorized_retro["oc_ratio_exact"],
            "oc_pass": authorized_retro["oc_pass"],
            "ccc_haircut_usd": authorized_retro["ccc_haircut_usd"],
            "lookahead_bias": authorized_retro["lookahead_bias"],
            "decision_status": authorized_retro["decision_status"],
        },
    }


def run_all_benchmarks() -> dict:
    """Run all 12 Chapter 26 scenarios, bitemporal timeline, split-agency sensitivity, and restatement audit."""
    vintages_core = load_vintages(include_backdate_stress=False)
    vintages_all = load_vintages(include_backdate_stress=True)

    scenario_results: list[dict] = []
    for spec in BENCHMARK_SCENARIOS:
        v_src = vintages_all if spec["use_backdate_stress"] else vintages_core
        res = evaluate_scenario(
            spec["scenario_id"],
            spec["label"],
            v_src,
            as_of_valid_time=spec["valid_time"],
            as_of_knowledge_time=spec["knowledge_time"],
            knowledge_axis=spec["knowledge_axis"],
            clause_regime=spec["clause_regime"],
            include_trade1=spec["include_trade1"],
            include_trade2=spec["include_trade2"],
        )
        scenario_results.append(res)

    timeline = build_bitemporal_timeline(vintages_core)
    split_agency = build_split_agency_sensitivity(vintages_core)
    backdate_audit = build_backdate_restatement_comparison(vintages_all)

    # Verify exact timing parameters on V26-011 (the focal downgrade)
    v_downgrade = next(v for v in vintages_core if v["vintage_id"] == "V26-011")

    summary_counts = {
        "total_scenarios": len(scenario_results),
        "core_vintage_rows": len(vintages_core),
        "total_vintage_rows_with_stress": len(vintages_all),
        "oc_pass_scenarios": sum(1 for r in scenario_results if r["oc_pass"]),
        "oc_fail_scenarios": sum(1 for r in scenario_results if not r["oc_pass"]),
        "lookahead_bias_caught": sum(1 for r in scenario_results if r["lookahead_bias"]),
        "stale_trustee_divergence_scenarios": sum(
            1 for r in scenario_results if r["distortion_vs_clean_agency"]["trustee_diverges_from_agency"]
        ),
        "effective_to_receipt_lag_hours": v_downgrade["effective_to_receipt_hours"],
        "trustee_feed_lag_hours": v_downgrade["trustee_lag_hours"],
    }

    return {
        "chapter": 26,
        "deal": DEAL_NAME,
        "branch": BRANCH_ID,
        "manager": MANAGER_NAME,
        "trustee": TRUSTEE_NAME,
        "deal_parameters": {
            "cpa_usd": CPA_USD,
            "opening_cash_usd": OPENING_CASH_USD,
            "class_a_debt_usd": CLASS_A_DEBT_USD,
            "class_b_debt_usd": CLASS_B_DEBT_USD,
            "covered_debt_ab_usd": COVERED_DEBT_AB_USD,
            "equity_par_usd": EQUITY_PAR_USD,
            "ccc_cap_bp": CCC_CAP_BP,
            "ccc_cap_usd": 7_500_000,
            "oc_trigger_bp": OC_TRIGGER_BP,
            "required_acpa_usd": 99_000_000,
            "trade_date_utc": TRADE_DATE_UTC,
            "downgrade_effective_utc": DOWNGRADE_EFFECTIVE_UTC,
            "agency_receipt_utc": AGENCY_RECEIPT_UTC,
            "trustee_ingestion_utc": TRUSTEE_INGESTION_UTC,
            "settlement_date_utc": SETTLEMENT_DATE_UTC,
            "determination_date_utc": DETERMINATION_DATE_UTC,
        },
        "summary_counts": summary_counts,
        "scenarios": scenario_results,
        "bitemporal_timeline": timeline,
        "split_agency_sensitivity": split_agency,
        "backdate_restatement_comparison": backdate_audit,
    }


def write_evidence_pack() -> tuple[Path, Path]:
    """Write deterministic evidence/downgrade26.json and evidence/d26-key.csv."""
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    report = run_all_benchmarks()

    json_path = EVIDENCE_DIR / "downgrade26.json"
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    key_path = EVIDENCE_DIR / "d26-key.csv"
    fieldnames = [
        "scenario_id",
        "valid_time_utc",
        "knowledge_time_utc",
        "knowledge_axis",
        "clause_regime",
        "ccc_par_usd",
        "ccc_excess_usd",
        "ccc_haircut_usd",
        "adjusted_collateral_usd",
        "oc_ratio_exact",
        "oc_pass",
        "lookahead_bias",
        "decision_status",
    ]
    with key_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in report["scenarios"]:
            writer.writerow({k: r[k] for k in fieldnames})

    return json_path, key_path


if __name__ == "__main__":
    j_path, k_path = write_evidence_pack()
    data = json.loads(j_path.read_text(encoding="utf-8"))
    print(f"Wrote {j_path} and {k_path}")
    print(json.dumps(data["summary_counts"], indent=2))
