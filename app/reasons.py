"""Explain the authoritative saved reason codes using their observed features."""

from pydantic import TypeAdapter

from app.models import DependencyFailure, Reason, ReasonCode

DEFINITIONS = {
    "R01_NEW_DEVICE": ("Device absent from the customer's prior 90 days", ("is_new_device",)),
    "R02_GEO_MISMATCH": (
        "New city or customer/merchant distance above the teaching threshold",
        ("is_new_city", "customer_merchant_distance_km"),
    ),
    "R03_ODD_HOUR": (
        "Authorisation in the 00:00–05:00 Asia/Kolkata window",
        ("hour_of_day", "is_night"),
    ),
    "R04_FAILED_ATTEMPTS": (
        "Recent observed payment failures reached the feature threshold",
        ("has_recent_failures",),
    ),
    "R05_AMOUNT_SPIKE": (
        "Amount is elevated relative to the preceding 90-day average",
        ("amount_to_avg_ratio",),
    ),
    "R06_NEW_ACCOUNT": ("Account is younger than 30 complete days", ("is_new_account",)),
    "R07_VELOCITY": (
        "Prior-hour attempts reached the saved velocity rule threshold",
        ("txn_count_last_1h",),
    ),
    "R08_HIGH_RISK_MCC": (
        "Merchant category is in the saved teaching rule's risk set",
        ("merchant_category",),
    ),
}


def explain_reasons(transaction):
    """Map saved reason codes to descriptions, observed features, and provenance.

    Preserve code order and raise DependencyFailure for an invalid feature contract.
    """
    features = transaction["features"]
    try:
        codes = TypeAdapter(list[ReasonCode]).validate_python(features["reason_codes"])
        if len(set(codes)) != len(codes):
            raise ValueError("Duplicate reason code")
        return [
            Reason(
                code=code,
                description=DEFINITIONS[code][0],
                observed={k: transaction.get(k, features.get(k)) for k in DEFINITIONS[code][1]},
                provenance=f"Supabase features; {features['feature_version']}",
            )
            for code in codes
        ]
    except Exception:
        raise DependencyFailure("feature_contract") from None
