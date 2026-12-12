"""Telegram front end for the AnyVid video compressor."""

import asyncio
import logging
import os
import tempfile
import uuid
from pathlib import Path

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputFile, Update
from telegram.constants import ChatAction
from telegram.error import BadRequest, TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from encoder import EncodingError, encode_profile
from profiles import DEFAULT_PROFILE_ID, PROFILES
from storage import SettingsStore


load_dotenv()
logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
)
logger = logging.getLogger("anyvid")

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
FFMPEG_PATH = os.getenv("FFMPEG_PATH", "ffmpeg")
FFPROBE_PATH = os.getenv("FFPROBE_PATH", "ffprobe")
DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
DATABASE_PATH = DATA_DIR / "settings.sqlite3"
MAX_INPUT_BYTES = 20 * 1024 * 1024
ENCODING_TARGET_KIB = int(os.getenv("PROFILE1_TARGET_KIB_PER_30S", "800"))

# Pending selections are intentionally short-lived in-memory references.
# The actual video is downloaded only after the user chooses to process it.
pending_videos: dict[str, tuple[int, str, object]] = {}
encoding_semaphore = asyncio.Semaphore(1)


def profile_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(
                f"پروفایل {profile.profile_id} — {profile.name}",
                callback_data=f"default:{profile.profile_id}",
            )]
            for profile in PROFILES.values()
        ]
    )


def video_keyboard(token: str, default_profile: int) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(
            f"▶️ اجرای پروفایل {profile.profile_id} — "
            f"{'Single-pass' if not profile.use_two_pass else 'Two-pass'}",
            callback_data=f"enc:{token}:{profile.profile_id}",
        )]
        for profile in PROFILES.values()
    ]
    buttons.append([
        InlineKeyboardButton(
            f"⚡ استفاده از پیش‌فرض (پروفایل {default_profile})",
            callback_data=f"use:{token}",
        )
    ])
    return InlineKeyboardMarkup(buttons)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "سلام! ویدئوی کمتر از ۲۰ مگابایت را برای من بفرست یا فوروارد کن.\n\n"
        "دو روش انکود با تنظیمات یکسان در دسترس است: پروفایل ۱ (Single-pass) "
        "و پروفایل ۲ (Two-pass). هر دو با سقف اندازه 360p، H.264 و صدای "
        "Opus با 20 kbps کار می‌کنند.\n\n"
        "برای تنظیم پروفایل پیش‌فرض از /menu استفاده کن."
    )


async def show_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = update.effective_chat.id
    store: SettingsStore = context.application.bot_data["store"]
    current = store.get_default_profile(chat_id)
    current_profile = PROFILES.get(current, PROFILES[DEFAULT_PROFILE_ID])
    await update.effective_message.reply_text(
        f"پروفایل پیش‌فرض فعلی: {current} — {current_profile.name}\n"
        "روش انکود پیش‌فرض را انتخاب کن:",
        reply_markup=profile_keyboard(),
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "/start — راهنما\n"
        "/menu — مشاهده و تنظیم پروفایل پیش‌فرض\n\n"
        "یک ویدئو ارسال یا فوروارد کن؛ سپس روش انکود را انتخاب کن."
    )


def extract_video(message):
    if message.video:
        return message.video.file_id, message.video.file_size, message.video.file_name
    if message.document and (
        (message.document.mime_type or "").startswith("video/")
    ):
        return (
            message.document.file_id,
            message.document.file_size,
            message.document.file_name,
        )
    return None


async def receive_video(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    video_data = extract_video(message)
    if not video_data:
        return

    file_id, file_size, file_name = video_data
    if file_size and file_size > MAX_INPUT_BYTES:
        await message.reply_text(
            "حجم فایل بیشتر از ۲۰ مگابایت است. لطفاً ویدئوی کوچک‌تری ارسال کن."
        )
        return

    token = uuid.uuid4().hex[:12]
    pending_videos[token] = (update.effective_chat.id, file_id, message)
    store: SettingsStore = context.application.bot_data["store"]
    default_profile = store.get_default_profile(update.effective_chat.id)
    if default_profile not in PROFILES:
        default_profile = DEFAULT_PROFILE_ID
    size_text = f"{file_size / (1024 * 1024):.2f} MB" if file_size else "نامشخص"
    name_text = Path(file_name).name if file_name else "ویدئوی دریافتی"

    await message.reply_text(
        f"ویدئو دریافت شد: {name_text}\n"
        f"حجم: {size_text}\n\n"
        "برای شروع، روش انکود را انتخاب کن:",
        reply_markup=video_keyboard(token, default_profile),
    )


async def handle_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    query = update.callback_query
    await query.answer()
    parts = (query.data or "").split(":")
    if len(parts) < 2:
        return

    action = parts[0]
    chat_id = update.effective_chat.id
    store: SettingsStore = context.application.bot_data["store"]

    if action == "default":
        profile_id = int(parts[1])
        if profile_id not in PROFILES:
            await query.edit_message_text("این پروفایل هنوز فعال نیست.")
            return
        store.set_default_profile(chat_id, profile_id)
        await query.edit_message_text(
            f"پروفایل {profile_id} به‌عنوان پروفایل پیش‌فرض ذخیره شد."
        )
        return

    if action not in {"enc", "use"}:
        return

    token = parts[1]
    pending = pending_videos.get(token)
    if not pending or pending[0] != chat_id:
        await query.edit_message_text(
            "این درخواست دیگر معتبر نیست. لطفاً ویدئو را دوباره ارسال کن."
        )
        return

    profile_id = (
        int(parts[2]) if action == "enc"
        else store.get_default_profile(chat_id)
    )
    if profile_id not in PROFILES:
        profile_id = DEFAULT_PROFILE_ID
    profile = PROFILES[profile_id]

    pending_videos.pop(token, None)
    pass_name = "Two-pass" if profile.use_two_pass else "Single-pass"
    await query.edit_message_text(
        f"پروفایل {profile_id} ({pass_name}) انتخاب شد. "
        "در حال آماده‌سازی و انکود ویدئو..."
    )
    await process_video(
        pending=pending,
        profile=profile,
        status_message=query.message,
        context=context,
    )


async def process_video(
    pending: tuple[int, str, object],
    profile,
    status_message,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    _, file_id, original_message = pending
    async with encoding_semaphore:
        try:
            await status_message.edit_text("در حال دانلود ویدئو از تلگرام...")
            await context.bot.send_chat_action(
                chat_id=status_message.chat_id,
                action=ChatAction.TYPING,
            )
            with tempfile.TemporaryDirectory(prefix="anyvid_") as temporary_dir:
                work_dir = Path(temporary_dir)
                input_path = work_dir / "input_video"
                output_path = work_dir / f"anyvid_profile{profile.profile_id}.mp4"

                telegram_file = await context.bot.get_file(file_id)
                await telegram_file.download_to_drive(custom_path=str(input_path))

                if input_path.stat().st_size > MAX_INPUT_BYTES:
                    raise EncodingError("حجم فایل دانلودشده بیشتر از ۲۰ مگابایت است.")

                await status_message.edit_text(
                    "در حال بررسی ویدئو و تخمین پیچیدگی تصویر..."
                )
                pass_name = "دوگذره (Two-pass)" if profile.use_two_pass else "تک‌گذره (Single-pass)"
                await status_message.edit_text(
                    f"در حال انکود پروفایل {profile.profile_id} — {pass_name}؛ "
                    "این مرحله ممکن است چند دقیقه طول بکشد..."
                )

                info, plan = await encode_profile(
                    str(input_path),
                    str(output_path),
                    ffmpeg_path=FFMPEG_PATH,
                    ffprobe_path=FFPROBE_PATH,
                    target_kib_per_30_seconds=ENCODING_TARGET_KIB,
                    use_two_pass=profile.use_two_pass,
                )

                output_size = output_path.stat().st_size
                await status_message.edit_text("انکود تمام شد؛ در حال ارسال خروجی...")
                caption = (
                    f"AnyVid | Profile {profile.profile_id} "
                    f"({'Two-pass' if profile.use_two_pass else 'Single-pass'})\n"
                    f"Resolution: {info.width}×{info.height} → حداکثر 360p\n"
                    f"Video bitrate target: {plan.video_bitrate_bps // 1000} kbps\n"
                    f"Audio: {'Opus 20 kbps' if info.has_audio else 'بدون صدای ورودی'}\n"
                    f"Output: {output_size / 1024:.1f} KiB"
                )
                try:
                    with output_path.open("rb") as output_file:
                        await original_message.reply_video(
                            video=InputFile(
                                output_file,
                                filename=f"anyvid_profile{profile.profile_id}.mp4",
                            ),
                            caption=caption,
                            supports_streaming=True,
                            read_timeout=300,
                            write_timeout=300,
                            connect_timeout=60,
                        )
                except (BadRequest, TelegramError) as send_error:
                    logger.warning("sendVideo failed; retrying as document: %s", send_error)
                    with output_path.open("rb") as output_file:
                        await original_message.reply_document(
                            document=InputFile(
                                output_file,
                                filename=f"anyvid_profile{profile.profile_id}.mp4",
                            ),
                            caption=caption,
                            read_timeout=300,
                            write_timeout=300,
                            connect_timeout=60,
                        )

                await status_message.edit_text("انکود و ارسال با موفقیت انجام شد.")
        except Exception as exc:
            logger.exception("Video processing failed")
            message = str(exc).strip() or "خطای نامشخص"
            if len(message) > 1200:
                message = message[-1200:]
            try:
                await status_message.edit_text(f"پردازش ناموفق بود:\n{message}")
            except TelegramError:
                pass


async def post_init(application: Application) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    application.bot_data["store"] = SettingsStore(str(DATABASE_PATH))


def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit(
            "TELEGRAM_BOT_TOKEN is missing. Copy .env.example to .env and add your bot token."
        )

    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .build()
    )
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("menu", show_menu))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CallbackQueryHandler(handle_callback))
    application.add_handler(
        MessageHandler(filters.VIDEO | filters.Document.VIDEO, receive_video)
    )
    logger.info("AnyVid bot is starting.")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
