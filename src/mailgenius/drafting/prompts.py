"""Token-budgeted context packer and prompt templates for email drafting."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Mapping, Sequence


def estimate_tokens(text: str) -> int:
    """Approximate LLM token count (~4 characters per token)."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


@dataclass(frozen=True)
class ContextTurn:
    """Single message turn considered for prompt packing."""

    sender: str
    body: str
    subject: str = ""
    timestamp: str = ""


@dataclass(frozen=True)
class PackedContext:
    """Formatted thread context respecting a target token budget."""

    formatted_text: str
    included_turns: int
    dropped_turns: int
    truncated_latest: bool
    estimated_tokens: int


@dataclass(frozen=True)
class PromptTemplate:
    """Reusable system + user prompt template pair."""

    name: str
    system: str
    user_template: str

    def render(self, variables: Mapping[str, str]) -> tuple[str, str]:
        safe = {k: str(v) for k, v in variables.items()}
        return self.system, self.user_template.format(**safe)


@dataclass(frozen=True)
class PackedPrompt:
    """Ready-to-send prompt payload paired with token accounting."""

    template_name: str
    system: str
    user: str
    estimated_tokens: int
    dropped_turns: int = 0

    def as_messages(self) -> list[dict[str, str]]:
        return [
            {"role": "system", "content": self.system},
            {"role": "user", "content": self.user},
        ]


BUILTIN_PROMPTS: dict[str, PromptTemplate] = {
    "reply": PromptTemplate(
        name="reply",
        system=(
            "You are MailGenius, an executive email assistant. Write clear, accurate, "
            "and courteous email replies grounded strictly in the provided thread context. "
            "Do not invent facts, dates, or commitments."
        ),
        user_template=(
            "Tone: {tone}\n"
            "Max words: {max_words}\n"
            "Language: {language}\n\n"
            "Thread Context:\n{context}\n\n"
            "Instruction:\n{instruction}\n\n"
            "Draft only the email reply body."
        ),
    ),
    "compose": PromptTemplate(
        name="compose",
        system=(
            "You are MailGenius, a concise email writer. Draft a well-structured message "
            "with a clear call to action and zero filler."
        ),
        user_template=(
            "Recipient: {recipient}\n"
            "Subject hint: {subject}\n"
            "Tone: {tone}\n"
            "Max words: {max_words}\n"
            "Key points:\n{instruction}"
        ),
    ),
    "rewrite": PromptTemplate(
        name="rewrite",
        system=(
            "You rewrite email drafts to improve clarity, tone, and brevity while "
            "preserving all factual details and commitments."
        ),
        user_template=(
            "Target tone: {tone}\n"
            "Max words: {max_words}\n"
            "Original draft:\n{context}\n\n"
            "Rewrite instructions: {instruction}"
        ),
    ),
    "summarize": PromptTemplate(
        name="summarize",
        system=(
            "Summarize email threads into concise bullet points highlighting decisions, "
            "action items, and open questions."
        ),
        user_template="Thread:\n{context}\n\nFocus: {instruction}",
    ),
}


class ContextPacker:
    """Packs email thread turns newest-first within a strict token budget."""

    def __init__(self, *, max_context_tokens: int = 1500, min_latest_chars: int = 200) -> None:
        self.max_context_tokens = max(64, max_context_tokens)
        self.min_latest_chars = min_latest_chars

    def pack(self, turns: Sequence[ContextTurn]) -> PackedContext:
        if not turns:
            return PackedContext(
                formatted_text="(No prior thread history.)",
                included_turns=0,
                dropped_turns=0,
                truncated_latest=False,
                estimated_tokens=6,
            )

        selected: list[str] = []
        used_tokens = 0
        truncated_latest = False

        for reverse_idx, turn in enumerate(reversed(turns)):
            header = f"From: {turn.sender}"
            if turn.timestamp:
                header += f" | {turn.timestamp}"
            if turn.subject:
                header += f"\nSubject: {turn.subject}"
            block = f"{header}\n{turn.body.strip()}"
            block_tokens = estimate_tokens(block)

            if reverse_idx == 0 and block_tokens > self.max_context_tokens:
                allowed_chars = max(self.min_latest_chars, self.max_context_tokens * 4 - len(header) - 24)
                truncated = f"{header}\n{turn.body.strip()[:allowed_chars].rstrip()}...[truncated]"
                selected.append(truncated)
                used_tokens = estimate_tokens(truncated)
                truncated_latest = True
                break

            if used_tokens + block_tokens > self.max_context_tokens:
                break

            selected.append(block)
            used_tokens += block_tokens

        selected.reverse()
        dropped = len(turns) - len(selected)
        prefix = f"[{dropped} earlier message(s) omitted for brevity]\n---\n" if dropped > 0 else ""
        formatted = prefix + "\n---\n".join(selected)
        return PackedContext(
            formatted_text=formatted,
            included_turns=len(selected),
            dropped_turns=dropped,
            truncated_latest=truncated_latest,
            estimated_tokens=estimate_tokens(formatted),
        )


class PromptBuilder:
    """Combines ContextPacker with reusable prompt templates."""

    def __init__(
        self,
        *,
        packer: ContextPacker | None = None,
        templates: Mapping[str, PromptTemplate] | None = None,
    ) -> None:
        self.packer = packer or ContextPacker()
        self.templates: dict[str, PromptTemplate] = dict(BUILTIN_PROMPTS)
        if templates:
            self.templates.update(templates)

    def build_reply_prompt(
        self,
        *,
        instruction: str,
        turns: Sequence[ContextTurn],
        tone: str = "professional",
        max_words: int = 200,
        language: str = "en",
    ) -> PackedPrompt:
        packed = self.packer.pack(turns)
        template = self.templates["reply"]
        system, user = template.render(
            {
                "tone": tone,
                "max_words": str(max_words),
                "language": language,
                "context": packed.formatted_text,
                "instruction": instruction.strip(),
            }
        )
        return PackedPrompt(
            template_name=template.name,
            system=system,
            user=user,
            estimated_tokens=estimate_tokens(system) + estimate_tokens(user),
            dropped_turns=packed.dropped_turns,
        )

    def render_named(self, name: str, variables: Mapping[str, str]) -> PackedPrompt:
        if name not in self.templates:
            raise KeyError(f"Unknown prompt template: '{name}'")
        template = self.templates[name]
        system, user = template.render(variables)
        return PackedPrompt(
            template_name=template.name,
            system=system,
            user=user,
            estimated_tokens=estimate_tokens(system) + estimate_tokens(user),
        )
