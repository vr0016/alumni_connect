# Alumni Connect

Student-alumni networking platform for MGIT: verified alumni directory, AI search and mentor matching, a RAG chatbot, resume-to-alumni skill-gap analysis, events and webinars, and mentorship tracking.

## Architecture
```
Browser --> Flask (gunicorn) --> PostgreSQL (Neon)         SQLite when DATABASE_URL is unset
                |
                +--> ai.py   TF-IDF search, mentor scoring, resume gap analysis, intro drafts
                +--> rag.py  corpus -> hybrid retrieval -> relevance gate -> grounded LLM answer -> citation check
                +--> LLM     Claude, or any OpenAI-compatible API; optional (extractive fallback)
```

## RAG chatbot (rag.py)
1. **Corpus:** verified alumni profiles and upcoming events, rebuilt on every question so it is never stale.
2. **History-aware query:** short follow-ups ("and in Hyderabad?") are searched with the previous question.
3. **Hybrid retrieval:** TF-IDF always; embeddings too if `USE_EMBEDDINGS=1`, fused with reciprocal rank fusion.
4. **Relevance gate:** if nothing is relevant the LLM is not called, which saves quota and avoids made-up answers.
5. **Grounded generation:** the LLM sees only numbered context items, must cite `[n]`, and is told to treat profile text as data (prompt-injection defence).
6. **Citation check:** citations pointing to nothing are removed; answers without citations are flagged in the UI.
7. **Fallback:** without an LLM key it lists the matching profiles (extractive mode).
8. **Abuse limits:** 500-character questions, 12 questions per minute per user.

`python eval_rag.py` measures retrieval on the seed data (hit@3, MRR, off-topic rejection). The labelled set is small and fictional, so build your own from real questions before quoting numbers.

## Reporting and Power BI (for admins / the placement cell)
Anonymous CSV exports on the Admin page, `export_csv.py`, optional read-only views in `reporting_views.sql`, ad hoc SQL in `analysis.sql`, and an Insights page that embeds a published Power BI report via `POWERBI_EMBED_URL`. Guide with relationships, DAX measures and page layouts: `POWERBI.md`.

## Run locally
```
pip install -r requirements.txt
python seed.py          # demo data; prints the admin login
python app.py           # http://127.0.0.1:5000
```
Tests (SQLite, or PostgreSQL with `DATABASE_URL` set): `pip install -r requirements-dev.txt && python -m pytest`

## Configuration
See `.env.example`. Key variables: `DATABASE_URL`, `SECRET_KEY`, `COOKIE_SECURE`, `ADMIN_PASSWORD`, `SEED_DEMO`, `ANTHROPIC_API_KEY` or `LLM_BASE_URL` + `LLM_API_KEY` + `LLM_MODEL`, `USE_EMBEDDINGS`.

## Deploy
Neon (free PostgreSQL) + Render (free web service). Steps in `DEPLOY.md`. `render.yaml` and `Dockerfile` are included.
