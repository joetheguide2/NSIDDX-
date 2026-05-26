import os
import httpx
import json

LLM_BASE = os.environ.get("MEDMO_BASE_URL", "http://localhost:8080/v1")

_client = httpx.Client(timeout=300.0)


def chat(messages: list[dict], max_tokens=8192, temperature=0.7) -> str:
    resp = _client.post(
        f"{LLM_BASE}/chat/completions",
        json={
            "model": "qwen",
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "top_p": 0.95,
            "top_k": 20,
            "presence_penalty": 0.0,
            "stream": False,
        },
    )
    resp.raise_for_status()
    data = resp.json()
    choices = data.get("choices")
    if not choices:
        raise RuntimeError(f"API returned empty choices. Response: {data}")
    message = choices[0].get("message")
    if not message:
        raise RuntimeError(f"API returned choice without message. Response: {data}")
    content = message.get("content")
    if content is None:
        raise RuntimeError(f"API returned None content. Response: {data}")
    return content


def simple_prompt(system: str, user: str, max_tokens=2048, temperature=0.3) -> str:
    return chat(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        max_tokens=max_tokens,
        temperature=temperature,
    )
