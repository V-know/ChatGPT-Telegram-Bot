from telegram.ext import ContextTypes, ConversationHandler
from telegram.constants import ParseMode
from telegram import (
    Update,
    ReplyKeyboardRemove)

import io
import time
import openai
import asyncio
from pathlib import Path
from typing import Dict

from db.MySqlConn import config
from buttons import get_project_root
from utils.error_report import build_full_report, build_summary, check_throttle, error_key
from config import (
    TYPING_REPLY,
    logger)


async def _download(file, directory: str, user_name: str, suffix: str) -> None:
    target_dir = get_project_root() / "data" / directory
    target_dir.mkdir(parents=True, exist_ok=True)
    await file.download_to_drive(target_dir / f'{user_name}-{time.strftime("%Y%m%d-%H%M%S")}{suffix}')


async def non_text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Stores the photos and asks for a location."""
    user = update.message.from_user
    if len(update.message.photo) != 0:
        await update.message.reply_text(text='Only text, thanks!')
        photo_file = await update.message.photo[-1].get_file()
        # can't get photo's name
        await _download(photo_file, "photos", user.name, ".jpg")
        logger.info("Photo of %s: %s", user.first_name, 'user_photo.jpg')
    else:
        await update.message.reply_text(text='Only text, thanks!')
        if update.message.document:
            file = await update.message.document.get_file()
            await _download(file, "documents", user.name, Path(file.file_path or "").suffix)
        if update.message.video:
            video = await update.message.video.get_file()
            await _download(video, "videos", user.name, Path(video.file_path or "").suffix or ".mp4")
    return TYPING_REPLY


def facts_to_str(user_data: Dict[str, str]) -> str:
    """Helper function for formatting the gathered user info."""
    facts = [f'{key} - {value}' for key, value in user_data.items()]
    return "\n".join(facts).join(['\n', '\n'])


async def done(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text("Conversation canceled.", reply_markup=ReplyKeyboardRemove())
    return ConversationHandler.END


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log the error and send a telegram message to notify the developer."""
    # Log the error before we do anything else, so we can see it even if something breaks.
    logger.error("Exception while handling an update:", exc_info=context.error)

    error_reply = ""
    if type(context.error) in (openai.ErrorObject.error.InvalidRequestError, openai.BadRequestError):
        error_reply = "The response was filtered due to the prompt triggering OpenAI’s content management " \
                      "policy. Please modify your prompt and retry. To learn more about our content filtering. "
    elif type(context.error) in [openai.ErrorObject.error.Timeout, asyncio.exceptions.TimeoutError]:
        error_reply = "Time out. Retry please!"

    user_message = update.message if isinstance(update, Update) else None
    if user_message:
        if error_reply:
            await user_message.reply_text(error_reply, parse_mode="Markdown", disable_web_page_preview=True)
        else:
            await user_message.reply_text(
                "Oops, our servers are overloaded due to high demand. Please take a break and try again later!",
                parse_mode="Markdown", disable_web_page_preview=True)
    await notify_developer(update, context)


async def notify_developer(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send a short summary to the developer with the full report attached as a file."""
    error = context.error
    try:
        should_notify, suppressed = check_throttle(error_key(error))
        if not should_notify:
            return
        summary = build_summary(update, error, suppressed)
        report = build_full_report(update, error, context.chat_data, context.user_data)
        document = io.BytesIO(report.encode("utf-8"))
        document.name = f'error-{time.strftime("%Y%m%d-%H%M%S")}.txt'
        try:
            await context.bot.send_document(
                chat_id=config["DEVELOPER_CHAT_ID"], document=document,
                caption=summary, parse_mode=ParseMode.HTML)
        except Exception:
            logger.exception("Failed to send error report document, falling back to text")
            await context.bot.send_message(
                chat_id=config["DEVELOPER_CHAT_ID"], text=summary, parse_mode=ParseMode.HTML)
    except Exception:
        logger.exception("Failed to notify developer about an error")
