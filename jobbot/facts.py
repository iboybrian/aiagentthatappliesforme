"""Load candidate_facts.yaml and report what is still unfilled.

    python -m jobbot.facts            # list TODO / CONFIRM / unconfirmed items

The bot only answers from this file. A TODO or CONFIRM value, or an entry with
`confirmed: false`, counts as missing and is asked on Telegram instead of used.
"""

import re
import sys
from datetime import date
from pathlib import Path

import yaml

PLACEHOLDER = re.compile(r"^\s*(TODO|CONFIRM)\b")
DEFAULT_PATH = "candidate_facts.yaml"


def load(path: str | Path = DEFAULT_PATH) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def _walk(node, path=""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _walk(v, f"{path}.{k}" if path else str(k))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk(v, f"{path}[{i}]")
    else:
        yield path, node


def problems(facts: dict) -> list[tuple[str, str]]:
    """(path, why) for every placeholder or unconfirmed entry."""
    out = [(p, str(v)) for p, v in _walk(facts) if isinstance(v, str) and PLACEHOLDER.match(v)]
    for section in ("skills", "claimed_years"):
        for name, entry in (facts.get(section) or {}).items():
            if isinstance(entry, dict) and entry.get("confirmed") is False:
                out.append((f"{section}.{name}", "confirmed: false"))
    return out


def years(facts: dict, skill: str, today: date | None = None) -> float | None:
    """Years of experience from `since` (YYYY-MM), or None if unknown/unconfirmed."""
    entry = (facts.get("skills") or {}).get(skill)
    if not isinstance(entry, dict) or entry.get("confirmed") is False:
        return None
    m = re.match(r"^(\d{4})-(\d{2})$", str(entry.get("since", "")))
    if not m:
        return None
    today = today or date.today()
    months = (today.year - int(m[1])) * 12 + (today.month - int(m[2]))
    return round(max(months, 0) / 12, 1)


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PATH
    if not Path(path).exists():
        print(f"{path} not found. Run: copy facts.draft.yaml {DEFAULT_PATH}")
        return 2
    facts = load(path)
    probs = problems(facts)
    if not probs:
        print("No TODO / CONFIRM items left.")
        return 0
    print(f"{len(probs)} item(s) still to fill or confirm in {path}:\n")
    for p, why in probs:
        print(f"  {p:55s} {why[:70]}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
