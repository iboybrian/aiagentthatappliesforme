"""The whole pipeline in one command.

    python -m jobbot.run                 # send what you approved, search, score, resolve, draft for approval
    python -m jobbot.run --search-only   # only search + score (no browser): safe for Task Scheduler at night

Stages, in order (each is the same command you can run by hand):
  1. decide   - read your Telegram taps and send the applications you approved
  2. discover - fetch new postings from the boards
  3. score    - fit score against the resumes; >= 50 goes to the queue
  4. resolve  - find each posting's real application form (opens Chrome; a human check waits for you)
  5. draft    - fill what can be filled and send each one to Telegram for your Aceptar/Rechazar

Nothing is ever sent without your Aceptar on Telegram. A stage that fails is reported and the next
one still runs; Ctrl+C stops everything (postings not processed yet stay queued).
"""

import argparse
import subprocess
import sys

BROWSER = {"decide", "resolve", "draft"}


def stages(args) -> list[list[str]]:
    plan = [["decide"], ["discover", "--pages", str(args.pages)], ["score", "--limit", str(args.score_limit)],
            ["resolve", "--limit", str(args.resolve_limit)], ["draft", "--limit", str(args.draft_limit)]]
    if args.search_only:
        plan = [s for s in plan if s[0] not in BROWSER]
    return plan


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--search-only", action="store_true", help="discover + score only; never opens a browser")
    ap.add_argument("--pages", type=int, default=4)
    ap.add_argument("--score-limit", type=int, default=60)
    ap.add_argument("--resolve-limit", type=int, default=20)
    ap.add_argument("--draft-limit", type=int, default=5)
    args = ap.parse_args()
    results = []
    for name, *extra in stages(args):
        print(f"\n===== {name} {' '.join(extra)} =====", flush=True)
        try:
            code = subprocess.run([sys.executable, "-m", f"jobbot.{name}", *extra]).returncode
        except KeyboardInterrupt:
            print("\nStopped with Ctrl+C.")
            return 130
        results.append((name, code))
    print("\n===== summary =====")
    for name, code in results:
        print(f"  {name:9s} {'ok' if code == 0 else f'FAILED (exit {code})'}")
    return 0 if all(c == 0 for _, c in results) else 1


if __name__ == "__main__":
    sys.exit(main())
