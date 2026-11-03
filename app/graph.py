"""Read an as-of neighbourhood from the existing task 2 graph."""

from datetime import datetime
from pathlib import Path

from neo4j import GraphDatabase, unit_of_work

from app.models import DependencyFailure

QUERY = (Path(__file__).parent / "cypher/neighbourhood.cypher").read_text()


class NeighbourhoodStore:
    def __init__(self, settings):
        self.settings = settings
        self.driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_username, settings.neo4j_password.get_secret_value()),
            connection_timeout=15,
            connection_acquisition_timeout=20,
            max_transaction_retry_time=5,
        )

    def get(self, transaction):
        try:
            with self.driver.session(
                database=self.settings.neo4j_database, default_access_mode="READ"
            ) as session:

                @unit_of_work(timeout=20)
                def read(tx):
                    return (
                        tx.run(
                            QUERY,
                            project=self.settings.neo4j_project,
                            customer_id=transaction["customer_id"],
                            device_id=transaction["device_id"],
                            as_of=transaction["transaction_time"],
                        )
                        .single(strict=True)
                        .data()
                    )

                row = session.execute_read(read)
            latest = row["snapshot_latest"]
            age_days = (
                None
                if latest is None
                else (
                    datetime.fromisoformat(transaction["transaction_time"])
                    - datetime.fromisoformat(latest.replace("Z", "+00:00"))
                ).total_seconds()
                / 86400
            )
            return {
                **row,
                "project": self.settings.neo4j_project,
                "as_of": transaction["transaction_time"],
                "snapshot_age_days": None if age_days is None else round(age_days, 1),
                "coverage": "partial_task2_sample",
                "peer_ids_limit": 20,
                "labels_used": False,
            }
        except Exception:
            raise DependencyFailure("neo4j") from None

    def close(self):
        self.driver.close()
