import os
import secrets
import time
from collections import Counter
from functools import wraps

from flask import Flask, Response, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

import ai
import rag
import reporting
from db import close_db, get_db, init_db, local_now

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)  # correct https/host behind Render's proxy
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1", MAX_CONTENT_LENGTH=1_000_000)
_key_file = os.path.join(os.path.dirname(__file__), ".secret_key")
if os.environ.get("SECRET_KEY"):
    app.secret_key = os.environ["SECRET_KEY"]
elif os.environ.get("COOKIE_SECURE") == "1":
    raise RuntimeError("Set SECRET_KEY in production.")
else:  # local development: keep a generated key in a file so sessions survive restarts
    if not os.path.exists(_key_file):
        open(_key_file, "w").write(secrets.token_hex(32))
    app.secret_key = open(_key_file).read()
app.teardown_appcontext(close_db)
init_db()


# ---------- helpers ----------
def now():
    return local_now().strftime("%Y-%m-%dT%H:%M")


_hits = {}


def rate_ok(uid, limit=12, window=60):
    """Per-user limit on chatbot calls (in-memory, per worker) to protect the LLM quota."""
    t = time.time()
    q = [x for x in _hits.get(uid, []) if t - x < window]
    ok = len(q) < limit
    if ok:
        q.append(t)
    _hits[uid] = q
    return ok


def powerbi_url():
    """Power BI 'Publish to web' link, accepted only if it points at Power BI."""
    u = os.environ.get("POWERBI_EMBED_URL", "").strip()
    return u if u.startswith("https://app.powerbi.com/") else ""


@app.route("/healthz")
def healthz():
    get_db().execute("SELECT 1")
    return {"status": "ok"}


def login_required(*roles):
    def deco(f):
        @wraps(f)
        def w(*a, **k):
            if not g.user:
                return redirect(url_for("login"))
            if roles and g.user["role"] not in roles:
                abort(403)
            return f(*a, **k)
        return w
    return deco


@app.before_request
def load_user():
    g.user = None
    if "uid" in session:
        g.user = get_db().execute("SELECT * FROM users WHERE id=?", (session["uid"],)).fetchone()
    if request.method == "POST":
        tok = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
        if not tok or tok != session.get("csrf"):
            abort(400, "Invalid or missing CSRF token. Reload the page and try again.")


@app.context_processor
def inject():
    session.setdefault("csrf", secrets.token_hex(16))
    unread = pending = 0
    if g.user:
        db = get_db()
        unread = db.execute("SELECT COUNT(*) FROM messages WHERE receiver_id=? AND is_read=0", (g.user["id"],)).fetchone()[0]
        if g.user["role"] == "alumni":
            pending = db.execute("SELECT COUNT(*) FROM connections WHERE alumni_id=? AND status='pending'", (g.user["id"],)).fetchone()[0]
            pending += db.execute("SELECT COUNT(*) FROM mentorships WHERE alumni_id=? AND status='requested'", (g.user["id"],)).fetchone()[0]
    return {"csrf": session["csrf"], "unread": unread, "pending": pending, "me": g.user, "show_demo": os.environ.get("SHOW_DEMO_LOGINS") == "1", "powerbi_on": bool(powerbi_url())}


def alumni_rows(only_open=False):
    q = "SELECT u.id, u.name, p.* FROM users u JOIN profiles p ON p.user_id=u.id WHERE u.role='alumni' AND u.verified=1"
    if only_open:
        q += " AND p.open_to_mentor=1"
    return get_db().execute(q + " ORDER BY u.name").fetchall()


def person(uid):
    return get_db().execute("SELECT u.id, u.name, u.role, u.verified, u.email, p.* FROM users u LEFT JOIN profiles p ON p.user_id=u.id WHERE u.id=?", (uid,)).fetchone()


# ---------- auth ----------
@app.route("/")
def home():
    return redirect(url_for("dashboard") if g.user else url_for("login"))


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        f, db = request.form, get_db()
        role = f.get("role")
        if role not in ("student", "alumni") or len(f.get("password", "")) < 6 or not f.get("name", "").strip():
            flash("Enter your name, pick a role and use a password of at least 6 characters.")
            return render_template("signup.html")
        try:
            cur = db.execute("INSERT INTO users (email,name,password,role,verified) VALUES (?,?,?,?,?)",
                             (f["email"].strip().lower(), f["name"].strip(), generate_password_hash(f["password"]), role, 1 if role == "student" else 0))
            db.execute("INSERT INTO profiles (user_id) VALUES (?)", (cur.lastrowid,))
            db.commit()
        except Exception:
            db.rollback()
            flash("That email is already registered.")
            return render_template("signup.html")
        flash("Account created. " + ("Alumni accounts are reviewed by an admin before they appear in the directory." if role == "alumni" else "Log in to continue."))
        return redirect(url_for("login"))
    return render_template("signup.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = get_db().execute("SELECT * FROM users WHERE email=?", (request.form["email"].strip().lower(),)).fetchone()
        if u and check_password_hash(u["password"], request.form["password"]):
            session.clear()
            session["uid"] = u["id"]
            return redirect(url_for("dashboard"))
        flash("Email or password is incorrect.")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------- dashboard & profile ----------
@app.route("/dashboard")
@login_required()
def dashboard():
    db, u = get_db(), g.user
    ctx = {"events": db.execute("SELECT * FROM events WHERE starts_at>=? ORDER BY starts_at LIMIT 4", (now(),)).fetchall()}
    if u["role"] == "student":
        me = person(u["id"])
        ctx["recs"] = ai.recommend_mentors(me, alumni_rows(), 4)
        ctx["mentorships"] = db.execute("SELECT m.*, a.name AS other FROM mentorships m JOIN users a ON a.id=m.alumni_id WHERE student_id=? AND status IN ('requested','active')", (u["id"],)).fetchall()
        ctx["incomplete"] = not (me["skills"] and me["target_role"])
    elif u["role"] == "alumni":
        ctx["requests"] = db.execute("SELECT c.*, s.name AS sname FROM connections c JOIN users s ON s.id=c.student_id WHERE alumni_id=? AND status='pending'", (u["id"],)).fetchall()
        ctx["mentorships"] = db.execute("SELECT m.*, s.name AS other FROM mentorships m JOIN users s ON s.id=m.student_id WHERE alumni_id=? AND status IN ('requested','active')", (u["id"],)).fetchall()
        ctx["incomplete"] = not person(u["id"])["company"]
    else:
        ctx["waiting"] = db.execute("SELECT COUNT(*) FROM users WHERE role='alumni' AND verified=0").fetchone()[0]
    return render_template("dashboard.html", **ctx)


@app.route("/profile/edit", methods=["GET", "POST"])
@login_required("student", "alumni")
def edit_profile():
    db = get_db()
    if request.method == "POST":
        f = request.form
        batch = int(f["batch"]) if f.get("batch", "").isdigit() else None
        db.execute("""UPDATE profiles SET batch=?, branch=?, company=?, job_title=?, location=?, skills=?, interests=?, bio=?,
                      linkedin=?, open_to_mentor=?, target_role=?, target_company=? WHERE user_id=?""",
                   (batch, f.get("branch", "").strip(), f.get("company", "").strip(), f.get("job_title", "").strip(), f.get("location", "").strip(),
                    f.get("skills", "").strip(), f.get("interests", "").strip(), f.get("bio", "").strip(), f.get("linkedin", "").strip(),
                    1 if f.get("open_to_mentor") else 0, f.get("target_role", "").strip(), f.get("target_company", "").strip(), g.user["id"]))
        db.commit()
        flash("Profile saved.")
        return redirect(url_for("dashboard"))
    return render_template("profile_edit.html", p=person(g.user["id"]))


# ---------- directory & AI search ----------
@app.route("/directory")
@login_required()
def directory():
    q = request.args.get("q", "").strip()
    company, batch, branch = (request.args.get(k, "").strip() for k in ("company", "batch", "branch"))
    rows = [a for a in alumni_rows()
            if (not company or company.lower() in a["company"].lower())
            and (not batch or str(a["batch"]) == batch) and (not branch or a["branch"] == branch)]
    results = ai.search(q, rows) if q else [{"p": a, "score": None, "why": []} for a in rows]
    allr = alumni_rows()
    return render_template("directory.html", results=results, q=q, company=company, batch=batch, branch=branch,
                           companies=sorted({a["company"] for a in allr if a["company"]}),
                           batches=sorted({a["batch"] for a in allr if a["batch"]}, reverse=True),
                           branches=sorted({a["branch"] for a in allr if a["branch"]}))


@app.route("/alumni/<int:uid>")
@login_required()
def alumni_detail(uid):
    a = person(uid)
    if not a or a["role"] != "alumni" or (not a["verified"] and g.user["role"] != "admin"):
        abort(404)
    db = get_db()
    conn = db.execute("SELECT * FROM connections WHERE student_id=? AND alumni_id=?", (g.user["id"], uid)).fetchone() if g.user["role"] == "student" else None
    ment = db.execute("SELECT * FROM mentorships WHERE student_id=? AND alumni_id=? AND status IN ('requested','active') ", (g.user["id"], uid)).fetchone() if g.user["role"] == "student" else None
    rating = db.execute("SELECT AVG(f.rating) r, COUNT(*) n FROM mentorship_feedback f JOIN mentorships m ON m.id=f.mentorship_id WHERE m.alumni_id=?", (uid,)).fetchone()
    return render_template("alumni_detail.html", a=a, conn=conn, ment=ment, rating=rating)


@app.route("/ask")
@login_required()
def ask():
    return render_template("ask.html", llm=ai.llm_enabled())


@app.route("/ask/chat", methods=["POST"])
@login_required()
def ask_chat():
    data = request.get_json(silent=True) or {}
    q = str(data.get("q", "")).strip()[:500]
    if not q:
        return jsonify(error="Type a question first."), 400
    if not rate_ok(g.user["id"]):
        return jsonify(error="You are asking too fast. Wait a minute and try again."), 429
    history = [h for h in (data.get("history") or []) if isinstance(h, dict)][-6:]
    events = get_db().execute("SELECT e.*, u.name AS host FROM events e JOIN users u ON u.id=e.host_id WHERE e.starts_at>=? ORDER BY e.starts_at", (now(),)).fetchall()
    return jsonify(rag.answer(q, history, alumni_rows(), events))


@app.route("/ai/intro", methods=["POST"])
@login_required("student")
def ai_intro():
    a = person(int(request.form["alumni_id"]))
    if not a or a["role"] != "alumni":
        abort(404)
    text, how = ai.draft_intro(person(g.user["id"]), a, request.form.get("purpose", "advice"))
    return jsonify(text=text, how=how)


@app.route("/resume", methods=["GET", "POST"])
@login_required("student")
def resume():
    result = None
    if request.method == "POST":
        text = request.form.get("resume", "")
        up = request.files.get("file")
        if up and up.filename:
            text += "\n" + up.read(300000).decode("utf-8", "ignore")
        if len(text.strip()) < 30:
            flash("Paste your resume text (or upload a .txt file) first.")
        else:
            result = ai.resume_gap(text, request.form.get("company", ""), request.form.get("role", ""), alumni_rows())
    me = person(g.user["id"])
    return render_template("resume.html", r=result, me=me)


@app.route("/analytics")
@login_required()
def analytics():
    rows = alumni_rows()
    bucket = lambda a: ai.role_bucket(a["job_title"], a["company"])
    top = lambda c, n: [list(x) for x in c.most_common(n)]
    data = {"companies": top(Counter(a["company"] for a in rows if a["company"]), 8),
            "batches": sorted([list(x) for x in Counter(a["batch"] for a in rows if a["batch"]).items()]),
            "skills": top(Counter(s for a in rows for s in ai.csv_set(a["skills"])), 10),
            "paths": top(Counter(bucket(a) for a in rows), 6),
            "cities": top(Counter(a["location"] for a in rows if a["location"]), 6)}
    return render_template("analytics.html", d=data, total=len(rows), mentors=sum(a["open_to_mentor"] for a in rows))


# ---------- connections & chat ----------
@app.route("/connect/<int:uid>", methods=["POST"])
@login_required("student")
def connect(uid):
    a = person(uid)
    if not a or a["role"] != "alumni" or not a["verified"]:
        abort(404)
    db = get_db()
    db.execute("INSERT OR IGNORE INTO connections (student_id, alumni_id, message) VALUES (?,?,?)", (g.user["id"], uid, request.form.get("message", "").strip()[:1000]))
    db.commit()
    flash("Connection request sent.")
    return redirect(url_for("alumni_detail", uid=uid))


@app.route("/requests")
@login_required("student", "alumni")
def requests_page():
    col, other = ("student_id", "alumni_id") if g.user["role"] == "student" else ("alumni_id", "student_id")
    rows = get_db().execute(f"SELECT c.*, u.name AS other_name, u.id AS other_id FROM connections c JOIN users u ON u.id=c.{other} WHERE c.{col}=? ORDER BY c.created_at DESC", (g.user["id"],)).fetchall()
    return render_template("requests.html", rows=rows)


@app.route("/requests/<int:cid>/<action>", methods=["POST"])
@login_required("student", "alumni")
def request_action(cid, action):
    db = get_db()
    c = db.execute("SELECT * FROM connections WHERE id=?", (cid,)).fetchone()
    if not c or g.user["id"] not in (c["student_id"], c["alumni_id"]):
        abort(404)
    if action in ("accept", "reject") and g.user["id"] == c["alumni_id"] and c["status"] == "pending":
        db.execute("UPDATE connections SET status=? WHERE id=?", ("accepted" if action == "accept" else "rejected", cid))
    elif action == "withdraw" and g.user["id"] == c["student_id"] and c["status"] == "pending":
        db.execute("DELETE FROM connections WHERE id=?", (cid,))
    else:
        abort(400)
    db.commit()
    return redirect(url_for("requests_page"))


def connected_ids():
    col, other = ("student_id", "alumni_id") if g.user["role"] == "student" else ("alumni_id", "student_id")
    return {r[0] for r in get_db().execute(f"SELECT {other} FROM connections WHERE {col}=? AND status='accepted'", (g.user["id"],))}


@app.route("/chat")
@login_required("student", "alumni")
def chat_list():
    db, convs = get_db(), []
    for uid in connected_ids():
        o = person(uid)
        last = db.execute("SELECT body FROM messages WHERE (sender_id=? AND receiver_id=?) OR (sender_id=? AND receiver_id=?) ORDER BY id DESC LIMIT 1", (g.user["id"], uid, uid, g.user["id"])).fetchone()
        un = db.execute("SELECT COUNT(*) FROM messages WHERE sender_id=? AND receiver_id=? AND is_read=0", (uid, g.user["id"])).fetchone()[0]
        convs.append({"o": o, "last": last["body"] if last else "", "unread": un})
    return render_template("chat_list.html", convs=convs)


@app.route("/chat/<int:uid>")
@login_required("student", "alumni")
def chat(uid):
    if uid not in connected_ids():
        abort(403)
    return render_template("chat.html", o=person(uid))


@app.route("/chat/<int:uid>/messages")
@login_required("student", "alumni")
def chat_messages(uid):
    if uid not in connected_ids():
        abort(403)
    db, me = get_db(), g.user["id"]
    db.execute("UPDATE messages SET is_read=1 WHERE sender_id=? AND receiver_id=?", (uid, me))
    db.commit()
    rows = db.execute("SELECT sender_id, body, created_at FROM messages WHERE (sender_id=? AND receiver_id=?) OR (sender_id=? AND receiver_id=?) ORDER BY id", (me, uid, uid, me)).fetchall()
    return jsonify([{"mine": r["sender_id"] == me, "body": r["body"], "at": r["created_at"]} for r in rows])


@app.route("/chat/<int:uid>/send", methods=["POST"])
@login_required("student", "alumni")
def chat_send(uid):
    body = (request.form.get("body") or "").strip()[:2000]
    if uid not in connected_ids():
        abort(403)
    if body:
        db = get_db()
        db.execute("INSERT INTO messages (sender_id, receiver_id, body) VALUES (?,?,?)", (g.user["id"], uid, body))
        db.commit()
    return jsonify(ok=True)


# ---------- events ----------
@app.route("/events")
@login_required()
def events():
    db = get_db()
    q = "SELECT e.*, u.name AS host, (SELECT COUNT(*) FROM event_rsvps r WHERE r.event_id=e.id) AS going, (SELECT COUNT(*) FROM event_rsvps r WHERE r.event_id=e.id AND r.user_id=?) AS mine FROM events e JOIN users u ON u.id=e.host_id "
    up = db.execute(q + "WHERE starts_at>=? ORDER BY starts_at", (g.user["id"], now())).fetchall()
    past = db.execute(q + "WHERE starts_at<? ORDER BY starts_at DESC LIMIT 6", (g.user["id"], now())).fetchall()
    return render_template("events.html", upcoming=up, past=past)


@app.route("/events/new", methods=["GET", "POST"])
@login_required("alumni", "admin")
def event_new():
    if g.user["role"] == "alumni" and not g.user["verified"]:
        abort(403)
    if request.method == "POST":
        f, db = request.form, get_db()
        if not f.get("title") or not f.get("starts_at"):
            flash("A title and start time are required.")
            return render_template("event_new.html")
        cur = db.execute("INSERT INTO events (host_id,title,kind,description,starts_at,link,capacity) VALUES (?,?,?,?,?,?,?)",
                         (g.user["id"], f["title"].strip(), f.get("kind", "webinar"), f.get("description", "").strip(), f["starts_at"], f.get("link", "").strip(),
                          int(f["capacity"]) if f.get("capacity", "").isdigit() else 0))
        db.commit()
        return redirect(url_for("event_detail", eid=cur.lastrowid))
    return render_template("event_new.html")


@app.route("/events/<int:eid>")
@login_required()
def event_detail(eid):
    db = get_db()
    e = db.execute("SELECT e.*, u.name AS host FROM events e JOIN users u ON u.id=e.host_id WHERE e.id=?", (eid,)).fetchone() or abort(404)
    att = db.execute("SELECT u.id, u.name, u.role FROM event_rsvps r JOIN users u ON u.id=r.user_id WHERE r.event_id=? ORDER BY u.name", (eid,)).fetchall()
    return render_template("event_detail.html", e=e, att=att, going=g.user["id"] in {a["id"] for a in att}, past=e["starts_at"] < now())


@app.route("/events/<int:eid>/rsvp", methods=["POST"])
@login_required()
def event_rsvp(eid):
    db = get_db()
    e = db.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone() or abort(404)
    has = db.execute("SELECT 1 FROM event_rsvps WHERE event_id=? AND user_id=?", (eid, g.user["id"])).fetchone()
    if has:
        db.execute("DELETE FROM event_rsvps WHERE event_id=? AND user_id=?", (eid, g.user["id"]))
    else:
        n = db.execute("SELECT COUNT(*) FROM event_rsvps WHERE event_id=?", (eid,)).fetchone()[0]
        if e["capacity"] and n >= e["capacity"]:
            flash("This event is full.")
            return redirect(url_for("event_detail", eid=eid))
        db.execute("INSERT INTO event_rsvps VALUES (?,?)", (eid, g.user["id"]))
    db.commit()
    return redirect(url_for("event_detail", eid=eid))


@app.route("/events/<int:eid>/delete", methods=["POST"])
@login_required("alumni", "admin")
def event_delete(eid):
    db = get_db()
    e = db.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone() or abort(404)
    if g.user["role"] != "admin" and e["host_id"] != g.user["id"]:
        abort(403)
    db.execute("DELETE FROM events WHERE id=?", (eid,))
    db.commit()
    return redirect(url_for("events"))


# ---------- mentorship ----------
def mentorship_or_404(mid):
    m = get_db().execute("SELECT m.*, s.name AS sname, a.name AS aname FROM mentorships m JOIN users s ON s.id=m.student_id JOIN users a ON a.id=m.alumni_id WHERE m.id=?", (mid,)).fetchone()
    if not m or g.user["id"] not in (m["student_id"], m["alumni_id"]):
        abort(404)
    return m


@app.route("/mentorship")
@login_required("student", "alumni")
def mentorship_list():
    col, other = ("student_id", "alumni_id") if g.user["role"] == "student" else ("alumni_id", "student_id")
    rows = get_db().execute(f"""SELECT m.*, u.name AS other,
        (SELECT COUNT(*) FROM mentorship_goals WHERE mentorship_id=m.id) AS gt,
        (SELECT COUNT(*) FROM mentorship_goals WHERE mentorship_id=m.id AND done=1) AS gd,
        (SELECT COUNT(*) FROM mentorship_sessions WHERE mentorship_id=m.id AND status='done') AS sd
        FROM mentorships m JOIN users u ON u.id=m.{other} WHERE m.{col}=? ORDER BY m.created_at DESC""", (g.user["id"],)).fetchall()
    return render_template("mentorship_list.html", rows=rows)


@app.route("/mentorship/request/<int:uid>", methods=["POST"])
@login_required("student")
def mentorship_request(uid):
    a = person(uid)
    goal = request.form.get("goal", "").strip()
    if not a or a["role"] != "alumni" or not a["open_to_mentor"] or not goal:
        flash("Describe what you want to achieve to request mentorship.")
        return redirect(url_for("alumni_detail", uid=uid))
    db = get_db()
    if not db.execute("SELECT 1 FROM mentorships WHERE student_id=? AND alumni_id=? AND status IN ('requested','active')", (g.user["id"], uid)).fetchone():
        db.execute("INSERT INTO mentorships (student_id, alumni_id, goal) VALUES (?,?,?)", (g.user["id"], uid, goal[:500]))
        db.commit()
    return redirect(url_for("mentorship_list"))


@app.route("/mentorship/<int:mid>")
@login_required("student", "alumni")
def mentorship_detail(mid):
    m, db = mentorship_or_404(mid), get_db()
    goals = db.execute("SELECT * FROM mentorship_goals WHERE mentorship_id=? ORDER BY id", (mid,)).fetchall()
    sessions = db.execute("SELECT * FROM mentorship_sessions WHERE mentorship_id=? ORDER BY scheduled_at", (mid,)).fetchall()
    fb = db.execute("SELECT * FROM mentorship_feedback WHERE mentorship_id=?", (mid,)).fetchone()
    return render_template("mentorship_detail.html", m=m, goals=goals, sessions=sessions, fb=fb)


@app.route("/mentorship/<int:mid>/<action>", methods=["POST"])
@login_required("student", "alumni")
def mentorship_action(mid, action):
    m, db, f, me = mentorship_or_404(mid), get_db(), request.form, g.user
    is_alum = me["id"] == m["alumni_id"]
    if action in ("accept", "decline") and is_alum and m["status"] == "requested":
        db.execute("UPDATE mentorships SET status=? WHERE id=?", ("active" if action == "accept" else "declined", mid))
    elif action == "complete" and m["status"] == "active":
        db.execute("UPDATE mentorships SET status='completed' WHERE id=?", (mid,))
    elif action == "goal" and m["status"] == "active" and f.get("title", "").strip():
        db.execute("INSERT INTO mentorship_goals (mentorship_id,title) VALUES (?,?)", (mid, f["title"].strip()[:200]))
    elif action == "session" and m["status"] == "active" and f.get("scheduled_at"):
        db.execute("INSERT INTO mentorship_sessions (mentorship_id,scheduled_at,agenda) VALUES (?,?,?)", (mid, f["scheduled_at"], f.get("agenda", "").strip()[:300]))
    elif action == "feedback" and not is_alum and m["status"] == "completed" and f.get("rating", "").isdigit() and 1 <= int(f["rating"]) <= 5:
        db.execute("INSERT OR IGNORE INTO mentorship_feedback VALUES (?,?,?)", (mid, int(f["rating"]), f.get("comment", "").strip()[:500]))
    else:
        abort(400)
    db.commit()
    return redirect(url_for("mentorship_detail", mid=mid))


@app.route("/mentorship/<int:mid>/goal/<int:gid>/toggle", methods=["POST"])
@login_required("student", "alumni")
def goal_toggle(mid, gid):
    mentorship_or_404(mid)
    db = get_db()
    db.execute("UPDATE mentorship_goals SET done=1-done WHERE id=? AND mentorship_id=?", (gid, mid))
    db.commit()
    return redirect(url_for("mentorship_detail", mid=mid))


@app.route("/mentorship/<int:mid>/session/<int:sid>/done", methods=["POST"])
@login_required("student", "alumni")
def session_done(mid, sid):
    mentorship_or_404(mid)
    db = get_db()
    db.execute("UPDATE mentorship_sessions SET status='done', notes=? WHERE id=? AND mentorship_id=?", (request.form.get("notes", "").strip()[:1000], sid, mid))
    db.commit()
    return redirect(url_for("mentorship_detail", mid=mid))


# ---------- admin ----------
@app.route("/admin")
@login_required("admin")
def admin():
    db = get_db()
    pending = db.execute("SELECT u.id,u.name,u.email,p.* FROM users u JOIN profiles p ON p.user_id=u.id WHERE u.role='alumni' AND u.verified=0").fetchall()
    stats = {"students": db.execute("SELECT COUNT(*) FROM users WHERE role='student'").fetchone()[0], "alumni": len(alumni_rows()),
             "connections": db.execute("SELECT COUNT(*) FROM connections WHERE status='accepted'").fetchone()[0],
             "mentorships": db.execute("SELECT COUNT(*) FROM mentorships WHERE status IN ('active','completed')").fetchone()[0],
             "events": db.execute("SELECT COUNT(*) FROM events").fetchone()[0]}
    return render_template("admin.html", pending=pending, stats=stats, datasets=list(reporting.COLUMNS))


@app.route("/admin/export/<name>.csv")
@login_required("admin")
def admin_export(name):
    if name not in reporting.COLUMNS:
        abort(404)
    return Response(reporting.to_csv(name, get_db()), mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename={name}.csv"})


@app.route("/insights")
@login_required()
def insights():
    return render_template("insights.html", url=powerbi_url())


@app.route("/admin/verify/<int:uid>/<action>", methods=["POST"])
@login_required("admin")
def admin_verify(uid, action):
    db = get_db()
    if action == "approve":
        db.execute("UPDATE users SET verified=1 WHERE id=? AND role='alumni'", (uid,))
    elif action == "reject":
        db.execute("DELETE FROM users WHERE id=? AND role='alumni' AND verified=0", (uid,))
    db.commit()
    return redirect(url_for("admin"))


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
