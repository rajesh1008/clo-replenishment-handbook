"""Chapter 25 · Operating vs Capital Retained-Risk Bridge (North Quay 1, branch C25).

As-of timestamp: noon UTC 21 June 2027 (2027-06-21T12:00:00Z).
Standard-library only; uses exact Fractions and integer USD / basis-point arithmetic
(zero floating-point drift).

Compares three bank-level structures for Larch (domestic commercial bank, USD reporting)
and Meridian (cross-border banking group, GBP reporting at stipulated 0.80 GBP/USD):
  1. TRAD_CLO: Traditional cash-flow CLO securitisation (North Quay 1, Haven trustee,
     Cedar Bridge manager). Larch retains a 5% vertical strip (USD 5m) PLUS a USD 4m
     revolving liquidity facility PLUS a USD 2m unfunded rep-and-warranty contingency —
     exposures absent from Haven's trustee OC/IC ratios.
  2. SYNTH_SRT: Balance-sheet Synthetic Risk Transfer. Larch retains legal title to the
     full USD 100m loan pool, keeps 0%-1% first loss (USD 1m) and 11%-100% senior
     (USD 89m), and buys protection on the 1%-11% mezzanine tranche (USD 10m) via a
     cash-collateralised CLN or eligible unfunded financial guarantee.
  3. SEC_MKT_INV: Secondary-market CLO tranche investment by Meridian (GBP-hedged Class A
     USD 20m and Class B USD 5m notes + USD 25m notional / USD 1.25m SA-CCR FX swap),
     governed by Basel CRE40.4 investor due-diligence and SEC-ERBA / SEC-SA perimeter.

Implements Basel CRE40 operational checklists (CRE40.24 traditional, CRE40.25 synthetic,
CRE40.4 investor due diligence), explicitly flagging CAPITAL_RELIEF_UNPROVEN whenever
legal true-sale, SRT quantitative test, implicit-support, CRM eligibility, or local
jurisdiction prerequisites are unconfirmed, plus a four-jurisdiction crosswalk
(US, UK PRA SS9/13, EU Reg 2017/2402 Art 6, India RBI 2021 Standard Assets Directions).

Teaching bridge disclaimer: Illustrative regulatory capital calculations only. Does not
constitute legal advice, accounting derecognition advice, or supervisory approval.
"""
import csv
import json
from datetime import datetime, timezone
from fractions import Fraction as F
from pathlib import Path

LAB_DIR = Path(__file__).resolve().parent
C25_DIR = LAB_DIR / "c25"
EVIDENCE_DIR = LAB_DIR.parent / "evidence"

AS_OF_UTC_STR = "2027-06-21T12:00:00Z"
DEAL_NAME = "North Quay 1"
BRANCH_ID = "C25"

BP_DENOM = 10_000
PENALTY_RW_BP = 125_000  # 1250% Basel securitisation fallback / penalty risk weight
MIN_CAPITAL_RATIO = F(8, 100)  # 8% Pillar 1 minimum capital ratio (illustrative)

# North Quay 1 operating baseline (Haven Trustee settlement-date view at C25)
POOL_PAR_USD = 100_000_000
UNSECURITISED_CORP_RW_BP = 10_000  # 100% standardised corporate risk weight
PRE_SECURITISATION_RWA_USD = 100_000_000

NQ1_OPERATING_BASELINE = {
    "deal": DEAL_NAME,
    "branch": BRANCH_ID,
    "as_of_utc": AS_OF_UTC_STR,
    "trustee": "Haven",
    "collateral_manager": "Cedar Bridge",
    "pool_par_usd": POOL_PAR_USD,
    "performing_loans_usd": 99_000_000,
    "cleared_principal_cash_usd": 2_700_000,
    "adjusted_collateral_usd": 101_700_000,
    "class_a_par_usd": 80_000_000,
    "class_b_par_usd": 10_000_000,
    "equity_par_usd": 10_000_000,
    "covered_debt_ab_usd": 90_000_000,
    "class_a_coupon_bp": 550,
    "class_b_coupon_bp": 750,
    "scheduled_interest_ab_usd": 5_150_000,  # 4,400,000 + 750,000
    "net_interest_available_usd": 6_695_000,
    "oc_trigger_bp": 11_000,  # 110.00% inclusive minimum
    "ic_trigger_bp": 12_000,  # 120.00% inclusive minimum
}

REQUIRED_EXPOSURE_COLUMNS = (
    "exposure_id",
    "structure_id",
    "bank",
    "bank_role",
    "reporting_ccy",
    "exposure_ccy",
    "fx_to_reporting_bp",
    "category",
    "tranche_name",
    "attachment_bp",
    "detachment_bp",
    "notional_usd",
    "funded_usd",
    "unfunded_usd",
    "ccf_bp",
    "retained_by_bank",
    "credit_protected",
    "in_trustee_oc_ic",
    "in_noteholder_register",
    "approach",
    "external_rating",
    "illustrative_rw_bp",
    "sec_sa_fallback_rw_bp",
    "notes",
)

VALID_STRUCTURES = ("TRAD_CLO", "SYNTH_SRT", "SEC_MKT_INV")
VALID_JURISDICTIONS = ("US", "UK", "EU", "INDIA")

# Four-jurisdiction regulatory crosswalk (illustrative teaching reference only)
JURISDICTION_CROSSWALK = {
    "US": {
        "jurisdiction": "US",
        "regime_name": "US Basel III Reg Q (12 CFR Part 217) & Dodd-Frank §941 / Reg RR (12 CFR Part 244)",
        "primary_citations": [
            "12 CFR §217.41(a)-(b) (Operational Criteria for Traditional and Synthetic Securitisations)",
            "12 CFR §217.42(g) (Implicit Support Prohibition and Capital Add-Back)",
            "12 CFR §217.43 (Simplified Supervisory Formula Approach - SSFA)",
            "12 CFR Part 244 (Reg RR 5% Credit Risk Retention; LSTA v. SEC 2018 open-market CLO distinction)",
            "Dodd-Frank Act §939A (Prohibition on Reliance on External Credit Ratings)",
        ],
        "retention_min_bp_short": 500,
        "retention_min_bp_long": 500,
        "mhp_months_short": 0,
        "mhp_months_long": 0,
        "synthetic_srt_permitted": True,
        "sec_erba_permitted": False,
        "srt_mezz_transfer_min_bp": 5000,
        "implicit_support_prohibited": True,
        "key_operational_notes": (
            "Balance-sheet CLO originators must satisfy 5% Reg RR retention and 12 CFR §217.41 "
            "operational criteria (GAAP sale / legal isolation for traditional; eligible CRM & legal "
            "opinion for synthetic). Dodd-Frank §939A prohibits SEC-ERBA; US banks must use SFA or SSFA "
            "(or 1250% fallback)."
        ),
    },
    "UK": {
        "jurisdiction": "UK",
        "regime_name": "UK PRA Rulebook Securitisation Part (SECN) & PRA Supervisory Statement SS9/13",
        "primary_citations": [
            "PRA Supervisory Statement SS9/13 (Securitisation: Significant Risk Transfer)",
            "UK Securitisation Regulations 2024 & PRA Securitisation Part (SECN 4 Due Diligence, SECN 5 Retention)",
            "UK CRR Articles 244 (Traditional SRT), 245 (Synthetic SRT), 250 (Implicit Support)",
        ],
        "retention_min_bp_short": 500,
        "retention_min_bp_long": 500,
        "mhp_months_short": 0,
        "mhp_months_long": 0,
        "synthetic_srt_permitted": True,
        "sec_erba_permitted": True,
        "srt_mezz_transfer_min_bp": 5000,
        "implicit_support_prohibited": True,
        "key_operational_notes": (
            "PRA SS9/13 requires formal supervisory notification and commensurate risk transfer "
            "assessment beyond mechanical 50% mezzanine / 80% first-loss tests, scrutinising high "
            "cost of protection, call features, excess spread, and pro-rata amortisation. Investors "
            "must verify 5% retention and perform ongoing SECN 4 due diligence."
        ),
    },
    "EU": {
        "jurisdiction": "EU",
        "regime_name": "EU Securitisation Regulation (EU) 2017/2402 & CRR Regulation (EU) 575/2013",
        "primary_citations": [
            "Regulation (EU) 2017/2402 Article 5 (Institutional Investor Due-Diligence Requirements)",
            "Regulation (EU) 2017/2402 Article 6 (5% Material Net Economic Interest Risk Retention)",
            "CRR Articles 244 & 245 (Traditional & Synthetic Significant Risk Transfer)",
            "CRR Article 250 (Prohibition on Implicit Support) & Article 270a (Additional Risk Weight)",
            "Regulation (EU) 2021/557 (On-Balance-Sheet Synthetic STS Framework; actively managed CLOs excluded)",
        ],
        "retention_min_bp_short": 500,
        "retention_min_bp_long": 500,
        "mhp_months_short": 0,
        "mhp_months_long": 0,
        "synthetic_srt_permitted": True,
        "sec_erba_permitted": True,
        "srt_mezz_transfer_min_bp": 5000,
        "implicit_support_prohibited": True,
        "key_operational_notes": (
            "Article 6 requires 5% ongoing material net economic interest (e.g., Art 6(3)(a) vertical "
            "slice) without hedging. CRR Arts 244/245 require >=50% mezzanine RWA transfer (or >=80% "
            "first-loss) plus commensurate risk transfer. Article 5 investor due-diligence failures "
            "trigger progressive CRR Art 270a penalty risk weights (250% up to 1250%)."
        ),
    },
    "INDIA": {
        "jurisdiction": "INDIA",
        "regime_name": "RBI Master Direction – Securitisation of Standard Assets Directions, 2021",
        "primary_citations": [
            "RBI DoR.STR.REC.53/21.04.177/2021-22 (Securitisation of Standard Assets Directions, 2021)",
            "Clauses 29-35 (True Sale Criteria and Legal Isolation via SPE)",
            "Clauses 39-44 (Minimum Holding Period - MHP: 3m for <=24m maturity, 6m for >24m maturity)",
            "Clauses 45-48 (Minimum Retention Requirement - MRR: 5% for <=24m maturity, 10% for >24m maturity)",
            "Clause 6 (Exclusion of Synthetic Securitisation, Re-securitisation, and Revolving Credit Facilities)",
        ],
        "retention_min_bp_short": 500,   # 5% for original maturity <= 24 months
        "retention_min_bp_long": 1000,   # 10% for original maturity > 24 months
        "mhp_months_short": 3,           # 3 months for original maturity <= 24 months
        "mhp_months_long": 6,            # 6 months for original maturity > 24 months
        "synthetic_srt_permitted": False,
        "sec_erba_permitted": True,
        "srt_mezz_transfer_min_bp": 5000,
        "implicit_support_prohibited": True,
        "key_operational_notes": (
            "RBI 2021 Standard Assets Directions mandate both Minimum Holding Period (MHP: 6 months "
            "for loans >24m maturity) and Minimum Retention Requirement (MRR: 10% for >24m non-RMBS "
            "loans — double the EU/UK/US 5% floor). Balance-sheet synthetic securitisations are not "
            "permitted under the Standard Assets Directions."
        ),
    },
}


def parse_utc(ts: str) -> datetime:
    """Parse strict ISO-8601 UTC timestamp ending in 'Z'."""
    if not isinstance(ts, str) or not ts.endswith("Z"):
        raise ValueError(f"Invalid UTC timestamp (must end with Z): {ts!r}")
    return datetime.fromisoformat(ts[:-1]).replace(tzinfo=timezone.utc)


def parse_bool(value, name: str = "boolean") -> bool:
    """Parse strict boolean or 'true'/'false' string."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low == "true":
            return True
        if low == "false":
            return False
    raise ValueError(f"Invalid boolean for {name}: {value!r}")


def parse_nonneg_int(value, name: str) -> int:
    """Parse exact non-negative integer (rejects booleans and floats)."""
    if isinstance(value, bool):
        raise ValueError(f"{name} must not be boolean")
    if isinstance(value, int):
        iv = value
    elif isinstance(value, str) and value.strip().isascii() and value.strip().isdigit():
        iv = int(value.strip())
    else:
        raise ValueError(f"Invalid non-negative integer for {name}: {value!r}")
    if iv < 0:
        raise ValueError(f"{name} must be non-negative, got {iv}")
    return iv


def format_decimal(frac: F, places: int = 2) -> str:
    """Deterministic half-up rounded decimal string from exact non-negative Fraction."""
    if frac < 0:
        return "-" + format_decimal(-frac, places)
    scale = 10 ** places
    scaled = frac * scale
    quotient = (2 * scaled.numerator + scaled.denominator) // (2 * scaled.denominator)
    if places == 0:
        return str(quotient)
    whole, rem = divmod(quotient, scale)
    return f"{whole}.{rem:0{places}d}"


def format_pct(frac: F, places: int = 2) -> str:
    """Format exact ratio Fraction as percentage string, e.g. 113/100 -> '113.00%'."""
    return f"{format_decimal(frac * 100, places)}%"


def exact_int_from_fraction(frac: F, label: str) -> int:
    """Require an exact integer result from Fraction arithmetic (no silent truncation)."""
    if frac.denominator != 1:
        raise ValueError(f"Non-integer dollar amount for {label}: {frac}")
    return int(frac.numerator)


def load_exposures(path: Path | None = None) -> list[dict]:
    """Load and strictly validate C25 exposures CSV."""
    target = path or (C25_DIR / "exposures.csv")
    rows: list[dict] = []
    seen_ids: set[str] = set()
    with target.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != REQUIRED_EXPOSURE_COLUMNS:
            raise ValueError(
                f"Unexpected exposures.csv schema: {reader.fieldnames!r}"
            )
        for raw in reader:
            exp_id = raw["exposure_id"].strip()
            if not exp_id or exp_id in seen_ids:
                raise ValueError(f"Duplicate or empty exposure_id: {exp_id!r}")
            seen_ids.add(exp_id)
            struct_id = raw["structure_id"].strip()
            if struct_id not in VALID_STRUCTURES:
                raise ValueError(f"Unknown structure_id: {struct_id!r}")
            notional = parse_nonneg_int(raw["notional_usd"], "notional_usd")
            funded = parse_nonneg_int(raw["funded_usd"], "funded_usd")
            unfunded = parse_nonneg_int(raw["unfunded_usd"], "unfunded_usd")
            if funded + unfunded != notional:
                raise ValueError(
                    f"Conservation failure on {exp_id}: funded ({funded}) + unfunded ({unfunded}) != notional ({notional})"
                )
            att = parse_nonneg_int(raw["attachment_bp"], "attachment_bp")
            det = parse_nonneg_int(raw["detachment_bp"], "detachment_bp")
            if det < att or det > BP_DENOM:
                raise ValueError(f"Invalid tranche bounds on {exp_id}: [{att}, {det}]")
            rows.append(
                {
                    "exposure_id": exp_id,
                    "structure_id": struct_id,
                    "bank": raw["bank"].strip(),
                    "bank_role": raw["bank_role"].strip(),
                    "reporting_ccy": raw["reporting_ccy"].strip(),
                    "exposure_ccy": raw["exposure_ccy"].strip(),
                    "fx_to_reporting_bp": parse_nonneg_int(raw["fx_to_reporting_bp"], "fx_to_reporting_bp"),
                    "category": raw["category"].strip(),
                    "tranche_name": raw["tranche_name"].strip(),
                    "attachment_bp": att,
                    "detachment_bp": det,
                    "notional_usd": notional,
                    "funded_usd": funded,
                    "unfunded_usd": unfunded,
                    "ccf_bp": parse_nonneg_int(raw["ccf_bp"], "ccf_bp"),
                    "retained_by_bank": parse_bool(raw["retained_by_bank"], "retained_by_bank"),
                    "credit_protected": parse_bool(raw["credit_protected"], "credit_protected"),
                    "in_trustee_oc_ic": parse_bool(raw["in_trustee_oc_ic"], "in_trustee_oc_ic"),
                    "in_noteholder_register": parse_bool(raw["in_noteholder_register"], "in_noteholder_register"),
                    "approach": raw["approach"].strip(),
                    "external_rating": raw["external_rating"].strip(),
                    "illustrative_rw_bp": parse_nonneg_int(raw["illustrative_rw_bp"], "illustrative_rw_bp"),
                    "sec_sa_fallback_rw_bp": parse_nonneg_int(raw["sec_sa_fallback_rw_bp"], "sec_sa_fallback_rw_bp"),
                    "notes": raw["notes"].strip(),
                }
            )
    if not rows:
        raise ValueError("exposures.csv must not be empty")
    return rows


def compute_trustee_operating_tests(baseline: dict | None = None) -> dict:
    """Compute Haven's exact trustee OC and IC ratios for North Quay 1.

    Crucially, these ratios depend ONLY on North Quay 1 SPV collateral, cash, and
    issued Class A+B debt. They are strictly invariant to Larch's 5% vertical strip,
    USD 4m revolving liquidity facility, USD 2m rep-and-warranty contingency, and
    Meridian's GBP cross-currency swap.
    """
    b = baseline or NQ1_OPERATING_BASELINE
    adj_coll = b["adjusted_collateral_usd"]
    debt_ab = b["covered_debt_ab_usd"]
    net_int = b["net_interest_available_usd"]
    sched_int = b["scheduled_interest_ab_usd"]

    oc_ratio = F(adj_coll, debt_ab)
    oc_trigger = F(b["oc_trigger_bp"], BP_DENOM)
    oc_pass = oc_ratio >= oc_trigger
    oc_cushion_usd = exact_int_from_fraction(adj_coll - oc_trigger * debt_ab, "oc_cushion_usd")

    ic_ratio = F(net_int, sched_int)
    ic_trigger = F(b["ic_trigger_bp"], BP_DENOM)
    ic_pass = ic_ratio >= ic_trigger
    ic_cushion_usd = exact_int_from_fraction(net_int - ic_trigger * sched_int, "ic_cushion_usd")

    return {
        "deal": b["deal"],
        "trustee": b["trustee"],
        "adjusted_collateral_usd": adj_coll,
        "covered_debt_ab_usd": debt_ab,
        "oc_ratio_exact": str(oc_ratio),
        "oc_ratio_pct": format_pct(oc_ratio),
        "oc_trigger_pct": format_pct(oc_trigger),
        "oc_pass": oc_pass,
        "oc_cushion_usd": oc_cushion_usd,
        "net_interest_available_usd": net_int,
        "scheduled_interest_ab_usd": sched_int,
        "ic_ratio_exact": str(ic_ratio),
        "ic_ratio_pct": format_pct(ic_ratio),
        "ic_trigger_pct": format_pct(ic_trigger),
        "ic_pass": ic_pass,
        "ic_cushion_usd": ic_cushion_usd,
        "invariance_note": (
            "Haven trustee OC (113.00%) and IC (130.00%) measure SPV-level debt coverage only; "
            "they exclude Larch's USD 4m liquidity facility, USD 2m rep-and-warranty contingency, "
            "5% vertical holder identity, and Meridian's FX swap CCR."
        ),
    }


def evaluate_jurisdiction_gate(
    structure_id: str,
    jurisdiction: str,
    retention_bp: int,
    loan_maturity_months: int = 60,
    holding_period_months: int = 12,
    use_sec_erba: bool = True,
) -> dict:
    """Evaluate jurisdiction-specific regulatory prerequisites for a structure."""
    if jurisdiction not in VALID_JURISDICTIONS:
        raise ValueError(f"Unsupported jurisdiction: {jurisdiction!r}")
    if structure_id not in VALID_STRUCTURES:
        raise ValueError(f"Unsupported structure_id: {structure_id!r}")
    parse_nonneg_int(retention_bp, "retention_bp")
    parse_nonneg_int(loan_maturity_months, "loan_maturity_months")
    parse_nonneg_int(holding_period_months, "holding_period_months")

    rule = JURISDICTION_CROSSWALK[jurisdiction]
    reasons: list[str] = []
    warnings: list[str] = []

    is_long_maturity = loan_maturity_months > 24
    required_retention_bp = (
        rule["retention_min_bp_long"] if is_long_maturity else rule["retention_min_bp_short"]
    )
    required_mhp_months = (
        rule["mhp_months_long"] if is_long_maturity else rule["mhp_months_short"]
    )

    if structure_id == "SYNTH_SRT" and not rule["synthetic_srt_permitted"]:
        reasons.append(f"JURISDICTION_SYNTHETIC_NOT_PERMITTED:{jurisdiction}")

    if structure_id == "TRAD_CLO":
        if retention_bp < required_retention_bp:
            reasons.append(
                f"JURISDICTION_MRR_BREACH:{jurisdiction}:held_{retention_bp}bp_lt_req_{required_retention_bp}bp"
            )
        if holding_period_months < required_mhp_months:
            reasons.append(
                f"JURISDICTION_MHP_BREACH:{jurisdiction}:held_{holding_period_months}m_lt_req_{required_mhp_months}m"
            )

    if use_sec_erba and not rule["sec_erba_permitted"]:
        warnings.append(f"SEC_ERBA_NOT_PERMITTED:{jurisdiction}_USE_SSFA_OR_SECSA")

    return {
        "jurisdiction": jurisdiction,
        "regime_name": rule["regime_name"],
        "passed": len(reasons) == 0,
        "required_retention_bp": required_retention_bp,
        "observed_retention_bp": retention_bp,
        "required_mhp_months": required_mhp_months,
        "observed_mhp_months": holding_period_months,
        "sec_erba_permitted": rule["sec_erba_permitted"],
        "synthetic_srt_permitted": rule["synthetic_srt_permitted"],
        "failure_codes": reasons,
        "warnings": warnings,
    }


def evaluate_structure(
    structure_id: str,
    exposures: list[dict],
    *,
    jurisdiction: str = "EU",
    checklist: dict | None = None,
    use_sec_sa_fallback: bool = False,
    protection_counterparty_rw_bp: int = 0,
    loan_maturity_months: int = 60,
    holding_period_months: int = 12,
    claim_originator_relief: bool | None = None,
) -> dict:
    """Evaluate operating vs bank-level capital bridge for a single structure.

    Flags CAPITAL_RELIEF_UNPROVEN whenever any mandatory Basel CRE40 operational
    requirement (legal true-sale, SRT quantitative test, implicit-support check,
    CRM eligibility, legal enforceability, maturity alignment, retention) or local
    jurisdiction gate is unconfirmed.
    """
    if structure_id not in VALID_STRUCTURES:
        raise ValueError(f"Unknown structure_id: {structure_id!r}")
    parse_nonneg_int(protection_counterparty_rw_bp, "protection_counterparty_rw_bp")

    items = [e for e in exposures if e["structure_id"] == structure_id]
    if not items:
        raise ValueError(f"No exposures found for structure {structure_id}")

    bank = items[0]["bank"]
    bank_role = items[0]["bank_role"]
    reporting_ccy = items[0]["reporting_ccy"]
    fx_bp = items[0]["fx_to_reporting_bp"]
    fx_rate = F(fx_bp, BP_DENOM)

    trustee_view = compute_trustee_operating_tests()
    trustee_applicable = structure_id in ("TRAD_CLO", "SEC_MKT_INV")

    # Default checklist values (all True unless caller overrides)
    ck = dict(checklist or {})

    # Determine whether SEC-SA fallback is forced (explicitly or by US Dodd-Frank §939A)
    jurisdiction_rule = JURISDICTION_CROSSWALK[jurisdiction]
    effective_sec_sa = use_sec_sa_fallback or (not jurisdiction_rule["sec_erba_permitted"])

    # Compute per-exposure EAD, visibility perimeter, and baseline illustrative RWA
    line_details: list[dict] = []
    funded_retained_usd = 0
    unfunded_retained_usd = 0
    retained_economic_usd = 0
    total_ead_usd = 0
    protected_notional_usd = 0
    off_tranche_absent_usd = 0
    absent_from_trustee_oc_ic_usd = 0
    absent_from_trustee_oc_ic_ids: list[str] = []
    off_tranche_absent_ids: list[str] = []
    vertical_retention_usd = 0

    for e in items:
        ead_frac = F(e["notional_usd"] * e["ccf_bp"], BP_DENOM)
        ead_usd = exact_int_from_fraction(ead_frac, f"ead:{e['exposure_id']}")

        if e["credit_protected"]:
            protected_notional_usd += e["notional_usd"]
            rw_bp = protection_counterparty_rw_bp
            rwa_usd = exact_int_from_fraction(
                F(e["notional_usd"] * rw_bp, BP_DENOM), f"rwa:{e['exposure_id']}"
            )
        else:
            rw_bp = e["sec_sa_fallback_rw_bp"] if effective_sec_sa else e["illustrative_rw_bp"]
            rwa_usd = exact_int_from_fraction(F(ead_usd * rw_bp, BP_DENOM), f"rwa:{e['exposure_id']}")

        if e["retained_by_bank"]:
            funded_retained_usd += e["funded_usd"]
            unfunded_retained_usd += e["unfunded_usd"]
            retained_economic_usd += ead_usd
            total_ead_usd += ead_usd
            if not e["in_trustee_oc_ic"]:
                absent_from_trustee_oc_ic_usd += ead_usd
                absent_from_trustee_oc_ic_ids.append(e["exposure_id"])
            if not e["in_trustee_oc_ic"] and not e["in_noteholder_register"]:
                off_tranche_absent_usd += ead_usd
                off_tranche_absent_ids.append(e["exposure_id"])
            if e["category"] == "retained_vertical_tranche":
                vertical_retention_usd += e["notional_usd"]

        line_details.append(
            {
                "exposure_id": e["exposure_id"],
                "category": e["category"],
                "tranche_name": e["tranche_name"],
                "notional_usd": e["notional_usd"],
                "funded_usd": e["funded_usd"],
                "unfunded_usd": e["unfunded_usd"],
                "ccf_bp": e["ccf_bp"],
                "ead_usd": ead_usd,
                "retained_by_bank": e["retained_by_bank"],
                "credit_protected": e["credit_protected"],
                "in_trustee_oc_ic": e["in_trustee_oc_ic"],
                "in_noteholder_register": e["in_noteholder_register"],
                "applied_rw_bp": rw_bp,
                "illustrative_rwa_usd": rwa_usd,
            }
        )

    illustrative_post_rwa_usd = sum(d["illustrative_rwa_usd"] for d in line_details)

    # Evaluate Basel CRE40 operational checklist and jurisdiction rules per structure
    failed_gates: list[str] = []
    checklist_evaluated: dict[str, bool | str] = {}

    if structure_id == "TRAD_CLO":
        legal_pool_on_bs_usd = 0  # Derecognised if legal true-sale confirmed
        retention_bp = exact_int_from_fraction(
            F(vertical_retention_usd * BP_DENOM, POOL_PAR_USD), "retention_bp"
        )
        gates = {
            "legal_true_sale_confirmed": parse_bool(ck.get("legal_true_sale_confirmed", True), "legal_true_sale_confirmed"),
            "srt_quantitative_test_confirmed": parse_bool(ck.get("srt_quantitative_test_confirmed", True), "srt_quantitative_test_confirmed"),
            "no_implicit_support_confirmed": parse_bool(ck.get("no_implicit_support_confirmed", True), "no_implicit_support_confirmed"),
            "no_prohibited_control_confirmed": parse_bool(ck.get("no_prohibited_control_confirmed", True), "no_prohibited_control_confirmed"),
            "retention_verified": parse_bool(ck.get("retention_verified", True), "retention_verified"),
        }
        checklist_evaluated = dict(gates)
        gate_to_code = {
            "legal_true_sale_confirmed": "CRE40.24_TRUE_SALE_UNCONFIRMED",
            "srt_quantitative_test_confirmed": "CRE40.24_SRT_QUANT_UNCONFIRMED",
            "no_implicit_support_confirmed": "CRE40.24_IMPLICIT_SUPPORT_RISK",
            "no_prohibited_control_confirmed": "CRE40.24_PROHIBITED_CONTROL",
            "retention_verified": "RETENTION_UNVERIFIED",
        }
        for g_name, g_ok in gates.items():
            if not g_ok:
                failed_gates.append(gate_to_code[g_name])

        jur_eval = evaluate_jurisdiction_gate(
            structure_id,
            jurisdiction,
            retention_bp=retention_bp,
            loan_maturity_months=loan_maturity_months,
            holding_period_months=holding_period_months,
            use_sec_erba=not effective_sec_sa,
        )
        failed_gates.extend(jur_eval["failure_codes"])

        pre_rwa_usd = PRE_SECURITISATION_RWA_USD
        if failed_gates:
            capital_status = "CAPITAL_RELIEF_UNPROVEN"
            recognized_rwa_usd = pre_rwa_usd
            recognized_rwa_relief_usd = 0
            # Without confirmed legal true sale, loans remain on regulatory balance sheet
            if not gates["legal_true_sale_confirmed"]:
                legal_pool_on_bs_usd = POOL_PAR_USD
        else:
            capital_status = "CAPITAL_RELIEF_ELIGIBLE"
            # Apply Basel CRE40.50 cap: securitisation RWA capped at underlying pool RWA
            recognized_rwa_usd = min(illustrative_post_rwa_usd, pre_rwa_usd)
            recognized_rwa_relief_usd = pre_rwa_usd - recognized_rwa_usd

    elif structure_id == "SYNTH_SRT":
        # Legal title to entire USD 100m pool stays on Larch's balance sheet
        legal_pool_on_bs_usd = POOL_PAR_USD
        mezz_total_usd = sum(
            e["notional_usd"] for e in items if e["category"] == "protected_mezzanine"
        )
        mezz_transfer_bp = exact_int_from_fraction(
            F(protected_notional_usd * BP_DENOM, mezz_total_usd), "mezz_transfer_bp"
        )
        # First-loss retained = 1m (1%), senior retained = 89m (89%); retention >= 5% satisfied
        retention_bp = exact_int_from_fraction(
            F(retained_economic_usd * BP_DENOM, POOL_PAR_USD), "srt_retention_bp"
        )
        gates = {
            "legal_true_sale_confirmed": "NOT_APPLICABLE_SYNTHETIC_ON_BALANCE_SHEET",
            "srt_quantitative_test_confirmed": parse_bool(ck.get("srt_quantitative_test_confirmed", True), "srt_quantitative_test_confirmed"),
            "crm_eligibility_confirmed": parse_bool(ck.get("crm_eligibility_confirmed", True), "crm_eligibility_confirmed"),
            "no_implicit_support_confirmed": parse_bool(ck.get("no_implicit_support_confirmed", True), "no_implicit_support_confirmed"),
            "no_maturity_mismatch_unadjusted": parse_bool(ck.get("no_maturity_mismatch_unadjusted", True), "no_maturity_mismatch_unadjusted"),
            "legal_enforceability_confirmed": parse_bool(ck.get("legal_enforceability_confirmed", True), "legal_enforceability_confirmed"),
        }
        checklist_evaluated = dict(gates)
        gate_to_code = {
            "srt_quantitative_test_confirmed": "CRE40.25_SRT_QUANT_UNCONFIRMED",
            "crm_eligibility_confirmed": "CRE40.25_CRM_INELIGIBLE",
            "no_implicit_support_confirmed": "CRE40.25_IMPLICIT_SUPPORT_RISK",
            "no_maturity_mismatch_unadjusted": "CRE40.25_MATURITY_MISMATCH",
            "legal_enforceability_confirmed": "CRE40.25_LEGAL_OPINION_MISSING",
        }
        for g_name, code in gate_to_code.items():
            if not gates[g_name]:
                failed_gates.append(code)
        if mezz_transfer_bp < jurisdiction_rule["srt_mezz_transfer_min_bp"]:
            failed_gates.append("CRE40.25_MEZZ_TRANSFER_BELOW_50PCT")

        jur_eval = evaluate_jurisdiction_gate(
            structure_id,
            jurisdiction,
            retention_bp=retention_bp,
            loan_maturity_months=loan_maturity_months,
            holding_period_months=holding_period_months,
            use_sec_erba=False,
        )
        failed_gates.extend(jur_eval["failure_codes"])

        pre_rwa_usd = PRE_SECURITISATION_RWA_USD
        if failed_gates:
            capital_status = "CAPITAL_RELIEF_UNPROVEN"
            recognized_rwa_usd = pre_rwa_usd
            recognized_rwa_relief_usd = 0
        else:
            capital_status = "CAPITAL_RELIEF_ELIGIBLE"
            recognized_rwa_usd = min(illustrative_post_rwa_usd, pre_rwa_usd)
            recognized_rwa_relief_usd = pre_rwa_usd - recognized_rwa_usd

    else:  # SEC_MKT_INV (Meridian secondary-market CLO tranche investor)
        legal_pool_on_bs_usd = 0
        retention_bp = 500  # Originator (Larch) 5% retention verified by Meridian
        gates = {
            "investor_dd_confirmed": parse_bool(ck.get("investor_dd_confirmed", True), "investor_dd_confirmed"),
            "originator_retention_verified": parse_bool(ck.get("originator_retention_verified", True), "originator_retention_verified"),
            "rating_or_sa_inputs_verified": parse_bool(ck.get("rating_or_sa_inputs_verified", True), "rating_or_sa_inputs_verified"),
            "fx_hedge_ccr_captured": parse_bool(ck.get("fx_hedge_ccr_captured", True), "fx_hedge_ccr_captured"),
        }
        checklist_evaluated = dict(gates)
        gate_to_code = {
            "investor_dd_confirmed": "CRE40.4_INVESTOR_DD_UNCONFIRMED",
            "originator_retention_verified": "CRE40.4_ORIGINATOR_RETENTION_UNVERIFIED",
            "rating_or_sa_inputs_verified": "CRE40.4_RATING_OR_SA_INPUTS_MISSING",
            "fx_hedge_ccr_captured": "FX_SWAP_CCR_OMITTED",
        }
        for g_name, code in gate_to_code.items():
            if not gates[g_name]:
                failed_gates.append(code)

        if claim_originator_relief:
            failed_gates.append("INVESTOR_CANNOT_CLAIM_ORIGINATOR_RELIEF")

        jur_eval = evaluate_jurisdiction_gate(
            structure_id,
            jurisdiction,
            retention_bp=retention_bp,
            loan_maturity_months=loan_maturity_months,
            holding_period_months=holding_period_months,
            use_sec_erba=not effective_sec_sa,
        )
        failed_gates.extend(jur_eval["failure_codes"])

        pre_rwa_usd = 0  # Secondary investor has no pre-securitisation loan pool
        recognized_rwa_relief_usd = 0

        # Under Basel CRE40.4, failure of investor due diligence, retention check, or
        # rating/SA inputs forces 1250% penalty risk weight on all securitisation notes!
        dd_breach = (
            not gates["investor_dd_confirmed"]
            or not gates["originator_retention_verified"]
            or not gates["rating_or_sa_inputs_verified"]
        )
        if dd_breach:
            penalty_rwa_usd = 0
            for d in line_details:
                if d["category"] == "secondary_tranche_investment":
                    d["applied_rw_bp"] = PENALTY_RW_BP
                    d["illustrative_rwa_usd"] = exact_int_from_fraction(
                        F(d["ead_usd"] * PENALTY_RW_BP, BP_DENOM), f"penalty:{d['exposure_id']}"
                    )
                penalty_rwa_usd += d["illustrative_rwa_usd"]
            recognized_rwa_usd = penalty_rwa_usd
            capital_status = "INVESTOR_DD_UNPROVEN_1250PCT"
        elif claim_originator_relief:
            recognized_rwa_usd = illustrative_post_rwa_usd
            capital_status = "CAPITAL_RELIEF_UNPROVEN"
        elif not gates["fx_hedge_ccr_captured"]:
            recognized_rwa_usd = illustrative_post_rwa_usd
            capital_status = "INVESTOR_PERIMETER_INCOMPLETE"
        else:
            recognized_rwa_usd = illustrative_post_rwa_usd
            capital_status = (
                "INVESTOR_DD_CONFIRMED_SECSA" if effective_sec_sa else "INVESTOR_DD_CONFIRMED"
            )

    reporting_rwa = exact_int_from_fraction(F(recognized_rwa_usd) * fx_rate, "reporting_rwa")
    reporting_ead = exact_int_from_fraction(F(total_ead_usd) * fx_rate, "reporting_ead")
    min_cap_usd = exact_int_from_fraction(F(recognized_rwa_usd) * MIN_CAPITAL_RATIO, "min_cap_usd")
    min_cap_reporting = exact_int_from_fraction(F(reporting_rwa) * MIN_CAPITAL_RATIO, "min_cap_reporting")

    return {
        "structure_id": structure_id,
        "bank": bank,
        "bank_role": bank_role,
        "jurisdiction": jurisdiction,
        "reporting_ccy": reporting_ccy,
        "fx_to_reporting_bp": fx_bp,
        "trustee_oc_ic_applicable": trustee_applicable,
        "trustee_oc_ratio": trustee_view["oc_ratio_exact"] if trustee_applicable else "N/A",
        "trustee_oc_pct": trustee_view["oc_ratio_pct"] if trustee_applicable else "N/A",
        "trustee_ic_ratio": trustee_view["ic_ratio_exact"] if trustee_applicable else "N/A",
        "trustee_ic_pct": trustee_view["ic_ratio_pct"] if trustee_applicable else "N/A",
        "legal_pool_on_bs_usd": legal_pool_on_bs_usd,
        "funded_retained_usd": funded_retained_usd,
        "unfunded_retained_usd": unfunded_retained_usd,
        "retained_economic_usd": retained_economic_usd,
        "protected_notional_usd": protected_notional_usd,
        "total_ead_usd": total_ead_usd,
        "reporting_ead": reporting_ead,
        "absent_from_trustee_oc_ic_usd": absent_from_trustee_oc_ic_usd,
        "absent_from_trustee_oc_ic_ids": absent_from_trustee_oc_ic_ids,
        "off_tranche_absent_usd": off_tranche_absent_usd,
        "off_tranche_absent_ids": off_tranche_absent_ids,
        "pre_rwa_usd": pre_rwa_usd,
        "illustrative_post_rwa_usd": illustrative_post_rwa_usd,
        "recognized_rwa_usd": recognized_rwa_usd,
        "recognized_rwa_relief_usd": recognized_rwa_relief_usd,
        "reporting_rwa": reporting_rwa,
        "min_capital_8pct_usd": min_cap_usd,
        "min_capital_8pct_reporting": min_cap_reporting,
        "sec_sa_fallback_applied": effective_sec_sa,
        "capital_status": capital_status,
        "checklist": checklist_evaluated,
        "jurisdiction_gate": jur_eval,
        "failure_codes": failed_gates,
        "exposures": line_details,
    }


def compute_loss_waterfall_sensitivity(loss_bps_grid: tuple[int, ...] = (50, 500, 1500)) -> list[dict]:
    """Compute exact tranche & bank credit losses across pool loss scenarios.

    Demonstrates why operating OC tests, bank economic loss absorption, and
    regulatory RWA diverge across TRAD_CLO, SYNTH_SRT, and SEC_MKT_INV:
      - 50 bp (0.5%, USD 500k): SYNTH_SRT Larch absorbs 100% (USD 500k); TRAD_CLO Larch 5% (USD 25k); Meridian USD 0.
      - 500 bp (5.0%, USD 5m): Haven OC breaches 110% (drops to 107.44%); SYNTH_SRT Larch capped at USD 1m first-loss while CLN absorbs USD 4m; TRAD_CLO Larch USD 250k; Meridian USD 0 principal loss.
      - 1500 bp (15.0%, USD 15m): SYNTH_SRT CLN exhausted (USD 10m), Larch loses USD 1m first-loss + USD 4m senior = USD 5m; TRAD_CLO Larch loses USD 500k equity + USD 250k Class B = USD 750k; Meridian loses 50% of Class B loss = USD 2.5m (GBP 2.0m).
    """
    results: list[dict] = []
    b = NQ1_OPERATING_BASELINE
    for loss_bp in loss_bps_grid:
        parse_nonneg_int(loss_bp, "loss_bp")
        if loss_bp > BP_DENOM:
            raise ValueError(f"loss_bp cannot exceed 10000: {loss_bp}")
        pool_loss_usd = exact_int_from_fraction(F(POOL_PAR_USD * loss_bp, BP_DENOM), "pool_loss")

        # North Quay 1 cash-flow waterfall (Equity 0-10m, Class B 10m-20m, Class A 20m-100m)
        eq_loss = min(pool_loss_usd, b["equity_par_usd"])
        rem_after_eq = pool_loss_usd - eq_loss
        class_b_loss = min(rem_after_eq, b["class_b_par_usd"])
        class_a_loss = max(0, rem_after_eq - class_b_loss)

        post_loss_adj_coll = b["adjusted_collateral_usd"] - pool_loss_usd
        post_loss_oc = F(post_loss_adj_coll, b["covered_debt_ab_usd"])
        post_loss_oc_pass = post_loss_oc >= F(b["oc_trigger_bp"], BP_DENOM)

        # 1. TRAD_CLO Larch 5% vertical strip loss (exact 1/20 of each tranche loss)
        trad_larch_loss = exact_int_from_fraction(
            F(eq_loss + class_b_loss + class_a_loss, 20), "trad_larch_loss"
        )

        # 2. SYNTH_SRT tranching: First Loss 0-1m (Larch), Mezz 1m-11m (CLN), Senior 11m-100m (Larch)
        srt_first_loss = min(pool_loss_usd, 1_000_000)
        rem_after_fl = pool_loss_usd - srt_first_loss
        srt_cln_mezz_loss = min(rem_after_fl, 10_000_000)
        srt_senior_loss = max(0, rem_after_fl - srt_cln_mezz_loss)
        srt_larch_total_loss = srt_first_loss + srt_senior_loss

        # 3. SEC_MKT_INV Meridian owns 25% of Class A (20m/80m) and 50% of Class B (5m/10m)
        meridian_loss_usd = exact_int_from_fraction(
            F(class_a_loss, 4) + F(class_b_loss, 2), "meridian_loss_usd"
        )
        meridian_loss_gbp = exact_int_from_fraction(F(meridian_loss_usd * 8000, BP_DENOM), "meridian_loss_gbp")

        results.append(
            {
                "pool_loss_bp": loss_bp,
                "pool_loss_pct": format_pct(F(loss_bp, BP_DENOM)),
                "pool_loss_usd": pool_loss_usd,
                "nq1_post_loss_oc_exact": str(post_loss_oc),
                "nq1_post_loss_oc_pct": format_pct(post_loss_oc),
                "nq1_post_loss_oc_pass": post_loss_oc_pass,
                "trad_clo_larch_vertical_loss_usd": trad_larch_loss,
                "synth_srt_larch_first_loss_usd": srt_first_loss,
                "synth_srt_cln_investor_loss_usd": srt_cln_mezz_loss,
                "synth_srt_larch_senior_loss_usd": srt_senior_loss,
                "synth_srt_larch_total_loss_usd": srt_larch_total_loss,
                "sec_mkt_meridian_loss_usd": meridian_loss_usd,
                "sec_mkt_meridian_loss_gbp": meridian_loss_gbp,
            }
        )
    return results


# 12 canonical Chapter 25 scenarios (matching lab/c25/blank.csv and evidence/c25-key.csv)
BENCHMARK_SCENARIOS = (
    {
        "scenario_id": "S01_TRAD_PROVEN",
        "label": "Traditional CLO (North Quay 1) — all Basel CRE40.24 operational gates confirmed (EU)",
        "structure_id": "TRAD_CLO",
        "jurisdiction": "EU",
        "checklist": {
            "legal_true_sale_confirmed": True,
            "srt_quantitative_test_confirmed": True,
            "no_implicit_support_confirmed": True,
            "no_prohibited_control_confirmed": True,
            "retention_verified": True,
        },
    },
    {
        "scenario_id": "S02_TRAD_NO_TRUE_SALE",
        "label": "Traditional CLO — legal true-sale opinion unconfirmed -> CAPITAL_RELIEF_UNPROVEN",
        "structure_id": "TRAD_CLO",
        "jurisdiction": "EU",
        "checklist": {
            "legal_true_sale_confirmed": False,
            "srt_quantitative_test_confirmed": True,
            "no_implicit_support_confirmed": True,
            "no_prohibited_control_confirmed": True,
            "retention_verified": True,
        },
    },
    {
        "scenario_id": "S03_TRAD_NO_SRT_QUANT",
        "label": "Traditional CLO — SRT quantitative test unconfirmed -> CAPITAL_RELIEF_UNPROVEN",
        "structure_id": "TRAD_CLO",
        "jurisdiction": "UK",
        "checklist": {
            "legal_true_sale_confirmed": True,
            "srt_quantitative_test_confirmed": False,
            "no_implicit_support_confirmed": True,
            "no_prohibited_control_confirmed": True,
            "retention_verified": True,
        },
    },
    {
        "scenario_id": "S04_TRAD_IMPLICIT_SUPPORT",
        "label": "Traditional CLO — implicit support / non-contractual recourse unconfirmed -> CAPITAL_RELIEF_UNPROVEN",
        "structure_id": "TRAD_CLO",
        "jurisdiction": "US",
        "checklist": {
            "legal_true_sale_confirmed": True,
            "srt_quantitative_test_confirmed": True,
            "no_implicit_support_confirmed": False,
            "no_prohibited_control_confirmed": True,
            "retention_verified": True,
        },
    },
    {
        "scenario_id": "S05_TRAD_INDIA_MRR_FAIL",
        "label": "Traditional CLO — India RBI 2021 10% MRR (>24m loans) breached by 5% strip -> CAPITAL_RELIEF_UNPROVEN",
        "structure_id": "TRAD_CLO",
        "jurisdiction": "INDIA",
        "loan_maturity_months": 60,
        "holding_period_months": 12,
        "checklist": {
            "legal_true_sale_confirmed": True,
            "srt_quantitative_test_confirmed": True,
            "no_implicit_support_confirmed": True,
            "no_prohibited_control_confirmed": True,
            "retention_verified": True,
        },
    },
    {
        "scenario_id": "S06_SRT_PROVEN_CLN",
        "label": "Balance-Sheet SRT — cash-collateralised CLN (1%-11% mezz), all CRE40.25 gates confirmed (UK PRA SS9/13)",
        "structure_id": "SYNTH_SRT",
        "jurisdiction": "UK",
        "protection_counterparty_rw_bp": 0,
        "checklist": {
            "srt_quantitative_test_confirmed": True,
            "crm_eligibility_confirmed": True,
            "no_implicit_support_confirmed": True,
            "no_maturity_mismatch_unadjusted": True,
            "legal_enforceability_confirmed": True,
        },
    },
    {
        "scenario_id": "S07_SRT_UNFUNDED_GUAR_50RW",
        "label": "Balance-Sheet SRT — eligible unfunded financial guarantee (50% RW guarantor) -> substitution CCR RWA USD 5m",
        "structure_id": "SYNTH_SRT",
        "jurisdiction": "EU",
        "protection_counterparty_rw_bp": 5000,
        "checklist": {
            "srt_quantitative_test_confirmed": True,
            "crm_eligibility_confirmed": True,
            "no_implicit_support_confirmed": True,
            "no_maturity_mismatch_unadjusted": True,
            "legal_enforceability_confirmed": True,
        },
    },
    {
        "scenario_id": "S08_SRT_NO_SRT_QUANT",
        "label": "Balance-Sheet SRT — PRA SS9/13 SRT quantitative / commensurate transfer unconfirmed -> CAPITAL_RELIEF_UNPROVEN",
        "structure_id": "SYNTH_SRT",
        "jurisdiction": "UK",
        "protection_counterparty_rw_bp": 0,
        "checklist": {
            "srt_quantitative_test_confirmed": False,
            "crm_eligibility_confirmed": True,
            "no_implicit_support_confirmed": True,
            "no_maturity_mismatch_unadjusted": True,
            "legal_enforceability_confirmed": True,
        },
    },
    {
        "scenario_id": "S09_SRT_IMPLICIT_OR_CRM_FAIL",
        "label": "Balance-Sheet SRT — implicit support & CRM eligibility unconfirmed -> CAPITAL_RELIEF_UNPROVEN",
        "structure_id": "SYNTH_SRT",
        "jurisdiction": "EU",
        "protection_counterparty_rw_bp": 0,
        "checklist": {
            "srt_quantitative_test_confirmed": True,
            "crm_eligibility_confirmed": False,
            "no_implicit_support_confirmed": False,
            "no_maturity_mismatch_unadjusted": True,
            "legal_enforceability_confirmed": True,
        },
    },
    {
        "scenario_id": "S10_INV_DD_PROVEN_ERBA",
        "label": "Secondary CLO Investor (Meridian GBP-hedged) — CRE40.4 DD & 5% retention verified, SEC-ERBA (UK)",
        "structure_id": "SEC_MKT_INV",
        "jurisdiction": "UK",
        "use_sec_sa_fallback": False,
        "checklist": {
            "investor_dd_confirmed": True,
            "originator_retention_verified": True,
            "rating_or_sa_inputs_verified": True,
            "fx_hedge_ccr_captured": True,
        },
    },
    {
        "scenario_id": "S11_INV_SEC_SA_FALLBACK",
        "label": "Secondary CLO Investor (Meridian) — US Dodd-Frank §939A / SEC-SA fallback (no SEC-ERBA)",
        "structure_id": "SEC_MKT_INV",
        "jurisdiction": "US",
        "use_sec_sa_fallback": True,
        "checklist": {
            "investor_dd_confirmed": True,
            "originator_retention_verified": True,
            "rating_or_sa_inputs_verified": True,
            "fx_hedge_ccr_captured": True,
        },
    },
    {
        "scenario_id": "S12_INV_DD_FAILED_1250",
        "label": "Secondary CLO Investor (Meridian) — CRE40.4 DD / originator retention unverified -> 1250% penalty RW",
        "structure_id": "SEC_MKT_INV",
        "jurisdiction": "EU",
        "use_sec_sa_fallback": False,
        "checklist": {
            "investor_dd_confirmed": False,
            "originator_retention_verified": False,
            "rating_or_sa_inputs_verified": True,
            "fx_hedge_ccr_captured": True,
        },
    },
)


def run_all_benchmarks(exposures: list[dict] | None = None) -> dict:
    """Run the full Chapter 25 operating-vs-capital retained-risk bridge benchmark suite."""
    exp_rows = exposures if exposures is not None else load_exposures()
    trustee = compute_trustee_operating_tests()
    scenario_results: list[dict] = []

    for spec in BENCHMARK_SCENARIOS:
        res = evaluate_structure(
            spec["structure_id"],
            exp_rows,
            jurisdiction=spec["jurisdiction"],
            checklist=spec["checklist"],
            use_sec_sa_fallback=spec.get("use_sec_sa_fallback", False),
            protection_counterparty_rw_bp=spec.get("protection_counterparty_rw_bp", 0),
            loan_maturity_months=spec.get("loan_maturity_months", 60),
            holding_period_months=spec.get("holding_period_months", 12),
        )
        res["scenario_id"] = spec["scenario_id"]
        res["label"] = spec["label"]
        scenario_results.append(res)

    loss_sensitivity = compute_loss_waterfall_sensitivity()

    # Cross-jurisdiction matrix on canonical baseline structures
    jurisdiction_matrix: dict[str, dict[str, dict]] = {}
    for jur in VALID_JURISDICTIONS:
        jurisdiction_matrix[jur] = {
            "TRAD_CLO": evaluate_jurisdiction_gate("TRAD_CLO", jur, retention_bp=500, loan_maturity_months=60, holding_period_months=12, use_sec_erba=True),
            "SYNTH_SRT": evaluate_jurisdiction_gate("SYNTH_SRT", jur, retention_bp=9000, loan_maturity_months=60, holding_period_months=12, use_sec_erba=False),
            "SEC_MKT_INV": evaluate_jurisdiction_gate("SEC_MKT_INV", jur, retention_bp=500, loan_maturity_months=60, holding_period_months=12, use_sec_erba=True),
        }

    counts = {
        "total_scenarios": len(scenario_results),
        "capital_relief_eligible": sum(1 for r in scenario_results if r["capital_status"] == "CAPITAL_RELIEF_ELIGIBLE"),
        "capital_relief_unproven": sum(1 for r in scenario_results if r["capital_status"] == "CAPITAL_RELIEF_UNPROVEN"),
        "investor_dd_confirmed": sum(1 for r in scenario_results if r["capital_status"].startswith("INVESTOR_DD_CONFIRMED")),
        "investor_dd_penalty_1250": sum(1 for r in scenario_results if r["capital_status"] == "INVESTOR_DD_UNPROVEN_1250PCT"),
    }

    return {
        "chapter": 25,
        "deal": DEAL_NAME,
        "branch": BRANCH_ID,
        "as_of_utc": AS_OF_UTC_STR,
        "teaching_disclaimer": (
            "Illustrative Basel CRE40 / local jurisdiction teaching bridge using exact rational "
            "arithmetic. Does not constitute legal, accounting, or supervisory sign-off."
        ),
        "trustee_operating_baseline": trustee,
        "summary_counts": counts,
        "scenarios": scenario_results,
        "loss_waterfall_sensitivity": loss_sensitivity,
        "jurisdiction_crosswalk": JURISDICTION_CROSSWALK,
        "jurisdiction_matrix": jurisdiction_matrix,
    }


def write_evidence_pack() -> tuple[Path, Path]:
    """Write deterministic evidence/capital25.json and evidence/c25-key.csv."""
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    report = run_all_benchmarks()

    json_path = EVIDENCE_DIR / "capital25.json"
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    key_path = EVIDENCE_DIR / "c25-key.csv"
    fieldnames = [
        "scenario_id",
        "structure_id",
        "bank",
        "jurisdiction",
        "trustee_oc_ratio",
        "trustee_ic_ratio",
        "retained_economic_usd",
        "off_tranche_absent_usd",
        "pre_rwa_usd",
        "recognized_rwa_usd",
        "recognized_rwa_relief_usd",
        "reporting_rwa",
        "reporting_ccy",
        "capital_status",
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
