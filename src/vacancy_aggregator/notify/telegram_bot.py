"""Run results to Telegram via Bot API (spec 001 §6.1, spec 038)."""

import asyncio
import html
import logging
from collections.abc import Sequence

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from vacancy_aggregator.config import EnvSettings, Settings
from vacancy_aggregator.config.models import NotificationSettings
from vacancy_aggregator.db.session import get_sessionmaker
from vacancy_aggregator.domain.notification_sets import SetSummary, set_summaries
from vacancy_aggregator.runs.pipeline import NewVacancy, RunResult

log = logging.getLogger(__name__)

MAX_LENGTH = 4096
_ICONS = {"success": "✅", "partial": "⚠️", "failed": "❌", "busy": "⏳"}
_MANUAL_TRIGGERS = {"manual", "cli"}
_WARNING_STATUSES = {"partial", "busy"}


def should_notify(results: Sequence[RunResult], cfg: NotificationSettings) -> bool:
    """Whether this batch is worth a message (spec 038 §3.2).

    `manual` is a permission, not content: without it manual/CLI runs stay silent. `summary`
    sends a message after every run; without it only the selected warnings or errors do.
    """
    if not cfg.enabled or not results:
        return False
    if "manual" not in cfg.events and all(r.trigger in _MANUAL_TRIGGERS for r in results):
        return False
    if "summary" in cfg.events:
        return True
    if "errors" in cfg.events and any(r.status == "failed" for r in results):
        return True
    return bool("warnings" in cfg.events and any(r.status in _WARNING_STATUSES for r in results))


def _source_line(r: RunResult, cfg: NotificationSettings) -> str:
    name = html.escape(r.source_name)
    icon = _ICONS.get(r.status, "•")
    if r.status == "failed":
        line = f"{icon} <b>{name}</b> — ошибка"
        if "errors" in cfg.events and r.error:
            line += f": {html.escape(r.error)}"
        return line
    if r.status == "busy":
        return f"{icon} <b>{name}</b> — уже выполняется"
    if r.status == "partial" and r.error and "warnings" in cfg.events:
        return (
            f"{icon} <b>{name}</b> — новых {r.created}, обновлено {r.updated} "
            f"({html.escape(r.error)})"
        )
    return f"{icon} <b>{name}</b> — новых {r.created}, обновлено {r.updated}"


def _vacancy_line(v: NewVacancy, score: int | None) -> str:
    title = html.escape(v.title)
    item = f'<a href="{html.escape(v.url, quote=True)}">{title}</a>' if v.url else title
    extra = " — ".join(html.escape(x) for x in (v.company, v.salary) if x)
    percent = f"{score}% — " if score is not None else ""
    line = f"• {percent}{item}"
    return f"{line} — {extra}" if extra else line


def _set_block(summary: SetSummary, by_id: dict[int, NewVacancy]) -> str:
    lines = [f"<b>{html.escape(summary.name)}</b> — {summary.count}"]
    listed = [(item, by_id[item.vacancy_id]) for item in summary.items if item.vacancy_id in by_id]
    if listed:
        lines.append("")
        lines += [_vacancy_line(v, item.score) for item, v in listed]
    hidden = summary.available - len(listed)
    if not listed and summary.available == 0:
        lines.append("Все подходящие вакансии показаны выше")
    elif hidden:
        lines.append(f"… и ещё {hidden}")
    return "\n".join(lines)


def format_message(
    results: Sequence[RunResult],
    cfg: NotificationSettings,
    summaries: Sequence[SetSummary] = (),
) -> str:
    """The batch message (spec 001 §6.1, spec 038 §5); split by `split_message` before sending."""
    blocks: list[str] = []
    summary_on = "summary" in cfg.events

    if summary_on:
        total_new = sum(r.created for r in results)
        lines = [f"<b>Сбор вакансий</b>: новых {total_new}", ""]
        lines += [_source_line(r, cfg) for r in results]
        if linked := sum(r.auto_linked for r in results):
            lines += ["", f"🔗 Автоматически слинковано: {linked} (требуют подтверждения)"]
        if returned := sum(r.returned for r in results):  # spec 029 §4.3: the number only
            lines += ["", f"↩️ Вернулись после скрытия: {returned}"]
        # Spec 030 §7, §8: the number only; not a reason to send the summary by itself.
        if hidden := sum(r.hidden_language for r in results):
            lines += ["", f"🈳 Скрыто по языку: {hidden}"]
        if deleted := sum(r.deleted_language for r in results):
            lines += ["", f"🈳 Удалено по языку: {deleted}"]
        blocks.append("\n".join(lines))

        by_id = {v.id: v for r in results for v in r.new}
        blocks += [_set_block(s, by_id) for s in summaries if s.count]
    else:
        if "warnings" in cfg.events:
            lines = [_source_line(r, cfg) for r in results if r.status in _WARNING_STATUSES]
            if lines:
                blocks.append("\n".join(["<b>Предупреждения</b>", *lines]))
        if "errors" in cfg.events:
            lines = [_source_line(r, cfg) for r in results if r.status == "failed"]
            if lines:
                blocks.append("\n".join(["<b>Ошибки</b>", *lines]))
    return "\n\n".join(blocks)


def split_message(text: str, limit: int = MAX_LENGTH) -> list[str]:
    """Parts of at most `limit` characters, split between lines; a long line is shortened."""
    parts: list[str] = []
    current = ""
    for raw in text.split("\n"):
        line = raw if len(raw) <= limit else raw[: limit - 1] + "…"
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) <= limit:
            current = candidate
        else:
            if current:
                parts.append(current)
            current = line
    if current or not parts:
        parts.append(current)
    return parts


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
    results: Sequence[RunResult],
    settings: Settings,
    env: EnvSettings,
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
) -> bool:
    """Send a batch summary if the settings ask for it. Never raises (spec 001 §6.1)."""
    cfg = settings.notifications
    if not should_notify(results, cfg):
        return False
    if env.telegram_bot_token is None or cfg.chat_id is None:
        log.warning("notifications enabled but TELEGRAM_BOT_TOKEN or chat_id is missing")
        return False
    summaries: list[SetSummary] = []
    if "summary" in cfg.events:
        new_ids = [v.id for r in results for v in r.new]
        if new_ids:
            try:
                maker = sessionmaker or get_sessionmaker()
                async with maker() as session:
                    summaries = await set_summaries(session, settings, new_ids)
            except Exception:
                # The summary without the lists is still useful (spec 038 §4).
                log.exception("failed to build the notification set summary")
    try:
        token = env.telegram_bot_token.get_secret_value()
        for part in split_message(format_message(results, cfg, summaries)):
            await send_message(token, cfg.chat_id, part)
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
