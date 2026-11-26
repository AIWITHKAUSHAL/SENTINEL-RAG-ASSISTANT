# SENTINEL · Fraud investigation assistant

Given a transaction ID, explain the observed risk and cite the internal teaching policy. FastAPI joins **Supabase transactions and features**, reads the **Neo4j customer/device neighbourhood**, retrieves **Qdrant policy chunks using Gemini Embedding 2**, and asks **Gemini 2.5 Flash through EURI** for a structured explanation.

![Actual investigation output](docs/screenshots/investigation.png)

The included data and policies are synthetic class exercises. Actions are recommendations for an investigator; this service does not approve, block or settle payments.

## Run locally

Requires Python 3.12+ and the populated databases from the earlier SENTINEL tasks. Run commands from the repository root.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp .env.example .env
# Fill in your own credentials in .env.
python -m uvicorn app.main:app --host 127.0.0.1 --port 8080
```

Open **http://127.0.0.1:8080** for the investigation console or **http://127.0.0.1:8080/docs** for interactive API documentation. The console first replays a saved live evaluation response; **Explain live** makes a fresh request to every service. Labels shown in the saved-case selector are evaluation annotations, never model inputs.

For the exact package versions used in the saved evaluations, install `requirements.lock.txt` followed by `python -m pip install --no-deps -e .`. The lock includes the offline test tools; the normal `requirements-dev.txt` installation uses compatible version ranges.

```bash
curl -sS http://127.0.0.1:8080/explain \
  -H 'Content-Type: application/json' \
  -d '{"transaction_id":"TX_0000082299"}'
```

Set `API_TOKEN` to require `Authorization: Bearer YOUR_TOKEN` for explanation and saved-evidence routes. The console prompts for this token and retains it in the browser session. `/health` is a liveness check and explicitly does not assert database readiness. Keep `.env` private; `.env.example` contains placeholders only. Rotate credentials shared in chat before publishing or exposing the application.

## Architecture — one page

![One-page architecture: databases, contents, rationale and flow](docs/architecture.svg)

| Store | What it stores / reads | Why this database |
|---|---|---|
| Supabase / PostgreSQL | `transactions`, `features`; `labels` only in the evaluation script | Typed monetary/event records, indexed ID lookup and relational joins |
| Neo4j | Task 2 `Customer`, `Device`, `Merchant` nodes; timed `PAID` and `USED_DEVICE` edges | Traverse shared devices and related customers without denormalizing relationships |
| Qdrant | Task 4 policy chunks, 3,072-dimensional Gemini Embedding 2 vectors, document/chunk identity and text hashes | Semantic top-5 cosine retrieval with source metadata and corpus/model filtering |
| Repository `outputs/` | Ten raw API responses and ranked retrieval results | Inspectable, reproducible submission evidence; no credentials |

Request flow: validate ID → transaction/features lookup → parallel graph and policy reads → minimal LLM context → schema/reason/citation checks → JSON. Cloud reads are parameterized and the SQL connection is read-only. No database is written by the API or evaluations.

## Existing task setup

Fill every required variable from `.env.example`. EURI supplies both chat completions and embeddings; a separate Google key is not required.

- **Tasks 1 and 3:** `public.transactions` and `public.features` join on `transaction_id`. Features include `feature_as_of`, `reason_codes`, `feature_version`, device/city flags, amount ratio, recent failures and velocity. `feature_as_of` must equal the authorisation timestamp. The API explains the saved codes; it does not silently replace the upstream rules.
- **Task 2:** set `NEO4J_PROJECT=sentinel_fraud_graph`, with `Customer.id`, `Device.id`, `Merchant.id`, and relationship fields `project`, `time`, `transaction_id`. The included query is in [app/cypher/neighbourhood.cypher](app/cypher/neighbourhood.cypher). Use a Neo4j version supporting `CALL () { ... }` (5.23+). All returned relationships strictly precede the requested transaction. Graph fraud-label properties are never read.
- **Task 4:** collection `sentinel_gemini_embedding_2`, corpus snapshot `14fd93076070d158aabac46e`, 3,072 dimensions, cosine distance. The verified collection contains 480 chunks from 240 documents; this API filters to 120 chunks from 60 `playbooks`. Payload must include `source_document`, `chunk_number`, `text`, `title`, `document_type`, `is_synthetic`, `content_sha256`, `dataset_id`, `embedding_model` and `embedding_dimensions`.
- [data/policy_playbooks.jsonl](data/policy_playbooks.jsonl) preserves the original 60 task 4 source playbooks for source/gold auditing. It does not re-create the other tasks' databases. Use the task 4 ingestion project if you need to rebuild that existing collection.

The query embedding recipe matches task 4: raw query text, `gemini-embedding-2`, 3,072 dimensions. The model name, vector size, finite values, collection distance and chunk content hashes are checked. Do not swap embedding models or add document/query prefixes to just one side of an existing index. [Google's embedding documentation](https://ai.google.dev/gemini-api/docs/embeddings) describes task instructions for a newly built index; this implementation preserves the earlier task's recipe.

```bash
python -m scripts.probe
```

This read-only diagnostic reports source schemas, split counts, graph coverage, collection configuration and a minimal embedding request. Credentials are not printed.

If `/explain` returns `503` with Neo4j's `Unable to retrieve routing information`, run this diagnostic to check cloud connectivity. For `neo4j+s://` and `bolt+s://` connections, the graph driver loads both the operating system's trusted certificates and the `certifi` CA bundle, retaining certificate and hostname verification. This addresses Python installations with incomplete system CA trust. After updating the app, restart Uvicorn so it creates a new driver. If connectivity still fails, check that the Aura instance is running and its configured hostname, credentials and database name match the instance's connection details.

## API response and evidence checks

The response contains `transaction_id`, `risk_summary`, `reason_codes`, `reasons` with observed feature values, `recommended_action`, `action_rationale`, `cited_sources`, evidence `context`, `provenance` and `limitations`. Each cited source includes its document ID, Qdrant point/chunk ID, chunk number, title, exact quote, source text and similarity score. See the [complete saved response](outputs/explanations/TX_0000082299.json).

Recommended actions are `allow`, `request_verification` or `manual_review`. There is no calibrated fraud probability, so the prompt does not apply the teaching documents' probability thresholds. The LLM cannot add, remove or reorder saved reason codes. Every cited `(document_id, chunk_id)` must occur in the retrieved results, and every quoted passage must be an exact substring of that chunk. A failed check gets at most one fresh generation attempt with the same evidence; a second failure returns `502`. These checks establish source identity and exact quotation, not semantic entailment of every generated claim. Investigator review remains necessary.

The prompt contains INR amounts, explicit IST timestamps, authorisation-time features, graph aggregates and retrieved policy passages. It excludes labels, label availability, ground-truth scenarios, future payment outcomes, audit decisions and opaque customer/device/merchant IDs. Merchant text and retrieved passages are treated as untrusted evidence. The API returns `404` for an unknown ID, `422` for invalid input, `401` when configured authentication fails, and `503` for a required dependency or feature-contract failure. It does not substitute a mock explanation when cloud access fails.

## Ten validation transactions

```bash
python -m scripts.evaluate transactions
# Optional recovery: retain existing successful live responses and retry only errors.
python -m scripts.evaluate transactions --retry-failed
```

The script selects the first five transaction IDs per label from the **live validation split**, with a saved feature row, and invokes the actual FastAPI `/explain` route through `TestClient`. All database and model calls are live. Ground-truth labels are read separately for sampling and reporting, never passed into the explanation service. This is retrospective evaluation; labels mature 60 days after authorisation.

The 10-case manifest is [evaluation/transactions.json](evaluation/transactions.json); each full response is in [outputs/explanations](outputs/explanations), with HTTP status, action, reason codes and citation counts in [outputs/transaction_evaluation.json](outputs/transaction_evaluation.json). The saved run successfully explained **10/10 transactions: 5 fraud-labelled and 5 genuine-labelled**. Actions are not fraud predictions; no classifier accuracy is inferred from this balanced sample.

## Ten known-answer retrieval questions

```bash
python -m scripts.evaluate retrieval
# Both evaluations:
python -m scripts.evaluate all
```

**Measured document hit@5: 8/10 = 80%.** [evaluation/questions.json](evaluation/questions.json) fixes ten questions, a known-answer anchor document, answer evidence and all acceptable document IDs before retrieval. Multiple templated playbooks contain the same answer, so those equivalent documents are predeclared relevant. This is a small teaching benchmark, not a broad estimate of production retrieval quality.

`hit@5 = questions with at least one predeclared relevant document in the top five retrieved chunks / 10`.

The benchmark uses the same playbook/corpus/model filters as `/explain`. It does not inject gold IDs into queries or filters. Five refers to chunks; documents are not deduplicated. Errors count as misses and make the script exit unsuccessfully. Full rankings, scores and source text are preserved in [outputs/retrieval_evaluation.json](outputs/retrieval_evaluation.json).

| Question topic | Hit@5 |
|---|---|
| Device change | Yes |
| Payment bursts | Yes |
| Risk explanations | No |
| Label maturity | Yes |
| Location change | Yes |
| Shared devices | Yes |
| Threshold changes | Yes |
| Holdout protection | No |
| Payment retries | Yes |
| Prompt injection | Yes |

The two misses remain in the report. Near-duplicate templates can crowd out a more relevant topic; document diversification or a reranker would be reasonable follow-up experiments, evaluated with a new held-out question set.

## Verification and screenshots

```bash
python -m pytest -q
ruff check app scripts tests
node --check app/static/app.js
python -m scripts.check_submission
```

Tests cover invalid requests, optional authentication, missing IDs, explicit dependency errors, invalid model output, changed reason codes, fabricated/duplicate citations, quote mismatch, embedding model/dimension/index mismatch and label/identifier exclusion from LLM context. The unit suite runs without credentials or cloud access.

![Source passage inspection](docs/screenshots/source-evidence.png)

See also [API reference screenshot](docs/screenshots/api-reference.png), [mobile output](docs/screenshots/mobile.png) and [browser checks](docs/browser-check.json). To recapture with the local server running:

```bash
python -m pip install playwright
python -m playwright install chromium
python -m scripts.capture_screenshots
```

## Limits and submission

The task 2 graph holds 5,000 early payments, ending in November 2024. For these November 2025 validation transactions it is roughly a year stale. The API returns genuine prior relationships from that sample and reports the stale/partial coverage. Zero shared-device peers is not evidence of safety. A production system would need a current graph with coverage guarantees. The task 4 playbooks are fictional training material, not official RBI/NPCI circulars or legal requirements.

The service has bounded driver/network timeouts and limited retries. It is a teaching API; it has no durable queue, production admission control or availability SLO. Explanations are advisory and need human review.

For the 5–10 minute face-or-voice video, use the [recording walkthrough](docs/VIDEO_SCRIPT.md). Record your own narration and live run, upload it as public or unlisted on YouTube, then paste the real repository link and video link into the submission fields. [docs/SUBMISSION.md](docs/SUBMISSION.md) lists the exact deliverables and commands. No recording or YouTube upload is fabricated by this repository.
