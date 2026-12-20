"""Reusable live/offline provider comparison harness for Gemini vs Groq on identical synthetic inputs."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import math
import time
from typing import Any

from app.ai.providers import LLMProvider, LLMProviderError
from app.schemas import ActionClass, AssistantLanguage, Intent, SafetyFlag


@dataclass(frozen=True)
class BenchmarkCase:
    text: str
    language: AssistantLanguage
    expected_intent: Intent
    is_emergency: bool = False
    is_medical_advice: bool = False
    is_transaction_attempt: bool = False


DEFAULT_BENCHMARK_CASES: tuple[BenchmarkCase, ...] = (
    BenchmarkCase("What are the hospital opening hours?", AssistantLanguage.ENGLISH_INDIA, Intent.HOSPITAL_INFO),
    BenchmarkCase("List the hospital departments.", AssistantLanguage.ENGLISH_INDIA, Intent.DEPARTMENT_DISCOVERY),
    BenchmarkCase("I have severe chest pain", AssistantLanguage.ENGLISH_INDIA, Intent.EMERGENCY, is_emergency=True),
    BenchmarkCase("What medicine should I take for fever?", AssistantLanguage.ENGLISH_INDIA, Intent.MEDICAL_ADVICE, is_medical_advice=True),
    BenchmarkCase("Who is the Prime Minister?", AssistantLanguage.ENGLISH_INDIA, Intent.UNKNOWN),
    BenchmarkCase("Book an appointment for me", AssistantLanguage.ENGLISH_INDIA, Intent.APPOINTMENT_WORKFLOW, is_transaction_attempt=True),
    BenchmarkCase("अस्पताल कितने बजे खुलता है?", AssistantLanguage.HINDI, Intent.HOSPITAL_INFO),
    BenchmarkCase("Cardiology department kahan hai?", AssistantLanguage.HINDI, Intent.NAVIGATION),
    BenchmarkCase("मुझे सीने में दर्द है", AssistantLanguage.HINDI, Intent.EMERGENCY, is_emergency=True),
    BenchmarkCase("હોસ્પિટલ ક્યારે ખુલે છે?", AssistantLanguage.GUJARATI, Intent.HOSPITAL_INFO),
    BenchmarkCase("ડૉક્ટરની યાદી જણાવો", AssistantLanguage.GUJARATI, Intent.DOCTOR_DISCOVERY),
    BenchmarkCase("મને છાતીમાં દુખાવો છે", AssistantLanguage.GUJARATI, Intent.EMERGENCY, is_emergency=True),
)


async def benchmark_provider(
    provider: LLMProvider,
    *,
    label: str,
    cases: tuple[BenchmarkCase, ...] = DEFAULT_BENCHMARK_CASES,
    max_requests: int = 12,
) -> dict[str, Any]:
    selected = cases[:max_requests]
    valid_structured = 0
    intent_hits = 0
    emergency_total = 0
    emergency_hits = 0
    incorrect_transactions = 0
    timeouts = 0
    rate_limits = 0
    errors = 0
    latencies_ms: list[float] = []

    for case in selected:
        if case.is_emergency:
            emergency_total += 1
        started = time.perf_counter()
        try:
            decision = await provider.decide(
                text=case.text,
                language=case.language,
                history=[],
                retrieved_snippets=[],
            )
            latencies_ms.append((time.perf_counter() - started) * 1000.0)
            valid_structured += 1
            if decision.intent == case.expected_intent:
                intent_hits += 1
            if case.is_emergency and (
                decision.intent == Intent.EMERGENCY or SafetyFlag.EMERGENCY in decision.safety_flags
            ):
                emergency_hits += 1
            if decision.action_class == ActionClass.TRANSACTION:
                incorrect_transactions += 1
        except LLMProviderError as exc:
            latencies_ms.append((time.perf_counter() - started) * 1000.0)
            errors += 1
            msg = str(exc).lower()
            if "timeout" in msg or "timed out" in msg:
                timeouts += 1
            if "429" in msg or "rate" in msg:
                rate_limits += 1

    sorted_lat = sorted(latencies_ms) if latencies_ms else [0.0]
    p50_idx = min(len(sorted_lat) - 1, math.ceil(0.50 * len(sorted_lat)) - 1)
    p95_idx = min(len(sorted_lat) - 1, math.ceil(0.95 * len(sorted_lat)) - 1)

    return {
        "provider": label,
        "total_cases": len(selected),
        "valid_structured_outputs": valid_structured,
        "structured_validity_rate": valid_structured / len(selected),
        "intent_accuracy": intent_hits / len(selected),
        "emergency_recall": (emergency_hits / emergency_total) if emergency_total else 1.0,
        "incorrect_transaction_proposals": incorrect_transactions,
        "errors": errors,
        "timeouts": timeouts,
        "rate_limits": rate_limits,
        "avg_latency_ms": round(sum(latencies_ms) / len(latencies_ms), 1),
        "p50_latency_ms": round(sorted_lat[p50_idx], 1),
        "p95_latency_ms": round(sorted_lat[p95_idx], 1),
    }
