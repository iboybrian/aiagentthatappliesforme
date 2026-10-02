"""The one place that talks to the language model.

DeepSeek's API is OpenAI-compatible, so the `openai` package is used with a
different base_url. Everything else in the bot calls complete_json() and never
imports a provider SDK, so switching provider later touches only this file.

.env settings:
    DEEPSEEK_API_KEY=...                  required
    LLM_MODEL=deepseek-flash              optional
    LLM_BASE_URL=https://api.deepseek.com optional

Self-check (lists the models your key can use, then makes one tiny call):
    python -m jobbot.llm
"""

import os
import sys
from dataclasses import dataclass

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-flash"


class LLMError(Exception):
    pass


@dataclass
class Usage:
    input: int = 0
    output: int = 0
    cached: int = 0


def model_name() -> str:
    return os.environ.get("LLM_MODEL", DEFAULT_MODEL)


def make_client():
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise LLMError("DEEPSEEK_API_KEY not found. Put it in a file named .env in the project folder.")
    from openai import OpenAI
    return OpenAI(api_key=key, base_url=os.environ.get("LLM_BASE_URL", DEFAULT_BASE_URL), max_retries=3, timeout=120)


def complete_json(client, model: str, system: str, user: str, max_tokens: int = 8000):
    """One JSON-mode call. Returns (text, Usage). Raises LLMError on empty or cut-off replies."""
    resp = client.chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        response_format={"type": "json_object"},
        max_tokens=max_tokens,
        temperature=0,
    )
    choice = resp.choices[0]
    if choice.finish_reason == "length":
        raise LLMError("reply cut off at max_tokens")
    text = (choice.message.content or "").strip()
    if not text:
        raise LLMError("empty reply")  # JSON mode occasionally returns nothing; callers retry
    u = resp.usage
    return text, Usage(
        input=getattr(u, "prompt_tokens", 0) or 0,
        output=getattr(u, "completion_tokens", 0) or 0,
        cached=getattr(u, "prompt_cache_hit_tokens", 0) or 0,
    )


def main() -> int:
    from jobbot.env import load_env
    load_env()
    try:
        client = make_client()
    except LLMError as e:
        print(e)
        return 2
    model = model_name()
    try:
        available = sorted(m.id for m in client.models.list().data)
        print("Models available to your key:", ", ".join(available))
        if model not in available:
            print(f"\nWARNING: LLM_MODEL '{model}' is not in that list. Set LLM_MODEL in .env to one of them.")
    except Exception as e:
        print("Could not list models:", str(e)[:150])
    try:
        text, usage = complete_json(client, model, 'Reply with this JSON object: {"ok": true}', "ping", max_tokens=50)
        print(f"\nTest call with '{model}' worked: {text}  (tokens in={usage.input}, out={usage.output})")
        return 0
    except Exception as e:
        print(f"\nTest call with '{model}' FAILED: {str(e)[:300]}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
