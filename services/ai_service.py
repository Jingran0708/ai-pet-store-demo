"""
services/ai_service.py
All OpenAI communication lives here.
To swap to a different LLM (Gemini, Claude, local model), only change this file.
"""
import httpx
from config import OPENAI_API_KEY, OPENAI_MODEL, OPENAI_MAX_TOKENS, OPENAI_TEMPERATURE


async def chat(system_prompt: str, messages: list, json_mode: bool = False) -> str:
    """
    Send a conversation to OpenAI and return the assistant reply text.
    If json_mode=True, forces the API to only return a valid JSON object
    (the system_prompt MUST instruct the model to produce JSON, or OpenAI rejects the request).
    Raises RuntimeError on API or network failure.
    """
    api_key = OPENAI_API_KEY.encode("ascii", errors="ignore").decode("ascii")
    payload = {
        "model": OPENAI_MODEL,
        "messages": [{"role": "system", "content": system_prompt}] + messages,
        "max_tokens": OPENAI_MAX_TOKENS,
        "temperature": OPENAI_TEMPERATURE,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
    data = response.json()
    if "error" in data:
        raise RuntimeError(data["error"].get("message", "OpenAI API error"))
    return data["choices"][0]["message"]["content"]


async def chat_with_tools(system_prompt: str, messages: list, tools: list, handlers: dict,
                          max_rounds: int = 4) -> str:
    """
    Like chat(), but lets the model call functions (OpenAI tool calling).
    tools:    OpenAI tool schemas
    handlers: {tool_name: python_function(**args) -> JSON-serialisable result}
    The model may call tools several times; we run them and feed results back
    until it produces a normal text reply.
    """
    import json
    api_key = OPENAI_API_KEY.encode("ascii", errors="ignore").decode("ascii")
    convo = [{"role": "system", "content": system_prompt}] + list(messages)

    async with httpx.AsyncClient(timeout=30) as client:
        for round_no in range(max_rounds + 1):
            payload = {
                "model": OPENAI_MODEL,
                "messages": convo,
                "max_tokens": OPENAI_MAX_TOKENS,
                "temperature": OPENAI_TEMPERATURE,
            }
            if round_no < max_rounds:          # last round: force a text answer
                payload["tools"] = tools
            response = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=payload,
            )
            data = response.json()
            if "error" in data:
                raise RuntimeError(data["error"].get("message", "OpenAI API error"))
            msg = data["choices"][0]["message"]
            calls = msg.get("tool_calls") or []
            if not calls:
                return msg.get("content") or ""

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
    return ""
