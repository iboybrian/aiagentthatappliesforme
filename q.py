import sqlite3
c = sqlite3.connect("data/jobbot.db")
print("--- paused ---")
for r in c.execute("""select j.id, j.company, j.title, q.kind, q.field_label, q.prompt, q.answered_at
                      from jobs j left join pending_questions q on q.job_id=j.id
                      where j.status='paused'"""):
    print(r)
print("--- skip reasons ---")
for r in c.execute("""select substr(skip_reason,1,60) r, count(*) n from jobs
                      where status='skipped' group by r order by n desc limit 15"""):
    print(r)