"""Calls to Claude (Anthropic): answers checked against a schema, and research with web search. Each call's
cost is worked out from the tokens it used and recorded in the project's costs.json (see costs.py).
"""

from __future__ import annotations

from pydantic import BaseModel

from . import config, costs


# Anthropic's list prices in USD per million tokens: input, output, 5-minute cache write, cache read
# (November 2026). A model missing here is still recorded, with its tokens but no price.
CLAUDE_PRICES = {
    "claude-fable-5-2": (8.00, 40.00, 10.00, 0.20),
    "claude-opus-5-5": (4.00, 20.00, 5.00, 0.20),
    "claude-opus-5": (5.00, 25.00, 6.25, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00, 2.50, 0.10),
    "claude-sonnet-5": (2.00, 10.00, 2.50, 0.20),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}
LONG_PROMPT = {"claude-haiku-5-5": (100_000, 5)}   # above this many prompt tokens, every rate is this many times higher
WEB_SEARCH_COST = 0.01   # USD per web search ($10 per 1,000)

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


def task_model(task: str) -> str:
    """The model that does this kind of call, from the settings."""
    return {"research": config.FACTCHECK_MODEL, "pick": config.VISION_MODEL, "motion": config.VISION_MODEL,
            "draw": config.DRAWING_MODEL or config.ANTHROPIC_MODEL}.get(task, config.ANTHROPIC_MODEL)


def usage_counts(usage) -> dict:
    """The billed amounts in a response's usage: tokens by kind, and web searches."""
    def num(obj, name):
        return int(getattr(obj, name, 0) or 0)
    cache = getattr(usage, "cache_creation", None)
    return {"input_tokens": num(usage, "input_tokens"), "output_tokens": num(usage, "output_tokens"),
            "cache_write_tokens": num(usage, "cache_creation_input_tokens"),
            "cache_write_1h_tokens": num(cache, "ephemeral_1h_input_tokens"),
            "cache_read_tokens": num(usage, "cache_read_input_tokens"),
            "searches": num(getattr(usage, "server_tool_use", None), "web_search_requests")}


def claude_usd(model: str, counts: dict) -> float | None:
    """What these amounts cost with this model (thinking is billed as output), or None for a model without a price."""
    if model not in CLAUDE_PRICES:
        return None
    inp, out, write, read = CLAUDE_PRICES[model]
    prompt = counts["input_tokens"] + counts["cache_write_tokens"] + counts["cache_read_tokens"]
    if model in LONG_PROMPT and prompt > LONG_PROMPT[model][0]:
        inp, out, write, read = (rate * LONG_PROMPT[model][1] for rate in (inp, out, write, read))
    hour = counts["cache_write_1h_tokens"]   # 1-hour cache writes cost twice the input rate
    tokens = (counts["input_tokens"] * inp + counts["output_tokens"] * out
              + (counts["cache_write_tokens"] - hour) * write + hour * inp * 2 + counts["cache_read_tokens"] * read)
    return tokens / 1_000_000 + counts["searches"] * WEB_SEARCH_COST


def usage_parts(model: str, usage) -> list[tuple[str, dict]]:
    """A response's billed amounts per model that ran. With `usage.iterations` (a server-side fallback, or a
    compaction), each attempt is counted at the model that made it (a compaction, which names none, at the model
    asked for); otherwise the whole usage belongs to `model`."""
    iterations = getattr(usage, "iterations", None) or []
    if not iterations:
        return [(model, usage_counts(usage))]
    parts = [(getattr(it, "model", None) or model, usage_counts(it)) for it in iterations]
    parts[-1][1]["searches"] += usage_counts(usage)["searches"]
    return parts


def record_usage(model: str, task: str, responses: list) -> float | None:
    """Record what these responses (one call, possibly continued) cost, in the project being charged: one entry per
    model that ran (a declined attempt and the fallback model's answer each at their own rates). Returns the cost in
    USD, or None when a model that ran has no price."""
    by_model: dict[str, dict] = {}
    for resp in responses:
        usage = getattr(resp, "usage", None)
        if usage is not None:
            for name, part in usage_parts(model, usage):
                counts = by_model.setdefault(str(name), {})
                for k, v in part.items():
                    counts[k] = counts.get(k, 0) + v
    total: float | None = 0.0
    for name, counts in by_model.items():
        details = {k: v for k, v in counts.items() if v or k in ("input_tokens", "output_tokens")}   # no empty counts
        usd = claude_usd(name, counts)
        costs.record_cost("Claude", task, costs.TASK_LABELS.get(task, task), usd=usd, model=name, **details)
        total = None if total is None or usd is None else total + usd
    return total if by_model else None


def claude_json(model: str, system: str, prompt: str, schema: type[BaseModel], max_tokens: int = 16000,
                task: str = ""):
    """Ask Claude for an answer that must match a Pydantic schema (structured outputs). `task` names the call
    in the video's costs (costs.TASK_LABELS)."""
    resp = anthropic_client().messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": prompt}],
        output_config={"format": {"type": "json_schema", "schema": schema.model_json_schema()}},
    )
    record_usage(model, task or schema.__name__.lower(), [resp])   # billed even if the answer is refused or cut off
    check_stop(resp, f"produce the {schema.__name__.lower()}")
    text = response_text(resp)
    try:
        return schema.model_validate_json(text)
    except ValueError as e:
        raise RuntimeError(f"Claude's answer did not match the {schema.__name__} schema: {e}\n{text[:500]}") from e


def claude_answer(model: str, system: str, messages: list, max_tokens: int = 16000, task: str = "",
                  doing: str = "answer"):
    """A plain answer to a conversation, as the response (no schema, and no tool forced, which these models refuse:
    the caller reads the text, checks it, and can ask again by adding the answer's content, unchanged, and what was
    wrong). The model thinks as much as the question needs; the answer is streamed, so a long one does not time out.
    `task` names the call in the video's costs; `doing` words a refusal or a cut-off answer."""
    with anthropic_client().messages.stream(model=model, max_tokens=max_tokens, system=system, messages=messages,
                                            thinking={"type": "adaptive"}) as stream:
        resp = stream.get_final_message()
    record_usage(model, task, [resp])   # billed even if the answer is refused or cut off
    check_stop(resp, doing)
    return resp


def claude_research(model: str, system: str, prompt: str, max_searches: int,
                    effort: str = "high", max_tokens: int = 16000, task: str = "research") -> tuple[str, int]:
    """Free-text answer, with Anthropic's web search tool when max_searches > 0. Returns (text, searches).
    A search loop that pauses is continued, and all its requests are recorded as one call."""
    extra = {}
    if max_searches > 0:
        extra["tools"] = [{"type": "web_search_20260209", "name": "web_search", "max_uses": max_searches}]
    messages = [{"role": "user", "content": prompt}]
    searches, responses = 0, []
    try:
        for _ in range(8):
            resp = anthropic_client().messages.create(
                model=model, max_tokens=max_tokens, system=system, messages=messages,
                output_config={"effort": effort}, **extra)
            responses.append(resp)
            searches += sum(1 for block in resp.content if block.type == "server_tool_use")
            if resp.stop_reason == "pause_turn":   # server-side search loop paused; send it back to continue
                messages.append({"role": "assistant", "content": resp.content})
                continue
            break
    finally:
        record_usage(model, task, responses)   # also what was spent before a request failed
    check_stop(resp, "fact-check the script")
    return response_text(resp), searches
