"""Backup writer: free OpenRouter models draft an answer from saved sources when the Claude API is unavailable.

Needs OPENROUTER_API_KEY in .env. JUSTIFI_BACKUP_MODELS (comma separated) changes the models and their order.
Free models may keep what they are sent, so no client details should go into a question.
"""
import json
import logging
import os

import httpx
from pydantic import BaseModel, ValidationError

URL = "https://openrouter.ai/api/v1/chat/completions"
MODELS = [m.strip() for m in os.getenv(
    "JUSTIFI_BACKUP_MODELS", "nvidia/nemotron-3-ultra-550b-a55b:free,z-ai/glm-5.3:free,nvidia/nemotron-3-ultra-550b-a55b:free").split(",") if m.strip()]
TIMEOUT = 120  # seconds for each model

log = logging.getLogger(__name__)


class BackupFailed(ValueError):
    pass


def enabled() -> bool:
    return bool(os.getenv("OPENROUTER_API_KEY", "").strip())


def write(prompt: str, schema: type[BaseModel]) -> tuple[BaseModel, str]:
    """The parsed answer and the model that wrote it. Moves on when a model is busy or its reply can't be read."""
    ask = f"{prompt}\n\nReply with one JSON object only, matching this JSON schema:\n{json.dumps(schema.model_json_schema())}"
    for model in MODELS:
        try:
            r = httpx.post(URL, timeout=TIMEOUT, headers={"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY'].strip()}"},
                           json={"model": model, "max_tokens": 32000, "messages": [{"role": "user", "content": ask}]})
            if r.status_code == 401:
                raise BackupFailed("The OpenRouter key was rejected. Check OPENROUTER_API_KEY in .env.")
            r.raise_for_status()
            text = r.json()["choices"][0]["message"]["content"] or ""
            return schema.model_validate_json(text[text.find("{"):text.rfind("}") + 1]), model
        except (httpx.HTTPError, KeyError, IndexError, json.JSONDecodeError, ValidationError) as e:
            log.warning("Backup model %s failed: %s", model, type(e).__name__)
    raise BackupFailed("The free backup models are busy or out of today's free requests. Try again later.")
