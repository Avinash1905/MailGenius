"""Unix MBOX mailbox archive reader with cursor-based incremental loading."""

from __future__ import annotations

import mailbox
from pathlib import Path

from mailgenius.core.exceptions import IngestionError, MailGeniusError
from mailgenius.ingestion.base import BaseMailSource, IngestionBatch, SyncCursor
from mailgenius.ingestion.eml_parser import EmlParser


class MboxReader(BaseMailSource):
    """Read messages sequentially from an MBOX archive file."""

    def __init__(
        self,
        mbox_path: str | Path,
        *,
        parser: EmlParser | None = None,
        source_name: str = "mbox",
    ) -> None:
        super().__init__(source_name)
        self.mbox_path = Path(mbox_path)
        self.parser = parser or EmlParser(source=source_name)
        self._mbox: mailbox.mbox | None = None

    def open(self) -> None:
        if not self.mbox_path.exists():
            raise IngestionError(
                f"MBOX archive does not exist: {self.mbox_path}",
                context={"path": str(self.mbox_path)},
            )
        self._mbox = mailbox.mbox(str(self.mbox_path), create=False)
        super().open()

    def close(self) -> None:
        if self._mbox is not None:
            self._mbox.close()
            self._mbox = None
        super().close()

    def message_count(self) -> int:
        """Return total number of entries currently stored in the archive."""
        opened_here = not self.is_open
        if opened_here:
            self.open()
        try:
            assert self._mbox is not None
            return len(self._mbox)
        finally:
            if opened_here:
                self.close()

    def fetch(self, *, cursor: SyncCursor | None = None, limit: int = 100) -> IngestionBatch:
        if limit <= 0:
            raise ValueError("limit must be positive")
        opened_here = not self.is_open
        if opened_here:
            self.open()
        try:
            assert self._mbox is not None
            start_index = self._parse_start_index(cursor)
            next_cursor = SyncCursor(
                source_name=self.source_name,
                position=str(start_index),
                last_uid=start_index,
            )
            batch = IngestionBatch(cursor=next_cursor)
            keys = sorted(self._mbox.keys())
            slice_keys = keys[start_index : start_index + limit]
            consumed = start_index

            for key in slice_keys:
                consumed += 1
                try:
                    raw_msg = self._mbox.get_bytes(key)
                    parsed = self.parser.parse_bytes(raw_msg)
                    batch.messages.append(parsed)
                except (MailGeniusError, OSError, KeyError, ValueError) as exc:
                    batch.errors.append(f"mbox[{key}]: {exc}")
                    batch.skipped_count += 1

            next_cursor.advance(position=str(consumed), last_uid=consumed)
            return batch
        finally:
            if opened_here:
                self.close()

    @staticmethod
    def _parse_start_index(cursor: SyncCursor | None) -> int:
        if cursor is None or not cursor.position:
            return cursor.last_uid if cursor is not None else 0
        try:
            return max(0, int(cursor.position))
        except ValueError as exc:
            raise IngestionError(
                f"Invalid MBOX cursor position: {cursor.position!r}",
                cause=exc,
            ) from exc
