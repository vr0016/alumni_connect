-- Ad hoc analysis queries for the portal (run in any SQL client; they work on both SQLite and PostgreSQL).
-- Each answers a question an admin or placement cell would ask. Write your findings next to them in your README.

-- 1. Connection funnel: how many requests are accepted, rejected or still waiting?
SELECT status, COUNT(*) AS requests,
       ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM connections), 1) AS pct_of_requests
FROM connections GROUP BY status ORDER BY requests DESC;

-- 2. Mentorship funnel: how many requests become active or completed, and how are they rated?
SELECT m.status, COUNT(*) AS mentorships, ROUND(AVG(f.rating), 2) AS avg_rating
FROM mentorships m LEFT JOIN mentorship_feedback f ON f.mentorship_id = m.id
GROUP BY m.status ORDER BY mentorships DESC;

-- 3. Demand versus supply: which companies do students want that few alumni can help with?
WITH demand AS (
  SELECT lower(p.target_company) AS company, COUNT(*) AS students
  FROM profiles p JOIN users u ON u.id = p.user_id
  WHERE u.role = 'student' AND p.target_company <> '' GROUP BY lower(p.target_company)),
supply AS (
  SELECT lower(p.company) AS company, COUNT(*) AS alumni
  FROM profiles p JOIN users u ON u.id = p.user_id
  WHERE u.role = 'alumni' AND u.verified = 1 AND p.company <> '' GROUP BY lower(p.company))
SELECT d.company, d.students, COALESCE(s.alumni, 0) AS alumni, d.students - COALESCE(s.alumni, 0) AS gap
FROM demand d LEFT JOIN supply s ON s.company = d.company ORDER BY gap DESC;

-- 4. Event engagement: which kinds of events attract the most RSVPs?
SELECT e.kind, COUNT(DISTINCT e.id) AS events, COUNT(r.user_id) AS rsvps,
       ROUND(1.0 * COUNT(r.user_id) / COUNT(DISTINCT e.id), 1) AS avg_rsvps_per_event
FROM events e LEFT JOIN event_rsvps r ON r.event_id = e.id GROUP BY e.kind ORDER BY rsvps DESC;

-- 5. Most active mentors (window function RANK)
SELECT alumni_id, mentorships, RANK() OVER (ORDER BY mentorships DESC) AS rnk
FROM (SELECT alumni_id, COUNT(*) AS mentorships FROM mentorships WHERE status IN ('active', 'completed') GROUP BY alumni_id) t
ORDER BY rnk;
