"""Run results to Telegram via Bot API (spec §6.1)."""

import asyncio
import html
import logging
from collections.abc import Sequence

import httpx

from vacancy_aggregator.config import EnvSettings, Settings
from vacancy_aggregator.config.models import NotificationSettings
from vacancy_aggregator.runs.pipeline import RunResult

log = logging.getLogger(__name__)

MAX_LENGTH = 4096
_ICONS = {"success": "✅", "partial": "⚠️", "failed": "❌", "busy": "⏳"}
_MANUAL_TRIGGERS = {"manual", "cli"}


def should_notify(results: Sequence[RunResult], cfg: NotificationSettings) -> bool:
    if not cfg.enabled or not results:
        return False
    if not cfg.notify_manual_runs and all(r.trigger in _MANUAL_TRIGGERS for r in results):
        return False
    has_errors = any(r.status in ("failed", "partial") for r in results)
    # Auto links: spec 004 §4a; hidden positions returned: spec 029 §4.3.
    has_new = any(r.created or r.auto_linked or r.returned for r in results)
    match cfg.mode:
        case "always":
            return True
        case "errors":
            return has_errors
        case _:
            return has_errors or has_new


def _source_line(r: RunResult) -> str:
    name = html.escape(r.source_name)
    icon = _ICONS.get(r.status, "•")
    if r.status == "failed":
        return f"{icon} <b>{name}</b> — {html.escape(r.error or 'ошибка')}"
    if r.status == "busy":
        return f"{icon} <b>{name}</b> — уже выполняется"
    line = f"{icon} <b>{name}</b> — новых {r.created}, обновлено {r.updated}"
    if r.status == "partial" and r.error:
        line += f" ({html.escape(r.error)})"
    return line


def format_message(results: Sequence[RunResult], cfg: NotificationSettings) -> str:
    total_new = sum(r.created for r in results)
    lines = [f"<b>Сбор вакансий</b>: новых {total_new}", ""]
    lines += [_source_line(r) for r in results]
    if linked := sum(r.auto_linked for r in results):
        lines += ["", f"🔗 Автоматически слинковано: {linked} (требуют подтверждения)"]
    if returned := sum(r.returned for r in results):  # spec 029 §4.3: the number only
        lines += ["", f"↩️ Вернулись после скрытия: {returned}"]
    # Spec 030 §7, §8: the number only; not a reason to send the summary by itself.
    if hidden := sum(r.hidden_language for r in results):
        lines += ["", f"🈳 Скрыто по языку: {hidden}"]
    if deleted := sum(r.deleted_language for r in results):
        lines += ["", f"🈳 Удалено по языку: {deleted}"]

    new = [(r, v) for r in results for v in r.new]
    shown: list[str] = []
    for _, v in new[: cfg.max_items]:
        title = html.escape(v.title)
        item = (
            f'• <a href="{html.escape(v.url, quote=True)}">{title}</a>' if v.url else f"• {title}"
        )
        extra = " — ".join(html.escape(x) for x in (v.company, v.salary) if x)
        shown.append(f"{item} — {extra}" if extra else item)

    def build(items: list[str], hidden: int) -> str:
        body = list(lines)
        if items:
            body += ["", "<b>Новые вакансии</b>", *items]
        if hidden:
            body.append(f"… и ещё {hidden}")
        return "\n".join(body)

    hidden = len(new) - len(shown)
    text = build(shown, hidden)
    while len(text) > MAX_LENGTH and shown:
        shown.pop()
        hidden += 1
        text = build(shown, hidden)
    return text[:MAX_LENGTH]


async def send_message(token: str, chat_id: int | str, text: str, *, retries: int = 3) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    async with httpx.AsyncClient(timeout=20) as client:
        for attempt in range(retries):
            try:
                response = await client.post(url, json=payload)
                if response.status_code == 200:
                    return
                if 400 <= response.status_code < 500 and response.status_code != 429:
                    raise RuntimeError(f"Bot API {response.status_code}: {response.text[:300]}")
            except httpx.HTTPError as exc:
                log.warning("Bot API request failed: %s", exc)
            await asyncio.sleep(2**attempt)
    raise RuntimeError("Bot API: не удалось отправить сообщение")


async def notify_results(
    results: Sequence[RunResult], settings: Settings, env: EnvSettings
) -> bool:
    """Send a batch summary if the settings ask for it. Never raises (spec §6.1)."""
    cfg = settings.notifications
    if not should_notify(results, cfg):
        return False
    if env.telegram_bot_token is None or cfg.chat_id is None:
        log.warning("notifications enabled but TELEGRAM_BOT_TOKEN or chat_id is missing")
        return False
    try:
        await send_message(
            env.telegram_bot_token.get_secret_value(), cfg.chat_id, format_message(results, cfg)
        )
    except Exception:
        log.exception("failed to send run notification")
        return False
    return True


async def notify_text(text: str, settings: Settings, env: EnvSettings) -> bool:
    """Free-form message (config errors, tests). Never raises."""
    cfg = settings.notifications
    if env.telegram_bot_token is None or cfg.chat_id is None:
        return False
    try:
        await send_message(env.telegram_bot_token.get_secret_value(), cfg.chat_id, text)
    except Exception:
        log.exception("failed to send notification")
        return False
    return True
