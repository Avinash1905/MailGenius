"""Provider-agnostic LLM drafting adapter with deterministic fallback."""

from __future__ import annotations

from dataclasses import dataclass, field
import time
from typing import Any, Mapping, Protocol, Sequence, runtime_checkable


@runtime_checkable
class LLMBackend(Protocol):
    """Minimal chat-completion interface implemented by LLM providers."""

    provider_name: str

    def complete(
        self,
        messages: Sequence[Mapping[str, str]],
        *,
        temperature: float = 0.3,
        max_tokens: int = 512,
    ) -> str:
        """Return generated text completion for chat messages."""
        ...


@dataclass(frozen=True)
class LLMAdapterConfig:
    """Operational settings for the LLM adapter."""

    temperature: float = 0.3
    max_tokens: int = 512
    max_retries: int = 2
    enable_fallback: bool = True
    min_response_chars: int = 12


@dataclass(frozen=True)
class LLMCompletionResult:
    """Structured outcome returned by `LLMDraftAdapter.generate()`."""

    text: str
    provider: str
    used_fallback: bool
    attempts: int
    latency_ms: float
    error: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)


class DeterministicFallbackGenerator:
    """Produces coherent, tone-aware email drafts offline without an LLM."""

    _GREETINGS: dict[str, str] = {
        "formal": "Dear {name},",
        "friendly": "Hi {name},",
        "concise": "Hi {name},",
        "empathetic": "Hello {name},",
        "professional": "Hello {name},",
    }
    _SIGNOFFS: dict[str, str] = {
        "formal": "Sincerely,",
        "friendly": "Best,",
        "concise": "Thanks,",
        "empathetic": "Warm regards,",
        "professional": "Best regards,",
    }

    def generate(
        self,
        *,
        instruction: str,
        recipient_name: str = "there",
        sender_name: str = "",
        tone: str = "professional",
        subject: str = "",
    ) -> str:
        tone_key = tone.lower().strip()
        greeting = self._GREETINGS.get(tone_key, "Hello {name},").format(name=recipient_name or "there")
        signoff = self._SIGNOFFS.get(tone_key, "Best regards,")

        cleaned_instruction = " ".join((instruction or "").strip().split())
        if cleaned_instruction and not cleaned_instruction.endswith((".", "!", "?")):
            cleaned_instruction += "."

        lines = [greeting, ""]
        if subject:
            lines.append(f"Regarding \"{subject.strip()}\":")
        if tone_key == "empathetic":
            lines.append("Thank you for your patience and for sharing these details.")
        lines.append(cleaned_instruction or "Thank you for your message. I will follow up shortly with more details.")

        if tone_key != "concise":
            lines.extend(["", "Please let me know if you have any questions or need anything else."])

        lines.extend(["", signoff])
        if sender_name:
            lines.append(sender_name)
        return "\n".join(lines).strip()


class LLMDraftAdapter:
    """Invokes an LLMBackend with retries and safe deterministic fallback."""

    def __init__(
        self,
        backend: LLMBackend | None = None,
        *,
        config: LLMAdapterConfig | None = None,
        fallback: DeterministicFallbackGenerator | None = None,
    ) -> None:
        self.backend = backend
        self.config = config or LLMAdapterConfig()
        self.fallback = fallback or DeterministicFallbackGenerator()

    def generate(
        self,
        *,
        messages: Sequence[Mapping[str, str]],
        instruction: str,
        recipient_name: str = "there",
        sender_name: str = "",
        tone: str = "professional",
        subject: str = "",
    ) -> LLMCompletionResult:
        """Attempt completion via backend; fall back cleanly on failure."""
        started = time.perf_counter()
        last_error: str | None = None
        attempts = 0

        if self.backend is not None:
            total_tries = max(1, self.config.max_retries + 1)
            for attempt in range(1, total_tries + 1):
                attempts = attempt
                try:
                    raw = self.backend.complete(
                        messages,
                        temperature=self.config.temperature,
                        max_tokens=self.config.max_tokens,
                    )
                    cleaned = (raw or "").strip()
                    if len(cleaned) >= self.config.min_response_chars:
                        return LLMCompletionResult(
                            text=cleaned,
                            provider=self.backend.provider_name,
                            used_fallback=False,
                            attempts=attempts,
                            latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
                            metadata={"response_chars": len(cleaned)},
                        )
                    last_error = f"Backend returned too-short response ({len(cleaned)} chars)"
                except Exception as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
        else:
            last_error = "No LLM backend configured"

        if not self.config.enable_fallback:
            raise RuntimeError(f"LLM draft generation failed after {attempts} attempt(s): {last_error}")

        fallback_text = self.fallback.generate(
            instruction=instruction,
            recipient_name=recipient_name,
            sender_name=sender_name,
            tone=tone,
            subject=subject,
        )
        return LLMCompletionResult(
            text=fallback_text,
            provider="deterministic-fallback",
            used_fallback=True,
            attempts=attempts,
            latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
            error=last_error,
            metadata={"tone": tone},
        )
