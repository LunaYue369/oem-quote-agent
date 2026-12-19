"""Shared OpenAI plumbing: load call settings, build the client, make one structured-output call."""

import json
import os
from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "llm.yaml"


@dataclass
class LLMConfig:
    """Settings for one model call, one section of config/llm.yaml."""
    model: str
    max_tokens: int
    temperature: float
    request_timeout_seconds: float


class LLMCallFailed(RuntimeError):
    """The model call did not produce a usable reply."""


def load_config(name: str) -> LLMConfig:
    """Read one section of config/llm.yaml."""
    raw = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))[name]
    return LLMConfig(
        model=str(raw["model"]),
        max_tokens=int(raw["max_tokens"]),
        temperature=float(raw["temperature"]),
        request_timeout_seconds=float(raw["request_timeout_seconds"]),
    )


def _env_file_key() -> str | None:
    """Look up OPENAI_API_KEY in the repository .env file."""
    path = ROOT / ".env"
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key.strip() == "OPENAI_API_KEY":
            return value.strip().strip('"').strip("'") or None
    return None


def build_llm_client():
    """Create the OpenAI client."""
    from openai import OpenAI

    key = os.environ.get("OPENAI_API_KEY") or _env_file_key()
    if not key:
        raise RuntimeError("OPENAI_API_KEY not found: set the environment variable or put it in .env at the repo root")
    return OpenAI(api_key=key)


def call_json(client, messages: list[dict], schema: dict, config: LLMConfig) -> dict:
    """Call the model with a strict JSON schema and return the parsed dict. Raises LLMCallFailed."""
    try:
        response = client.chat.completions.create(
            model=config.model,
            messages=messages,
            response_format={"type": "json_schema", "json_schema": schema},
            max_tokens=config.max_tokens,
            temperature=config.temperature,
            timeout=config.request_timeout_seconds,
        )
    except Exception as err:
        raise LLMCallFailed(f"request failed: {type(err).__name__}: {err}") from err

    choice = response.choices[0]
    if choice.finish_reason == "length":
        raise LLMCallFailed(f"reply truncated at max_tokens={config.max_tokens}; raise max_tokens in config/llm.yaml")
    refusal = getattr(choice.message, "refusal", None)
    if refusal:
        raise LLMCallFailed(f"model refused: {refusal}")
    content = choice.message.content
    if content is None:
        raise LLMCallFailed(f"model returned no content, finish_reason={choice.finish_reason}")
    try:
        payload = json.loads(content)
    except json.JSONDecodeError as err:
        raise LLMCallFailed(f"reply is not valid JSON: {err}. First 200 characters: {content[:200]}") from err
    if not isinstance(payload, dict):
        raise LLMCallFailed(f"reply JSON is not an object but {type(payload).__name__}: {content[:200]}")

    return payload
