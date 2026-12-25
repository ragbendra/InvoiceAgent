import asyncio

import httpx

from app import notifications


def test_callback_disabled_without_url(monkeypatch) -> None:
    monkeypatch.setattr(notifications.settings, "n8n_callback_url", None)
    monkeypatch.setattr(notifications, "SessionLocal", lambda: 1 / 0)

    asyncio.run(notifications.notify_status(1))


def test_callback_errors_do_not_propagate(monkeypatch) -> None:
    def broken_session():
        raise httpx.ConnectError("down")

    monkeypatch.setattr(notifications.settings, "n8n_callback_url", "http://n8n.invalid")
    monkeypatch.setattr(notifications, "SessionLocal", broken_session)

    asyncio.run(notifications.notify_status(1))
