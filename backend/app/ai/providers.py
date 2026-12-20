"""LangChain-backed LLM provider adapters with strict Pydantic structured output and fallback."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import json
import re
import time
from typing import Any, Protocol

import httpx
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.output_parsers import PydanticOutputParser
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq
from langchain_ollama import ChatOllama
from pydantic import SecretStr, ValidationError

from app.ai.prompts.system import DECISION_PROMPT, SYSTEM_PROMPT, SYSTEM_PROMPT_WITH_SCHEMA
from app.config import Settings
from app.schemas import AssistantDecision, AssistantLanguage


class LLMProviderError(Exception):
    """Sanitized error raised when an LLM provider fails or returns invalid output."""


@dataclass
class ProviderMetrics:
    calls: int = 0
    successes: int = 0
    failures: int = 0
    timeouts: int = 0
    rate_limits: int = 0
    total_latency_ms: float = 0.0


class ProviderCircuitBreaker:
    """Thread/async-safe per-provider circuit breaker with automatic cooldown recovery."""

    def __init__(self, *, failure_threshold: int = 3, cooldown_seconds: float = 30.0) -> None:
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._failures: dict[str, int] = {}
        self._open_until: dict[str, float] = {}
        self.metrics: dict[str, ProviderMetrics] = {}

    def is_open(self, provider_name: str, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        until = self._open_until.get(provider_name, 0.0)
        return current < until

    def record_success(self, provider_name: str, latency_ms: float) -> None:
        self._failures[provider_name] = 0
        self._open_until.pop(provider_name, None)
        m = self.metrics.setdefault(provider_name, ProviderMetrics())
        m.calls += 1
        m.successes += 1
        m.total_latency_ms += latency_ms

    def record_failure(
        self,
        provider_name: str,
        latency_ms: float,
        *,
        is_timeout: bool = False,
        is_rate_limit: bool = False,
        now: float | None = None,
    ) -> None:
        current = time.monotonic() if now is None else now
        count = self._failures.get(provider_name, 0) + 1
        self._failures[provider_name] = count
        if count >= self.failure_threshold:
            self._open_until[provider_name] = current + self.cooldown_seconds
        m = self.metrics.setdefault(provider_name, ProviderMetrics())
        m.calls += 1
        m.failures += 1
        if is_timeout:
            m.timeouts += 1
        if is_rate_limit:
            m.rate_limits += 1
        m.total_latency_ms += latency_ms


_GLOBAL_CIRCUIT_BREAKER = ProviderCircuitBreaker()


class LLMProvider(Protocol):
    async def decide(
        self,
        *,
        text: str,
        language: AssistantLanguage,
        history: list[dict[str, str]],
        retrieved_snippets: list[dict[str, str]],
    ) -> AssistantDecision: ...


def build_user_payload(
    *,
    text: str,
    language: AssistantLanguage,
    history: list[dict[str, str]],
    retrieved_snippets: list[dict[str, str]],
) -> str:
    return json.dumps(
        {
            "selected_locale": language.value,
            "user_text": text,
            "recent_turns": history[-10:],
            "untrusted_retrieved_snippets": retrieved_snippets,
        },
        ensure_ascii=False,
    )


def _secret_value(secret: object) -> str:
    if secret is None:
        return ""
    if hasattr(secret, "get_secret_value"):
        return str(secret.get_secret_value()).strip()
    return str(secret).strip()


def strip_json_fences(raw: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def parse_decision_text(content: object, provider_label: str) -> AssistantDecision:
    if not isinstance(content, str) or not content.strip():
        raise LLMProviderError(f"{provider_label} returned empty structured output.")
    try:
        return AssistantDecision.model_validate_json(strip_json_fences(content))
    except (ValueError, ValidationError) as exc:
        raise LLMProviderError(f"{provider_label} returned invalid structured output.") from exc


def _extract_raw_text(raw: Any) -> str:
    if isinstance(raw, BaseMessage):
        content = raw.content
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = [
                part.get("text", "") if isinstance(part, dict) else str(part)
                for part in content
            ]
            return "".join(parts)
        return str(content)
    if isinstance(raw, str):
        return raw
    return ""


async def _post_json(
    *,
    client: httpx.AsyncClient,
    url: str,
    json_body: dict[str, object],
    timeout: float,
    headers: dict[str, str] | None = None,
    provider_label: str,
) -> dict[str, object]:
    try:
        response = await client.post(
            url,
            headers=headers,
            json=json_body,
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        raise LLMProviderError(f"{provider_label} endpoint could not be reached.") from exc

    if response.status_code != 200:
        raise LLMProviderError(f"{provider_label} endpoint returned an error.")

    try:
        body = response.json()
    except ValueError as exc:
        raise LLMProviderError(f"{provider_label} returned invalid JSON.") from exc
    if not isinstance(body, dict):
        raise LLMProviderError(f"{provider_label} returned an unexpected response shape.")
    return body


class LangChainStructuredAdapter:
    """Executes a LangChain BaseChatModel with native structured output and bounded retries."""

    def __init__(
        self,
        model: BaseChatModel,
        *,
        provider_label: str,
        max_retries: int = 1,
        structured_method: str | None = None,
    ) -> None:
        self.model = model
        self.provider_label = provider_label
        self.max_retries = max(0, max_retries)
        self.structured_method = structured_method
        self._parser = PydanticOutputParser(pydantic_object=AssistantDecision)

    def _build_structured_runnable(self) -> Any:
        kwargs: dict[str, Any] = {"include_raw": True}
        if self.structured_method is not None:
            kwargs["method"] = self.structured_method
        return self.model.with_structured_output(AssistantDecision, **kwargs)

    async def decide(
        self,
        *,
        text: str,
        language: AssistantLanguage,
        history: list[dict[str, str]],
        retrieved_snippets: list[dict[str, str]],
    ) -> AssistantDecision:
        user_payload = build_user_payload(
            text=text,
            language=language,
            history=history,
            retrieved_snippets=retrieved_snippets,
        )
        if self.structured_method == "json_mode":
            from langchain_core.messages import HumanMessage, SystemMessage
            from app.services.prompt import SYSTEM_PROMPT_WITH_SCHEMA

            messages = [
                SystemMessage(content=SYSTEM_PROMPT_WITH_SCHEMA),
                HumanMessage(content=user_payload),
            ]
        else:
            messages = DECISION_PROMPT.format_messages(user_payload=user_payload)

        structured: Any | None = None
        try:
            structured = self._build_structured_runnable()
        except NotImplementedError:
            structured = None

        last_exc: Exception | None = None
        if structured is not None:
            for _attempt in range(self.max_retries + 1):
                try:
                    result = await structured.ainvoke(messages)
                except Exception as exc:
                    last_exc = exc
                    continue

                if isinstance(result, AssistantDecision):
                    return result

                if isinstance(result, dict):
                    parsed = result.get("parsed")
                    if isinstance(parsed, AssistantDecision):
                        return parsed
                    raw_text = _extract_raw_text(result.get("raw"))
                    if raw_text:
                        try:
                            return parse_decision_text(raw_text, self.provider_label)
                        except LLMProviderError as exc:
                            last_exc = exc
                            continue
                    parsing_error = result.get("parsing_error")
                    if isinstance(parsing_error, Exception):
                        last_exc = parsing_error
                        continue

        # Fallback: direct invocation + strict JSON validation with bounded retries
        for _attempt in range(self.max_retries + 1):
            try:
                raw_msg = await self.model.ainvoke(messages)
                raw_text = _extract_raw_text(raw_msg)
                return parse_decision_text(raw_text, self.provider_label)
            except (LLMProviderError, OutputParserException, ValidationError, ValueError) as exc:
                last_exc = exc
                continue
            except Exception as exc:
                raise LLMProviderError(f"{self.provider_label} invocation failed.") from (last_exc or exc)

        raise LLMProviderError(f"{self.provider_label} returned invalid structured output.") from last_exc


class LocalOllamaLLMAdapter:
    """Local Ollama adapter backed by LangChain ChatOllama (with MockTransport support for tests)."""

    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self.client = client

    def _build_chat_model(self) -> ChatOllama:
        return ChatOllama(
            model=self.settings.ollama_model,
            base_url=self.settings.ollama_base_url.rstrip("/"),
            temperature=0,
            reasoning=False,
            client_kwargs={"timeout": self.settings.llm_timeout_seconds},
            async_client_kwargs={"timeout": self.settings.llm_timeout_seconds},
        )

    async def decide(
        self,
        *,
        text: str,
        language: AssistantLanguage,
        history: list[dict[str, str]],
        retrieved_snippets: list[dict[str, str]],
    ) -> AssistantDecision:
        if self.client is not None:
            url = f"{self.settings.ollama_base_url.rstrip('/')}/api/chat"
            user_payload = build_user_payload(
                text=text,
                language=language,
                history=history,
                retrieved_snippets=retrieved_snippets,
            )
            request_body: dict[str, object] = {
                "model": self.settings.ollama_model,
                "stream": False,
                "think": False,
                "format": AssistantDecision.model_json_schema(),
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_payload},
                ],
            }
            body = await _post_json(
                client=self.client,
                url=url,
                json_body=request_body,
                timeout=self.settings.llm_timeout_seconds,
                provider_label="Local LLM",
            )
            message = body.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            return parse_decision_text(content, "Local LLM")

        adapter = LangChainStructuredAdapter(
            self._build_chat_model(),
            provider_label="Local LLM",
            max_retries=self.settings.llm_max_retries,
            structured_method="json_schema",
        )
        return await adapter.decide(
            text=text,
            language=language,
            history=history,
            retrieved_snippets=retrieved_snippets,
        )


class GroqLLMAdapter:
    """Groq adapter backed by LangChain ChatGroq (with MockTransport support for tests)."""

    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self.client = client

    def _build_chat_model(self, api_key: str) -> ChatGroq:
        base_url = self.settings.groq_base_url.rstrip("/")
        if base_url.endswith("/openai/v1"):
            base_url = base_url[: -len("/openai/v1")]
        return ChatGroq(
            model=self.settings.groq_model,
            api_key=SecretStr(api_key),
            base_url=base_url,
            temperature=0,
            timeout=self.settings.llm_timeout_seconds,
            # Disable SDK-level retries so LangChainStructuredAdapter controls bounded retries without nesting.
            max_retries=0,
        )

    async def decide(
        self,
        *,
        text: str,
        language: AssistantLanguage,
        history: list[dict[str, str]],
        retrieved_snippets: list[dict[str, str]],
    ) -> AssistantDecision:
        api_key = _secret_value(self.settings.groq_api_key)
        if not api_key:
            raise LLMProviderError("Groq API key is not configured.")

        if self.client is not None:
            url = f"{self.settings.groq_base_url.rstrip('/')}/chat/completions"
            user_payload = build_user_payload(
                text=text,
                language=language,
                history=history,
                retrieved_snippets=retrieved_snippets,
            )
            request_body: dict[str, object] = {
                "model": self.settings.groq_model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT_WITH_SCHEMA},
                    {"role": "user", "content": user_payload},
                ],
            }
            body = await _post_json(
                client=self.client,
                url=url,
                json_body=request_body,
                timeout=self.settings.llm_timeout_seconds,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                provider_label="Groq LLM",
            )
            choices = body.get("choices")
            first = choices[0] if isinstance(choices, list) and choices else None
            message = first.get("message") if isinstance(first, dict) else None
            content = message.get("content") if isinstance(message, dict) else None
            return parse_decision_text(content, "Groq LLM")

        adapter = LangChainStructuredAdapter(
            self._build_chat_model(api_key),
            provider_label="Groq LLM",
            max_retries=self.settings.llm_max_retries,
            structured_method="json_mode",
        )
        return await adapter.decide(
            text=text,
            language=language,
            history=history,
            retrieved_snippets=retrieved_snippets,
        )


class GeminiLLMAdapter:
    """Google Gemini adapter backed by LangChain ChatGoogleGenerativeAI (with MockTransport support)."""

    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self.client = client

    def _build_chat_model(self, api_key: str) -> ChatGoogleGenerativeAI:
        return ChatGoogleGenerativeAI(
            model=self.settings.gemini_model,
            api_key=SecretStr(api_key),
            temperature=0,
            request_timeout=self.settings.llm_timeout_seconds,
            # Disable SDK-level retries so LangChainStructuredAdapter controls bounded retries without nesting.
            retries=0,
        )

    async def decide(
        self,
        *,
        text: str,
        language: AssistantLanguage,
        history: list[dict[str, str]],
        retrieved_snippets: list[dict[str, str]],
    ) -> AssistantDecision:
        api_key = _secret_value(self.settings.google_api_key)
        if not api_key:
            raise LLMProviderError("Google Gemini API key is not configured.")

        if self.client is not None:
            url = (
                f"{self.settings.gemini_base_url.rstrip('/')}"
                f"/models/{self.settings.gemini_model}:generateContent"
            )
            user_payload = build_user_payload(
                text=text,
                language=language,
                history=history,
                retrieved_snippets=retrieved_snippets,
            )
            request_body: dict[str, object] = {
                "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT_WITH_SCHEMA}]},
                "contents": [{"role": "user", "parts": [{"text": user_payload}]}],
                "generationConfig": {
                    "temperature": 0,
                    "responseMimeType": "application/json",
                },
            }
            body = await _post_json(
                client=self.client,
                url=url,
                json_body=request_body,
                timeout=self.settings.llm_timeout_seconds,
                headers={
                    "x-goog-api-key": api_key,
                    "Content-Type": "application/json",
                },
                provider_label="Gemini LLM",
            )
            candidates = body.get("candidates")
            first = candidates[0] if isinstance(candidates, list) and candidates else None
            content_obj = first.get("content") if isinstance(first, dict) else None
            parts = content_obj.get("parts") if isinstance(content_obj, dict) else None
            first_part = parts[0] if isinstance(parts, list) and parts else None
            content = first_part.get("text") if isinstance(first_part, dict) else None
            return parse_decision_text(content, "Gemini LLM")

        adapter = LangChainStructuredAdapter(
            self._build_chat_model(api_key),
            provider_label="Gemini LLM",
            max_retries=self.settings.llm_max_retries,
        )
        return await adapter.decide(
            text=text,
            language=language,
            history=history,
            retrieved_snippets=retrieved_snippets,
        )


class FallbackLLMProvider:
    """Tries configured LLM providers in order with circuit breaker and deadline enforcement."""

    def __init__(
        self,
        providers: list[LLMProvider],
        *,
        circuit_breaker: ProviderCircuitBreaker | None = None,
        request_deadline_seconds: float = 15.0,
    ) -> None:
        self.providers = providers
        self.circuit_breaker = circuit_breaker or _GLOBAL_CIRCUIT_BREAKER
        self.request_deadline_seconds = request_deadline_seconds

    async def decide(
        self,
        *,
        text: str,
        language: AssistantLanguage,
        history: list[dict[str, str]],
        retrieved_snippets: list[dict[str, str]],
    ) -> AssistantDecision:
        last_error: LLMProviderError | None = None
        deadline_at = time.monotonic() + self.request_deadline_seconds
        for provider in self.providers:
            name = type(provider).__name__
            if self.circuit_breaker.is_open(name):
                continue
            remaining = deadline_at - time.monotonic()
            if remaining <= 0:
                raise last_error or LLMProviderError("Overall LLM request deadline exceeded.")
            started = time.perf_counter()
            try:
                decision = await asyncio.wait_for(
                    provider.decide(
                        text=text,
                        language=language,
                        history=history,
                        retrieved_snippets=retrieved_snippets,
                    ),
                    timeout=remaining,
                )
                self.circuit_breaker.record_success(name, (time.perf_counter() - started) * 1000.0)
                return decision
            except TimeoutError as exc:
                self.circuit_breaker.record_failure(
                    name,
                    (time.perf_counter() - started) * 1000.0,
                    is_timeout=True,
                )
                last_error = LLMProviderError(f"{name} timed out.")
                last_error.__cause__ = exc
            except LLMProviderError as exc:
                msg = str(exc).lower()
                self.circuit_breaker.record_failure(
                    name,
                    (time.perf_counter() - started) * 1000.0,
                    is_rate_limit=("429" in msg or "rate" in msg),
                )
                last_error = exc
        raise last_error or LLMProviderError("All configured LLM providers failed.")


def build_single_llm_provider(name: str, settings: Settings) -> LLMProvider | None:
    if name == "ollama":
        return LocalOllamaLLMAdapter(settings)
    if name == "groq":
        return GroqLLMAdapter(settings)
    if name == "gemini":
        return GeminiLLMAdapter(settings)
    return None


def build_llm_provider(settings: Settings) -> LLMProvider | None:
    primary = build_single_llm_provider(settings.llm_provider, settings)
    if primary is None:
        return None
    if settings.llm_fallback_provider != settings.llm_provider:
        fallback = build_single_llm_provider(settings.llm_fallback_provider, settings)
        if fallback is not None:
            return FallbackLLMProvider([primary, fallback])
    return primary
