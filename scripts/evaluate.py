"""Run the real HTTP endpoint and document retrieval benchmark, saving raw evidence."""

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.gateway import Gateway
from app.main import create_app
from app.models import DependencyFailure
from app.retrieval import PolicyRetriever
from app.store import TransactionStore

ROOT = Path(__file__).resolve().parent.parent


def save(path, value):
    """Write indented UTF-8 JSON, creating parent directories as needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, default=str) + "\n")


def explain_cases(settings, retry_failed=False):
    """Save API results for ten balanced validation cases and report overall success.

    Reuse saved successful explanations when retry_failed is enabled.
    """
    cases = TransactionStore(settings).validation_cases()
    assert Counter(int(c["fraud_label"]) for c in cases) == {1: 5, 0: 5}
    manifest = {
        "selected_at": datetime.now(UTC).isoformat(),
        "source": "live_supabase",
        "selection": "First 5 transaction IDs per label in validation with a saved feature row",
        "purpose": "Retrospective demonstration; labels are evaluation-only, never LLM input",
        "cases": cases,
    }
    save(ROOT / "evaluation/transactions.json", manifest)
    rows = []
    headers = {"Authorization": "Bearer " + settings.api_token.get_secret_value()}
    with TestClient(create_app(settings=settings)) as client:
        for case in cases:
            tid = case["transaction_id"]
            saved = ROOT / f"outputs/explanations/{tid}.json"
            body = json.loads(saved.read_text()) if retry_failed and saved.exists() else {}
            reused = "risk_summary" in body
            if reused:
                status = 200
            else:
                response = client.post("/explain", json={"transaction_id": tid}, headers=headers)
                body = response.json()
                status = response.status_code
            save(ROOT / f"outputs/explanations/{tid}.json", body)
            rows.append(
                {
                    "transaction_id": tid,
                    "split": case["split"],
                    "fraud_label": int(case["fraud_label"]),
                    "http_status": status,
                    "reused_saved_success": reused,
                    "recommended_action": body.get("recommended_action"),
                    "reason_codes": body.get("reason_codes", []),
                    "citation_count": len(body.get("cited_sources", [])),
                    "elapsed_ms": body.get("provenance", {}).get("elapsed_ms"),
                }
            )
            save(
                ROOT / "outputs/transaction_evaluation.json",
                {
                    "executed_at": datetime.now(UTC).isoformat(),
                    "mode": "live",
                    "selection": manifest["selection"],
                    "completed": len(rows),
                    "successful": sum(r["http_status"] == 200 for r in rows),
                    "cases": rows,
                },
            )
            print(
                f"{tid}: HTTP {status}; {rows[-1]['citation_count']} citations",
                flush=True,
            )
    return all(row["http_status"] == 200 for row in rows)


def retrieval(settings):
    """Save the live retrieval benchmark and return whether every query ran successfully."""
    benchmark = json.loads((ROOT / "evaluation/questions.json").read_text())
    questions = benchmark["questions"]
    assert len(questions) == 10
    gateway = Gateway(settings)
    retriever = PolicyRetriever(settings, gateway)
    rows = []
    try:
        for question in questions:
            try:
                chunks = retriever.search(question["question"], limit=5)
                hit = bool(
                    set(question["relevant_document_ids"]) & {c["document_id"] for c in chunks}
                )
                rows.append({**question, "hit_at_5": hit, "retrieved": chunks})
                print(f"{question['id']}: hit@5={hit}", flush=True)
            except DependencyFailure as exc:
                rows.append({**question, "hit_at_5": False, "error": exc.service, "retrieved": []})
    finally:
        retriever.close()
        gateway.close()
    hits = sum(row["hit_at_5"] for row in rows)
    report = {
        "executed_at": datetime.now(UTC).isoformat(),
        "mode": "live",
        "metric": "Document hit@5 = questions with any predeclared relevant document among the top 5 chunks / 10",
        "gold_provenance": benchmark["gold_provenance"],
        "collection": settings.qdrant_collection,
        "dataset_id": settings.qdrant_dataset_id,
        "embedding_model": settings.embedding_model,
        "dimensions": settings.embedding_dimensions,
        "document_type_filter": "playbooks",
        "k": 5,
        "questions": len(rows),
        "hits": hits,
        "hit_at_5": hits / len(rows),
        "results": rows,
    }
    save(ROOT / "outputs/retrieval_evaluation.json", report)
    print(f"Retrieval hit@5: {hits}/10 = {hits / 10:.0%}", flush=True)
    return not any("error" in row for row in rows)


def main():
    """Run the requested evaluation parts and exit nonzero if any part fails."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "part", choices=["transactions", "retrieval", "all"], default="all", nargs="?"
    )
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Preserve saved successful responses; retry only errors",
    )
    args = parser.parse_args()
    settings = Settings()
    passed = True
    if args.part in {"transactions", "all"}:
        passed &= explain_cases(settings, retry_failed=args.retry_failed)
    if args.part in {"retrieval", "all"}:
        passed &= retrieval(settings)
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
