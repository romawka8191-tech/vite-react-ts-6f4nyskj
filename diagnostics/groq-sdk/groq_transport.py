"""Groq transport adapter using the official groq Python SDK (httpx)."""
from __future__ import annotations

import time
from groq import Groq, APIConnectionError, APIStatusError

BASE_URL = "https://api.groq.com/openai/v1"
MODEL = "qwen/qwen3.8-27b"


def call_groq(api_key: str, messages: list[dict], timeout: int, seed: int, base_url: str = BASE_URL, max_retries: int = 5):
    """Call Groq through the official SDK (httpx), never urllib.

    SDK-level retries are disabled so that this function has one visible,
    auditable retry policy. Cloudflare 403/1010 is never retried.
    """
    client = Groq(
        api_key=api_key,
        base_url=base_url.rstrip("/") + "/",
        timeout=timeout,
        max_retries=0,
    )
    body = {
        "model": MODEL,
        "messages": messages,
        "temperature": 0,
        "seed": seed,
        "response_format": {"type": "json_object"},
        "max_tokens": 450,
    }
    attempt = 0
    try:
        while True:
            try:
                response = client.chat.completions.create(**body)
                content = response.choices[0].message.content
                if not isinstance(content, str) or not content.strip():
                    raise RuntimeError("Groq SDK returned an empty/non-text completion")
                usage_obj = response.usage
                if usage_obj is None:
                    usage = {}
                elif hasattr(usage_obj, "model_dump"):
                    usage = usage_obj.model_dump(exclude_none=True)
                elif isinstance(usage_obj, dict):
                    usage = usage_obj
                else:
                    usage = {}
                return content, usage, attempt + 1, response.id
            except APIStatusError as exc:
                response_obj = getattr(exc, "response", None)
                status_code = int(getattr(exc, "status_code", 0) or 0)
                headers = getattr(response_obj, "headers", {}) or {}
                ray_id = headers.get("cf-ray") or headers.get("CF-Ray")
                body_text = ""
                if response_obj is not None:
                    try:
                        body_text = response_obj.text[:1200]
                    except Exception:
                        body_text = ""
                if not body_text:
                    body_text = str(exc)[:1200]

                # Retry only transient API statuses. In particular, do not retry
                # 401/403 (including Cloudflare 1010), 404, or model validation errors.
                if status_code in (429, 500, 502, 503, 504) and attempt < max_retries:
                    retry_after = headers.get("retry-after") or headers.get("Retry-After")
                    delay = float(retry_after) if retry_after and retry_after.replace(".", "", 1).isdigit() else min(60, 2 ** (attempt + 1))
                    print(f"  API ответил {status_code}; повтор через {delay:.0f} сек.")
                    time.sleep(delay)
                    attempt += 1
                    continue
                ray_text = f"; Cloudflare Ray ID: {ray_id}" if ray_id else "; Cloudflare Ray ID отсутствует"
                raise RuntimeError(f"Groq API HTTP {status_code}{ray_text}: {body_text}") from exc
            except APIConnectionError as exc:
                if attempt < max_retries:
                    delay = min(30, 2 ** (attempt + 1))
                    print(f"  Ошибка соединения; повтор через {delay:.0f} сек.")
                    time.sleep(delay)
                    attempt += 1
                    continue
                raise RuntimeError(f"Groq API connection error: {exc}") from exc
    finally:
        client.close()
