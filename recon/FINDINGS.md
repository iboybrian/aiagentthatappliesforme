# Recon findings (2026-09-26, round 1)

Run from a cloud container (datacenter IP). Home-PC behavior may differ,
especially for Cloudflare checks.

## Per board

| Board | Discovery source | Where Apply goes | Login to apply | Bot protection seen |
|---|---|---|---|---|
| We Work Remotely | HTML listing pages | External ATS (Sticker Mule posting -> `jobs.ashbyhq.com`) | No | Cloudflare challenge on some posting pages from a cloud IP; plain curl always blocked |
| GetOnBrd | Public JSON API `getonbrd.com/api/v0/...` (has `remote_modality`, `countries`, salary) | Native form `www.getonbrd.com/jobs/<slug>/applications/new` | Yes (not yet inspected) | Page bundles `SafeInvisibleReCAPTCHA` |
| Himalayas | Public JSON API `himalayas.app/jobs/api` (cursor paging; has `locationRestrictions`, `timezoneRestrictions`, salary) | Himalayas job page, then external ATS (not verified: HTML is behind Cloudflare) | Unknown | Cloudflare 403 on HTML pages from a cloud IP; API is open |
| BuiltIn | HTML listing pages; job page embeds `Builtin.jobPostInit({...})` JSON with `applyUrl` and `isEasyApply` | `?handler=ApplyRedirect` -> login wall (`applyRequired=true`) for non-Easy-Apply; some postings are native Easy Apply | Yes (BuiltIn account, Google One Tap) | None seen |
| n8n Community | Discourse JSON `community.n8n.io/c/jobs/13.json`, `/t/<id>.json` | No form. DM, email, public thread reply, or Loom video | Forum account for DM/reply | None |
| Torre | not reached (`app.torre.ai` blocked) | | | |
| LatoJobs | not reached (`www.latojobs.com` blocked) | | | |
| RemoteRocketship | not reached (`www.remoterocketship.com` blocked) | | | |

ATS form hosts (`jobs.ashbyhq.com`, `boards.greenhouse.io`, `job-boards.greenhouse.io`,
`jobs.lever.co`, `apply.workable.com`) were still blocked, so no ATS form has been
inspected yet.

## Location eligibility (Guatemala-based candidate)

- Himalayas, newest 300 jobs, all categories: 51% US and/or Canada only, 43% other
  specific countries only, 6% no restriction, 0% listing Guatemala or a LatAm region.
- GetOnBrd, 336 recent jobs across data/AI/devops/programming: 17% `fully_remote`
  (open anywhere), 29% `remote_local` (remote inside one country), rest hybrid/on-site.
- BuiltIn "remote" postings often say "Hiring Remotely in <US city>", meaning US only.

## Engineering notes

- Headless Chromium's default UA ("HeadlessChrome") gets Cloudflare-blocked; a normal
  Chrome UA is needed. Python's default urllib UA is also blocked on Himalayas.
- Full-page screenshots hang when a font CDN is unreachable; use a timeout.
