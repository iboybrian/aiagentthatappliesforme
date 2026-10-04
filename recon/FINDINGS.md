# Recon findings

Run from a cloud container (datacenter IP, US-region). Home-PC behavior may
differ, especially Cloudflare/bot-detection checks, which tend to trust
residential IPs more.

## Round 2 update (2026-09-27): real ATS forms inspected

### Greenhouse — `job-boards.greenhouse.io/<company>/jobs/<id>` (real Anthropic posting)

Fully reachable, no login wall, no CAPTCHA rendered on the form itself
(reCAPTCHA script is bundled but invisible — likely fires only on suspicious
submits). 35 fields, 22 required. Confirms nearly every gotcha in your brief:

- **Custom comboboxes, not native `<select>`**: every "Select..." dropdown
  (specialty, sponsorship, relocation, arbitration agreement, gender, race,
  veteran status) is a styled div, not a real `<select>`. Needs click-to-open,
  then click the matching `[role=option]` — my generic recon script mislabels
  these as blank `input` fields, which is expected; the real filler needs a
  Greenhouse-specific selector strategy, not a generic one.
- **Open-ended text questions**: "Why Anthropic?" (hints at 200–400 words),
  "Additional Information", "What is the address you plan on working from?".
  These need your facts file + LLM drafting, logged in full in the audit.
- **A new category your spec didn't name: legal-agreement questions.**
  "Please read the arbitration agreement... Agreement to Arbitrate*" is a
  required dropdown gating a legal waiver, separate from a
  skill/fact/protected-attribute question. **Decision needed:** default to
  the company's stated default (usually "I agree" — declining often blocks
  submission entirely), or always route to Telegram like a protected-attribute
  question? My recommendation: treat any binding legal/policy waiver
  (arbitration, background-check consent, non-compete acknowledgment) as a
  Telegram case on first sighting per company, then remember your answer in
  the facts file — same mechanism as a missing fact, but flagged as
  "legal", not "missing", in the Telegram message so you know it's not a
  skip-if-declined situation.
- **EEO/self-ID section at the bottom**: Gender, Hispanic/Latino, Race,
  Veteran status, disability status — all optional, all comboboxes with a
  "Decline to self-identify" option where offered. Per your rule, these are
  always left to Telegram — confirmed this is a recurring, predictable
  section (same wording/order across most Greenhouse boards), so the filler
  can special-case "leave the entire EEO block blank" without ever asking you
  about it a second time, rather than pausing per-question. Recommend this
  block never even generates a Telegram ping — it's blank-by-default, not
  missing-fact.
- **File upload has extra chooser buttons** (Dropbox, Google Drive, "Enter
  manually" paste-text) beside the plain file input. The filler should only
  ever use the native file input via Playwright's `set_input_files` on your
  local resume PDF — never touch the Dropbox/Google Drive pickers (those are
  OAuth flows we should never automate).

### Lever — `jobs.lever.co/<company>/<id>/apply` (real Ro Health posting)

Reachable, no login wall. 19 fields, 7 required, native `<select>` elements
(a real dropdown, easier than Greenhouse's). **No CAPTCHA widget rendered
on-page** for this posting, despite hCaptcha/reCAPTCHA scripts being bundled
defensively — meaning Lever's CAPTCHA is likely invisible/behavior-scored and
may only trigger a visible challenge after a submit attempt looks
bot-like. Practical takeaway for the filler: don't rule Lever out up front,
but check for a challenge iframe appearing immediately after clicking
Submit, and if one appears, treat it exactly like your CAPTCHA rule — pause,
screenshot, Telegram, don't attempt to solve. Standard fields: name, email,
phone, current company, LinkedIn/GitHub/portfolio URLs, sponsorship
(free text, not a toggle), expected compensation (free text), specialty
(native select), then the same EEO block (Gender/Race/Veteran, all
optional selects with "Decline to self-identify").

### Ashby — `jobs.ashbyhq.com/<company>/<id>/application` (real Sticker Mule posting)

Works now that `app.ashbyhq.com` is reachable. The posting page has an
"Apply for this Job" button that opens `/application`, a client-rendered
form. 10 fields, 9 required: name, email, resume (native file input), location
(plain text, not an autocomplete), and company-specific open-text questions
(here: "What agents would you recommend building for Sticker Mule?", "What
agents have you built?", a code-sample link, a GitHub link). reCAPTCHA script is
bundled but nothing visible. No login. Plain inputs, so this is the easiest
filler of the three so far. The catch is the custom questions: Ashby forms are
mostly company-written essays, so they hit the facts file and LLM path hard,
and a required GitHub/code-sample link you don't have is a Telegram case.

### Workable — not yet confirmed

`apply.workable.com` itself responds but I couldn't find a live posting ID
in this pass (one guessed ID came back as expired/invalid). Low priority —
Workable is common but the two other ATSs cover more of your target
companies' listings so far. Will pick one up opportunistically in v1 dev.

### GetOnBrd — apply wizard (steps 1-2 of 3 seen, from logged-in saved pages)

Posting: `/jobs/<slug>/applications/new`. Needs login (otherwise redirects to
`/webpros/login`). 3-step wizard: Experiencia, Información básica, Vista previa.
Plain multipart POSTs with a Rails CSRF token (`data-turbo="false"`, full page
load per step). **Clicking "Siguiente" on step 1 creates a draft application**
(step 2's form action carries an application id), so recon and shadow-mode runs
leave drafts behind unless the filler cleans up or reuses them.

Step 1 (`?step=experience`): two rich-text editors (`<lexxy-editor>`,
contenteditable) mirrored into hidden inputs `job_application[professional_background]`
(300-2000 chars) and `[academic_background]` (100-2000). Both come **prefilled
from the saved GetOnBrd profile**, so the filler normally just advances.

Step 2 (`step=basic`):
- `job_application[resume_id]` (required, native `<select>`): picks from CVs
  already uploaded to the GetOnBrd profile. Brian's profile has three; none is
  the demand-planning CV. A new file can be uploaded in a modal
  (`resume[file]`, pdf/doc/docx/rtf/txt, max 5MB). **The modal also has two
  checkboxes, "use as my default CV" and "update my profile with this CV".
  Both change the profile and must stay unchecked.**
- `job_application[expected_salary]` (required, `type=number`): USD per month,
  `step=50`, `max=50000`, plus `data-max-salary="4200.0"` which looks like the
  posting's own ceiling. A stepper-style number input, so `fill()` works but
  the value must be a multiple of 50 (2500 qualifies).
- `job_application[reason_to_apply]` (required textarea, 50-1000 chars):
  company-specific ("why Niuro?"). Needs the job description plus facts; the
  riskiest field for invented claims.
- `webpro[visible_for_companies]` checkbox: profile privacy setting; never touch.
- Hidden `answers` input again, empty here: employer questions apparently
  appear only on some postings.
- No CAPTCHA markup on steps 1-2. Submit button: "Siguiente: Revisar y enviar".

Not seen: step 3 (preview + final submit). The "Tus postulaciones" page is a
plain list.

### Torre — discovery works via public API; the apply UI is a Flutter canvas app

- **Discovery:** `POST https://search.torre.co/opportunities/_search` is public
  and returned 2,616 remote results for "data analyst". Each result carries
  `remote`, `compensation`, `deadline`, `status`, `skills`, `questions`,
  `quickApply` and, for outside jobs, `externalApplicationUrl`.
- **Stale listings:** two of three sample results had a `deadline` in the past
  (2026-03-04) while `status` still said `open`. Discovery has to filter on
  `deadline` itself.
- **Jobs with `externalApplicationUrl`:** discovery only; the apply happens on
  the company's ATS, so the Greenhouse/Lever/Ashby fillers handle them.
- **Native Torre apply (`quickApply`):** the web app at `torre.ai/app/...` is
  Flutter (CanvasKit). It draws to a canvas, so there are no DOM inputs to
  select. Playwright can only drive it through Flutter's accessibility tree
  (the "Enable accessibility" placeholder), which is fragile and untested here.
  Also needs your login. Treat native Torre apply as the most automation-hostile
  piece of the whole project: v1 does discovery only, and the native apply is a
  v2 experiment once the rest works.

### LatoJobs — confirmed: link-out aggregator, not a native form

Clicking "Apply" opens an interstitial ("Just 30 seconds before you apply")
nudging you to create a LatoJobs candidate account, but has a **"Continue to
[Company] without an account"** link that goes straight to the real posting
(in the sample case, iFood's own career site). So LatoJobs needs its own
discovery module (it lists Guatemala and other LatAm countries explicitly —
best regional fit of any board so far) but the actual apply form is
whatever ATS the target company uses — same downstream Greenhouse/Lever/etc.
fillers apply.

### RemoteRocketship — confirmed: apply link is hidden behind forced signup

Worse than LatoJobs: there's no "continue without an account" option. The
job page shows a modal — "Sign up to apply to this job" — and the actual
outbound apply link is not present in the page until you create a
RemoteRocketship account and log in. This means using it at all requires
creating and maintaining a throwaway login for a service whose core pitch is
"jobs you won't find elsewhere," which cuts against low-friction, and adds
one more account to keep credentials for. **Recommendation: drop
RemoteRocketship from v1.** It adds an account-management burden for a board
that (based on the sample) skews toward non-remote-eligible listings (the US
state-specific, non-technical roles like "Service Technician") rather than
your three tracks.

### n8n Community forum — confirmed: no forms, ever

Discourse JSON API (`community.n8n.io/c/jobs/13.json`,
`/t/<id>.json`) lists postings cleanly with tags, but every posting in the
sample asks candidates to apply by DM, email, a public thread reply, or a
Loom video — never a form. Auto-replying publicly under your name in threads
with 100+ replies would look like spam and isn't a form-fill task at all.
**Recommendation: discovery-only in v1** — save matches to SQLite, you apply
by hand (DM/email/Loom, whichever that posting asks for).

## Round 1 findings (2026-09-26): still valid

- Himalayas and GetOnBrd both expose public JSON APIs with location/salary
  fields — no scraping needed for discovery on those two.
- WWR job pages sometimes now show "Create an account to view full job
  details" instead of an apply link (seen on 2 of 3 sampled postings in round
  2, vs. 0 of 2 in round 1 — this may be per-listing, e.g. premium/sponsored
  postings, or a rollout since round 1). The filler needs to treat this as
  "skip, log as blocked" rather than treating every WWR post as
  guaranteed-reachable.
- BuiltIn needs its own account before the apply link resolves (same
  "requires login" pattern as GetOnBrd/RemoteRocketship, but Easy Apply
  postings, `isEasyApply: true` in the page's embedded JSON, skip the wall).
- Headless Chromium's default UA ("HeadlessChrome") gets Cloudflare-blocked;
  a normal Chrome UA is required everywhere. Full-page screenshots need a
  timeout in case a font CDN is unreachable.

## Location eligibility (Guatemala-based candidate) — unchanged from round 1

- Himalayas, newest 300 jobs, all categories: 51% US and/or Canada only, 43%
  other specific countries only, 6% no restriction, 0% listing Guatemala or a
  LatAm region.
- GetOnBrd, 336 recent jobs across data/AI/devops/programming: 17%
  `fully_remote` (open anywhere), 29% `remote_local` (remote inside one
  country), rest hybrid/on-site.
- LatoJobs is the one board that explicitly organizes by LatAm country
  (Guatemala, Brazil, Mexico, Argentina, Colombia, ...) — likely the best
  eligibility hit rate of the six, though this wasn't measured numerically.

## Network

All hosts needed so far are now allowed. Still denied and not needed: `boards.greenhouse.io` (old Greenhouse host; `job-boards.greenhouse.io` is the current one).

## Engineering notes

- Custom "Select..." comboboxes (Greenhouse) need a per-ATS click-then-pick
  strategy; the generic recon walker correctly flags them as unlabeled inputs
  — that's a signal to write ATS-specific selectors, not a bug to fix in the
  generic scanner.
- File inputs: always use the plain native `<input type=file>` via
  Playwright's `set_input_files`; ignore Dropbox/Google Drive/paste-text
  alternatives next to it.
- EEO/self-identification blocks are near-identical across Greenhouse and
  Lever postings (Gender, Race/Ethnicity, Veteran status, sometimes
  disability) — can be hardcoded as "always skip, never ask" rather than
  triggering a Telegram message every time.


## Round 3 (2026-10-10): Himalayas job pages sit behind a Cloudflare human check

Seen from the cloud container and, per the user, on the home PC too: opening a
Himalayas job page shows "Performing security verification / Verify you are
human" (Cloudflare Turnstile checkbox) until a person clicks it. After that the
page loads normally. The first version of `jobbot.resolve` waited 4 seconds,
saw no Apply button and marked four good postings skipped. Fixed: a human check
pauses the posting and records a `captcha` pending question; the interactive run
waits up to 150s for a person to solve it in the visible window; a technical
failure leaves the posting queued. The bot never clicks the check itself.

Expectation (unverified): a solved check stores a clearance cookie in
`.browser-profile`, so one solve should cover several postings on the same site
for a while. The scheduled run therefore needs a Telegram ping when the
clearance has expired.

Follow-up (2026-10-04): on the home PC the checkbox kept coming back after
every click. That is Cloudflare spotting a Playwright-driven Chrome (the
automation flag and the debugger attached to the page). Fix: visible runs now
start installed Chrome as an ordinary program (`jobbot.browser.start`), open
each page while the bot is disconnected, watch the tab title from outside the
page, and connect only after the check is gone. Headless runs and tests can
still use Playwright's own launch (`JOBBOT_BROWSER=playwright` forces it).
