import sqlite3
c = sqlite3.connect("data/jobbot.db")
for name in ("TalentCross", "Health Hue"):
    n = c.execute("update jobs set status='queued', skip_reason=NULL where company like ? and status='skipped'", (f"%{name}%",)).rowcount
    print(name, n, "empleo(s) a la cola")
c.commit()