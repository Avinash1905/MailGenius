"""Reusable reply template registry with placeholder validation."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Iterable, Mapping


_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")


class TemplateError(Exception):
    """Base error for template registry and rendering operations."""


class TemplateNotFoundError(TemplateError):
    """Raised when a requested template ID does not exist."""


class MissingVariableError(TemplateError):
    """Raised when required template placeholders are not provided."""


@dataclass(frozen=True)
class RenderedTemplate:
    """Output produced after interpolating a reply template."""

    template_id: str
    subject: str
    body: str
    used_variables: dict[str, str]


@dataclass(frozen=True)
class ReplyTemplate:
    """Reusable subject and body reply template with `{{variable}}` slots."""

    template_id: str
    name: str
    category: str
    subject_template: str
    body_template: str
    defaults: Mapping[str, str] = field(default_factory=dict)
    tags: tuple[str, ...] = ()
    description: str = ""

    @property
    def variables(self) -> tuple[str, ...]:
        combined = f"{self.subject_template}\n{self.body_template}"
        return tuple(dict.fromkeys(_PLACEHOLDER_RE.findall(combined)))

    @property
    def required_variables(self) -> tuple[str, ...]:
        return tuple(v for v in self.variables if v not in self.defaults)

    def render(self, variables: Mapping[str, str] | None = None, *, strict: bool = True) -> RenderedTemplate:
        """Substitute placeholders using provided variables and template defaults."""
        merged: dict[str, str] = {k: str(v) for k, v in self.defaults.items()}
        if variables:
            for key, value in variables.items():
                if value is not None:
                    merged[key] = str(value)

        missing = [name for name in self.variables if name not in merged]
        if strict and missing:
            raise MissingVariableError(
                f"Template '{self.template_id}' is missing required variables: {', '.join(missing)}"
            )

        def _replace(match: re.Match[str]) -> str:
            key = match.group(1)
            return merged.get(key, match.group(0))

        subject = _PLACEHOLDER_RE.sub(_replace, self.subject_template).strip()
        body = _PLACEHOLDER_RE.sub(_replace, self.body_template).strip()
        used = {k: merged[k] for k in self.variables if k in merged}
        return RenderedTemplate(
            template_id=self.template_id,
            subject=subject,
            body=body,
            used_variables=used,
        )


def builtin_templates() -> tuple[ReplyTemplate, ...]:
    """Return a curated set of default MailGenius reply templates."""
    return (
        ReplyTemplate(
            template_id="ack_receipt",
            name="Acknowledge Receipt",
            category="general",
            subject_template="Re: {{subject}}",
            body_template=(
                "Hi {{recipient_name}},\n\n"
                "Thanks for reaching out. I have received your message regarding {{topic}} "
                "and will follow up by {{eta}}.\n\n"
                "Best,\n{{sender_name}}"
            ),
            defaults={"eta": "end of day tomorrow", "topic": "this request"},
            tags=("ack", "quick", "inbox"),
            description="Quick acknowledgment confirming receipt and expected reply window.",
        ),
        ReplyTemplate(
            template_id="meeting_confirm",
            name="Confirm Meeting",
            category="scheduling",
            subject_template="Confirmed: {{meeting_title}}",
            body_template=(
                "Hi {{recipient_name}},\n\n"
                "Confirming our meeting on {{date}} at {{time}}. "
                "Agenda: {{agenda}}.\n\n"
                "Looking forward to speaking with you.\n\n"
                "Best,\n{{sender_name}}"
            ),
            defaults={"agenda": "review updates and next steps"},
            tags=("calendar", "meeting"),
            description="Standard confirmation with date, time, and agenda.",
        ),
        ReplyTemplate(
            template_id="polite_decline",
            name="Polite Decline",
            category="general",
            subject_template="Re: {{subject}}",
            body_template=(
                "Hi {{recipient_name}},\n\n"
                "Thank you for thinking of us for {{opportunity}}. "
                "Unfortunately, we are unable to move forward right now due to {{reason}}. "
                "Please keep us in mind for future updates.\n\n"
                "Best regards,\n{{sender_name}}"
            ),
            defaults={"reason": "current priorities and bandwidth"},
            tags=("decline", "outreach"),
            description="Courteous decline preserving the relationship.",
        ),
        ReplyTemplate(
            template_id="support_resolved",
            name="Support Resolution",
            category="support",
            subject_template="Resolved: {{ticket_id}} - {{issue_summary}}",
            body_template=(
                "Hello {{recipient_name}},\n\n"
                "We have resolved issue {{ticket_id}} ({{issue_summary}}). "
                "{{resolution_details}}\n\n"
                "Please reply if you notice anything unexpected.\n\n"
                "Kind regards,\n{{sender_name}}"
            ),
            defaults={"resolution_details": "Everything is now operating normally."},
            tags=("support", "resolution"),
            description="Closing reply after resolving a customer ticket.",
        ),
    )


class TemplateRegistry:
    """In-memory registry for storing, searching, and rendering reply templates."""

    def __init__(self, *, load_builtins: bool = True) -> None:
        self._templates: dict[str, ReplyTemplate] = {}
        if load_builtins:
            self.register_many(builtin_templates())

    def register(self, template: ReplyTemplate) -> None:
        if not template.template_id.strip():
            raise TemplateError("Template ID must not be empty")
        self._templates[template.template_id] = template

    def register_many(self, templates: Iterable[ReplyTemplate]) -> None:
        for template in templates:
            self.register(template)

    def get(self, template_id: str) -> ReplyTemplate:
        template = self._templates.get(template_id)
        if template is None:
            raise TemplateNotFoundError(f"Unknown template ID: '{template_id}'")
        return template

    def remove(self, template_id: str) -> bool:
        return self._templates.pop(template_id, None) is not None

    def list_all(self) -> list[ReplyTemplate]:
        return sorted(self._templates.values(), key=lambda t: (t.category, t.template_id))

    def search(
        self,
        *,
        category: str | None = None,
        tag: str | None = None,
        query: str | None = None,
    ) -> list[ReplyTemplate]:
        q = query.lower().strip() if query else ""
        cat = category.lower().strip() if category else ""
        tg = tag.lower().strip() if tag else ""
        results: list[ReplyTemplate] = []
        for tmpl in self.list_all():
            if cat and tmpl.category.lower() != cat:
                continue
            if tg and tg not in {t.lower() for t in tmpl.tags}:
                continue
            if q and q not in f"{tmpl.name} {tmpl.description} {tmpl.body_template}".lower():
                continue
            results.append(tmpl)
        return results

    def render(self, template_id: str, variables: Mapping[str, str] | None = None, *, strict: bool = True) -> RenderedTemplate:
        return self.get(template_id).render(variables, strict=strict)
