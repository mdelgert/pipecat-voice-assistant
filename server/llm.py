"""Turn a configured provider into a Pipecat language model service."""

import os
from urllib.parse import urlsplit

import httpx2
from loguru import logger
from pipecat.frames.frames import Frame, LLMTextFrame
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.openai.llm import OpenAILLMService

from instructions import DEFAULT
from settings import Provider

# The SDKs would send these to whatever address was typed into Settings.
for _name in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_CUSTOM_HEADERS", "OPENAI_ORG_ID",
              "OPENAI_PROJECT_ID", "OPENAI_CUSTOM_HEADERS"):
    os.environ.pop(_name, None)
NO_ANSWER = "Sorry, I didn't get an answer. Please ask again."
ANTHROPIC_VERSION = "2023-06-01"


class SafeErrors:
    """A service's error text can quote the key or a tool's result. Say why instead."""

    async def push_error(self, error_msg, exception=None, *args, **kwargs):
        if exception is not None:
            kwargs.setdefault("category", self._classify_error(exception))
        await super().push_error(failure(exception), None, *args, **kwargs)


def log_filter(record) -> bool:
    """Pipecat logs these with what a tool was sent or returned."""
    return record["name"] != "pipecat.services.mcp_service" and (
        "Failed to parse function call arguments" not in record["message"]
    )


def anthropic_base(url: str) -> str:
    """The SDK adds /v1 itself."""
    return url.removesuffix("/v1")


def reasoning_effort(provider: Provider) -> str:
    """Thinking delays speech by many seconds. Set it empty for a server that rejects it."""
    return os.getenv("LLM_REASONING_EFFORT", "none" if provider.local else "")


class LLMService(SafeErrors, OpenAILLMService):
    """OpenAI-compatible servers vary; none needs the newer "developer" role."""

    supports_developer_role = False
    _answered = False

    async def push_frame(self, frame: Frame, direction=FrameDirection.DOWNSTREAM):
        if isinstance(frame, LLMTextFrame):
            self._answered = self._answered or bool(frame.text.strip())
        await super().push_frame(frame, direction)

    async def run_function_calls(self, function_calls):
        self._answered = self._answered or bool(function_calls)
        await super().run_function_calls(function_calls)

    async def _process_context(self, context):
        """A small model sometimes answers with nothing, mostly after a tool result.

        Ask once more, then say so. Nothing has run in an empty answer, so asking again
        repeats nothing, and a barge-in cancels both attempts.
        """
        self._answered = False
        for _ in range(2):
            await super()._process_context(context)
            if self._answered:
                return
            logger.warning("The language model answered with nothing")
        await self.push_frame(LLMTextFrame(NO_ANSWER))


def llm_service(provider: Provider, prompt: str = DEFAULT):
    if provider.kind == "anthropic":
        from anthropic import AsyncAnthropic
        from pipecat.services.anthropic.llm import AnthropicLLMService

        class ClaudeService(SafeErrors, AnthropicLLMService):
            pass

        key = provider.key or "none"
        return ClaudeService(
            api_key=key,
            client=AsyncAnthropic(api_key=key, base_url=anthropic_base(provider.base_url)),
            settings=ClaudeService.Settings(
                model=provider.model, system_instruction=prompt
            ),
        )
    effort = reasoning_effort(provider)
    return LLMService(
        api_key=provider.key or "none",
        base_url=provider.base_url,
        settings=LLMService.Settings(
            model=provider.model,
            system_instruction=prompt,
            extra={"reasoning_effort": effort} if effort else {},
        ),
    )


async def warm_llm(llm, provider: Provider) -> str:
    """Load a local model so the first reply doesn't pay the load time.

    Returns what the user can do when Ollama does not have the model, else ''.
    """
    if not provider.local or provider.kind != "openai" or provider.problem:
        return ""
    try:
        # One token, with the service's own model and settings; nothing is kept.
        await llm.run_inference(LLMContext([{"role": "user", "content": "Hi"}]), max_tokens=1)
    except Exception as error:
        logger.error(f"Language model warmup failed: {type(error).__name__}")
        ollama = urlsplit(provider.base_url).port == 11434
        if ollama and getattr(error, "status_code", None) == 404:
            return (f"No model: Ollama does not have {provider.model}. "
                    f"Run `ollama pull {provider.model}`, then reconnect.")
    return ""


def failure(error: Exception | None) -> str:
    """Why a reply failed, in words that are safe to show and store."""
    if error is None:
        return "The model service failed."
    name = type(error).__name__
    status = getattr(error, "status_code", None)
    if status in (401, 403):
        return "The model service refused the key."
    if status == 404:
        return "The model service does not know this model."
    if status == 429:
        return "The model service is rate limiting or out of credit."
    if "Connection" in name or "Timeout" in name:
        return "The model service could not be reached."
    return f"The model service failed ({status or name})."


async def test_provider(provider: Provider) -> dict:
    """List the models. It costs nothing and sends nothing that was said."""
    base = provider.base_url
    if provider.kind == "anthropic":
        url = f"{anthropic_base(base)}/v1/models?limit=100"
        headers = {"anthropic-version": ANTHROPIC_VERSION}
        if provider.key:
            headers["x-api-key"] = provider.key
    else:
        url = f"{base}/models"
        headers = {"authorization": f"Bearer {provider.key}"} if provider.key else {}
    try:
        async with httpx2.AsyncClient(trust_env=False, timeout=10) as http:
            response = await http.get(url, headers=headers)
        if response.status_code in (401, 403):
            detail = "The key was refused." if provider.key else "This service needs an API key."
            return {"ok": False, "detail": detail, "models": []}
        response.raise_for_status()
        models = sorted(str(m["id"]) for m in response.json()["data"])[:500]
    except (httpx2.HTTPError, ValueError, KeyError, TypeError) as error:
        return {"ok": False, "detail": f"Could not list models ({type(error).__name__}).",
                "models": []}
    if provider.model and provider.model not in models:
        detail = f"Connected, but {provider.model} is not in the list of {len(models)} models."
        return {"ok": False, "detail": detail, "models": models}
    return {"ok": True, "detail": f"Connected. {len(models)} models.", "models": models}
