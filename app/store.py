"""Read transaction and feature records from the task 1 Supabase source."""

import json
from datetime import datetime

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from app.models import DependencyFailure

FEATURE_FIELDS = (
    "feature_as_of",
    "amount_to_avg_ratio",
    "is_new_device",
    "customer_merchant_distance_km",
    "is_new_city",
    "hour_of_day",
    "is_night",
    "has_recent_failures",
    "is_new_account",
    "txn_count_last_1h",
    "txn_amount_last_24h_paise",
    "distinct_customers_per_device_7d",
    "combined_risk_flags",
    "missing_customer_location",
    "missing_device",
    "cold_start",
    "reason_codes",
    "feature_version",
)


def iso(value):
    """Convert datetime values to ISO 8601 strings, leaving other values unchanged."""
    return value.isoformat() if isinstance(value, datetime) else value


class TransactionStore:
    def __init__(self, settings):
        """Store connection settings for subsequent database reads."""
        self.settings = settings

    def connect(self):
        """Open a TLS database connection with read-only mode and a statement timeout."""
        conn = psycopg.connect(
            self.settings.database_url.get_secret_value(),
            sslmode="require",
            connect_timeout=15,
            row_factory=dict_row,
        )
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET statement_timeout = '60000ms'")
        return conn

    def get(self, transaction_id):
        """Return a transaction with matching saved features, or None if absent.

        Exclude labels and outcomes, validate feature timing, and normalize values.
        Raise DependencyFailure for database errors or invalid feature records.
        """
        s = sql.Identifier(self.settings.source_schema)
        # Labels, outcomes, decisions and ground_truth are deliberately absent.
        query = sql.SQL("""
            SELECT t.transaction_id, t.customer_id, t.merchant_id, t.device_id,
                   t.amount_paise, t.payment_channel, t.merchant_category,
                   t.transaction_time, t.split, t.is_synthetic, to_jsonb(f) AS features
            FROM {s}.transactions t
            LEFT JOIN {s}.features f USING (transaction_id)
            WHERE t.transaction_id = %s
        """).format(s=s)
        try:
            with self.connect() as conn:
                row = conn.execute(query, (transaction_id,)).fetchone()
            if row is None:
                return None
            if not row["features"]:
                raise ValueError("Missing feature record")
            row["features"] = {k: row["features"].get(k) for k in FEATURE_FIELDS}
            features = row["features"]
            as_of = datetime.fromisoformat(features["feature_as_of"].replace("Z", "+00:00"))
            if as_of != row["transaction_time"]:
                raise ValueError("Feature timestamp differs from authorisation")
            if isinstance(features["reason_codes"], str):
                features["reason_codes"] = json.loads(features["reason_codes"])
            row["transaction_time"] = iso(row["transaction_time"])
            row["amount_paise"] = int(row["amount_paise"])
            return row
        except Exception:
            raise DependencyFailure("transaction_store") from None

    def validation_cases(self):
        """Evaluation only: read labels separately, never during explanation."""
        s = sql.Identifier(self.settings.source_schema)
        query = sql.SQL("""
            SELECT t.transaction_id, t.split, l.fraud_label,
                   l.label_available_at, t.transaction_time
            FROM {s}.labels l JOIN {s}.transactions t USING (transaction_id)
            JOIN {s}.features f USING (transaction_id)
            WHERE t.split = 'validation' AND l.fraud_label = %s
            ORDER BY t.transaction_id LIMIT 5
        """).format(s=s)
        with self.connect() as conn:
            return [
                dict(row) for label in (1, 0) for row in conn.execute(query, (label,)).fetchall()
            ]
