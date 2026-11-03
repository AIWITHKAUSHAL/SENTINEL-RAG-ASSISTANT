"""Read-only schema and service discovery; never print credentials or source records."""

import json
import traceback

import httpx
import psycopg
from neo4j import GraphDatabase
from psycopg import sql
from qdrant_client import QdrantClient

from app.config import Settings


def main():
    s = Settings()
    results = {}
    try:
        with psycopg.connect(
            s.database_url.get_secret_value(), sslmode="require", connect_timeout=15
        ) as c:
            c.execute("SET TRANSACTION READ ONLY")
            c.execute("SET statement_timeout='20s'")
            results["tables"] = dict(
                c.execute(
                    "SELECT table_name, array_agg(column_name ORDER BY ordinal_position) "
                    "FROM information_schema.columns WHERE table_schema=%s "
                    "AND table_name IN ('transactions','features','labels') GROUP BY table_name",
                    (s.source_schema,),
                ).fetchall()
            )
            results["splits"] = c.execute(
                sql.SQL("SELECT split, count(*) FROM {}.transactions GROUP BY split").format(
                    sql.Identifier(s.source_schema)
                )
            ).fetchall()
    except Exception as exc:
        results["sql_error"] = type(exc).__name__
    try:
        with GraphDatabase.driver(
            s.neo4j_uri,
            auth=(s.neo4j_username, s.neo4j_password.get_secret_value()),
            connection_timeout=15,
        ) as driver:
            rows, _, _ = driver.execute_query(
                "MATCH ()-[p:PAID]->() WHERE p.project=$project "
                "RETURN count(p) AS payments, toString(min(p.time)) AS earliest, "
                "toString(max(p.time)) AS latest",
                project=s.neo4j_project,
                database_=s.neo4j_database,
                routing_="r",
            )
            results["graph"] = [r.data() for r in rows]
    except Exception as exc:
        results["graph_error"] = type(exc).__name__
    try:
        client = QdrantClient(
            url=s.qdrant_url,
            api_key=s.qdrant_api_key.get_secret_value(),
            timeout=20,
            check_compatibility=False,
        )
        try:
            info = client.get_collection(s.qdrant_collection)
            results["qdrant"] = {
                "points": info.points_count,
                "vectors": str(info.config.params.vectors),
            }
            points, _ = client.scroll(s.qdrant_collection, limit=1, with_vectors=False)
            results["payload_fields"] = sorted(points[0].payload) if points else []
        finally:
            client.close()
    except Exception as exc:
        results["qdrant_error"] = type(exc).__name__
        results["qdrant_error_message"] = str(exc).replace(
            s.qdrant_api_key.get_secret_value(), "[REDACTED]"
        )
        results["qdrant_error_stack"] = [
            f"{f.name}:{f.lineno}" for f in traceback.extract_tb(exc.__traceback__)
        ]
    try:
        with httpx.Client(timeout=25) as client:
            response = client.get(
                s.euri_base_url.rstrip("/") + "/models",
                headers={"Authorization": "Bearer " + s.euri_api_key.get_secret_value()},
            )
            results["euri_status"] = response.status_code
            if response.is_success:
                body = response.json()
                results["configured_llm_available"] = any(
                    m.get("id") == s.llm_model for m in body.get("data", [])
                )
            response = client.post(
                s.euri_base_url.rstrip("/") + "/embeddings",
                headers={"Authorization": "Bearer " + s.euri_api_key.get_secret_value()},
                json={
                    "model": s.embedding_model,
                    "input": ["Review a new device payment"],
                    "dimensions": s.embedding_dimensions,
                    "encoding_format": "float",
                },
            )
            results["embedding_status"] = response.status_code
            if response.is_success:
                results["embedding_model"] = response.json().get("model")
                results["embedding_dimensions"] = len(response.json()["data"][0]["embedding"])
            else:
                message = response.text
                for secret in (s.euri_api_key, s.qdrant_api_key, s.database_url, s.neo4j_password):
                    message = message.replace(secret.get_secret_value(), "[REDACTED]")
                results["embedding_error"] = message[:700]
    except Exception as exc:
        results["euri_error"] = type(exc).__name__
    print(json.dumps(results, indent=2, default=str))


if __name__ == "__main__":
    main()
