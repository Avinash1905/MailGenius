"""Missing-attachment mention detector for outgoing MailGenius drafts."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Sequence


@dataclass(frozen=True)
class AttachmentMention:
    """Single detected phrase implying a file should be attached."""

    phrase: str
    category: str
    weight: float
    line_number: int


@dataclass(frozen=True)
class AttachmentCheckResult:
    """Evaluation result indicating whether the sender may have forgotten an attachment."""

    should_warn: bool
    confidence: float
    attachment_count: int
    mentions: tuple[AttachmentMention, ...] = ()
    referenced_files: tuple[str, ...] = ()
    message: str = ""


_MENTION_PATTERNS: tuple[tuple[str, re.Pattern[str], float], ...] = (
    ("explicit_attach", re.compile(r"\b(please find attached|see attached|attached (is|are|here|below|file|document|report|invoice|deck|resume|pdf)|i(?:'ve| have) attached|attaching the)\b", re.I), 0.85),
    ("implicit_attach", re.compile(r"\b(attached for your review|attachment included|enclosed (is|are|here)|here is the (attached|file|report|pdf))\b", re.I), 0.72),
    ("file_reference", re.compile(r"\b(included the (spreadsheet|slides|deck|contract|invoice|pdf|document)|find (it|them) attached)\b", re.I), 0.65),
)

_FILENAME_RE = re.compile(
    r"\b([A-Za-z0-9_\-]{2,}\.(?:pdf|docx?|xlsx?|pptx?|csv|zip|png|jpe?g|txt))\b",
    re.I,
)

_NEGATION_GUARDS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(no attachment|without (an )?attachment|forgot to attach|didn't attach|did not attach|will attach (later|soon|separately)|attach (it )?later)\b", re.I),
    re.compile(r"\b(link instead of|not attached|unable to attach|please attach|could you attach|can you attach)\b", re.I),
)


def _strip_quoted_lines(body: str) -> list[tuple[int, str]]:
    lines: list[tuple[int, str]] = []
    for idx, line in enumerate((body or "").splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith(">"):
            continue
        if stripped == "--":
            break
        if re.match(r"^On .+ wrote:$", stripped, re.I):
            break
        lines.append((idx, line))
    return lines


def _is_negated(line: str) -> bool:
    return any(guard.search(line) for guard in _NEGATION_GUARDS)


class AttachmentMentionDetector:
    """Warns when an email claims to include attachments but none are attached."""

    def __init__(self, *, warn_threshold: float = 0.6) -> None:
        self.warn_threshold = warn_threshold

    def check(
        self,
        *,
        subject: str,
        body: str,
        attachments: Sequence[str] = (),
    ) -> AttachmentCheckResult:
        """Inspect draft subject and body for unfulfilled attachment mentions."""
        attachment_count = len(attachments)
        if attachment_count > 0:
            return AttachmentCheckResult(
                should_warn=False,
                confidence=0.0,
                attachment_count=attachment_count,
                message=f"{attachment_count} attachment(s) present.",
            )

        mentions: list[AttachmentMention] = []
        referenced_files: list[str] = []

        subj_line = (subject or "").strip()
        if subj_line and not _is_negated(subj_line):
            for category, pattern, weight in _MENTION_PATTERNS:
                for match in pattern.finditer(subj_line):
                    mentions.append(AttachmentMention(match.group(0), category, weight, 0))

        for line_no, line in _strip_quoted_lines(body):
            if _is_negated(line):
                continue
            for category, pattern, weight in _MENTION_PATTERNS:
                for match in pattern.finditer(line):
                    mentions.append(AttachmentMention(match.group(0), category, weight, line_no))
            for fn_match in _FILENAME_RE.finditer(line):
                fname = fn_match.group(1)
                if fname not in referenced_files:
                    referenced_files.append(fname)

        if not mentions and not referenced_files:
            return AttachmentCheckResult(
                should_warn=False,
                confidence=0.0,
                attachment_count=0,
                message="No attachment references detected.",
            )

        base_conf = max((m.weight for m in mentions), default=0.0)
        bonus = min(0.14, 0.07 * len(referenced_files))
        if not mentions and referenced_files:
            base_conf = 0.52
        confidence = round(min(0.99, base_conf + bonus), 3)
        should_warn = confidence >= self.warn_threshold

        if should_warn:
            preview = mentions[0].phrase if mentions else referenced_files[0]
            msg = f"Your draft mentions '{preview}', but no files are attached."
        else:
            msg = "Low-confidence file mention detected."

        return AttachmentCheckResult(
            should_warn=should_warn,
            confidence=confidence,
            attachment_count=0,
            mentions=tuple(mentions),
            referenced_files=tuple(referenced_files),
            message=msg,
        )
