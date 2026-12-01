"""Telegram client lifecycle: one client per run, history only (no updates)."""

from pathlib import Path

import pytest

from vacancy_aggregator.config import EnvSettings
from vacancy_aggregator.connectors import telegram
from vacancy_aggregator.connectors.base import ConnectorError


class FakeClient:
    """Just enough of TelegramClient for the connector's connection handling."""

    def __init__(self) -> None:
        self.connected = False
        self.authorized = True
        self.connects = 0
        self.disconnects = 0

    def is_connected(self) -> bool:
        return self.connected

    async def connect(self) -> None:
        self.connects += 1
        self.connected = True

    async def is_user_authorized(self) -> bool:
        return self.authorized

    async def disconnect(self) -> None:
        self.disconnects += 1
        self.connected = False


@pytest.fixture
def env(tmp_path: Path) -> EnvSettings:
    env = EnvSettings(
        _env_file=None,
        data_dir=tmp_path,
        telegram_api_id=1,
        telegram_api_hash="hash",
    )
    path = telegram.session_path(env)
    # Never the real `data/`: an ignored `data_dir` overwrote the working Telegram session once.
    assert path.parent == tmp_path
    path.write_text("session", encoding="utf-8")
    return env


@pytest.fixture
def made(monkeypatch) -> list[FakeClient]:
    clients: list[FakeClient] = []

    def make_client(_env: EnvSettings, _session: str = "") -> FakeClient:
        clients.append(FakeClient())
        return clients[-1]

    monkeypatch.setattr(telegram, "make_client", make_client)
    return clients


async def test_connect_reuses_the_connected_client(
    env: EnvSettings, made: list[FakeClient]
) -> None:
    # Recheck opens many vacancies with one connector: a client per call flooded the account.
    connector = telegram.TelegramConnector()
    first = await connector._connect(env)
    second = await connector._connect(env)
    assert second is first and first is made[0]
    assert len(made) == 1 and first.connects == 1
    await connector.close()
    assert first.disconnects == 1 and not first.connected


async def test_a_new_client_after_close(env: EnvSettings, made: list[FakeClient]) -> None:
    connector = telegram.TelegramConnector()
    first = await connector._connect(env)
    await connector.close()
    second = await connector._connect(env)
    assert second is not first and second.connects == 1
    await connector.close()


async def test_an_invalid_session_does_not_keep_the_client_connected(
    env: EnvSettings, monkeypatch
) -> None:
    client = FakeClient()
    client.authorized = False
    monkeypatch.setattr(telegram, "make_client", lambda *_a, **_k: client)
    with pytest.raises(ConnectorError, match="сессия недействительна"):
        await telegram.TelegramConnector()._connect(env)
    assert (client.connects, client.disconnects, client.connected) == (1, 1, False)


def test_the_client_reads_history_only(env: EnvSettings, monkeypatch) -> None:
    captured: dict = {}

    class Client:
        def __init__(self, _session, _api_id, _api_hash, **kwargs) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(telegram, "TelegramClient", Client)
    telegram.make_client(env)
    assert captured["receive_updates"] is False
