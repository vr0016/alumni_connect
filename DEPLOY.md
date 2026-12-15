# Deploying (Neon + Render, free tiers)

1. **Database:** create a free project at neon.com, copy the connection string (starts with `postgresql://`).
2. **Code:** upload this folder to a new GitHub repository (web upload works; do not upload `venv`, `portal.db` or `.env`).
3. **Web service:** on render.com choose New > Blueprint (uses `render.yaml`) or New > Web Service with
   Build `pip install -r requirements-prod.txt`, Start `python seed.py --if-empty && gunicorn app:app --workers 2 --timeout 60`.
4. **Environment:** `DATABASE_URL` (Neon string), `SECRET_KEY` (random), `COOKIE_SECURE=1`, `ADMIN_PASSWORD` (strong),
   `SEED_DEMO=1` for demo data or `0` for a clean start, and optionally `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` (or `ANTHROPIC_API_KEY`).
5. Open the Render URL. The first request after 15 minutes idle takes about a minute (free tier spin-up).

Notes: free web services lose local files on restart, which is why data lives in PostgreSQL. Render's own free Postgres expires after 30 days, so Neon is used instead.
Check current limits on both sites before relying on them.
