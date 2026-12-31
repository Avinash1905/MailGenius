"""Tone and formality style adapter for MailGenius email drafts."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re


class ToneProfile(str, Enum):
    """Target stylistic profile for draft adaptation."""

    FORMAL = "formal"
    FRIENDLY = "friendly"
    CONCISE = "concise"
    EMPATHETIC = "empathetic"
    EXECUTIVE = "executive"


@dataclass(frozen=True)
class ToneAdaptationResult:
    """Result of adapting an email draft to a target tone profile."""

    original_text: str
    adapted_text: str
    target_tone: ToneProfile
    original_formality: float
    adapted_formality: float
    applied_changes: tuple[str, ...] = ()


_CONTRACTIONS_EXPAND: dict[str, str] = {
    "can't": "cannot", "won't": "will not", "don't": "do not", "doesn't": "does not",
    "didn't": "did not", "isn't": "is not", "aren't": "are not", "wasn't": "was not",
    "weren't": "were not", "i'm": "I am", "we're": "we are", "you're": "you are",
    "it's": "it is", "that's": "that is", "i've": "I have", "we've": "we have",
    "i'll": "I will", "we'll": "we will", "let's": "let us",
}

_CONTRACTIONS_COLLAPSE: dict[str, str] = {
    "cannot": "can't", "will not": "won't", "do not": "don't", "does not": "doesn't",
    "did not": "didn't", "is not": "isn't", "are not": "aren't", "i am": "I'm",
    "we are": "we're", "you are": "you're", "it is": "it's", "that is": "that's",
    "i have": "I've", "we have": "we've", "i will": "I'll", "we will": "we'll",
}

_PROFILE_REPLACEMENTS: dict[ToneProfile, tuple[tuple[str, str], ...]] = {
    ToneProfile.FORMAL: (
        ("hey ", "Dear "),
        ("hi ", "Hello "),
        ("thanks!", "Thank you."),
        ("thanks", "thank you"),
        ("asap", "at your earliest convenience"),
        ("gonna", "going to"),
        ("wanna", "want to"),
        ("fyi", "for your information"),
        ("cheers,", "Sincerely,"),
        ("best,", "Kind regards,"),
        ("got it", "noted"),
    ),
    ToneProfile.FRIENDLY: (
        ("dear sir or madam", "Hi there"),
        ("sincerely,", "Warmly,"),
        ("kind regards,", "Best,"),
        ("at your earliest convenience", "when you get a chance"),
        ("please be advised that", "just a quick heads-up that"),
        ("i would like to inform you", "wanted to let you know"),
        ("do not hesitate to contact", "feel free to reach out to"),
    ),
    ToneProfile.CONCISE: (
        ("i am writing to let you know that ", ""),
        ("just wanted to check in on ", "Checking in on "),
        ("please do not hesitate to reach out if you have any questions", "Let me know if you have questions"),
        ("at this point in time", "now"),
        ("in order to", "to"),
        ("due to the fact that", "because"),
        ("please find attached", "Attached:"),
        ("thank you in advance for your patience and understanding", "Thanks for your patience"),
    ),
    ToneProfile.EMPATHETIC: (
        ("you failed to", "it looks like we missed"),
        ("as i already stated", "to clarify from my earlier note"),
        ("that is not possible", "I understand why that matters, though we cannot do that directly"),
        ("sorry for the delay", "I appreciate your patience and sincerely apologize for the delay"),
        ("wrong", "unexpected"),
    ),
    ToneProfile.EXECUTIVE: (
        ("i think maybe we could", "I recommend we"),
        ("just checking in to see", "Status request:"),
        ("long story short", "Bottom line"),
        ("please find attached", "Summary attached:"),
        ("kindly let me know your thoughts", "Decision needed"),
        ("at your earliest convenience", "by EOD"),
    ),
}

_FORMAL_MARKERS = frozenset({"sincerely", "regards", "dear", "respectfully", "kindly", "hereby", "convenience", "appreciate", "furthermore", "therefore"})
_INFORMAL_MARKERS = frozenset({"hey", "cool", "awesome", "yep", "nope", "gonna", "wanna", "btw", "fyi", "cheers", "thx", "lol"})


def _preserve_case(source: str, replacement: str) -> str:
    if not replacement:
        return ""
    if source.isupper() and len(source) > 1:
        return replacement.upper()
    if source[0].isupper():
        return replacement[0].upper() + replacement[1:]
    return replacement


def _replace_word_phrase(text: str, phrase: str, replacement: str) -> tuple[str, bool]:
    pattern = re.compile(r"\b" + re.escape(phrase) + r"\b", re.IGNORECASE)
    changed = False

    def _sub(match: re.Match[str]) -> str:
        nonlocal changed
        changed = True
        return _preserve_case(match.group(0), replacement)

    return pattern.sub(_sub, text), changed


def formality_score(text: str) -> float:
    """Estimate formality level in [0.0, 1.0] based on lexical and contraction cues."""
    if not text or not text.strip():
        return 0.5
    words = re.findall(r"[a-z']+", text.lower())
    if not words:
        return 0.5
    contractions = sum(1 for w in words if w in _CONTRACTIONS_EXPAND)
    formal_hits = sum(1 for w in words if w in _FORMAL_MARKERS)
    informal_hits = sum(1 for w in words if w in _INFORMAL_MARKERS)
    exclamations = text.count("!")

    score = 0.55
    score += min(0.3, formal_hits * 0.08)
    score -= min(0.3, informal_hits * 0.1)
    score -= min(0.2, contractions * 0.05)
    score -= min(0.15, exclamations * 0.04)
    return round(max(0.0, min(1.0, score)), 3)


class ToneAdapter:
    """Transforms draft phrasing and contractions to match a target ToneProfile."""

    def adapt(self, text: str, tone: ToneProfile) -> ToneAdaptationResult:
        """Rewrite draft text to match the requested tone profile."""
        original = text or ""
        orig_score = formality_score(original)
        updated = original
        changes: list[str] = []

        if tone in (ToneProfile.FORMAL, ToneProfile.EXECUTIVE):
            for short, expanded in _CONTRACTIONS_EXPAND.items():
                updated, did = _replace_word_phrase(updated, short, expanded)
                if did:
                    changes.append(f"expand:{short}->{expanded}")
        elif tone == ToneProfile.FRIENDLY:
            for expanded, short in _CONTRACTIONS_COLLAPSE.items():
                updated, did = _replace_word_phrase(updated, expanded, short)
                if did:
                    changes.append(f"contract:{expanded}->{short}")

        for source, target in _PROFILE_REPLACEMENTS.get(tone, ()):
            pattern = re.compile(re.escape(source), re.IGNORECASE)
            if pattern.search(updated):
                updated = pattern.sub(lambda m, t=target: _preserve_case(m.group(0), t), updated)
                changes.append(f"phrase:{source.strip()}->{target.strip() or '(removed)'}")

        if tone == ToneProfile.FORMAL:
            if "!" in updated:
                updated = updated.replace("!", ".")
                changes.append("punctuation:exclamation->period")
        elif tone == ToneProfile.CONCISE:
            updated = re.sub(r"[ \t]{2,}", " ", updated)
            updated = re.sub(r"\n{3,}", "\n\n", updated).strip()

        if tone == ToneProfile.EXECUTIVE and updated and len(updated.split()) > 12:
            if not updated.lstrip().startswith(("TL;DR:", "Summary:", "Bottom line:")):
                sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", updated) if s.strip()]
                if len(sentences) >= 3:
                    updated = f"Summary: {sentences[0]}\n\n" + " ".join(sentences[1:])
                    changes.append("structure:prepend_summary")

        new_score = formality_score(updated)
        return ToneAdaptationResult(
            original_text=original,
            adapted_text=updated,
            target_tone=tone,
            original_formality=orig_score,
            adapted_formality=new_score,
            applied_changes=tuple(changes),
        )
