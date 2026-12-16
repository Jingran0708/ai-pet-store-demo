"""
services/ai_service.py
All OpenAI communication lives here.
To swap to a different LLM (Gemini, Claude, local model), only change this file.

Every failure (timeout, network, API error, empty reply) is raised as RuntimeError with
a message that is safe to show. The real reason goes to the server log only.
"""
import asyncio
import json

import httpx
from config import OPENAI_API_KEY, OPENAI_MODEL, OPENAI_MAX_TOKENS, OPENAI_TEMPERATURE

_URL = "https://api.openai.com/v1/chat/completions"
_TIMEOUT = httpx.Timeout(20, connect=5)
_UNAVAILABLE = "The assistant is temporarily unavailable."


async def _complete(payload: dict, attempts: int = 2) -> dict:
    """Send one request and return the assistant message. Retries brief outages once."""
    api_key = OPENAI_API_KEY.encode("ascii", errors="ignore").decode("ascii")
    payload = {
        "model": OPENAI_MODEL,
        "max_tokens": OPENAI_MAX_TOKENS,
        "temperature": OPENAI_TEMPERATURE,
        **payload,
    }
    for attempt in range(attempts):
        if attempt:
            await asyncio.sleep(0.6)
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
                response = await client.post(
                    _URL,
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json=payload,
                )
            data = response.json()
            if response.status_code == 200:
                return data["choices"][0]["message"]
            error = data.get("error") or {}
            print(f"[ai] attempt {attempt + 1}: HTTP {response.status_code} {error.get('code')} {error.get('message')}")
            if response.status_code < 500 and (
                    response.status_code != 429 or error.get("code") == "insufficient_quota"):
                break       # trying again won't help
        except (httpx.HTTPError, ValueError, KeyError, IndexError, AttributeError, TypeError) as exc:
            print(f"[ai] attempt {attempt + 1}: {type(exc).__name__} {exc}")
    raise RuntimeError(_UNAVAILABLE)


def _text(message: dict) -> str:
    text = (message.get("content") or "").strip()
    if not text:
        print("[ai] empty reply")
        raise RuntimeError(_UNAVAILABLE)
    return text


async def chat(system_prompt: str, messages: list, json_mode: bool = False, attempts: int = 2) -> str:
    """
    Send a conversation to OpenAI and return the assistant reply text.
    If json_mode=True, forces the API to only return a valid JSON object
    (the system_prompt MUST instruct the model to produce JSON, or OpenAI rejects the request).
    """
    payload = {"messages": [{"role": "system", "content": system_prompt}] + messages}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    return _text(await _complete(payload, attempts))


async def chat_with_tools(system_prompt: str, messages: list, tools: list, handlers: dict,
                          max_rounds: int = 4) -> str:
    """
    Like chat(), but lets the model call functions (OpenAI tool calling).
    tools:    OpenAI tool schemas
    handlers: {tool_name: python_function(**args) -> JSON-serialisable result}
    The model may call tools several times; we run them and feed results back
    until it produces a normal text reply.
    """
    convo = [{"role": "system", "content": system_prompt}] + list(messages)

    for round_no in range(max_rounds + 1):
        payload = {"messages": convo}
        if round_no < max_rounds:          # last round: force a text answer
            payload["tools"] = tools
        msg = await _complete(payload)
        calls = msg.get("tool_calls") or []
        if not calls:
            return _text(msg)

        convo.append({"role": "assistant", "content": msg.get("content"), "tool_calls": calls})
        for call in calls:
            fn = call["function"]["name"]
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
                result = handlers[fn](**args)
            except Exception as exc:
                result = {"error": str(exc)}
            print(f"[tool] {fn}({call['function'].get('arguments')})")
            convo.append({
                "role": "tool", "tool_call_id": call["id"],
                "content": json.dumps(result, ensure_ascii=False),
            })
    raise RuntimeError(_UNAVAILABLE)
