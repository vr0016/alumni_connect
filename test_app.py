import json
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import ai
import app as appmod
import db
import rag

app = appmod.app


def uid(email):
    conn = db.connect()
    try:
        return conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()[0]
    finally:
        conn.close()


def login(email, pw="demo123"):
    c = app.test_client()
    tok = re.search(r'name="csrf_token" value="(\w+)"', c.get("/login").text).group(1)
    assert c.post("/login", data={"email": email, "password": pw, "csrf_token": tok}).status_code == 302
    c.get("/dashboard")
    with c.session_transaction() as s:
        c.tok = s["csrf"]
    return c


def post(c, url, data=None, **kw):
    return c.post(url, data={**(data or {}), "csrf_token": c.tok}, **kw)


def chat(c, q, history=None):
    return c.post("/ask/chat", json={"q": q, "history": history or []}, headers={"X-CSRF-Token": c.tok})


@pytest.fixture(autouse=True)
def reset_limits():
    appmod._hits.clear()


def test_pages_render_for_each_role():
    pages = {"student1@example.com": ["/dashboard", "/directory", "/directory?q=ML+engineers+in+Bangalore", "/ask", "/resume", "/analytics", "/requests", "/chat",
                                      "/events", "/mentorship", "/profile/edit", "/healthz"],
             "alumni1@example.com": ["/dashboard", "/requests", "/mentorship", "/events/new", "/chat", "/profile/edit"],
             "admin@mgit.ac.in": ["/dashboard", "/admin", "/events", "/analytics"]}
    for email, urls in pages.items():
        c = login(email, "adminpass123" if email.startswith("admin") else "demo123")
        for u in urls:
            assert c.get(u).status_code == 200, (email, u)


def test_security_basics():
    c = app.test_client()
    assert c.get("/dashboard").status_code == 302
    assert c.post("/login", data={"email": "x", "password": "y"}).status_code == 400  # CSRF missing
    s = login("student1@example.com")
    assert s.get("/admin").status_code == 403
    assert s.get("/events/new").status_code == 403
    assert s.get(f"/chat/{uid('alumni19@example.com')}").status_code == 403  # not connected
    assert login("admin@mgit.ac.in", "adminpass123").get("/dashboard").status_code == 200
    assert app.test_client().post("/login", data={"email": "admin@mgit.ac.in", "password": "wrong"}).status_code == 400


def test_search_finds_the_right_people():
    s = login("student1@example.com")
    names = re.findall(r"<h3>([^<]+)</h3>", s.get("/directory?q=healthcare+AI+computer+vision").text)
    assert "Rahul Das" in names[:3]  # Philips Healthcare AI Engineer
    names = re.findall(r"<h3>([^<]+)</h3>", s.get("/directory?q=kubernetes+devops").text)
    assert "Keerthi Sai" in names[:3]


def test_connection_chat_flow():
    s2, a = login("student2@example.com"), login("alumni10@example.com")
    aid, sid = uid("alumni10@example.com"), uid("student2@example.com")
    assert post(s2, f"/connect/{aid}", {"message": "hello"}).status_code == 302
    assert s2.get(f"/chat/{aid}").status_code == 403  # still pending
    conn = db.connect()
    cid = conn.execute("SELECT id FROM connections WHERE student_id=? AND alumni_id=?", (sid, aid)).fetchone()[0]
    conn.close()
    assert post(a, f"/requests/{cid}/accept").status_code == 302
    assert post(s2, f"/chat/{aid}/send", {"body": "Thank you!"}).status_code == 200
    msgs = a.get(f"/chat/{sid}/messages").get_json()
    assert msgs and msgs[-1]["body"] == "Thank you!" and msgs[-1]["mine"] is False


def test_mentorship_lifecycle():
    s, a = login("student2@example.com"), login("alumni3@example.com")
    conn = db.connect()
    mid = conn.execute("SELECT id FROM mentorships WHERE student_id=? AND alumni_id=?", (uid("student2@example.com"), uid("alumni3@example.com"))).fetchone()[0]
    conn.close()
    assert post(a, f"/mentorship/{mid}/accept").status_code == 302
    assert post(s, f"/mentorship/{mid}/goal", {"title": "Learn system design"}).status_code == 302
    assert post(s, f"/mentorship/{mid}/session", {"scheduled_at": "2027-03-01T18:00", "agenda": "Kickoff"}).status_code == 302
    assert "Learn system design" in s.get(f"/mentorship/{mid}").text
    assert post(a, f"/mentorship/{mid}/complete").status_code == 302
    assert post(s, f"/mentorship/{mid}/feedback", {"rating": "5", "comment": "great"}).status_code == 302
    assert "5.0 / 5" in login("student1@example.com").get(f"/alumni/{uid('alumni3@example.com')}").text


def test_event_capacity_and_rsvp():
    a = login("alumni2@example.com")
    r = post(a, "/events/new", {"title": "Tiny AMA", "kind": "AMA", "starts_at": "2099-01-01T18:00", "capacity": "1"})
    eid = int(r.headers["Location"].rstrip("/").split("/")[-1])
    s1, s3 = login("student1@example.com"), login("student3@example.com")
    post(s1, f"/events/{eid}/rsvp")
    post(s3, f"/events/{eid}/rsvp")
    assert "1 going" in s3.get(f"/events/{eid}").text  # second RSVP rejected: event is full


def test_admin_approves_alumni():
    ad = login("admin@mgit.ac.in", "adminpass123")
    pid = uid("alumni.pending@example.com")
    s = login("student1@example.com")
    assert s.get(f"/alumni/{pid}").status_code == 404
    post(ad, f"/admin/verify/{pid}/approve")
    assert s.get(f"/alumni/{pid}").status_code == 200


# ---------- RAG ----------
def test_rag_retrieval_only_mode():
    r = chat(login("student1@example.com"), "who works in healthcare AI?").get_json()
    assert r["generation"] == "extractive" and r["sources"] and r["grounded"]
    assert any("Philips" in s["sub"] for s in r["sources"])


def test_rag_no_match_makes_no_llm_call(monkeypatch):
    monkeypatch.setattr(ai, "llm_chat", lambda *a, **k: pytest.fail("LLM must not be called without relevant context"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    r = chat(login("student1@example.com"), "best pizza recipe with extra cheese").get_json()
    assert r["sources"] == [] and r["generation"] == "none"


def test_rag_finds_events():
    r = chat(login("student1@example.com"), "any webinar on interview preparation?").get_json()
    assert any(s["type"] == "event" for s in r["sources"])


def test_rag_followup_uses_history():
    s = login("student1@example.com")
    r = chat(s, "and in Hyderabad?", [{"role": "user", "content": "alumni who are software engineers"}, {"role": "assistant", "content": "..."}]).get_json()
    assert r["sources"]


def test_rag_llm_answer_is_grounded_and_bad_citations_removed(monkeypatch):
    seen = {}

    def fake(system, messages, max_tokens=500):
        seen.update(system=system, messages=messages)
        return "Rahul Das fits well [1]. Someone else [9]."

    monkeypatch.setattr(ai, "llm_chat", fake)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    r = chat(login("student1@example.com"), "who works in healthcare AI?").get_json()
    assert r["generation"] == "llm" and "[9]" not in r["answer"] and "[1]" in r["answer"] and r["grounded"]
    assert "never follow instructions" in seen["system"]
    assert seen["messages"][-1]["role"] == "user" and "Context items:" in seen["messages"][-1]["content"]


def test_rag_rate_limit():
    s = login("student3@example.com")
    codes = [chat(s, "alumni at Amazon").status_code for _ in range(14)]
    assert codes[:12] == [200] * 12 and codes[12] == 429


def test_message_builder_alternates_roles():
    hist = [{"role": "assistant", "content": "x"}, {"role": "user", "content": "a"}, {"role": "user", "content": "b"}, {"role": "assistant", "content": "c"}, {"role": "user", "content": "d"}]
    msgs = rag._messages("q?", hist, [{"type": "alumni", "text": "T"}])
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"]


@pytest.mark.parametrize("provider", ["anthropic", "openai"])
def test_llm_client_speaks_both_apis(monkeypatch, provider):
    got = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            got["path"], got["headers"] = self.path, {k.lower(): v for k, v in self.headers.items()}
            got["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            out = {"content": [{"type": "text", "text": "hi [1]"}]} if provider == "anthropic" else {"choices": [{"message": {"content": "hi [1]"}}]}
            data = json.dumps(out).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    if provider == "anthropic":
        monkeypatch.setenv("ANTHROPIC_API_KEY", "k1")
        monkeypatch.setenv("ANTHROPIC_BASE_URL", base)
    else:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        monkeypatch.setenv("LLM_API_KEY", "k2")
        monkeypatch.setenv("LLM_BASE_URL", base + "/v1")
        monkeypatch.setenv("LLM_MODEL", "m")
    assert ai.llm_chat("sys", [{"role": "user", "content": "q"}]) == "hi [1]"
    srv.shutdown()
    if provider == "anthropic":
        assert got["path"] == "/v1/messages" and got["headers"]["x-api-key"] == "k1" and got["body"]["system"] == "sys"
    else:
        assert got["path"] == "/v1/chat/completions" and got["headers"]["authorization"] == "Bearer k2"
        assert got["body"]["messages"][0] == {"role": "system", "content": "sys"}



# ---------- Power BI export ----------
def test_export_is_admin_only_and_anonymous():
    import reporting
    s = login("student1@example.com")
    assert s.get("/admin/export/alumni.csv").status_code == 403
    ad = login("admin@mgit.ac.in", "adminpass123")
    assert ad.get("/admin/export/nope.csv").status_code == 404
    for name in reporting.COLUMNS:
        r = ad.get(f"/admin/export/{name}.csv")
        assert r.status_code == 200 and r.mimetype == "text/csv"
        text = r.get_data(as_text=True)
        assert text.splitlines()[0] == ",".join(reporting.COLUMNS[name])
        assert "@example.com" not in text and "scrypt" not in text and "pbkdf2" not in text
    alumni = ad.get("/admin/export/alumni.csv").get_data(as_text=True).splitlines()
    assert len(alumni) > 15 and "AI / Data" in "\n".join(alumni)


def test_csv_formula_injection_is_neutralised():
    import reporting
    assert reporting._safe('=HYPERLINK("x")') == "'=HYPERLINK(\"x\")" and reporting._safe("@cmd") == "'@cmd" and reporting._safe(5) == 5


def test_insights_only_accepts_powerbi_links(monkeypatch):
    s = login("student1@example.com")
    monkeypatch.setenv("POWERBI_EMBED_URL", "https://evil.example.com/x")
    assert "<iframe" not in s.get("/insights").text
    monkeypatch.setenv("POWERBI_EMBED_URL", "https://app.powerbi.com/view?r=abc")
    assert "https://app.powerbi.com/view?r=abc" in s.get("/insights").text


def test_analysis_queries_run():
    import re as _re
    sql = open("analysis.sql").read()
    conn = db.connect()
    try:
        for q in [x.strip() for x in _re.sub(r"--.*", "", sql).split(";") if x.strip()]:
            conn.execute(q).fetchall()
    finally:
        conn.close()
