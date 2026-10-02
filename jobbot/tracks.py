"""The three job tracks: search terms per board and a cheap title/tag prefilter.

The prefilter only decides whether a posting is worth an LLM scoring call. It
is deliberately loose; fit scoring makes the real decision.
"""

import re

TRACKS = {
    "demand_planning": {
        "queries": ["demand planning", "demand planner", "supply chain planning", "supply planner", "S&OP", "inventory planning"],
        "title": r"demand (plan|forecast)|supply (chain|planning|planner)|s&op|sales (and|&) operations|inventory (plan|analy|manag)|forecast|replenishment|production planner|planning analyst|master planner|procurement analyst|logistics analyst",
    },
    "data_analyst": {
        "queries": ["data analyst", "business intelligence", "BI analyst", "power bi", "analytics engineer", "reporting analyst", "data engineer"],
        "title": r"data analy|business intelligence|\bbi\b|analytics|power ?bi|tableau|reporting analyst|insights analyst|data engineer|business analyst|data scientist",
    },
    "ai_automation": {
        "queries": ["ai automation", "automation specialist", "n8n", "ai agent", "workflow automation", "llm engineer", "chatbot"],
        "title": r"automation|n8n|make\.com|zapier|ai agent|agentic|\bllm\b|prompt engineer|ai (engineer|specialist|consultant|developer)|chatbot|voicebot|workflow|\brpa\b|gen ?ai|generative",
    },
}

_COMPILED = {k: re.compile(v["title"], re.I) for k, v in TRACKS.items()}


def match_tracks(*texts: str) -> list[str]:
    blob = " ".join(t for t in texts if t)
    return [k for k, rx in _COMPILED.items() if rx.search(blob)]


def all_queries() -> list[str]:
    seen, out = set(), []
    for t in TRACKS.values():
        for q in t["queries"]:
            if q.lower() not in seen:
                seen.add(q.lower())
                out.append(q)
    return out
