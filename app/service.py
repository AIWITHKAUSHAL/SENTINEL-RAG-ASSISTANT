"""Orchestrate reads, construct minimal context, and validate source references."""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.gateway import Gateway
from app.graph import NeighbourhoodStore
from app.models import ExplainResponse, GroundingFailure, Source
from app.reasons import explain_reasons
from app.retrieval import PolicyRetriever
from app.store import TransactionStore


def validate_answer(answer, reasons, chunks):
    """Resolve citations against retrieved chunks and preserve saved reason codes.

    Return validated sources, raising GroundingFailure for changed codes,
    unavailable or duplicate citations, or quotes absent from their chunks.
    """
    if answer.reason_codes != [r.code for r in reasons]:
        raise GroundingFailure("Model changed the saved reason codes")
    available = {(p["document_id"], p["chunk_id"]): p for p in chunks}
    sources, seen = [], set()
    for ref in answer.cited_sources:
        key = (ref.document_id, ref.chunk_id)
        if key not in available or key in seen:
            raise GroundingFailure("Model cited an unavailable or duplicate chunk")
        chunk = available[key]
        if ref.quote not in chunk["text"]:
            raise GroundingFailure("Citation quote is absent from the cited chunk")
        sources.append(Source(**chunk, quote=ref.quote))
        seen.add(key)
    return sources


def retrieval_query(transaction, reasons):
    """Build a policy search query from the payment channel and observed risk signals."""
    # Use signals rather than opaque transaction/customer IDs as semantic input.
    topics = "; ".join(r.description for r in reasons) or "no saved risk flags"
    return (
        "What evidence and review procedure should an investigator use for "
        f"{transaction['payment_channel']} payments involving {topics}? "
        "Consider legitimate explanations and record unknown information."
    )


class ExplainService:
    def __init__(self, settings):
        """Initialize evidence stores, the model gateway, and concurrent read workers."""
        self.settings = settings
        self.store = TransactionStore(settings)
        self.gateway = Gateway(settings)
        self.graph = NeighbourhoodStore(settings)
        self.retriever = PolicyRetriever(settings, self.gateway)
        self.pool = ThreadPoolExecutor(max_workers=4)

    def explain(self, transaction_id):
        """Build an evidence-validated explanation, or return None for a missing record.

        Fetch graph and policy evidence concurrently and retry invalid generation
        once. Propagate dependency or grounding failures if no valid answer is available.
        """
        started = time.monotonic()
        transaction = self.store.get(transaction_id)
        if transaction is None:
            return None
        reasons = explain_reasons(transaction)
        query = retrieval_query(transaction, reasons)
        graph_future = self.pool.submit(self.graph.get, transaction)
        retrieval_future = self.pool.submit(self.retriever.search, query)
        graph = graph_future.result()
        chunks = retrieval_future.result()
        limitations = [
            "Synthetic educational transactions and internal teaching playbooks; not official regulatory guidance.",
            "Reason codes are saved feature outputs, not calibrated fraud probabilities or a fraud verdict.",
            "Task 2 graph covers a partial sample. Missing edges do not establish absence of risk.",
            "Citation identity and exact quotes are checked; semantic faithfulness still requires investigator review.",
            "Recommended actions are advisory and are never executed by this API.",
        ]
        if graph["snapshot_age_days"] is None or graph["snapshot_age_days"] > 7:
            limitations.append("Graph snapshot is stale relative to this authorisation.")
        if transaction["features"].get("missing_device"):
            limitations.append("Device fingerprint is missing; device risk is unknown.")
        if transaction["features"].get("missing_customer_location"):
            limitations.append("Customer location is missing; geographical evidence is incomplete.")
        if transaction["features"].get("cold_start"):
            limitations.append("No prior 90-day customer history; amount baseline is unavailable.")
        model_context = {
            "transaction": {
                k: transaction[k]
                for k in (
                    "amount_paise",
                    "payment_channel",
                    "merchant_category",
                    "transaction_time",
                )
            },
            "features": {
                k: v
                for k, v in transaction["features"].items()
                if k not in {"reason_codes", "feature_version"}
            },
            "reason_codes": [r.code for r in reasons],
            "reasons": [r.model_dump() for r in reasons],
            "graph": {k: v for k, v in graph.items() if not k.endswith("_ids")},
            "retrieved_chunks": chunks,
            "limitations": limitations,
        }
        model_context["transaction"].update(
            {
                "currency": "INR",
                "amount_inr": str(Decimal(transaction["amount_paise"]) / Decimal(100)),
                "authorisation_time_ist": datetime.fromisoformat(transaction["transaction_time"])
                .astimezone(ZoneInfo("Asia/Kolkata"))
                .isoformat(),
            }
        )
        # One bounded repair attempt can fix malformed JSON, changed codes or bad quotes.
        # Evidence is unchanged; invalid responses never escape the service.
        for attempt in range(2):
            try:
                answer = self.gateway.explain(model_context)
                sources = validate_answer(answer, reasons, chunks)
                break
            except GroundingFailure as exc:
                if attempt:
                    raise
                model_context["validation_feedback"] = (
                    f"Your previous response failed validation: {exc}. "
                    "Repeat the exact saved reason-code list. Copy an exact contiguous quote "
                    "from a retrieved chunk, preserving punctuation. Return complete valid JSON."
                )
        return ExplainResponse(
            transaction_id=transaction_id,
            risk_summary=answer.risk_summary,
            reason_codes=answer.reason_codes,
            reasons=reasons,
            recommended_action=answer.recommended_action,
            action_rationale=answer.action_rationale,
            cited_sources=sources,
            context={"transaction": transaction, "neighbourhood": graph},
            provenance={
                "generated_at": datetime.now(UTC).isoformat(),
                "mode": "live",
                "transaction_store": "supabase",
                "graph_store": "neo4j",
                "policy_store": "qdrant",
                "llm_provider": "euri",
                "llm_model": self.settings.llm_model,
                "embedding_model": self.settings.embedding_model,
                "embedding_dimensions": self.settings.embedding_dimensions,
                "collection": self.settings.qdrant_collection,
                "dataset_id": self.settings.qdrant_dataset_id,
                "retrieval_query": query,
                "retrieved_chunk_ids": [p["chunk_id"] for p in chunks],
                "labels_in_model_context": False,
                "elapsed_ms": round((time.monotonic() - started) * 1000),
                "generation_attempts": attempt + 1,
            },
            limitations=limitations,
        )

    def close(self):
        """Finish pending work and release gateway, graph, and retrieval resources."""
        self.pool.shutdown(wait=True, cancel_futures=True)
        self.gateway.close()
        self.graph.close()
        self.retriever.close()
