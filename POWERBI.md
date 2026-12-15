# Power BI dashboard for Alumni Connect (for admins and the placement cell)

The portal exports anonymous datasets (ids and attributes only: no emails, names, passwords or messages).
Build the report in **Power BI Desktop** (free, Windows only), then optionally publish and embed it.

## 1. Get the data
- **From the live site:** log in as admin, open Admin > "Data for Power BI", download the 7 CSV files.
- **From the command line:** `python export_csv.py powerbi_data` (uses `DATABASE_URL` if set, otherwise the local SQLite file).
- **Direct database (optional):** run `reporting_views.sql` once, then in Power BI use Get data > PostgreSQL database with the read-only `powerbi_reader` login. It can see only the `rpt_*` views.

## 2. Load and model
Get data > Text/CSV for each file. In Power Query set `created_at`, `joined_at` and `starts_at` to Date/Time.
Create these relationships (many-to-one, single direction):

| From (many) | To (one) |
|---|---|
| connections[alumni_id] | alumni[alumni_id] |
| connections[student_id] | students[student_id] |
| mentorships[alumni_id] | alumni[alumni_id] |
| mentorships[student_id] | students[student_id] |
| skills[alumni_id] | alumni[alumni_id] |
| event_rsvps[event_id] | events[id] |

## 3. Measures (Modeling > New measure)
```
Total Alumni = DISTINCTCOUNT(alumni[alumni_id])
Mentors Available = CALCULATE([Total Alumni], alumni[open_to_mentor] = 1)
Total Students = DISTINCTCOUNT(students[student_id])
Connection Requests = COUNTROWS(connections)
Acceptance Rate =
  DIVIDE(
    CALCULATE(COUNTROWS(connections), connections[status] = "accepted"),
    CALCULATE(COUNTROWS(connections), connections[status] <> "pending")
  )
Active Mentorships = CALCULATE(COUNTROWS(mentorships), mentorships[status] = "active")
Mentorship Completion Rate =
  DIVIDE(
    CALCULATE(COUNTROWS(mentorships), mentorships[status] = "completed"),
    CALCULATE(COUNTROWS(mentorships), mentorships[status] IN {"active", "completed"})
  )
Goal Completion = DIVIDE(SUM(mentorships[goals_done]), SUM(mentorships[goals_total]))
Avg Mentor Rating = AVERAGE(mentorships[rating])
Event Fill Rate =
  DIVIDE(
    CALCULATE(SUM(events[rsvps]), events[capacity] > 0),
    CALCULATE(SUM(events[capacity]), events[capacity] > 0)
  )
```
Format the rate measures as percentages. Capacity 0 means unlimited, which is why fill rate filters it out.
These measures are written from the data model and have not been run in Power BI: check each one when you build it.

## 4. Pages to build
1. **Overview:** cards (Total Alumni, Total Students, Mentors Available, Acceptance Rate, Active Mentorships); alumni by batch (column); role_category (donut); top 10 companies (bar). Slicers: batch, branch.
2. **Careers and skills:** top skills (bar of skills[skill] count); company by role_category (matrix); alumni by location (bar).
3. **Mentorship funnel:** requests by status (funnel); Goal Completion, Mentorship Completion Rate, Avg Mentor Rating (cards); sessions_held against goals_done (scatter).
4. **Engagement:** connections by month and status (stacked column); event rsvps against capacity (clustered bar) with Event Fill Rate; RSVPs by attendee_role.

Pair each page with a written finding and a recommendation. `analysis.sql` has the SQL versions of the funnel, demand-versus-supply and engagement questions.

## 5. Share it
- **Always possible:** commit the `.pbix` file and 4 screenshots to GitHub and put them in your README.
- **Publish to the Power BI service:** needs a Power BI account from a **work or school email** (personal Gmail or Outlook addresses are not accepted). Your college email may or may not be on a Microsoft 365 tenant, so check.
- **Embed in the portal:** in the service use File > Embed report > Publish to web (public), copy the link, and set `POWERBI_EMBED_URL` on Render. The portal then shows an **Insights** page. Microsoft's documentation says creating the code needs a Pro or Premium-per-user licence, and an admin can disable the feature, so confirm what your account allows.
- **Warning:** Publish to web makes the report public to anyone with the link. Use it only with the demo or aggregated data, never real student records.
