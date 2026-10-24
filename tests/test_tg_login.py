"""QR login flow of `va tg login` with a fake Telethon client."""

from pathlib import Path

import pytest
from telethon import errors

from vacancy_aggregator import cli


class FakeQR:
    def __init__(self, outcomes: list) -> None:
        self.outcomes, self.url, self.recreated = outcomes, "tg://login?token=1", 0

    async def wait(self, timeout: float) -> None:  # noqa: ASYNC109 - mirrors QRLogin.wait
        outcome = self.outcomes.pop(0)
        if outcome is not None:
            raise outcome

    async def recreate(self) -> None:
        self.recreated += 1
        self.url = f"tg://login?token={self.recreated + 1}"


class FakeClient:
    def __init__(self, qr: FakeQR, passwords: list[str]) -> None:
        self.qr, self.passwords, self.tried = qr, passwords, []

    async def qr_login(self) -> FakeQR:
        return self.qr

    async def sign_in(self, password: str) -> None:
        self.tried.append(password)
        if password != self.passwords[-1]:
            raise errors.PasswordHashInvalidError(request=None)


@pytest.fixture(autouse=True)
def no_screen(monkeypatch) -> list[str]:
    shown: list[str] = []
    monkeypatch.setattr(cli, "_show_qr", lambda url, path: shown.append(url))
    return shown


async def test_expired_code_is_recreated(tmp_path: Path, no_screen) -> None:
    qr = FakeQR([TimeoutError(), None])
    await cli._qr_login(FakeClient(qr, []), tmp_path / "qr.svg")
    assert qr.recreated == 1
    assert no_screen == ["tg://login?token=1", "tg://login?token=2"]


async def test_two_factor_password_retries(tmp_path: Path, monkeypatch) -> None:
    answers = iter(["wrong", "right"])
    monkeypatch.setattr(cli.typer, "prompt", lambda *a, **k: next(answers))
    client = FakeClient(FakeQR([errors.SessionPasswordNeededError(request=None)]), ["right"])
    await cli._qr_login(client, tmp_path / "qr.svg")
    assert client.tried == ["wrong", "right"]
