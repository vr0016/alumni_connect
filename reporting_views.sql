-- Optional: let Power BI read PostgreSQL directly, with a read-only login that can only see anonymised views.
-- Run once (e.g. in the Neon SQL editor), after replacing the password. Needs the app to have created its tables first.
-- Neon note: if CREATE ROLE is refused in the SQL editor, create the role in the Neon console instead.

CREATE OR REPLACE VIEW rpt_alumni AS
  SELECT u.id AS alumni_id, p.batch, p.branch, p.company, p.job_title, p.location, p.skills, p.open_to_mentor, u.created_at AS joined_at
  FROM users u JOIN profiles p ON p.user_id = u.id WHERE u.role = 'alumni' AND u.verified = 1;

CREATE OR REPLACE VIEW rpt_students AS
  SELECT u.id AS student_id, p.batch, p.branch, p.target_role, p.target_company, p.skills, u.created_at AS joined_at
  FROM users u JOIN profiles p ON p.user_id = u.id WHERE u.role = 'student';

CREATE OR REPLACE VIEW rpt_connections AS
  SELECT id, student_id, alumni_id, status, created_at FROM connections;

CREATE OR REPLACE VIEW rpt_mentorships AS
  SELECT m.id, m.student_id, m.alumni_id, m.status, m.created_at,
         (SELECT COUNT(*) FROM mentorship_goals g WHERE g.mentorship_id = m.id) AS goals_total,
         (SELECT COUNT(*) FROM mentorship_goals g WHERE g.mentorship_id = m.id AND g.done = 1) AS goals_done,
         (SELECT COUNT(*) FROM mentorship_sessions s WHERE s.mentorship_id = m.id AND s.status = 'done') AS sessions_held,
         f.rating
  FROM mentorships m LEFT JOIN mentorship_feedback f ON f.mentorship_id = m.id;

CREATE OR REPLACE VIEW rpt_events AS
  SELECT e.id, e.title, e.kind, e.starts_at, e.host_id, e.capacity,
         (SELECT COUNT(*) FROM event_rsvps r WHERE r.event_id = e.id) AS rsvps
  FROM events e;

CREATE OR REPLACE VIEW rpt_event_rsvps AS
  SELECT r.event_id, u.role AS attendee_role FROM event_rsvps r JOIN users u ON u.id = r.user_id;

CREATE OR REPLACE VIEW rpt_skills AS
  SELECT DISTINCT p.user_id AS alumni_id, lower(trim(s)) AS skill
  FROM profiles p JOIN users u ON u.id = p.user_id
  CROSS JOIN LATERAL regexp_split_to_table(p.skills, ',') AS s
  WHERE u.role = 'alumni' AND u.verified = 1 AND trim(s) <> '';

CREATE ROLE powerbi_reader LOGIN PASSWORD 'CHANGE-ME-LONG-RANDOM';
GRANT USAGE ON SCHEMA public TO powerbi_reader;
GRANT SELECT ON rpt_alumni, rpt_students, rpt_connections, rpt_mentorships, rpt_events, rpt_event_rsvps, rpt_skills TO powerbi_reader;
-- The role has no access to users, profiles, messages or any other table.
