# 7–9 minute live recording guide

Record your own voice or face throughout. Open the local investigation console, your editor and a terminal. Keep `.env` closed. Upload the finished recording to YouTube as public or unlisted.

| Time | Show | Explain in your own words |
|---|---|---|
| 0:00–0:50 | Investigation console | “An investigator has a transaction ID and needs the observed risks, the context and the policy evidence. This API joins three different kinds of evidence and returns a checked JSON explanation.” Explain that the data is synthetic and actions are advisory. |
| 0:50–1:50 | README architecture diagram | Supabase stores transactions/features because those are typed relational records. Neo4j stores customers/devices/merchants and timed relationships for neighbourhood traversal. Qdrant stores policy vectors and document/chunk metadata for semantic retrieval. EURI provides Gemini Embedding 2 and the explanation LLM. |
| 1:50–2:40 | `app/main.py`, `app/store.py` | Show `POST /explain`, the request schema and the read-only parameterized SQL. `features` joins by transaction ID. Labels are absent from this query. Feature timestamp must match authorisation. |
| 2:40–3:30 | `app/cypher/neighbourhood.cypher`, `app/retrieval.py` | Relationships must precede authorisation. Point out the partial, stale task 2 graph. Query embeddings must match task 4's model and dimensions; Qdrant filters playbooks, corpus snapshot and embedding model. |
| 3:30–4:25 | `app/service.py`, `app/gateway.py` | Show the minimal LLM context, explicit INR/IST values and the prompt. Explain why labels/future outcomes are excluded. Show reason-code matching and document/chunk/quote validation. A rejected response can be regenerated once; repeated failure becomes `502`. |
| 4:25–5:45 | Terminal and console | Run the curl command below. Show the risk summary, reason codes, action and citation. In the console press **Explain live**, then expand the full source passage. Say the similarity score is a retrieval score, not a fraud probability. Switch to a genuine-labelled saved case and explain why risk flags can still fire. |
| 5:45–6:40 | `evaluation/transactions.json`, `outputs/transaction_evaluation.json` | Show all 10 real validation IDs: five fraud, five genuine. Labels select and annotate the evaluation cases but never enter the prompt. Show a saved raw JSON response. This demonstrates explanations, not classifier accuracy. |
| 6:40–7:35 | `evaluation/questions.json`, `outputs/retrieval_evaluation.json` | Show a question, its known-answer document and acceptable equivalent template variants. Explain the hit@5 denominator and top-five chunks. Report 8/10, 80%, and show the two misses without concealing them. |
| 7:35–8:30 | Tests and README | Run the offline test suite, explain exact-citation checks versus semantic truth, then show setup and limitations. End with the public repository URL and the fact that no credentials are committed. |

```bash
source .venv/bin/activate
python -m uvicorn app.main:app --host 127.0.0.1 --port 8080
```

In a second terminal:

```bash
curl -sS http://127.0.0.1:8080/explain \
  -H 'Content-Type: application/json' \
  -d '{"transaction_id":"TX_0000082299"}' | python -m json.tool
python -m pytest -q
```

If you set `API_TOKEN`, include your bearer header but hide the token from the recording. The evaluations can take several minutes and incur provider usage. For a short video, show the saved full evaluation artifacts and run one fresh explanation live. Do not present saved replay as a fresh live call.
