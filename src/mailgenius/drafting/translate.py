"""Multilingual email translation prompt adapter with token protection."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Mapping


@dataclass(frozen=True)
class LanguageSpec:
    """Metadata guiding translation prompts for a target language."""

    code: str
    name: str
    supports_formal_register: bool = False
    rtl: bool = False


SUPPORTED_LANGUAGES: dict[str, LanguageSpec] = {
    "en": LanguageSpec("en", "English"),
    "es": LanguageSpec("es", "Spanish", supports_formal_register=True),
    "fr": LanguageSpec("fr", "French", supports_formal_register=True),
    "de": LanguageSpec("de", "German", supports_formal_register=True),
    "pt": LanguageSpec("pt", "Portuguese", supports_formal_register=True),
    "it": LanguageSpec("it", "Italian", supports_formal_register=True),
    "nl": LanguageSpec("nl", "Dutch", supports_formal_register=True),
    "ja": LanguageSpec("ja", "Japanese", supports_formal_register=True),
    "ko": LanguageSpec("ko", "Korean", supports_formal_register=True),
    "zh": LanguageSpec("zh", "Chinese (Simplified)"),
    "ar": LanguageSpec("ar", "Arabic", rtl=True),
    "hi": LanguageSpec("hi", "Hindi", supports_formal_register=True),
    "ru": LanguageSpec("ru", "Russian", supports_formal_register=True),
}

_PROTECTED_RE = re.compile(
    r"(```.*?```|`[^`]+`|\{\{[^}]+\}\}|https?://[^\s<>\"')]+|[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,})",
    re.DOTALL,
)


@dataclass(frozen=True)
class ProtectedText:
    """Source text with sensitive literals swapped for stable sentinel tokens."""

    masked_text: str
    token_map: Mapping[str, str] = field(default_factory=dict)

    def restore(self, translated_text: str) -> str:
        """Restore masked URLs, emails, code spans, and template placeholders."""
        restored = translated_text
        for token, original in self.token_map.items():
            restored = restored.replace(token, original)
        return restored


@dataclass(frozen=True)
class TranslationPrompt:
    """Prepared LLM prompt pair and restoration metadata for email translation."""

    source_lang: str
    target_lang: str
    system: str
    user: str
    token_map: Mapping[str, str] = field(default_factory=dict)

    def as_messages(self) -> list[dict[str, str]]:
        return [
            {"role": "system", "content": self.system},
            {"role": "user", "content": self.user},
        ]

    def finalize(self, raw_translation: str) -> str:
        """Restore any protected literal tokens in the model's translated output."""
        return ProtectedText("", self.token_map).restore((raw_translation or "").strip())


def mask_protected_tokens(text: str) -> ProtectedText:
    """Replace URLs, email addresses, code spans, and template slots with sentinels."""
    token_map: dict[str, str] = {}
    counter = 0

    def _replace(match: re.Match[str]) -> str:
        nonlocal counter
        original = match.group(0)
        for existing_key, existing_val in token_map.items():
            if existing_val == original:
                return existing_key
        sentinel = f"[[MG_TOKEN_{counter}]]"
        counter += 1
        token_map[sentinel] = original
        return sentinel

    masked = _PROTECTED_RE.sub(_replace, text or "")
    return ProtectedText(masked_text=masked, token_map=token_map)


class TranslationPromptAdapter:
    """Builds translation prompts preserving formatting, tone, glossary, and literals."""

    def __init__(self, *, glossary: Mapping[str, str] | None = None) -> None:
        self.glossary: dict[str, str] = dict(glossary or {})

    def _get_lang_spec(self, code: str) -> LanguageSpec:
        normalized = (code or "").strip().lower().split("-", 1)[0]
        if normalized not in SUPPORTED_LANGUAGES:
            supported = ", ".join(sorted(SUPPORTED_LANGUAGES))
            raise ValueError(f"Unsupported language code '{code}'. Supported: {supported}")
        return SUPPORTED_LANGUAGES[normalized]

    def build_prompt(
        self,
        *,
        text: str,
        target_lang: str,
        source_lang: str = "en",
        tone: str = "professional",
        formal_register: bool = True,
        extra_glossary: Mapping[str, str] | None = None,
    ) -> TranslationPrompt:
        """Construct a system/user translation prompt with protected tokens."""
        src = self._get_lang_spec(source_lang)
        dst = self._get_lang_spec(target_lang)
        protected = mask_protected_tokens(text)

        merged_glossary = dict(self.glossary)
        if extra_glossary:
            merged_glossary.update(extra_glossary)

        register_note = ""
        if dst.supports_formal_register:
            register_note = (
                f" Use the {'formal' if formal_register else 'informal'} register appropriate for {dst.name} business email."
            )
        rtl_note = " Ensure phrasing reads naturally for right-to-left display." if dst.rtl else ""

        system = (
            f"You are MailGenius's expert email translator. Translate from {src.name} to {dst.name} "
            f"with a {tone} tone.{register_note}{rtl_note} "
            "Preserve paragraph breaks, greetings, sign-offs, and keep all [[MG_TOKEN_N]] placeholders verbatim. "
            "Return only the translated email text."
        )

        lines = [f"Target language: {dst.name} ({dst.code})"]
        if merged_glossary:
            glossary_str = "\n".join(f"- {k} => {v}" for k, v in sorted(merged_glossary.items()))
            lines.append(f"Mandatory glossary:\n{glossary_str}")
        lines.append(f"Text to translate:\n{protected.masked_text}")

        return TranslationPrompt(
            source_lang=src.code,
            target_lang=dst.code,
            system=system,
            user="\n\n".join(lines),
            token_map=protected.token_map,
        )

    def missing_tokens(self, prompt: TranslationPrompt, translated_text: str) -> list[str]:
        """Return any sentinel tokens dropped or altered by the translator."""
        return [tok for tok in prompt.token_map if tok not in (translated_text or "")]
