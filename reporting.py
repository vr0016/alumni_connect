"""Reporting datasets for Power BI (or any BI tool). Contains NO emails, passwords, names or message text:
only ids and attributes. Used by the admin CSV export and by export_csv.py."""
import csv
import io

from ai import role_bucket

COLUMNS = {
    "alumni": ["alumni_id", "batch", "branch", "company", "job_title", "role_category", "location", "skills", "open_to_mentor", "joined_at"],
    "students": ["student_id", "batch", "branch", "target_role", "target_company", "skills", "joined_at"],
    "connections": ["id", "student_id", "alumni_id", "status", "created_at"],
    "mentorships": ["id", "student_id", "alumni_id", "status", "created_at", "goals_total", "goals_done", "sessions_held", "rating"],
    "events": ["id", "title", "kind", "starts_at", "host_id", "capacity", "rsvps"],
    "event_rsvps": ["event_id", "attendee_role"],
    "skills": ["alumni_id", "skill"],
}

SQL = {
    "alumni": """SELECT u.id AS alumni_id, p.batch, p.branch, p.company, p.job_title, p.location, p.skills, p.open_to_mentor, u.created_at AS joined_at
                 FROM users u JOIN profiles p ON p.user_id=u.id WHERE u.role='alumni' AND u.verified=1 ORDER BY u.id""",
    "students": """SELECT u.id AS student_id, p.batch, p.branch, p.target_role, p.target_company, p.skills, u.created_at AS joined_at
                   FROM users u JOIN profiles p ON p.user_id=u.id WHERE u.role='student' ORDER BY u.id""",
    "connections": "SELECT id, student_id, alumni_id, status, created_at FROM connections ORDER BY id",
    "mentorships": """SELECT m.id, m.student_id, m.alumni_id, m.status, m.created_at,
        (SELECT COUNT(*) FROM mentorship_goals g WHERE g.mentorship_id=m.id) AS goals_total,
        (SELECT COUNT(*) FROM mentorship_goals g WHERE g.mentorship_id=m.id AND g.done=1) AS goals_done,
        (SELECT COUNT(*) FROM mentorship_sessions s WHERE s.mentorship_id=m.id AND s.status='done') AS sessions_held,
        f.rating FROM mentorships m LEFT JOIN mentorship_feedback f ON f.mentorship_id=m.id ORDER BY m.id""",
    "events": """SELECT e.id, e.title, e.kind, e.starts_at, e.host_id, e.capacity,
        (SELECT COUNT(*) FROM event_rsvps r WHERE r.event_id=e.id) AS rsvps FROM events e ORDER BY e.id""",
    "event_rsvps": "SELECT r.event_id, u.role AS attendee_role FROM event_rsvps r JOIN users u ON u.id=r.user_id ORDER BY r.event_id",
}


def _safe(v):
    """Stop spreadsheet formula injection: a cell starting with = + - @ would run as a formula in Excel."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return "" if v is None else v


def rows(name, conn):
    if name == "skills":
        out = []
        for a in rows("alumni", conn):
            for s in sorted({x.strip().lower() for x in (a["skills"] or "").split(",") if x.strip()}):
                out.append({"alumni_id": a["alumni_id"], "skill": s})
        return out
    data = [dict(r) for r in conn.execute(SQL[name]).fetchall()]
    if name == "alumni":
        for r in data:
            r["role_category"] = role_bucket(r["job_title"], r["company"])
    return data


def to_csv(name, conn):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLUMNS[name])
    for r in rows(name, conn):
        w.writerow([_safe(r.get(c)) for c in COLUMNS[name]])
    return buf.getvalue()
