"""Email-aware tokenizer, stopword filter, stemmer, and header analyzer."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

DEFAULT_STOPWORDS: frozenset[str] = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "been", "being", "but", "by",
        "can", "did", "do", "does", "for", "from", "had", "has", "have", "he",
        "her", "here", "him", "his", "how", "i", "if", "in", "into", "is", "it",
        "its", "me", "my", "no", "not", "of", "on", "or", "our", "out", "re",
        "fwd", "she", "so", "some", "such", "than", "that", "the", "their",
        "them", "then", "there", "these", "they", "this", "to", "too", "up",
        "us", "very", "was", "we", "were", "what", "when", "where", "which",
        "who", "will", "with", "would", "you", "your",
    }
)

_TOKEN_RE = re.compile(
    r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}|"
    r"https?://[^\s<>\"']+|"
    r"[a-zA-Z0-9]+(?:[-'][a-zA-Z0-9]+)*"
)
_EMAIL_ADDR_RE = re.compile(r"([a-zA-Z0-9._%+-]+)@([a-zA-Z0-9.-]+\.[a-zA-Z]{2,})")
_URL_HOST_RE = re.compile(r"https?://([^/:?#\s]+)", re.IGNORECASE)
_SUBJECT_PREFIX_RE = re.compile(r"^(?:\s*(?:re|fwd?|aw|sv)\s*:\s*)+", re.IGNORECASE)

_SUFFIX_RULES: tuple[tuple[str, str], ...] = (
    ("ations", "ate"),
    ("ation", "ate"),
    ("ments", "ment"),
    ("ness", ""),
    ("ings", ""),
    ("ing", ""),
    ("ied", "y"),
    ("ies", "y"),
    ("ers", "er"),
    ("ed", ""),
    ("es", ""),
    ("s", ""),
)


def strip_subject_prefixes(subject: str) -> str:
    """Remove leading Re:/Fwd:/Aw:/Sv: prefixes from an email subject line."""
    return _SUBJECT_PREFIX_RE.sub("", subject).strip()


def light_stem(token: str) -> str:
    """Apply conservative English suffix stripping without corrupting short words."""
    if len(token) <= 4 or "@" in token or "." in token or token.isdigit():
        return token
    for suffix, replacement in _SUFFIX_RULES:
        if token.endswith(suffix):
            stem = token[: -len(suffix)] + replacement
            if len(stem) >= 3:
                return stem
    return token


@dataclass(frozen=True)
class AnalyzerConfig:
    """Configuration controlling tokenization and normalization."""

    lowercase: bool = True
    remove_stopwords: bool = True
    apply_stemming: bool = True
    split_email_addresses: bool = True
    extract_url_hosts: bool = True
    min_token_length: int = 2
    stopwords: frozenset[str] = field(default_factory=lambda: DEFAULT_STOPWORDS)


class EmailAnalyzer:
    """Analyze email subjects, headers, and bodies into normalized search tokens."""

    def __init__(self, config: AnalyzerConfig | None = None) -> None:
        self.config = config or AnalyzerConfig()

    def analyze(self, text: str) -> list[str]:
        """Tokenize and normalize free-form email text into searchable terms."""
        if not text:
            return []
        tokens: list[str] = []
        for raw in _TOKEN_RE.findall(text):
            if raw.lower().startswith(("http://", "https://")):
                if self.config.extract_url_hosts:
                    host_match = _URL_HOST_RE.match(raw)
                    if host_match:
                        host = host_match.group(1)
                        host = host.lower() if self.config.lowercase else host
                        tokens.append(host)
                        for part in host.split("."):
                            self._emit(part, tokens)
                continue

            email_match = _EMAIL_ADDR_RE.fullmatch(raw)
            if email_match:
                full_addr = raw.lower() if self.config.lowercase else raw
                tokens.append(full_addr)
                if self.config.split_email_addresses:
                    local, domain = email_match.group(1), email_match.group(2)
                    self._emit(domain, tokens, stem=False)
                    for part in re.split(r"[._+-]+", local):
                        self._emit(part, tokens)
                    for part in domain.split("."):
                        self._emit(part, tokens, stem=False)
                continue

            self._emit(raw, tokens)
        return tokens

    def analyze_subject(self, subject: str) -> list[str]:
        """Strip reply/forward prefixes and analyze an email subject."""
        return self.analyze(strip_subject_prefixes(subject))

    def analyze_address_header(self, header_value: str) -> list[str]:
        """Analyze From/To/Cc header values into addresses, domains, and display names."""
        return self.analyze(header_value)

    def analyze_unique(self, text: str) -> list[str]:
        """Analyze text and return unique tokens preserving first-seen order."""
        return list(dict.fromkeys(self.analyze(text)))

    def analyze_batch(self, texts: Iterable[str]) -> list[list[str]]:
        """Analyze multiple strings sequentially."""
        return [self.analyze(t) for t in texts]

    def _emit(self, raw: str, out: list[str], *, stem: bool = True) -> None:
        token = raw.lower() if self.config.lowercase else raw
        if len(token) < self.config.min_token_length:
            return
        if self.config.remove_stopwords and token.lower() in self.config.stopwords:
            return
        if stem and self.config.apply_stemming:
            token = light_stem(token)
        if len(token) >= self.config.min_token_length:
            out.append(token)
