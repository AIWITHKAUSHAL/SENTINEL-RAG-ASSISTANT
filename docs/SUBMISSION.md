# Submission

The code field needs the URL of this **public GitHub repository**. The video field needs your actual **public or unlisted YouTube video** lasting 5–10 minutes, with your face or voice and a live run.

Included evidence:

- FastAPI `POST /explain` and an investigation console.
- Supabase transaction/features, existing Neo4j graph and existing Gemini Embedding 2 Qdrant policy retrieval.
- Risk summary, saved reason codes, advisory action and document/chunk citations.
- Ten saved live validation responses and a balanced 5/5 evaluation manifest.
- Ten questions with known-answer documents; measured hit@5 of 80%.
- One-page README architecture diagram, setup steps and actual output screenshots.
- Offline regression tests and a secret/submission scan.
- A 7–9 minute face/voice recording guide in `docs/VIDEO_SCRIPT.md`.

Before submitting, rotate credentials exposed in chat, update your ignored `.env`, record the video and upload it to YouTube. The repository has no fabricated video link. Never show the `.env` file in the recording.

If publishing manually from a fresh checkout:

```bash
git init
git add .
git commit -m "Build SENTINEL evidence-grounded fraud investigation API"
gh repo create SENTINEL-RAG-ASSISTANT --public --source=. --remote=origin --push
```

Use `python -m scripts.check_submission` before staging; `.env` must be ignored. Do not put database passwords, EURI keys or Qdrant tokens into GitHub settings intended for public display, the README or the video description.
