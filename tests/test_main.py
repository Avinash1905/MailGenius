"""Smoke tests for the MailGenius entrypoint and package metadata."""

from __future__ import annotations

import importlib
import importlib.util
import json

from mailgenius.api.app import create_app, get_app_metadata
from mailgenius.cli import main as cli_main


def test_package_metadata_fields() -> None:
    meta = get_app_metadata()
    assert meta["title"] == "MailGenius API"
    assert isinstance(meta["version"], str) and meta["version"]
    assert isinstance(meta["has_fastapi"], bool)


def test_create_app_returns_valid_container() -> None:
    app = create_app(rate_limit_requests=50, rate_limit_window_seconds=30.0)
    assert app is not None
    assert hasattr(app, "state")


def test_cli_info_prints_json(capsys) -> None:
    exit_code = cli_main(["info"])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["title"] == "MailGenius API"


def test_optional_main_module_importable_if_present() -> None:
    spec = importlib.util.find_spec("mailgenius.main")
    if spec is None:
        return
    mod = importlib.import_module("mailgenius.main")
    assert mod is not None
