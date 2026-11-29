"""Query the unchanged task 4 Gemini Embedding 2 vector space."""

import hashlib
import math

from qdrant_client import QdrantClient, models

from app.models import DependencyFailure


class PolicyRetriever:
    def __init__(self, settings, gateway):
        """Configure the Qdrant client and gateway used to embed search queries."""
        self.settings = settings
        self.gateway = gateway
        self.client = QdrantClient(
            url=settings.qdrant_url,
            api_key=settings.qdrant_api_key.get_secret_value(),
            timeout=30,
            check_compatibility=False,
        )

    def search(self, query, limit=5):
        """Return matching policy chunks after validating vector space and provenance.

        Raise DependencyFailure if retrieval fails or evidence integrity is invalid.
        """
        # Task 4 embedded raw document text without instruction prefixes.
        # Keep that exact embedding recipe for queries into this existing collection.
        vector = self.gateway.embed([query])[0]
        s = self.settings
        conditions = {
            "dataset_id": s.qdrant_dataset_id,
            "embedding_model": s.embedding_model,
            "document_type": "playbooks",
        }
        try:
            info = self.client.get_collection(s.qdrant_collection)
            params = info.config.params.vectors
            if (
                not isinstance(params, models.VectorParams)
                or params.size != s.embedding_dimensions
                or params.distance != models.Distance.COSINE
            ):
                raise ValueError("Collection vector space mismatch")
            response = self.client.query_points(
                collection_name=s.qdrant_collection,
                query=vector,
                query_filter=models.Filter(
                    must=[
                        models.FieldCondition(key=k, match=models.MatchValue(value=v))
                        for k, v in conditions.items()
                    ]
                ),
                limit=limit,
                with_payload=True,
                with_vectors=False,
            )
            chunks = []
            for p in response.points:
                payload = p.payload
                if not payload or any(payload.get(k) != v for k, v in conditions.items()):
                    raise ValueError("Payload provenance mismatch")
                if payload.get("embedding_dimensions") != s.embedding_dimensions:
                    raise ValueError("Payload dimensions mismatch")
                text = payload["text"]
                if hashlib.sha256(text.encode()).hexdigest() != payload["content_sha256"]:
                    raise ValueError("Chunk content hash mismatch")
                if not math.isfinite(p.score):
                    raise ValueError("Invalid similarity score")
                chunks.append(
                    {
                        "document_id": payload["source_document"],
                        "chunk_id": str(p.id),
                        "chunk_number": payload["chunk_number"],
                        "title": payload["title"],
                        "document_type": payload["document_type"],
                        "is_synthetic": payload["is_synthetic"],
                        "retrieval_score": round(p.score, 6),
                        "text": text,
                    }
                )
            if not chunks:
                raise ValueError("No policy evidence")
            return chunks
        except Exception:
            raise DependencyFailure("qdrant") from None

    def close(self):
        """Release the Qdrant client's connections."""
        self.client.close()
