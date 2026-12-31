"""HTML-to-text email body sanitizer using stdlib ``html.parser``."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlparse

_IGNORED_TAGS = frozenset({"script", "style", "head", "noscript", "iframe", "object", "svg", "template"})
_BLOCK_TAGS = frozenset(
    {"p", "div", "section", "article", "header", "footer", "blockquote", "tr", "table", "h1", "h2", "h3", "h4", "h5", "h6"}
)
_SAFE_SCHEMES = frozenset({"http", "https", "mailto"})


@dataclass(frozen=True, slots=True)
class SanitizedHtml:
    """Structured output returned after sanitizing an HTML email body."""

    text: str
    links: tuple[str, ...] = ()
    tracking_pixels_removed: int = 0


class _EmailHtmlParser(HTMLParser):
    def __init__(self, *, include_links: bool = True) -> None:
        super().__init__(convert_charrefs=True)
        self.include_links = include_links
        self._skip_depth = 0
        self._parts: list[str] = []
        self._href_stack: list[str] = []
        self.links: list[str] = []
        self.tracking_pixels = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if lower in _IGNORED_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return

        if lower == "img":
            if self._is_tracking_pixel(attr_map):
                self.tracking_pixels += 1
                return
            alt = attr_map.get("alt", "").strip()
            if alt:
                self._parts.append(f"[{alt}]")
            return

        if lower == "br":
            self._parts.append("\n")
        elif lower == "li":
            self._parts.append("\n- ")
        elif lower in _BLOCK_TAGS:
            self._parts.append("\n\n")
        elif lower == "td":
            self._parts.append("  ")
        elif lower == "a":
            href = attr_map.get("href", "").strip()
            safe_href = _sanitize_url(href)
            self._href_stack.append(safe_href)
            if safe_href and safe_href not in self.links:
                self.links.append(safe_href)

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in _IGNORED_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if self._skip_depth > 0:
            return

        if lower == "a" and self._href_stack:
            href = self._href_stack.pop()
            if self.include_links and href:
                self._parts.append(f" ({href})")
        elif lower in _BLOCK_TAGS:
            self._parts.append("\n\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0 or not data:
            return
        self._parts.append(data)

    def get_text(self) -> str:
        raw = "".join(self._parts)
        raw = html.unescape(raw)
        lines = [" ".join(line.split()) for line in raw.splitlines()]
        collapsed = "\n".join(lines)
        collapsed = re.sub(r"\n{3,}", "\n\n", collapsed)
        return collapsed.strip()

    @staticmethod
    def _is_tracking_pixel(attrs: dict[str, str]) -> bool:
        width = attrs.get("width", "").strip().lower().removesuffix("px")
        height = attrs.get("height", "").strip().lower().removesuffix("px")
        if width in {"0", "1"} and height in {"0", "1"}:
            return True
        style = attrs.get("style", "").lower().replace(" ", "")
        return "display:none" in style or "visibility:hidden" in style


def _sanitize_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url)
    if parsed.scheme.lower() in _SAFE_SCHEMES:
        return url
    return ""


def sanitize_html_body(
    html_body: str,
    *,
    include_links: bool = True,
) -> SanitizedHtml:
    """Convert an HTML email body into safe, readable plain text."""
    if not html_body or not html_body.strip():
        return SanitizedHtml(text="")
    parser = _EmailHtmlParser(include_links=include_links)
    parser.feed(html_body)
    parser.close()
    return SanitizedHtml(
        text=parser.get_text(),
        links=tuple(parser.links),
        tracking_pixels_removed=parser.tracking_pixels,
    )


def html_to_plain_text(html_body: str, *, include_links: bool = False) -> str:
    """Convenience helper returning only the sanitized plain-text body."""
    return sanitize_html_body(html_body, include_links=include_links).text
