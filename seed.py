"""Creates the admin account and (unless SEED_DEMO=0) fictional demo data.
Run: python seed.py   |   python seed.py --if-empty   (does nothing when users already exist)
Env: ADMIN_EMAIL, ADMIN_PASSWORD (random if unset), DEMO_PASSWORD (default demo123), SEED_DEMO (default 1)."""
import os
import random
import secrets
import sys
from datetime import datetime, timedelta

from werkzeug.security import generate_password_hash

import db as dbm

dbm.init_db()
conn = dbm.connect()
if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
    if "--if-empty" in sys.argv:
        raise SystemExit(0)
    raise SystemExit("Database already has users. Delete portal.db (or the tables) to re-seed.")
random.seed(7)
pw = generate_password_hash(os.environ.get("DEMO_PASSWORD", "demo123"))
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@mgit.ac.in")
ADMIN_PW = os.environ.get("ADMIN_PASSWORD") or secrets.token_urlsafe(10)
conn.execute("INSERT INTO users (email,name,password,role,verified) VALUES (?,?,?,?,1)", (ADMIN_EMAIL, "Placement Cell Admin", generate_password_hash(ADMIN_PW), "admin"))
if os.environ.get("SEED_DEMO", "1") != "1":
    conn.commit()
    print(f"Created admin {ADMIN_EMAIL}" + ("" if os.environ.get("ADMIN_PASSWORD") else f" with generated password: {ADMIN_PW}"))
    raise SystemExit(0)


def add(email, name, role, verified=1, **p):
    cur = conn.execute("INSERT INTO users (email,name,password,role,verified) VALUES (?,?,?,?,?)", (email, name, pw, role, verified))
    cols = ["user_id"] + list(p)
    conn.execute(f"INSERT INTO profiles ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [cur.lastrowid] + list(p.values()))
    return cur.lastrowid



JOBS = [
    ("Google", "Software Engineer", "python, java, data structures, algorithms, system design, kubernetes", "Hyderabad", "distributed systems, backend"),
    ("Microsoft", "Software Engineer II", "c++, python, azure, system design, algorithms, rest api", "Hyderabad", "cloud, developer tools"),
    ("Amazon", "SDE II", "java, aws, microservices, system design, data structures, sql", "Bangalore", "scalability, e-commerce"),
    ("Amazon", "Applied Scientist", "machine learning, python, deep learning, pytorch, statistics, nlp", "Bangalore", "nlp, research"),
    ("Deloitte", "Data Analyst", "sql, power bi, excel, python, data analysis, statistics", "Hyderabad", "analytics, consulting"),
    ("Flipkart", "Backend Engineer", "java, spring boot, kafka, redis, microservices, sql", "Bangalore", "e-commerce, scale"),
    ("Qualcomm", "Embedded Software Engineer", "c, c++, embedded systems, linux, iot", "Hyderabad", "chips, firmware"),
    ("Swiggy", "ML Engineer", "python, machine learning, scikit-learn, spark, sql, deep learning", "Bangalore", "recommendation systems, food tech"),
    ("Salesforce", "Full Stack Developer", "javascript, react, node, postgresql, rest api, docker", "Hyderabad", "full stack, saas"),
    ("TCS", "Systems Engineer", "java, sql, testing, agile, selenium", "Hyderabad", "enterprise software"),
    ("Infosys", "Technology Analyst", "java, spring boot, mysql, agile, rest api", "Pune", "enterprise software"),
    ("NVIDIA", "Deep Learning Engineer", "python, pytorch, computer vision, deep learning, c++, opencv", "Bangalore", "computer vision, gpus"),
    ("Cred", "Product Manager", "product management, sql, agile, excel, figma", "Bangalore", "fintech, product"),
    ("Zoho", "Member Technical Staff", "java, javascript, mysql, html, css, rest api", "Chennai", "saas, web"),
    ("University of Texas at Dallas", "MS Student, Computer Science", "python, machine learning, statistics, algorithms", "Dallas", "higher studies, research, healthcare ai"),
    ("Philips Healthcare", "AI Engineer", "python, deep learning, computer vision, tensorflow, opencv, healthcare", "Bangalore", "healthcare informatics, medical imaging"),
    ("Razorpay", "SRE", "kubernetes, docker, aws, linux, ci/cd, python", "Bangalore", "devops, payments"),
    ("Accenture", "Cloud Engineer", "azure, aws, docker, linux, ci/cd", "Hyderabad", "cloud migration"),
    ("Google", "Machine Learning Engineer", "python, tensorflow, machine learning, nlp, algorithms, llm", "Hyderabad", "llm, search"),
    ("Startup (own venture)", "Co-founder and CTO", "react, node, mongodb, aws, product management", "Hyderabad", "startups, edtech"),
]
NAMES = ["Ananya Rao", "Rohit Varma", "Sneha Iyer", "Karthik Reddy", "Divya Nair", "Arjun Mehta", "Pooja Sharma", "Vikram Singh", "Meera Krishnan",
         "Sandeep Kumar", "Harini Venkat", "Aditya Joshi", "Lavanya Prasad", "Naveen Chary", "Ishita Gupta", "Rahul Das", "Keerthi Sai", "Manish Patel", "Bhavana Reddy"]
aids = []
for i, (n, j) in enumerate(zip(NAMES, JOBS)):
    co, title, skills, city, interests = j
    batch = random.choice(range(2017, 2025))
    aids.append(add(f"alumni{i+1}@example.com", n, "alumni", batch=batch, branch=random.choice(["CSE", "CSE", "IT", "ECE", "CSE (AI&ML)"]), company=co,
                    job_title=title, location=city, skills=skills, interests=interests, open_to_mentor=int(i % 3 != 2),
                    bio=f"{title} at {co}. Happy to help juniors with {interests.split(',')[0]} and placements.", linkedin="https://www.linkedin.com/"))
add("alumni.pending@example.com", "Teja Kolli", "alumni", verified=0, batch=2020, branch="CSE", company="Oracle", job_title="Cloud Engineer", location="Hyderabad", skills="aws, docker")

sids = [
    add("student1@example.com", "Vrunda Demo", "student", batch=2027, branch="CSE", skills="python, machine learning, pytorch, flask, react, opencv",
        interests="healthcare ai, hackathons, computer vision", target_role="ML Engineer", target_company="Philips Healthcare", bio="Final-year student."),
    add("student2@example.com", "Sai Demo", "student", batch=2027, branch="IT", skills="java, sql, spring boot", interests="backend, fintech", target_role="Backend Engineer", target_company="Amazon"),
    add("student3@example.com", "Nisha Demo", "student", batch=2028, branch="ECE", skills="c, embedded systems, iot", interests="firmware, chips", target_role="Embedded Engineer", target_company="Qualcomm"),
]
for a in aids[:6]:
    conn.execute("INSERT OR IGNORE INTO connections (student_id, alumni_id, status, message) VALUES (?,?,?,?)", (sids[0], a, "accepted" if a in aids[:3] else "pending", "Hello, I would love your guidance."))
conn.execute("INSERT INTO messages (sender_id, receiver_id, body) VALUES (?,?,?)", (aids[0], sids[0], "Happy to help. What are you preparing for right now?"))

d = lambda days, h=18: (dbm.local_now() + timedelta(days=days)).replace(hour=h, minute=0).strftime("%Y-%m-%dT%H:%M")
for host, title, kind, days, desc in [
    (aids[0], "Cracking big-tech interviews: what actually works", "webinar", 6, "System design and DSA prep plan from someone who has been on both sides of the table."),
    (aids[7], "From college project to ML engineer", "AMA", 10, "Ask anything about building a portfolio, hackathons and landing an ML role."),
    (aids[14], "MS in the US: applications, funding and timelines", "webinar", 14, "A walkthrough of GRE-optional applications, SOPs and scholarships."),
    (aids[2], "Mock interviews weekend", "mock interviews", -9, "Past event. 20 students took 30-minute mock interviews."),
]:
    eid = conn.execute("INSERT INTO events (host_id,title,kind,description,starts_at,link,capacity) VALUES (?,?,?,?,?,?,?)", (host, title, kind, desc, d(days), "https://meet.google.com/", 60)).lastrowid
    conn.execute("INSERT INTO event_rsvps VALUES (?,?)", (eid, sids[0]))

m = conn.execute("INSERT INTO mentorships (student_id, alumni_id, goal, status) VALUES (?,?,?, 'active')", (sids[0], aids[3], "Crack ML engineer interviews by March")).lastrowid
for t, dn in [("Finish two end-to-end ML projects", 1), ("Complete system design basics", 0), ("Do 5 mock interviews", 0)]:
    conn.execute("INSERT INTO mentorship_goals (mentorship_id,title,done) VALUES (?,?,?)", (m, t, dn))
conn.execute("INSERT INTO mentorship_sessions (mentorship_id,scheduled_at,agenda,notes,status) VALUES (?,?,?,?, 'done')", (m, d(-5), "Roadmap and project review", "Focus on deployment and metrics. Add a README with results.",))
conn.execute("INSERT INTO mentorship_sessions (mentorship_id,scheduled_at,agenda) VALUES (?,?,?)", (m, d(4), "Mock ML interview"))
conn.execute("INSERT INTO mentorships (student_id, alumni_id, goal) VALUES (?,?,?)", (sids[1], aids[2], "Move from Java basics to system design for SDE roles"))
conn.commit()
print("Seeded demo data. Demo logins: student1@example.com, alumni1@example.com (password:", os.environ.get("DEMO_PASSWORD", "demo123") + ")")
print(f"Admin: {ADMIN_EMAIL}" + ("" if os.environ.get("ADMIN_PASSWORD") else f" / {ADMIN_PW}"))
