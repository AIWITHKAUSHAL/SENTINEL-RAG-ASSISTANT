"""Evidence and API failure tests run offline, without credentials or network."""

import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.gateway import Gateway
from app.main import create_app
from app.models import DependencyFailure, GroundingFailure, LLMAnswer
from app.service import ExplainService, validate_answer

CHUNK = {
    "document_id": "DOC_playbooks_0000001",
    "chunk_id": "chunk-1",
    "chunk_number": 1,
    "title": "Device investigation",
    "document_type": "playbooks",
    "is_synthetic": True,
    "retrieval_score": 0.8,
    "text": "Compare the observed device with the payer's preceding 90 days of activity. Treat a missing fingerprint as unknown.",
}


def answer(**changes):
    """Build a valid model answer with optional field overrides for contract tests."""
    return LLMAnswer(
        **(
            {
                "risk_summary": "The supplied evidence supports reviewing the payment and its device history.",
                "reason_codes": [],
                "recommended_action": "manual_review",
                "action_rationale": "Review device history before making a decision.",
                "cited_sources": [
                    {
                        "document_id": CHUNK["document_id"],
                        "chunk_id": CHUNK["chunk_id"],
                        "quote": "Treat a missing fingerprint as unknown.",
                    }
                ],
            }
            | changes
        )
    )


def test_valid_citation_is_resolved_from_retrieved_evidence():
    """Verify accepted citations inherit their text and metadata from retrieved evidence."""
    sources = validate_answer(answer(), [], [CHUNK])
    assert sources[0].text == CHUNK["text"]
    assert sources[0].is_synthetic


@pytest.mark.parametrize(
    "change",
    [
        {"document_id": "invented"},
        {"chunk_id": "invented"},
        {"quote": "Block this transaction because it is fraudulent."},
    ],
)
def test_unretrieved_or_fabricated_citations_are_rejected(change):
    """Verify unavailable source identities and fabricated quotes fail grounding checks."""
    candidate = answer()
    candidate.cited_sources[0] = candidate.cited_sources[0].model_copy(update=change)
    with pytest.raises(GroundingFailure):
        validate_answer(candidate, [], [CHUNK])


def test_model_cannot_add_reason_codes():
    """Verify model output cannot introduce a reason code absent from saved features."""
    with pytest.raises(GroundingFailure):
        validate_answer(answer(reason_codes=["R01_NEW_DEVICE"]), [], [CHUNK])


def test_duplicate_citations_are_rejected():
    """Verify an answer cannot cite the same retrieved chunk twice."""
    candidate = answer()
    candidate.cited_sources.append(candidate.cited_sources[0])
    with pytest.raises(GroundingFailure):
        validate_answer(candidate, [], [CHUNK])


class FakeService:
    def __init__(self, result=None, error=None):
        """Configure a stub result or exception and initialize its call tracker."""
        self.result, self.error = result, error
        self.called = False

    def explain(self, tid):
        """Record access and return the configured result or raise the configured error."""
        self.called = True
        if self.error:
            raise self.error
        return self.result


def client(service, token=""):
    """Create an API test client with an injected service and optional bearer token."""
    return TestClient(create_app(service, SimpleNamespace(api_token=SecretStr(token))))


@pytest.mark.parametrize(
    "body", [{}, {"transaction_id": "bad"}, {"transaction_id": "TX_0000082299", "fraud_label": 1}]
)
def test_request_validation_precedes_dependency_access(body):
    """Verify malformed request bodies are rejected before calling the service."""
    fake = FakeService()
    with client(fake) as c:
        assert c.post("/explain", json=body).status_code == 422
    assert not fake.called


def test_missing_transaction_is_404():
    """Verify an absent transaction produces HTTP 404."""
    with client(FakeService()) as c:
        assert c.post("/explain", json={"transaction_id": "TX_9999999999"}).status_code == 404


@pytest.mark.parametrize(
    "error,status",
    [(DependencyFailure("neo4j"), 503), (GroundingFailure("sensitive internal detail"), 502)],
)
def test_failure_is_explicit_without_internal_details(error, status):
    """Verify service failures return the expected status without internal error text."""
    with client(FakeService(error=error)) as c:
        response = c.post("/explain", json={"transaction_id": "TX_0000082299"})
    assert response.status_code == status
    assert "sensitive" not in response.text


def test_authentication_precedes_database_access():
    """Verify a configured bearer token is required before the service is called."""
    fake = FakeService()
    with client(fake, "test-token") as c:
        assert c.post("/explain", json={"transaction_id": "TX_0000082299"}).status_code == 401
        assert not fake.called
        assert (
            c.post(
                "/explain",
                json={"transaction_id": "TX_0000082299"},
                headers={"Authorization": "Bearer test-token"},
            ).status_code
            == 404
        )


def test_liveness_does_not_claim_database_readiness():
    """Verify the liveness response explicitly excludes dependency readiness checks."""
    with client(FakeService()) as c:
        response = c.get("/health")
        assert response.json()["dependencies_checked"] is False


def gateway_with_response(body, status=200):
    """Create a gateway whose mock transport returns a fixed JSON body and HTTP status."""
    settings = SimpleNamespace(
        euri_base_url="https://unit.test/v1",
        euri_api_key=SecretStr("secret-unit-key"),
        embedding_model="gemini-embedding-2",
        embedding_dimensions=3,
        llm_model="test-model",
    )
    return Gateway(
        settings, transport=httpx.MockTransport(lambda request: httpx.Response(status, json=body))
    )


@pytest.mark.parametrize(
    "body",
    [
        {"model": "different-model", "data": [{"index": 0, "embedding": [1, 2, 3]}]},
        {"model": "gemini-embedding-2", "data": [{"index": 0, "embedding": [1, 2]}]},
        {"model": "gemini-embedding-2", "data": [{"index": 0, "embedding": [0, 0, 0]}]},
        {"model": "gemini-embedding-2", "data": [{"index": 1, "embedding": [1, 2, 3]}]},
    ],
)
def test_embedding_space_mismatches_are_rejected(body):
    """Verify invalid embedding models, dimensions, vectors, and indices are rejected."""
    g = gateway_with_response(body)
    try:
        with pytest.raises(DependencyFailure):
            g.embed(["query"])
    finally:
        g.close()


def test_gateway_errors_never_echo_response_or_credentials():
    """Verify gateway exceptions omit credentials found in upstream error responses."""
    g = gateway_with_response({"error": "secret-unit-key"}, 401)
    try:
        with pytest.raises(DependencyFailure) as exc:
            g.embed(["query"])
        assert "secret-unit-key" not in str(exc.value)
    finally:
        g.close()


def test_truncated_llm_json_is_rejected():
    """Verify an incomplete generation fails even when its JSON matches the schema."""
    g = gateway_with_response(
        {
            "choices": [
                {"finish_reason": "length", "message": {"content": answer().model_dump_json()}}
            ]
        }
    )
    try:
        with pytest.raises(GroundingFailure):
            g.explain({})
    finally:
        g.close()


def test_labels_and_opaque_customer_device_ids_never_reach_model():
    """Verify model context excludes labels and private IDs while retaining limitations."""
    transaction = {
        "transaction_id": "TX_0000082299",
        "customer_id": "private-customer",
        "device_id": "private-device",
        "merchant_id": "private-merchant",
        "amount_paise": 5000,
        "transaction_time": "2025-11-01T00:00:00+00:00",
        "payment_channel": "UPI",
        "merchant_category": "food",
        "fraud_label": 1,
        "label_available_at": "later",
        "features": {
            "reason_codes": [],
            "feature_version": "test",
            "feature_as_of": "2025-11-01T00:00:00Z",
        },
    }
    graph = {"snapshot_age_days": 400, "device_peer_ids": ["private-peer"], "device_peer_count": 1}
    captured = {}

    def generate(context):
        """Capture a detached copy of model context and return a valid test answer."""
        captured.update(deepcopy(context))
        return answer()

    s = ExplainService.__new__(ExplainService)
    s.settings = SimpleNamespace(
        llm_model="test-model",
        embedding_model="gemini-embedding-2",
        embedding_dimensions=3072,
        qdrant_collection="test",
        qdrant_dataset_id="snapshot",
    )
    s.store = SimpleNamespace(get=lambda tid: transaction)
    s.graph = SimpleNamespace(get=lambda tx: graph)
    s.retriever = SimpleNamespace(search=lambda query: [CHUNK])
    s.gateway = SimpleNamespace(explain=generate)
    with ThreadPoolExecutor(max_workers=2) as pool:
        s.pool = pool
        response = s.explain(transaction["transaction_id"])
    prompt = json.dumps(captured)
    for excluded in (
        "fraud_label",
        "label_available_at",
        "private-customer",
        "private-device",
        "private-merchant",
        "private-peer",
    ):
        assert excluded not in prompt
    assert response.provenance["labels_in_model_context"] is False
    assert any("stale" in text for text in response.limitations)
