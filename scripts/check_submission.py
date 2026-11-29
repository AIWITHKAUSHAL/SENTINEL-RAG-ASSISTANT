"""Check required artifacts and scan publishable text files for credentials."""

import json
import re
import subprocess
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlparse

from app.models import ExplainResponse

ROOT = Path(__file__).resolve().parent.parent


def check():
    """Assert credential hygiene, saved evidence integrity, and required artifact presence."""
    paths = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT, text=True
    ).splitlines()
    assert ".env" not in paths, "A real .env file must never be tracked"
    subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=ROOT, check=True)
    secrets = []
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            key, _, value = line.partition("=")
            value = value.strip().strip("'\"")
            if (
                key in {"EURI_API_KEY", "QDRANT_API_KEY", "NEO4J_PASSWORD", "API_TOKEN"}
                and len(value) >= 12
            ):
                secrets.append(value)
            if key in {"DATABASE_URL", "MONGODB_URI"}:
                password = urlparse(value).password
                if password:
                    secrets.extend([password, unquote(password)])
    patterns = [
        r"euri-[0-9a-f]{32,}",
        r"gh[pousr]_[A-Za-z0-9]{25,}",
        r"eyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}",
    ]
    failures = []
    for relative in paths:
        path = ROOT / relative
        if not path.is_file():
            continue
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            continue
        if any(re.search(pattern, text) for pattern in patterns) or any(
            secret in text for secret in secrets
        ):
            failures.append(relative)
    assert not failures, f"Possible credentials found in publishable files: {failures}"
    manifest = json.loads((ROOT / "evaluation/transactions.json").read_text())
    assert len(manifest["cases"]) == 10
    assert Counter(int(c["fraud_label"]) for c in manifest["cases"]) == {0: 5, 1: 5}
    for case in manifest["cases"]:
        assert case["split"] == "validation"
        response = ExplainResponse.model_validate_json(
            (ROOT / f"outputs/explanations/{case['transaction_id']}.json").read_text()
        )
        assert response.transaction_id == case["transaction_id"]
        assert response.context["transaction"]["split"] == "validation"
        assert response.reason_codes == response.context["transaction"]["features"]["reason_codes"]
        assert "fraud_label" not in response.context["transaction"]
        assert response.provenance["labels_in_model_context"] is False
        assert response.provenance["mode"] == "live"
        assert response.provenance["embedding_model"] == "gemini-embedding-2"
        for source in response.cited_sources:
            assert source.chunk_id in response.provenance["retrieved_chunk_ids"]
            assert source.quote in source.text
    gold = json.loads((ROOT / "evaluation/questions.json").read_text())
    report = json.loads((ROOT / "outputs/retrieval_evaluation.json").read_text())
    assert len(gold["questions"]) == report["questions"] == len(report["results"]) == 10
    assert not any("error" in row for row in report["results"])
    hits = 0
    for expected, row in zip(gold["questions"], report["results"], strict=True):
        assert row["question"] == expected["question"]
        assert row["relevant_document_ids"] == expected["relevant_document_ids"]
        assert len(row["retrieved"]) <= 5
        hit = bool(set(row["relevant_document_ids"]) & {p["document_id"] for p in row["retrieved"]})
        assert row["hit_at_5"] == hit
        hits += hit
    assert report["hits"] == hits and report["hit_at_5"] == hits / 10
    for relative in (
        "README.md",
        ".env.example",
        "docs/architecture.svg",
        "docs/VIDEO_SCRIPT.md",
        "docs/screenshots/investigation.png",
        "docs/screenshots/api-reference.png",
        "docs/screenshots/source-evidence.png",
        "docs/screenshots/mobile.png",
    ):
        assert (ROOT / relative).is_file(), f"Missing required artifact: {relative}"
    print(f"PASS: {len(paths)} publishable paths scanned; no credentials found.")
    print(f"PASS: 10 live validation responses (5/5), exact citations, retrieval hit@5={hits}/10.")


if __name__ == "__main__":
    check()
