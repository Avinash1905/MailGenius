"""Incremental IMAP4 sync adapter with UIDVALIDITY cursor tracking."""

from __future__ import annotations

import imaplib
import re
from collections.abc import Callable
from typing import Any, Protocol

from mailgenius.core.config import ImapSettings
from mailgenius.core.exceptions import MailGeniusError, SourceConnectionError
from mailgenius.core.resilience import RetryPolicy, execute_with_retry
from mailgenius.ingestion.base import BaseMailSource, IngestionBatch, SyncCursor
from mailgenius.ingestion.eml_parser import EmlParser

_UIDVALIDITY_RE = re.compile(rb"UIDVALIDITY\s+(\d+)", re.IGNORECASE)


class ImapClientProtocol(Protocol):
    """Minimal subset of ``imaplib.IMAP4`` needed by ``ImapAdapter``."""

    def login(self, user: str, password: str) -> tuple[str, list[Any]]: ...
    def select(self, mailbox: str = "INBOX", readonly: bool = True) -> tuple[str, list[Any]]: ...
    def uid(self, command: str, *args: str) -> tuple[str, list[Any]]: ...
    def logout(self) -> tuple[str, list[Any]]: ...


def _default_client_factory(settings: ImapSettings) -> ImapClientProtocol:
    if settings.use_ssl:
        return imaplib.IMAP4_SSL(
            host=settings.host,
            port=settings.port,
            timeout=settings.timeout_seconds,
        )
    return imaplib.IMAP4(
        host=settings.host,
        port=settings.port,
        timeout=settings.timeout_seconds,
    )


class ImapAdapter(BaseMailSource):
    """Incremental IMAP source fetching messages strictly newer than the last UID."""

    def __init__(
        self,
        settings: ImapSettings,
        *,
        parser: EmlParser | None = None,
        client_factory: Callable[[ImapSettings], ImapClientProtocol] | None = None,
        retry_policy: RetryPolicy | None = None,
        source_name: str = "imap",
    ) -> None:
        super().__init__(source_name)
        self.settings = settings
        self.parser = parser or EmlParser(source=source_name)
        self._client_factory = client_factory or _default_client_factory
        self._retry_policy = retry_policy or RetryPolicy(
            max_attempts=3,
            base_delay_seconds=0.1,
            retryable_exceptions=(OSError, TimeoutError, imaplib.IMAP4.abort),
        )
        self._client: ImapClientProtocol | None = None
        self._uid_validity: int = 0

    def open(self) -> None:
        if not self.settings.host:
            raise SourceConnectionError("IMAP host must be configured")
        try:
            client = execute_with_retry(
                lambda: self._client_factory(self.settings),
                self._retry_policy,
            )
            status, _ = client.login(self.settings.username, self.settings.password)
            if status != "OK":
                raise SourceConnectionError(f"IMAP login failed with status {status!r}")
            select_status, data = client.select(self.settings.mailbox, readonly=True)
            if select_status != "OK":
                raise SourceConnectionError(
                    f"IMAP select({self.settings.mailbox!r}) failed with status {select_status!r}"
                )
            self._uid_validity = self._extract_uidvalidity(data)
            self._client = client
            super().open()
        except SourceConnectionError:
            raise
        except Exception as exc:
            raise SourceConnectionError(
                f"Failed to connect to IMAP server {self.settings.host}:{self.settings.port}",
                cause=exc,
            ) from exc

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.logout()
            except Exception:
                pass
            self._client = None
        super().close()

    def fetch(self, *, cursor: SyncCursor | None = None, limit: int = 50) -> IngestionBatch:
        if limit <= 0:
            raise ValueError("limit must be positive")
        opened_here = not self.is_open
        if opened_here:
            self.open()
        try:
            assert self._client is not None
            last_uid = 0
            if cursor is not None and cursor.uid_validity == self._uid_validity:
                last_uid = max(0, cursor.last_uid)

            next_cursor = SyncCursor(
                source_name=self.source_name,
                position=str(last_uid),
                uid_validity=self._uid_validity,
                last_uid=last_uid,
            )
            batch = IngestionBatch(cursor=next_cursor)

            uids = self._search_uids_after(last_uid)[:limit]
            for uid_val in uids:
                raw = self._fetch_rfc822(uid_val)
                if raw is None:
                    batch.skipped_count += 1
                    continue
                try:
                    batch.messages.append(self.parser.parse_bytes(raw))
                except MailGeniusError as exc:
                    batch.errors.append(f"uid={uid_val}: {exc}")
                    batch.skipped_count += 1
                next_cursor.advance(position=str(uid_val), last_uid=uid_val)
            return batch
        finally:
            if opened_here:
                self.close()

    def _search_uids_after(self, last_uid: int) -> list[int]:
        assert self._client is not None
        criteria = f"UID {last_uid + 1}:*" if last_uid > 0 else "ALL"
        status, data = self._client.uid("SEARCH", criteria)
        if status != "OK" or not data or not data[0]:
            return []
        raw_ids = data[0].decode("ascii", errors="ignore").split()
        parsed = [int(tok) for tok in raw_ids if tok.isdigit()]
        return sorted(uid for uid in parsed if uid > last_uid)

    def _fetch_rfc822(self, uid: int) -> bytes | None:
        assert self._client is not None
        status, data = self._client.uid("FETCH", str(uid), "(RFC822)")
        if status != "OK" or not data:
            return None
        for item in data:
            if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], bytes):
                return item[1]
        return None

    @staticmethod
    def _extract_uidvalidity(select_data: list[Any]) -> int:
        for entry in select_data:
            raw = entry if isinstance(entry, bytes) else str(entry).encode("ascii", errors="ignore")
            match = _UIDVALIDITY_RE.search(raw)
            if match:
                return int(match.group(1))
        return 0
