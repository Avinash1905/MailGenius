"""JWZ-style email conversation thread grouping algorithm."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from mailgenius.core.cache import sha256_text
from mailgenius.core.models import EmailMessage, EmailThread
from mailgenius.core.utils import normalize_message_id, normalize_subject


@dataclass(slots=True)
class _Container:
    """Tree node representing a single Message-ID in the JWZ container graph."""

    message_id: str
    message: EmailMessage | None = None
    parent: _Container | None = None
    children: list[_Container] = field(default_factory=list)

    def has_descendant(self, target: _Container) -> bool:
        stack = list(self.children)
        visited: set[str] = set()
        while stack:
            node = stack.pop()
            if node is target:
                return True
            if node.message_id in visited:
                continue
            visited.add(node.message_id)
            stack.extend(node.children)
        return False

    def add_child(self, child: _Container) -> None:
        if child is self or child.has_descendant(self):
            return
        if child.parent is not None and child in child.parent.children:
            child.parent.children.remove(child)
        child.parent = self
        if child not in self.children:
            self.children.append(child)

    def detach_from_parent(self) -> None:
        if self.parent is not None and self in self.parent.children:
            self.parent.children.remove(self)
        self.parent = None

    def iter_messages(self) -> list[EmailMessage]:
        collected: list[EmailMessage] = []
        stack = [self]
        visited: set[str] = set()
        while stack:
            node = stack.pop()
            if node.message_id in visited:
                continue
            visited.add(node.message_id)
            if node.message is not None:
                collected.append(node.message)
            stack.extend(reversed(node.children))
        return collected


class JWZThreadGrouper:
    """Group messages into ``EmailThread`` objects using a simplified JWZ algorithm."""

    def __init__(self, *, group_by_subject: bool = True) -> None:
        self.group_by_subject = group_by_subject

    def group(self, messages: Iterable[EmailMessage]) -> list[EmailThread]:
        """Partition ``messages`` into chronologically ordered conversation threads."""
        id_table: dict[str, _Container] = {}

        def get_container(msg_id: str) -> _Container:
            node = id_table.get(msg_id)
            if node is None:
                node = _Container(message_id=msg_id)
                id_table[msg_id] = node
            return node

        # Step 1: Build parent/child links from References and In-Reply-To headers.
        for message in messages:
            mid = normalize_message_id(message.message_id)
            if not mid:
                mid = f"<fallback-{sha256_text(message.subject + str(message.sent_at))[:20]}>"
            container = get_container(mid)
            container.message = message

            chain = list(dict.fromkeys(normalize_message_id(r) for r in message.references if r))
            reply_id = normalize_message_id(message.in_reply_to)
            if reply_id and reply_id not in chain:
                chain.append(reply_id)

            prev: _Container | None = None
            for ref_id in chain:
                ref_node = get_container(ref_id)
                if prev is not None and ref_node.parent is None and not ref_node.has_descendant(prev):
                    prev.add_child(ref_node)
                prev = ref_node

            if prev is not None and prev is not container:
                if container.parent is None or container.parent is prev:
                    prev.add_child(container)

        # Step 2: Collect roots and prune empty dummy nodes.
        roots = [node for node in id_table.values() if node.parent is None]
        pruned_roots: list[_Container] = []
        for root in roots:
            pruned_roots.extend(self._prune_empty(root))

        # Step 3: Optionally merge root sets sharing the same normalized subject.
        if self.group_by_subject:
            pruned_roots = self._merge_by_subject(pruned_roots)

        # Step 4: Materialize sorted EmailThread instances.
        threads: list[EmailThread] = []
        for root in pruned_roots:
            msgs = root.iter_messages()
            if not msgs:
                continue
            msgs.sort(key=lambda m: (m.sent_at, m.message_id))
            thread_subject = normalize_subject(msgs[0].subject) or "(no subject)"
            thread_id = f"thr_{sha256_text(msgs[0].message_id)[:16]}"
            thread = EmailThread(thread_id=thread_id, subject=thread_subject)
            for msg in msgs:
                thread.add_message(msg)
            threads.append(thread)

        threads.sort(
            key=lambda t: t.latest_message.sent_at if t.latest_message is not None else t.thread_id,
            reverse=True,
        )
        return threads

    def _prune_empty(self, node: _Container) -> list[_Container]:
        new_children: list[_Container] = []
        for child in list(node.children):
            new_children.extend(self._prune_empty(child))
        node.children = []
        for child in new_children:
            node.add_child(child)

        if node.message is None:
            promoted = list(node.children)
            for child in promoted:
                child.detach_from_parent()
            node.children = []
            return promoted
        return [node]

    def _merge_by_subject(self, roots: list[_Container]) -> list[_Container]:
        subject_table: dict[str, _Container] = {}
        merged: list[_Container] = []

        for root in roots:
            msgs = root.iter_messages()
            if not msgs:
                continue
            subject = normalize_subject(msgs[0].subject).lower()
            if not subject:
                merged.append(root)
                continue
            existing = subject_table.get(subject)
            if existing is None:
                subject_table[subject] = root
                merged.append(root)
                continue
            existing.add_child(root)

        return [node for node in merged if node.parent is None]
