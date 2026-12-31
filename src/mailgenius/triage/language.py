"""Email text normalizer and lightweight language detector for triage."""

from __future__ import annotations

from dataclasses import dataclass
import html
import re
import unicodedata


@dataclass(frozen=True)
class LanguageDetection:
    """Language detection outcome with confidence and ranked alternatives."""

    language: str
    confidence: float
    script: str
    candidates: tuple[tuple[str, float], ...] = ()
    normalized_text: str = ""


_STOPWORDS: dict[str, frozenset[str]] = {
    "en": frozenset({"the", "and", "is", "in", "to", "for", "of", "with", "that", "this", "we", "you", "have", "please", "your", "are", "from", "will"}),
    "es": frozenset({"el", "la", "los", "las", "de", "que", "y", "en", "para", "por", "con", "una", "como", "gracias", "hola", "favor", "su", "es"}),
    "fr": frozenset({"le", "la", "les", "de", "des", "et", "en", "est", "pour", "dans", "vous", "nous", "merci", "bonjour", "avec", "une", "sur", "pas"}),
    "de": frozenset({"der", "die", "das", "und", "ist", "in", "den", "von", "für", "mit", "nicht", "sie", "wir", "danke", "hallo", "bitte", "auf", "ein"}),
    "pt": frozenset({"o", "a", "os", "as", "de", "do", "da", "e", "em", "para", "com", "não", "uma", "por", "obrigado", "olá", "você", "que"}),
    "it": frozenset({"il", "lo", "la", "gli", "le", "di", "che", "e", "in", "per", "con", "non", "una", "grazie", "ciao", "salve", "sono", "del"}),
}

_DIACRITIC_HINTS: dict[str, str] = {
    "es": "ñ¿¡",
    "fr": "çœàèêëîïû",
    "de": "ßäöü",
    "pt": "ãõç",
    "it": "àèéìòù",
}

_WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)
_URL_RE = re.compile(r"https?://\S+", re.I)
_EMAIL_RE = re.compile(r"\S+@\S+\.\S+")
_SIG_SEP_RE = re.compile(r"\n--\s*\n.*$", re.DOTALL)
_QUOTE_HEADER_RE = re.compile(r"\nOn .{5,120} wrote:\s*$", re.I | re.MULTILINE)
_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
_MULTI_WS_RE = re.compile(r"[ \t]+")


def strip_email_noise(text: str, *, strip_quotes: bool = True, strip_signature: bool = True) -> str:
    """Clean raw email text by unescaping HTML, removing quotes, and collapsing whitespace."""
    cleaned = html.unescape(text or "")
    cleaned = _ZERO_WIDTH_RE.sub("", cleaned)
    cleaned = unicodedata.normalize("NFKC", cleaned)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")

    if strip_signature:
        cleaned = _SIG_SEP_RE.sub("", cleaned)

    if strip_quotes:
        lines: list[str] = []
        for line in cleaned.split("\n"):
            if line.lstrip().startswith(">"):
                continue
            lines.append(line)
        cleaned = "\n".join(lines)
        match = _QUOTE_HEADER_RE.search(cleaned)
        if match:
            cleaned = cleaned[: match.start()]

    cleaned = _URL_RE.sub(" ", cleaned)
    cleaned = _EMAIL_RE.sub(" ", cleaned)
    cleaned = _MULTI_WS_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _detect_script(text: str) -> tuple[str, str | None]:
    counts: dict[str, int] = {
        "latin": 0, "cyrillic": 0, "arabic": 0, "cjk": 0, "hangul": 0, "devanagari": 0, "hiragana": 0,
    }
    for ch in text:
        if not ch.isalpha():
            continue
        cp = ord(ch)
        if cp < 0x0250:
            counts["latin"] += 1
        elif 0x0400 <= cp <= 0x04FF:
            counts["cyrillic"] += 1
        elif 0x0600 <= cp <= 0x06FF:
            counts["arabic"] += 1
        elif 0x0900 <= cp <= 0x097F:
            counts["devanagari"] += 1
        elif 0x3040 <= cp <= 0x30FF:
            counts["hiragana"] += 1
        elif 0xAC00 <= cp <= 0xD7AF:
            counts["hangul"] += 1
        elif 0x4E00 <= cp <= 0x9FFF:
            counts["cjk"] += 1

    dominant, value = max(counts.items(), key=lambda item: item[1])
    if value == 0:
        return "unknown", "und"
    script_to_lang: dict[str, str | None] = {
        "latin": None,
        "cyrillic": "ru",
        "arabic": "ar",
        "devanagari": "hi",
        "hiragana": "ja",
        "hangul": "ko",
        "cjk": "zh",
    }
    return dominant, script_to_lang[dominant]


class LanguageDetector:
    """Detects primary email language using script ranges and stopword scoring."""

    def __init__(self, *, default_language: str = "und") -> None:
        self.default_language = default_language

    def normalize(self, text: str) -> str:
        """Normalize an email body for downstream classification."""
        return strip_email_noise(text)

    def detect(self, text: str) -> LanguageDetection:
        """Detect language code and confidence from raw email text."""
        normalized = strip_email_noise(text)
        if not normalized:
            return LanguageDetection(
                language=self.default_language,
                confidence=0.0,
                script="unknown",
                normalized_text="",
            )

        script, fixed_lang = _detect_script(normalized)
        if fixed_lang is not None:
            return LanguageDetection(
                language=fixed_lang,
                confidence=0.92 if len(normalized) >= 12 else 0.72,
                script=script,
                candidates=((fixed_lang, 1.0),),
                normalized_text=normalized,
            )

        tokens = [tok.lower() for tok in _WORD_RE.findall(normalized)]
        if not tokens:
            return LanguageDetection(
                language=self.default_language,
                confidence=0.0,
                script=script,
                normalized_text=normalized,
            )

        scores: dict[str, float] = {lang: 0.0 for lang in _STOPWORDS}
        lowered = normalized.lower()
        for lang, stops in _STOPWORDS.items():
            hits = sum(1 for tok in tokens if tok in stops)
            scores[lang] += hits * 1.5
            hint_chars = _DIACRITIC_HINTS.get(lang, "")
            if hint_chars:
                scores[lang] += sum(1.0 for ch in lowered if ch in hint_chars) * 0.8

        ranked = sorted(scores.items(), key=lambda pair: pair[1], reverse=True)
        total = sum(val for _, val in ranked)
        if total <= 0:
            return LanguageDetection(
                language=self.default_language,
                confidence=0.1,
                script=script,
                normalized_text=normalized,
            )

        candidates = tuple((lang, round(val / total, 3)) for lang, val in ranked if val > 0)
        best_lang, best_score = ranked[0]
        runner_up = ranked[1][1] if len(ranked) > 1 else 0.0
        margin = (best_score - runner_up) / total
        length_factor = min(1.0, len(tokens) / 20.0)
        confidence = round(max(0.2, min(0.99, (0.4 + 0.55 * margin) * (0.65 + 0.35 * length_factor))), 3)

        return LanguageDetection(
            language=best_lang,
            confidence=confidence,
            script=script,
            candidates=candidates,
            normalized_text=normalized,
        )
