"""The one model call of a check.

The key and model name come from the environment (backend.config.load_env
puts .env there). The key is kept in a SecretStr and passed to the client
explicitly, so no other credential in the environment (for example
ANTHROPIC_AUTH_TOKEN or a saved profile) is ever used instead. No tools, no
retries: a failed call is reported as one clear line.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import anthropic
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError

from backend.checking.prompt import Prompt
from backend.checking.schemas import ModelOutput, Usage

MAX_TOKENS = 16000
TIMEOUT_SECONDS = 120.0
KEY_VAR = "ANTHROPIC_API_KEY"
MODEL_VAR = "ANTHROPIC_MODEL"
BAD_ANSWER = "bad_answer"  # reason for an answer that is incomplete or unreadable


class ModelCallError(RuntimeError):
    """A failed model call; the message is safe to show and never holds the key.

    `reason` names the kind of failure (for example "timeout" or "rate_limit"),
    so a caller such as the API can choose a status code without parsing text.
    """

    def __init__(self, message: str, reason: str = "failed") -> None:
        super().__init__(message)
        self.reason = reason


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    api_key: SecretStr
    model: str


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if environ is None else environ
    key = env.get(KEY_VAR, "").strip()
    model = env.get(MODEL_VAR, "").strip()
    if not key:
        raise ModelCallError(
            f"{KEY_VAR} is not set. Add it to .env (see .env.example).", "not_configured"
        )
    if not model:
        raise ModelCallError(
            f"{MODEL_VAR} is not set. Add it to .env (see .env.example).", "not_configured"
        )
    return Settings(api_key=SecretStr(key), model=model)


class MessagesAPI(Protocol):
    def create(self, **kwargs: Any) -> Any: ...


class Client(Protocol):
    @property
    def messages(self) -> MessagesAPI: ...


def make_client(settings: Settings) -> Client:
    return anthropic.Anthropic(
        api_key=settings.api_key.get_secret_value(),
        max_retries=0,
        timeout=TIMEOUT_SECONDS,
    )


def output_schema(output: type[BaseModel] = ModelOutput) -> dict[str, Any]:
    """The output model (ModelOutput, or ModelDiffOutput for a diff) as a JSON
    schema the structured-output API accepts."""
    return anthropic.transform_schema(output)


@dataclass(frozen=True)
class ModelAnswer:
    findings: list[dict[str, Any]]  # raw items; validated one by one later
    usage: Usage
    latency_ms: int


def redact(text: str, settings: Settings) -> str:
    key = settings.api_key.get_secret_value()
    return text.replace(key, "[redacted]") if key else text


def _error_message(exc: Exception, settings: Settings) -> tuple[str, str]:
    """(safe message, reason) for one failed call."""
    # Most specific first: APITimeoutError is a subclass of APIConnectionError.
    match exc:
        case anthropic.NotFoundError():
            message = f"{MODEL_VAR} '{settings.model}' was not found; check the model list."
            return message, "model_not_found"
        case anthropic.AuthenticationError():
            return f"The Anthropic API rejected the key (401). Check {KEY_VAR}.", "auth"
        case anthropic.PermissionDeniedError():
            return "The API key is not allowed to make this request (403).", "auth"
        case anthropic.RateLimitError():
            return "Rate limit or quota reached (429). Wait and try again later.", "rate_limit"
        case anthropic.APITimeoutError():
            return f"The model call timed out after {TIMEOUT_SECONDS:.0f} seconds.", "timeout"
        case anthropic.APIConnectionError():
            return "Could not reach the Anthropic API (network error).", "network"
        case anthropic.BadRequestError():
            return f"The Anthropic API rejected the request (400): {exc.message}", "rejected"
        case anthropic.APIStatusError():
            return f"The Anthropic API returned an error (status {exc.status_code}).", "upstream"
        case _:
            return f"The model call failed ({type(exc).__name__}).", "failed"


def parse_response(response: Any) -> tuple[list[dict[str, Any]], Usage]:
    """Accept only a complete answer made of text (and thinking) blocks holding the JSON."""
    stop = getattr(response, "stop_reason", None)
    if stop == "max_tokens":
        raise ModelCallError("The model's answer was cut off (stop reason max_tokens).", BAD_ANSWER)
    if stop == "refusal":
        raise ModelCallError("The model declined to answer (stop reason refusal).", BAD_ANSWER)
    if stop != "end_turn":
        raise ModelCallError(
            f"The model's answer is incomplete (stop reason {stop}).", BAD_ANSWER
        )

    texts = []
    for block in getattr(response, "content", None) or []:
        kind = getattr(block, "type", None)
        if kind == "text":
            texts.append(block.text)
        elif kind not in ("thinking", "redacted_thinking"):
            raise ModelCallError(
                f"The model's answer contains an unexpected {kind} block.", BAD_ANSWER
            )
    if not texts:
        raise ModelCallError("The model's answer has no text.", BAD_ANSWER)

    try:
        data = json.loads("".join(texts))
    except json.JSONDecodeError as exc:
        raise ModelCallError("The model's answer is not valid JSON.", BAD_ANSWER) from exc
    if not isinstance(data, dict) or not isinstance(data.get("findings"), list):
        raise ModelCallError('The model\'s answer has no "findings" list.', BAD_ANSWER)

    u = getattr(response, "usage", None)
    usage = Usage(
        input_tokens=int(getattr(u, "input_tokens", 0) or 0),
        output_tokens=int(getattr(u, "output_tokens", 0) or 0),
    )
    return data["findings"], usage


def call_model(
    client: Client, settings: Settings, prompt: Prompt, output: type[BaseModel] = ModelOutput
) -> ModelAnswer:
    started = time.perf_counter()
    try:
        response = client.messages.create(
            model=settings.model,
            max_tokens=MAX_TOKENS,
            system=prompt.system,
            messages=[{"role": "user", "content": prompt.user}],
            output_config={"format": {"type": "json_schema", "schema": output_schema(output)}},
        )
    except Exception as exc:  # every SDK and transport error becomes one safe line
        message, reason = _error_message(exc, settings)
        raise ModelCallError(redact(message, settings), reason) from None
    latency_ms = round((time.perf_counter() - started) * 1000)
    try:
        findings, usage = parse_response(response)
    except ValidationError as exc:  # defensive: usage fields of an odd type
        raise ModelCallError("The model's answer could not be read.", BAD_ANSWER) from exc
    return ModelAnswer(findings, usage, latency_ms)
