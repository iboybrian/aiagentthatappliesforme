"""The job tracks: search terms per board and a cheap title/tag prefilter.

The prefilter only decides whether a posting is worth an LLM scoring call. It
is deliberately loose; fit scoring makes the real decision. Titles come in
English and Spanish (GetOnBrd is mostly Spanish), so every track lists both.

A track is a search area, not a resume: the scorer still judges every posting
against the three resumes plus the recent roles in candidate_facts.yaml.
"""

import re

TRACKS = {
    "demand_planning": {
        "queries": ["demand planning", "demand planner", "supply chain planning", "supply planner", "S&OP", "inventory planning",
                    "planificación de demanda"],
        "title": r"demand (plan|forecast)|supply (chain|planning|planner)|s&op|sales (and|&) operations|inventory (plan|analy|manag|control)|"
                 r"forecast|replenishment|production planner|planning analyst|master planner|procurement analyst|logistics analyst|"
                 r"(buyer|factory|materials?|merchandise|allocation|assortment) planner|planner ?/ ?buyer|"
                 r"planificaci[oó]n|planeaci[oó]n|planeador|planificador|demanda|pron[oó]stico|abastecimiento|inventario|"
                 r"cadena de suministro",
    },
    "data_analyst": {
        "queries": ["data analyst", "business intelligence", "BI analyst", "power bi", "analytics engineer", "reporting analyst",
                    "data engineer", "analista de datos"],
        "title": r"data analy|business intelligence|\bbi\b|analytics|power ?bi|tableau|reporting analyst|insights analyst|data engineer|"
                 r"business analyst|data scientist|data (quality|governance)|"
                 r"analista de (datos|negocio|bi|inteligencia)|inteligencia de negocios|anal[ií]tica|ingenier[oa] de datos|"
                 r"cient[ií]fic[oa] de datos",
    },
    "ai_automation": {
        "queries": ["ai automation", "automation specialist", "n8n", "ai agent", "workflow automation", "llm engineer", "chatbot",
                    "automatización"],
        "title": r"automation|n8n|make\.com|zapier|ai agent|agentic|\bllm\b|prompt engineer|ai (engineer|specialist|consultant|developer)|"
                 r"chatbot|voicebot|workflow|\brpa\b|gen ?ai|generative|"
                 r"automatizaci[oó]n|automatizaciones|\bia\b|inteligencia artificial",
    },
    # Brian's current job at Office Depot (Regional Category Buyer). Scored against the demand-planning resume
    # plus the Office Depot buyer role from candidate_facts.yaml (see scoring.facts_summary).
    "buying_category": {
        "queries": ["category manager", "category buyer", "buyer", "purchasing analyst", "procurement specialist",
                    "merchandise planner", "comprador"],
        "title": r"\bbuyer\b|category (manager|management|analyst|specialist|lead)|merchandis|purchasing|procurement|"
                 r"sourcing (analyst|specialist)|comprador|compras|gerente de categor[ií]a",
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
