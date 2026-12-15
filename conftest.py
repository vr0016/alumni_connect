import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
for k in ("ANTHROPIC_API_KEY", "LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL", "USE_EMBEDDINGS", "COOKIE_SECURE"):
    os.environ.pop(k, None)
if not os.environ.get("DATABASE_URL"):
    os.environ["DATABASE"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ.update(ADMIN_PASSWORD="adminpass123", SECRET_KEY="test-secret", SEED_DEMO="1")

import db  # noqa: E402

if db.IS_PG:
    # The tests wipe this app's tables first. Never allow that on a remote (production) database.
    if not any(h in db.DATABASE_URL for h in ("@localhost", "@127.0.0.1")) and os.environ.get("ALLOW_DESTRUCTIVE_TESTS") != "1":
        raise SystemExit("Refusing to run tests against a non-local DATABASE_URL (they delete all data). Use a local test database.")
    import psycopg
    with psycopg.connect(db.DATABASE_URL, autocommit=True) as c:
        c.execute("DROP TABLE IF EXISTS mentorship_feedback, mentorship_sessions, mentorship_goals, mentorships, event_rsvps, events, messages, connections, profiles, users CASCADE")
subprocess.run([sys.executable, os.path.join(ROOT, "seed.py")], check=True, env=os.environ.copy(), cwd=ROOT)
