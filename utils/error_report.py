"""Build compact, readable error notifications for the developer chat."""
import html
import json
import time
import traceback
from pathlib import Path
from typing import Dict, Optional, Tuple

from telegram import Update

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CAPTION_LIMIT = 1024
THROTTLE_SECONDS = 60

_recent_errors: Dict[Tuple[str, str], Dict[str, float]] = {}


def _esc(text: str) -> str:
    return html.escape(text, quote=False)


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"


def find_relevant_frame(error: BaseException) -> Optional[traceback.FrameSummary]:
    """Return the deepest traceback frame from project code, falling back to the last frame."""
    frames = traceback.extract_tb(error.__traceback__)
    for frame in reversed(frames):
        path = Path(frame.filename).resolve()
        parts = path.parts
        if "site-packages" in parts or "venv" in parts:
            continue
        if path.is_relative_to(PROJECT_ROOT):
            return frame
    return frames[-1] if frames else None


def _frame_location(frame: traceback.FrameSummary) -> str:
    path = Path(frame.filename).resolve()
    if path.is_relative_to(PROJECT_ROOT):
        return str(path.relative_to(PROJECT_ROOT))
    return frame.filename


def describe_message(update: object) -> str:
    if not isinstance(update, Update):
        return "N/A"
    if update.callback_query:
        return f"[callback] {update.callback_query.data}"
    message = update.effective_message
    if not message:
        return "[no message]"
    if message.text:
        return _truncate(message.text, 200)
    for kind in ("photo", "document", "video", "voice", "audio", "sticker", "animation", "location"):
        if getattr(message, kind, None):
            return f"[{kind}]"
    return "[other]"


def describe_user(update: object) -> str:
    if not isinstance(update, Update):
        return "N/A"
    user = update.effective_user
    chat = update.effective_chat
    who = "unknown"
    if user:
        name = f"@{user.username}" if user.username else user.full_name
        who = f"{name} ({user.id})"
    return f"{who} · chat {chat.id}" if chat else who


def error_key(error: BaseException) -> Tuple[str, str]:
    frame = find_relevant_frame(error)
    location = f"{frame.filename}:{frame.lineno}" if frame else ""
    return type(error).__name__, location


def check_throttle(key: Tuple[str, str], now: Optional[float] = None) -> Tuple[bool, int]:
    """Return (should_notify, suppressed_count_since_last_notification)."""
    now = time.monotonic() if now is None else now
    entry = _recent_errors.get(key)
    if entry and now - entry["last_sent"] < THROTTLE_SECONDS:
        entry["suppressed"] += 1
        return False, 0
    suppressed = int(entry["suppressed"]) if entry else 0
    _recent_errors[key] = {"last_sent": now, "suppressed": 0}
    return True, suppressed


def build_summary(update: object, error: BaseException, suppressed: int = 0) -> str:
    """HTML summary that fits in a Telegram caption."""
    for detail_limit in (300, 100, 0):
        summary = _build_summary(update, error, suppressed, detail_limit)
        if len(summary) <= CAPTION_LIMIT:
            return summary
    return f"🚨 <b>{_esc(type(error).__name__)}</b>"


def _build_summary(update: object, error: BaseException, suppressed: int, detail_limit: int) -> str:
    lines = [f"🚨 <b>{_esc(type(error).__name__)}</b>"]
    if suppressed:
        lines[0] += f"  (+{suppressed} similar suppressed)"
    detail = str(error).strip()
    if detail and detail_limit:
        lines.append(_esc(_truncate(detail, detail_limit)))

    frame = find_relevant_frame(error)
    if frame:
        lines.append("")
        lines.append(f"📍 <code>{_esc(_frame_location(frame))}:{frame.lineno}</code> "
                     f"in <code>{_esc(frame.name)}</code>")
        if frame.line:
            lines.append(f"<code>{_esc(_truncate(frame.line.strip(), 150))}</code>")

    lines.append("")
    lines.append(f"👤 {_esc(describe_user(update))}")
    lines.append(f"💬 {_esc(describe_message(update))}")
    lines.append(f"🕒 {time.strftime('%Y-%m-%d %H:%M:%S')}")

    return "\n".join(lines)


def build_full_report(update: object, error: BaseException, chat_data=None, user_data=None) -> str:
    tb_string = "".join(traceback.format_exception(None, error, error.__traceback__))
    update_obj = update.to_dict() if isinstance(update, Update) else str(update)
    return (
        f"error type = {type(error).__module__}.{type(error).__name__}\n"
        f"error = {error}\n"
        f"user = {describe_user(update)}\n"
        f"message = {describe_message(update)}\n\n"
        f"{tb_string}\n"
        f"context.chat_data = {chat_data}\n"
        f"context.user_data = {user_data}\n\n"
        f"update = {json.dumps(update_obj, indent=2, ensure_ascii=False, default=str)}\n"
    )
