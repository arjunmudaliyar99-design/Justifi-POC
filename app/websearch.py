"""Web search through Claude's own search tool, limited to the legal sites we name.

Links are taken from the tool's results, never from what the model writes, so a made-up link can't get in.
"""
import os

import anthropic

MODEL = os.getenv("JUSTIFI_MODEL", "claude-haiku-5-5")
client = anthropic.Anthropic()


class SearchFailed(ValueError):
    pass


def run(prompt: str, domains: list[str], max_uses: int = 3) -> tuple[list[dict], str]:
    """Return ([{title, url}] in result order, the model's closing text)."""
    messages = [{"role": "user", "content": prompt}]
    tools = [{"type": "web_search_20250305", "name": "web_search", "max_uses": max_uses, "allowed_domains": domains}]
    hits, text, error = {}, "", ""
    for _ in range(3):  # a long search can pause and be resumed
        r = client.messages.create(model=MODEL, max_tokens=8000, output_config={"effort": "low"},
                                   tools=tools, messages=messages)
        for b in r.content:
            if b.type == "web_search_tool_result":
                if isinstance(b.content, list):
                    for x in b.content:
                        hits.setdefault(x.url, {"title": x.title, "url": x.url})
                else:
                    error = b.content.error_code
            elif b.type == "text":
                text += b.text
        if r.stop_reason != "pause_turn":
            break
        messages.append({"role": "assistant", "content": r.content})
    if error and not hits:
        raise SearchFailed(f"Web search failed ({error}).")
    return list(hits.values()), text
