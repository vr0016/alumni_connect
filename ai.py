"""AI helpers. Everything works offline (TF-IDF + rules, pure Python). Optional: an LLM key for drafting and
chat answers, and USE_EMBEDDINGS=1 for dense (embedding) retrieval."""
import json
import os
import re
import urllib.request
import math
from collections import Counter

CONCEPTS = {
    "ml": "machine learning artificial intelligence data science", "ai": "artificial intelligence machine learning deep learning",
    "dl": "deep learning neural networks", "nlp": "natural language processing text language models llm",
    "llm": "large language models nlp generative ai", "backend": "server api databases microservices",
    "frontend": "react javascript ui web", "fullstack": "full stack frontend backend web",
    "swe": "software engineer developer", "sde": "software development engineer developer",
    "devops": "cloud docker kubernetes ci cd aws", "cloud": "aws azure gcp devops",
    "data": "analytics sql data science", "cyber": "security infosec", "pm": "product manager product management",
    "mba": "management product consulting", "ms": "masters higher studies abroad university",
    "gate": "higher studies mtech exam", "hyd": "hyderabad", "blr": "bangalore bengaluru",
    "startup": "founder early stage product", "preparation": "prep practice mock", "research": "phd publications higher studies",
}

SKILLS = [
    "python", "java", "c++", "c", "javascript", "typescript", "go", "rust", "sql", "react", "node", "flask", "django",
    "fastapi", "spring boot", "html", "css", "docker", "kubernetes", "aws", "azure", "gcp", "linux", "git", "ci/cd",
    "machine learning", "deep learning", "nlp", "computer vision", "pytorch", "tensorflow", "scikit-learn", "pandas",
    "numpy", "data structures", "algorithms", "system design", "dbms", "operating systems", "computer networks",
    "microservices", "rest api", "mongodb", "postgresql", "mysql", "redis", "kafka", "spark", "tableau", "power bi",
    "excel", "statistics", "data analysis", "llm", "langchain", "opencv", "android", "kotlin", "flutter", "figma",
    "product management", "agile", "testing", "selenium", "cybersecurity", "embedded systems", "iot", "blockchain",
]
ALIASES = {"js": "javascript", "ts": "typescript", "ml": "machine learning", "dl": "deep learning", "k8s": "kubernetes",
           "dsa": "data structures", "node.js": "node", "reactjs": "react", "postgres": "postgresql", "cv": "computer vision"}


def expand(q):
    toks = re.findall(r"[a-z0-9+#.]+", q.lower())
    return f"{q} {q} " + " ".join(CONCEPTS[t] for t in toks if t in CONCEPTS)


_emb = None
_cache = {}


def _norm(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def embed(texts):
    """Normalised embedding vectors, or None when embeddings are off or unavailable.
    Enable with USE_EMBEDDINGS=1 and `pip install fastembed` (light) or sentence-transformers."""
    global _emb
    if os.environ.get("USE_EMBEDDINGS") != "1":
        return None
    try:
        if _emb is None:
            name = os.environ.get("EMBED_MODEL")
            try:
                from fastembed import TextEmbedding
                _emb = ("fe", TextEmbedding(name or "BAAI/bge-small-en-v1.5"))
            except ImportError:
                from sentence_transformers import SentenceTransformer
                _emb = ("st", SentenceTransformer(name or "all-MiniLM-L6-v2"))
        kind, model = _emb
        if len(_cache) > 5000:
            _cache.clear()
        missing = [t for t in dict.fromkeys(texts) if t not in _cache]
        if missing:
            vecs = list(model.embed(missing)) if kind == "fe" else model.encode(missing)
            for t, v in zip(missing, vecs):
                _cache[t] = _norm([float(x) for x in v])
        return [_cache[t] for t in texts]
    except Exception:
        return None


STOP = set("a an the and or of in at to for with on by from is are be as it this that who what which me my i you your we our can do does about any anyone someone how learn help helps looking want need find good best people person guide tell show know get please".split())


def _stem(w):
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def _feats(text):
    t = [_stem(w.strip(".")) for w in re.findall(r"[a-z0-9+#.]+", text.lower())]
    t = [w for w in t if len(w) > 1 and w not in STOP]
    return t + [a + " " + b for a, b in zip(t, t[1:])]


def lexical_sims(query, docs):
    """TF-IDF cosine similarity in plain Python (no scikit-learn or numpy needed)."""
    if not docs:
        return []
    q = expand(query)
    counts = [Counter(_feats(x)) for x in docs]
    qc = Counter(_feats(q))
    df, n = Counter(), len(docs) + 1
    for c in counts + [qc]:
        df.update(c.keys())

    def vec(c):
        v = {t: (1 + math.log(f)) * (math.log((1 + n) / (1 + df[t])) + 1) for t, f in c.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    qv = vec(Counter({t: f for t, f in qc.items() if df[t] > 1}))  # ignore query terms that appear in no document
    return [sum(w * dv.get(t, 0.0) for t, w in qv.items()) for dv in map(vec, counts)]


def dense_sims(query, docs):
    """Cosine similarity from embeddings, or None if embeddings are not enabled."""
    if not docs:
        return []
    d = embed([expand(query)] + docs)
    if d is None:
        return None
    return [sum(x * y for x, y in zip(d[0], v)) for v in d[1:]]


def similarities(query, docs):
    d = dense_sims(query, docs)
    return d if d is not None else lexical_sims(query, docs)


def doc_for(p):
    return (f"{p['name']}. {p['job_title']} at {p['company']}. {p['branch']} batch {p['batch']}. "
            f"Skills: {p['skills']}. Interests: {p['interests']}. Location: {p['location']}. {p['bio']}")


def csv_set(s):
    return {x.strip().lower() for x in (s or "").split(",") if x.strip()}


def _why(query, doc):
    qt = set(re.findall(r"[a-z0-9+#.]{2,}", expand(query).lower()))
    dt = set(re.findall(r"[a-z0-9+#.]{2,}", doc.lower()))
    stop = {"the", "and", "for", "with", "who", "are", "work", "working", "alumni", "from", "that"}
    return sorted((qt & dt) - stop)[:4]


def search(query, people, limit=30):
    docs = [doc_for(p) for p in people]
    out = []
    for p, s, d in zip(people, similarities(query, docs), docs):
        if s > (0.3 if os.environ.get("USE_EMBEDDINGS") == "1" else 0.04):
            out.append({"p": p, "score": round(s * 100), "why": _why(query, d)})
    return sorted(out, key=lambda x: -x["score"])[:limit]


def recommend_mentors(student, alumni, limit=5):
    my_skills = csv_set(student["skills"]) | csv_set(student["interests"])
    q = f"{student['target_role']} {student['skills']} {student['interests']} {student['branch']}"
    sims = similarities(q, [doc_for(a) for a in alumni])
    top = max(sims) if sims and max(sims) > 0 else 1
    res = []
    for a, s in zip(alumni, sims):
        a_sk = csv_set(a["skills"])
        shared = sorted(my_skills & a_sk)
        overlap = len(shared) / max(len(my_skills), 1)
        same_branch = bool(student["branch"]) and student["branch"] == a["branch"]
        target_hit = bool(student["target_company"]) and student["target_company"].lower() in a["company"].lower()
        role_hit = bool(student["target_role"]) and any(w in a["job_title"].lower() for w in student["target_role"].lower().split() if len(w) > 3)
        score = 0.5 * (s / top) + 0.3 * min(overlap * 2, 1) + 0.1 * same_branch + 0.1 * (target_hit or role_hit)
        why = []
        if target_hit: why.append(f"works at your target company, {a['company']}")
        if role_hit: why.append(f"is a {a['job_title']}, close to your target role")
        if shared: why.append("shares " + ", ".join(shared[:3]))
        if same_branch: why.append(f"same branch ({a['branch']})")
        res.append({"p": a, "score": round(score * 100), "why": why or ["profile similarity"]})
    return sorted(res, key=lambda x: -x["score"])[:limit]


def extract_skills(text):
    t = " " + re.sub(r"[^a-z0-9+#./ ]", " ", text.lower()) + " "
    found = {s for s in SKILLS if re.search(r"(?<![a-z0-9+#])" + re.escape(s) + r"(?![a-z0-9+#])", t)}
    found |= {v for k, v in ALIASES.items() if re.search(r"(?<![a-z0-9+#])" + re.escape(k) + r"(?![a-z0-9+#])", t)}
    return found


def resume_gap(resume_text, company, role, alumni):
    comp, pool, label = (company or "").lower().strip(), [], ""
    if comp:
        pool = [a for a in alumni if comp in a["company"].lower()]
        label = f"alumni at {company}"
    if len(pool) < 2 and role:
        words = [w for w in role.lower().split() if len(w) > 2]
        extra = [a for a in alumni if a not in pool and any(w in a["job_title"].lower() for w in words)]
        pool += extra
        label = f"alumni at {company} and in similar roles" if comp and pool else f"alumni working as {role}"
    if not pool:
        pool, label = list(alumni), "all alumni"
    counts = Counter(s for a in pool for s in csv_set(a["skills"]))
    top = counts.most_common(12)
    mine = extract_skills(resume_text)
    matched = [(s, c) for s, c in top if s in mine]
    gaps = [(s, c) for s, c in top if s not in mine]
    sims = similarities(resume_text, [doc_for(a) for a in pool])
    contacts = [a for a, _ in sorted(zip(pool, sims), key=lambda x: -x[1])[:3]]
    return {"label": label, "pool_size": len(pool), "mine": sorted(mine), "matched": matched, "gaps": gaps,
            "readiness": round(100 * len(matched) / len(top)) if top else 0, "contacts": contacts}


def _post(url, headers, payload):
    req = urllib.request.Request(url, json.dumps(payload).encode(), {"User-Agent": "alumni-connect/1.0", **headers})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.load(r)


def llm_enabled():
    return bool(os.environ.get("ANTHROPIC_API_KEY") or (os.environ.get("LLM_API_KEY") and os.environ.get("LLM_BASE_URL") and os.environ.get("LLM_MODEL")))


def llm_chat(system, messages, max_tokens=500):
    """Chat completion. Uses Claude if ANTHROPIC_API_KEY is set, otherwise any OpenAI-compatible
    API (LLM_BASE_URL + LLM_API_KEY + LLM_MODEL, e.g. Groq or Gemini). Returns None on any failure."""
    try:
        if os.environ.get("ANTHROPIC_API_KEY"):
            base = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
            j = _post(base + "/v1/messages", {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01", "content-type": "application/json"},
                      {"model": os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5"), "max_tokens": max_tokens, "system": system, "messages": messages})
            return j["content"][0]["text"].strip()
        if llm_enabled():
            j = _post(os.environ["LLM_BASE_URL"].rstrip("/") + "/chat/completions", {"Authorization": "Bearer " + os.environ["LLM_API_KEY"], "content-type": "application/json"},
                      {"model": os.environ["LLM_MODEL"], "max_tokens": max_tokens, "messages": [{"role": "system", "content": system}] + messages})
            return j["choices"][0]["message"]["content"].strip()
    except Exception as e:  # network, quota, bad key...
        print("LLM call failed:", type(e).__name__, e)
    return None


def llm(system, user, max_tokens=500):
    return llm_chat(system, [{"role": "user", "content": user}], max_tokens)


PURPOSES = {
    "advice": "I'm trying to decide how to shape my final year and would value your perspective on getting into the field.",
    "referral": "I'm preparing to apply to roles at your company and would be grateful for any guidance on the process, or a referral if you feel I'm a fit.",
    "mentorship": "I'm looking for a mentor and your path from MGIT to your current role is exactly what I'd like to learn from.",
    "interview": "I have interviews coming up and would appreciate tips on what your team looks for.",
}


def draft_intro(student, alum, purpose="advice"):
    first = alum["name"].split()[0]
    facts = f"Student: {student['name']}, {student['branch']}, skills: {student['skills']}, target: {student['target_role']}. " \
            f"Alumnus: {alum['name']}, {alum['job_title']} at {alum['company']}, batch {alum['batch']}, skills: {alum['skills']}."
    text = llm("You write short, warm, specific first messages from a college student to an alumnus. Max 110 words, "
               "no flattery, one concrete ask (a 15 minute call), mention one real detail from their profile. Plain text only.",
               f"{facts}\nPurpose: {PURPOSES.get(purpose, purpose)}")
    if text:
        return text, "ai"
    skill = next(iter(sorted(csv_set(student["skills"]) & csv_set(alum["skills"]))), None)
    link = f" I noticed we both work with {skill}." if skill else ""
    return (f"Hello {first},\n\nI'm {student['name']}, a {student['branch'] or 'student'} student at MGIT. I came across your "
            f"profile and saw you're a {alum['job_title']} at {alum['company']}.{link} {PURPOSES.get(purpose, purpose)}\n\n"
            f"Would you be open to a 15-minute call or a few messages here? Thank you for your time.\n\n{student['name']}"), "template"


_BUCKETS = {"AI / Data": ("ml", "machine", "data", "ai ", "research scientist"), "Software": ("software", "developer", "engineer", "sde", "backend", "full"),
            "Cloud / DevOps": ("devops", "cloud", "sre", "platform"), "Product / Management": ("product", "manager", "consult", "analyst"),
            "Higher studies": ("student", "phd", "ms ")}


def role_bucket(job_title, company):
    t = ((job_title or "") + " ").lower()
    if "university" in (company or "").lower() or "student" in t:
        return "Higher studies"
    for k, words in _BUCKETS.items():
        if any(w in t for w in words):
            return k
    return "Other"
