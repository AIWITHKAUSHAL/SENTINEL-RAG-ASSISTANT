"""Read an as-of neighbourhood from the existing task 2 graph."""

import ssl
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import certifi
from neo4j import GraphDatabase, unit_of_work

from app.models import DependencyFailure

QUERY = (Path(__file__).parent / "cypher/neighbourhood.cypher").read_text()


def create_graph_driver(settings):
    """Create a Neo4j driver, extending CA trust for verified TLS URI schemes."""
    uri = settings.neo4j_uri
    parts = urlsplit(uri)
    options = {}
    if parts.scheme in {"neo4j+s", "bolt+s"}:
        # Some Python installations lack the public roots needed by Aura.
        # Extend OS trust with the same CA bundle used by our HTTP clients.
        context = ssl.create_default_context()
        context.load_verify_locations(cafile=certifi.where())
        options["ssl_context"] = context
        # Neo4j requires an unsuffixed scheme for a custom SSL context.
        # The context still enforces encryption, CA trust and hostname checks.
        uri = urlunsplit(parts._replace(scheme=parts.scheme.removesuffix("+s")))
    return GraphDatabase.driver(
        uri,
        auth=(settings.neo4j_username, settings.neo4j_password.get_secret_value()),
        connection_timeout=15,
        connection_acquisition_timeout=20,
        max_transaction_retry_time=5,
        **options,
    )


class NeighbourhoodStore:
    def __init__(self, settings):
        """Store graph settings and initialize the Neo4j driver."""
        self.settings = settings
        self.driver = create_graph_driver(settings)

    def get(self, transaction):
        """Read graph context as of authorisation, including snapshot age and coverage.

        Raise DependencyFailure if the graph cannot provide valid context.
        """
        try:
            with self.driver.session(
                database=self.settings.neo4j_database, default_access_mode="READ"
            ) as session:

                @unit_of_work(timeout=20)
                def read(tx):
                    """Run the neighbourhood query in a managed read transaction."""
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
        """Release the Neo4j driver's connections."""
        self.driver.close()
