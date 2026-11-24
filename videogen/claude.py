"""Calls to Claude (Anthropic): answers checked against a schema, and research with web search.
"""

from __future__ import annotations

from pydantic import BaseModel


_client = None


def anthropic_client():
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment
    return _client


def check_stop(resp, task: str) -> None:
    """Turn a declined or truncated answer into a clear error instead of a JSON parsing failure."""
    if resp.stop_reason == "refusal":
        details = getattr(resp, "stop_details", None)
        why = getattr(details, "explanation", None) or "no reason given"
        raise RuntimeError(f"Claude declined to {task}: {why}")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError(f"Claude's answer was cut off while trying to {task}. Raise max_tokens for this call (videogen/).")


def response_text(resp) -> str:
    return "".join(block.text for block in resp.content if block.type == "text")


def claude_json(model: str, system: str, prompt: str, schema: type[BaseModel], max_tokens: int = 16000):
    """Ask Claude for an answer that must match a Pydantic schema (structured outputs)."""
    resp = anthropic_client().messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": prompt}],
        output_config={"format": {"type": "json_schema", "schema": schema.model_json_schema()}},
    )
    check_stop(resp, f"produce the {schema.__name__.lower()}")
    text = response_text(resp)
    try:
        return schema.model_validate_json(text)
    except ValueError as e:
        raise RuntimeError(f"Claude's answer did not match the {schema.__name__} schema: {e}\n{text[:500]}") from e


def claude_research(model: str, system: str, prompt: str, max_searches: int,
                    effort: str = "high", max_tokens: int = 16000) -> tuple[str, int]:
    """Free-text answer, with Anthropic's web search tool when max_searches > 0. Returns (text, searches)."""
    extra = {}
    if max_searches > 0:
        extra["tools"] = [{"type": "web_search_20260209", "name": "web_search", "max_uses": max_searches}]
    messages = [{"role": "user", "content": prompt}]
    searches = 0
    for _ in range(8):
        resp = anthropic_client().messages.create(
            model=model, max_tokens=max_tokens, system=system, messages=messages,
            output_config={"effort": effort}, **extra)
        searches += sum(1 for block in resp.content if block.type == "server_tool_use")
        if resp.stop_reason == "pause_turn":   # server-side search loop paused; send it back to continue
            messages.append({"role": "assistant", "content": resp.content})
            continue
        break
    check_stop(resp, "fact-check the script")
    return response_text(resp), searches
