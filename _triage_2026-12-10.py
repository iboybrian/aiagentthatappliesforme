"""Triage of data/needs_review.jsonl after the 2026-12-10 run.

Only actions that direct textual evidence supports:
- 4 Jobgether/Lever apply pages: real 404 "posting ... closed or removed" -> skip_job + mark_resolved.
- job 3386 (CI&T): application #43 already submitted -> mark_resolved.
- jobs 1/4: J0/J3 debug lines with fake URLs u0/u3 -> mark_resolved (noise cleanup).
- 3072/3017/2944: previous 'posting removed' skip had no support (Cloudflare challenge, not 404) -> back to queue.
- 3172/3160/2759: live LatoJobs postings whose CTA is 'Postularme en el sitio de la empresa'
  (company site), not an Apply button the resolver knows -> leave queued, annotate, stay pending.
- 2216/3145/3072/3017/2944: Himalayas Cloudflare/login wall -> stay pending, re-login, never skipped as dead.
"""
import shutil
from jobbot import db, review

shutil.copy("data/needs_review.jsonl", "data/needs_review.pre-2026-12-10.jsonl")
conn = db.connect("data/jobbot.db")

SKIP_404 = {
    3425: "https://jobs.lever.co/jobgether/619bf20e-3f58-45d6-be2a-f13f9ad036d9/apply",
    3437: "https://jobs.lever.co/jobgether/5168a8d0-e8fe-47e3-98ba-dccc32c18ac8/apply",
    3489: "https://jobs.lever.co/jobgether/1a429774-b962-4216-a895-0a0a9258e693/apply",
    3540: "https://jobs.lever.co/jobgether/76f5536d-47a0-4c30-bf6e-7361f6bedaf8/apply",
}
for jid, url in SKIP_404.items():
    reason = ("404 textual en la página de aplicar de Lever: 'Sorry, we couldn't find anything here. "
              "The job posting you're looking for might have closed, or it has been removed. (404 error).' "
              f"URL: {url}")
    db.skip_job(conn, jid, reason)
    n = review.mark_resolved(jid, "skip_job por 404 real en la página de aplicar (posting cerrado/eliminado); "
                                 "la página dijo literalmente que el empleo puede estar cerrado o eliminado.")
    print(f"job {jid}: skipped + {n} review entries resolved")

# 3386: the CI&T application was already submitted; the Telegram 400 was an earlier attempt.
n = review.mark_resolved(3386, "Application #43 submitted (submitted_at 2026-12-10T04:19:20Z); el error de "
                              "Telegram 400 era de un intento anterior y ya aplica.")
print(f"job 3386: {n} review entries resolved (application ya enviada)")

# Jobs 1/4: J0/J3 debug artifacts (fake urls u0/u3), not real vacancies.
for jid in (1, 4):
    n = review.mark_resolved(jid, "Línea de depuración (J0/J3, URL ficticia u0/u3), no es una vacante real; "
                                 "se cierra para limpiar la revisión.")
    print(f"job {jid}: {n} debug entries resolved")

# Himalayas postings whose earlier 'posting removed' skip had no support: Cloudflare challenge, not 404.
for jid in (3072, 3017, 2944):
    conn.execute("UPDATE jobs SET status='queued', skip_reason=NULL, note=? WHERE id=?",
                 ("Re-colocada en cola 2026-12-10: el skip 'posting removed' no tenía respaldo; la página "
                  "muestra challenge de Cloudflare, no 404. Requiere re-login en himalayas.app.", jid))
    conn.commit()
    print(f"job {jid}: back to queued (was skipped 'posting removed' without support)")

# Live LatoJobs postings: the CTA is 'Postularme en el sitio de la empresa' (company site),
# not an Apply button the resolver recognises. Keep queued; document, do not skip.
for jid, cta in (
    (3172, "Postularme en el sitio de la empresa"),
    (3160, "Candidatar-se no site da empresa"),
    (2759, "Postularme en el sitio de la empresa"),
):
    conn.execute("UPDATE jobs SET note=? WHERE id=?",
                 (f"Publicación viva en LatoJobs; el CTA es '{cta}' (sitio de la empresa), no un botón "
                  f"Apply que el resolver detecte. Requiere revisión/manual o soporte nuevo en el resolver. "
                  f"No se skipea: la vacante está abierta.", jid))
    conn.commit()
    print(f"job {jid}: note added (live posting, company-site CTA)")

print("\n--- verification ---")
for jid in sorted(set(SKIP_404) | {3386, 1, 4, 3072, 3017, 2944, 3172, 3160, 2759}):
    r = conn.execute("SELECT id, title, status, skip_reason FROM jobs WHERE id=?", (jid,)).fetchone()
    print(jid, r["status"], "|", (r["skip_reason"] or "")[:80])