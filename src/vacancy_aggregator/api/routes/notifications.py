"""Run lists and Telegram notification previews (spec 039 §8)."""

from fastapi import APIRouter, HTTPException

from vacancy_aggregator.api.deps import SessionDep, SettingsDep
from vacancy_aggregator.api.schemas import (
    NotificationPreviewOut,
    NotificationPreviewRequest,
    NotificationTemplateOut,
    NotificationTestOut,
    RunVacanciesOut,
)
from vacancy_aggregator.config import get_env
from vacancy_aggregator.config.templates import DEFAULT_TEMPLATE
from vacancy_aggregator.domain import notification_context, run_lists
from vacancy_aggregator.domain.notification_context import NotificationContext
from vacancy_aggregator.notify import telegram_bot
from vacancy_aggregator.notify.template import is_empty, render, split_message, synthetic_context

router = APIRouter(tags=["notifications"])


@router.get("/runs/{run_id}/vacancies", response_model=RunVacanciesOut)
async def get_run_vacancies(session: SessionDep, run_id: int) -> RunVacanciesOut:
    """The full lists of the run: new, updated, returned (spec 039 §4.3)."""
    lists = await run_lists.run_vacancies(session, run_id)
    if lists is None:
        raise HTTPException(404, "run not found")
    return RunVacanciesOut.model_validate(lists)


async def _context(
    session: SessionDep,
    settings: SettingsDep,
    body: NotificationPreviewRequest,
) -> NotificationContext:
    if body.kind == "digest" or body.run_id is None:
        return synthetic_context(body.kind, body.sample)
    context = await notification_context.build_single_run_context(session, settings, body.run_id)
    if context is None:
        raise HTTPException(404, "run not found")
    return context


@router.post("/notifications/preview", response_model=NotificationPreviewOut)
async def preview(
    session: SessionDep, settings: SettingsDep, body: NotificationPreviewRequest
) -> NotificationPreviewOut:
    """Render the draft template on a run or on the built-in data; no sending."""
    context = await _context(session, settings, body)
    try:
        return NotificationPreviewOut(text=render(body.template, context))
    except Exception as exc:
        return NotificationPreviewOut(error=str(exc))


@router.post("/notifications/test", response_model=NotificationTestOut)
async def send_test(
    session: SessionDep, settings: SettingsDep, body: NotificationPreviewRequest
) -> NotificationTestOut:
    """Render the same way and send it to the configured chat (spec 039 §8)."""
    context = await _context(session, settings, body)
    try:
        text = render(body.template, context)
    except Exception as exc:
        return NotificationTestOut(error=str(exc))
    if is_empty(text):
        return NotificationTestOut(empty=True)
    env = get_env()
    chat_id = settings.notifications.chat_id
    if env.telegram_bot_token is None or chat_id is None:
        return NotificationTestOut(error="TELEGRAM_BOT_TOKEN или chat_id не заданы")
    try:
        token = env.telegram_bot_token.get_secret_value()
        for part in split_message(text):
            await telegram_bot.send_message(token, chat_id, part)
    except Exception as exc:
        return NotificationTestOut(error=str(exc))
    return NotificationTestOut(sent=True)


@router.get("/notifications/default-template", response_model=NotificationTemplateOut)
async def default_template() -> NotificationTemplateOut:
    """The built-in template for the reset button (spec 039 §8)."""
    return NotificationTemplateOut(template=DEFAULT_TEMPLATE)
