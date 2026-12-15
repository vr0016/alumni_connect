"""Retrieval benchmark for the RAG chatbot. Run: python eval_rag.py  (needs seeded data: python seed.py)

Measures whether the right alumni/events appear in the top results (hit@3, MRR) and whether
off-topic questions are correctly rejected (so the LLM is never called with irrelevant context).
The labelled set is small and written against the fictional seed data: replace it with real
questions from your users before quoting numbers."""
import os

import db
import rag

L = lambda d: d["text"].lower()
QUERIES = [
    ("who works in healthcare AI?", lambda d: "philips" in L(d)),
    ("ML engineers in Bangalore", lambda d: d["type"] == "alumni" and "bangalore" in L(d) and any(w in L(d) for w in ("machine learning", "ml engineer", "applied scientist", "deep learning"))),
    ("who can help with higher studies abroad?", lambda d: "university of texas" in L(d) or "ms in the us" in L(d)),
    ("kubernetes and devops", lambda d: d["type"] == "alumni" and "kubernetes" in L(d)),
    ("embedded systems firmware", lambda d: "embedded" in L(d)),
    ("product manager at a fintech", lambda d: "product manager" in L(d)),
    ("full stack react developer", lambda d: "full stack" in L(d)),
    ("computer vision engineer", lambda d: d["type"] == "alumni" and "computer vision" in L(d)),
    ("data analyst with power bi", lambda d: "power bi" in L(d)),
    ("someone at Amazon", lambda d: d["type"] == "alumni" and "amazon" in L(d)),
    ("backend java microservices", lambda d: d["type"] == "alumni" and "microservices" in L(d) and "java" in L(d)),
    ("any webinar on interview preparation?", lambda d: d["type"] == "event" and "interview" in L(d)),
    ("upcoming session about MS in the US", lambda d: d["type"] == "event" and "ms in the us" in L(d)),
    ("alumni who started their own company", lambda d: "co-founder" in L(d)),
    ("cloud engineer with azure", lambda d: "cloud engineer" in L(d) or ("azure" in L(d) and d["type"] == "alumni")),
    ("NLP and LLM work", lambda d: d["type"] == "alumni" and ("nlp" in L(d) or "llm" in L(d))),
]
OFF_TOPIC = ["best pizza recipe with extra cheese", "weather in Paris tomorrow", "how do I learn to play the guitar", "who won the cricket world cup"]

conn = db.connect()
alumni = conn.execute("SELECT u.id, u.name, p.* FROM users u JOIN profiles p ON p.user_id=u.id WHERE u.role='alumni' AND u.verified=1").fetchall()
now = db.local_now().strftime("%Y-%m-%dT%H:%M")
events = conn.execute("SELECT e.*, u.name AS host FROM events e JOIN users u ON u.id=e.host_id WHERE e.starts_at>=?", (now,)).fetchall()
docs = rag.build_corpus(alumni, events)

hit3, mrr, p3 = 0, 0.0, 0.0
for q, rel in QUERIES:
    hits, mode = rag.retrieve(q, docs, 5)
    ranks = [i for i, h in enumerate(hits, 1) if rel(h)]
    hit3 += bool(ranks and ranks[0] <= 3)
    mrr += 1 / ranks[0] if ranks else 0
    p3 += sum(1 for h in hits[:3] if rel(h)) / 3
    print(f"{'ok  ' if ranks and ranks[0] <= 3 else 'MISS'} {q!r:48} first relevant rank: {ranks[0] if ranks else '-'}")
n = len(QUERIES)
rejected = sum(1 for q in OFF_TOPIC if not rag.retrieve(q, docs, 5)[0])
print(f"\nretrieval mode: {mode} | corpus: {len(docs)} documents ({len(alumni)} alumni, {len(events)} events)")
print(f"hit@3 = {hit3}/{n} ({100 * hit3 / n:.0f}%) | MRR = {mrr / n:.2f} | precision@3 = {p3 / n:.2f}")
print(f"off-topic questions rejected without calling the LLM: {rejected}/{len(OFF_TOPIC)}")
