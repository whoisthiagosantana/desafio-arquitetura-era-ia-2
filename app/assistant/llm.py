import json

import httpx
from opentelemetry.trace import SpanKind

from . import config, telemetry

_client = httpx.Client(
    base_url=config.PROVIDER_BASE_URL,
    headers={"Authorization": f"Bearer {config.PROVIDER_API_KEY}"},
    timeout=20.0,
)

PROVIDER_NAME = "provider-fake"


def _messages_attribute(messages: list[dict]) -> str:
    """Formato de mensagens das GenAI semantic conventions, serializado em uma string."""
    return json.dumps([{"role": m["role"], "parts": [{"type": "text", "content": m["content"]}]} for m in messages],
                      ensure_ascii=False)


def chat(messages: list[dict]) -> tuple[str, dict]:
    """Devolve o texto gerado e o objeto usage do provider."""
    model = config.CHAT_MODEL
    with telemetry.span(f"chat {model}", kind=SpanKind.CLIENT,
                        **{"gen_ai.operation.name": "chat", "gen_ai.provider.name": PROVIDER_NAME,
                           "gen_ai.request.model": model}) as span:
        telemetry.set_content(span, "gen_ai.input.messages", _messages_attribute(messages))
        response = _client.post("/chat/completions", json={"model": model, "messages": messages})
        response.raise_for_status()
        body = response.json()
        text = body["choices"][0]["message"]["content"]
        usage = body.get("usage", {})
        span.set_attributes({
            "gen_ai.response.model": body.get("model", model),
            "gen_ai.usage.input_tokens": usage.get("prompt_tokens", 0),
            "gen_ai.usage.output_tokens": usage.get("completion_tokens", 0),
            "gen_ai.usage.cache_read.input_tokens":
                (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0),
        })
        telemetry.set_content(span, "gen_ai.output.messages",
                              _messages_attribute([{"role": "assistant", "content": text}]))
    return text, usage


def embed(texts: list[str]) -> list[list[float]]:
    model = config.EMBEDDING_MODEL
    with telemetry.span(f"embeddings {model}", kind=SpanKind.CLIENT,
                        **{"gen_ai.operation.name": "embeddings", "gen_ai.provider.name": PROVIDER_NAME,
                           "gen_ai.request.model": model}) as span:
        response = _client.post("/embeddings", json={"model": model, "input": texts})
        response.raise_for_status()
        body = response.json()
        span.set_attribute("gen_ai.usage.input_tokens", body.get("usage", {}).get("prompt_tokens", 0))
    data = sorted(body["data"], key=lambda item: item["index"])
    return [item["embedding"] for item in data]
