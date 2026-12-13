"""Telegram front end for the AnyVid video compressor."""
import asyncio
import logging
import os
import tempfile
import uuid
from pathlib import Path

from dotenv import load_dotenv
from telegram import (BotCommand, InlineKeyboardButton, InlineKeyboardMarkup,
                      InputFile, MenuButtonCommands, ReplyParameters, Update)
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest, TelegramError
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,
                          ContextTypes, MessageHandler, filters)

from encoder import EncodingError, encode_profile
from profiles import DEFAULT_PROFILE_ID, PROFILES
from storage import SettingsStore

load_dotenv()
logging.basicConfig(format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
                    level=os.getenv("LOG_LEVEL", "INFO").upper())
logger = logging.getLogger("anyvid")
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
FFMPEG_PATH = os.getenv("FFMPEG_PATH", "ffmpeg")
FFPROBE_PATH = os.getenv("FFPROBE_PATH", "ffprobe")
DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
DATABASE_PATH = DATA_DIR / "settings.sqlite3"
MAX_INPUT_BYTES = 20 * 1024 * 1024
pending_videos: dict[str, tuple[int, str, object]] = {}
encoding_semaphore = asyncio.Semaphore(1)

def profile_keyboard():
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(f"Level {6 - profile_id}", callback_data=f"default:{profile_id}")
        for profile_id in sorted(PROFILES)
    ]])

def video_keyboard(token):
    levels = [
        InlineKeyboardButton(str(6 - profile_id), callback_data=f"enc:{token}:{profile_id}")
        for profile_id in sorted(PROFILES, reverse=True)
    ]
    return InlineKeyboardMarkup([
        levels,
        [
            InlineKeyboardButton("Gif LQ", callback_data=f"gif:{token}:lq"),
            InlineKeyboardButton("Gif MQ", callback_data=f"gif:{token}:mq"),
        ],
    ])

def _mb(size):
    return f"{size / (1024 * 1024):.1f} MB"

def _bitrate(value):
    return f"{max(1, round(value / 1000))} kbps" if value else "Unknown"

def _audio_description(info):
    if not info.has_audio:
        return "None"
    return f"{(info.audio_codec or 'Unknown').upper()} {_bitrate(info.audio_bitrate_bps)}"

def _caption(profile, source, output, display_name=None):
    method = "Two-pass" if profile.use_two_pass else "Single-pass"
    lines = [
        f"{display_name or profile.name} ({method})",
        f"Resolution: {source.width}×{source.height} → {output.width}×{output.height}",
        f"Video bitrate: {_bitrate(source.video_bitrate_bps)} → {_bitrate(output.video_bitrate_bps)}",
        f"Audio: {_audio_description(source)} → {_audio_description(output)}",
        f"Size: {_mb(source.size_bytes)} → {_mb(output.size_bytes)}",
    ]
    return "<pre>" + "\n".join(lines) + "</pre>"

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "Welcome to AnyVid!\n\n"
        "Send or forward a video smaller than 20 MB to get started. "
        "Choose an encoding profile, or set a default with /menu.\n\n"
        "Use /help to see available commands.")

async def show_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    store = context.application.bot_data["store"]
    current = store.get_default_profile(chat_id)
    current_profile = PROFILES.get(current, PROFILES[DEFAULT_PROFILE_ID])
    await update.effective_message.reply_text(
        f"Current default: {current_profile.name}\nChoose your default encoding profile:",
        reply_markup=profile_keyboard())

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "/start — Start the bot\n/menu — View or change your default profile\n"
        "/help — Show this help message\n\n"
        "Send or forward a video, then choose an encoding profile.")

def extract_video(message):
    if message.video:
        return message.video.file_id, message.video.file_size, message.video.file_name
    if message.document and (message.document.mime_type or "").startswith("video/"):
        return message.document.file_id, message.document.file_size, message.document.file_name
    return None

async def receive_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    video_data = extract_video(message)
    if not video_data:
        return
    file_id, file_size, file_name = video_data
    if file_size and file_size > MAX_INPUT_BYTES:
        await message.reply_text("This file is larger than 20 MB. Please send a smaller video.")
        return
    token = uuid.uuid4().hex[:12]
    pending_videos[token] = (update.effective_chat.id, file_id, message)
    store = context.application.bot_data["store"]
    default_profile = store.get_default_profile(update.effective_chat.id)
    if default_profile not in PROFILES:
        default_profile = DEFAULT_PROFILE_ID
    size_text = _mb(file_size) if file_size else "Unknown"
    name_text = Path(file_name).name if file_name else "Received video"
    await message.reply_text(
        f"{name_text}\nSize: {size_text}\n\nChoose the compression level:",
        reply_markup=video_keyboard(token))

async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    parts = (query.data or "").split(":")
    if len(parts) < 2:
        return
    action = parts[0]
    chat_id = update.effective_chat.id
    store = context.application.bot_data["store"]
    if action == "default":
        profile_id = int(parts[1])
        if profile_id not in PROFILES:
            await query.edit_message_text("This profile is not available.")
            return
        store.set_default_profile(chat_id, profile_id)
        await query.edit_message_text(f"Default profile set to {PROFILES[profile_id].name}.")
        return
    if action not in {"enc", "use", "gif"}:
        return
    token = parts[1]
    pending = pending_videos.get(token)
    if not pending or pending[0] != chat_id:
        await query.edit_message_text("This request has expired. Please send the video again.")
        return
    include_audio = action != "gif"
    if action == "gif":
        gif_level = parts[2].lower()
        if gif_level not in {"lq", "mq"}:
            return
        profile_id = 1 if gif_level == "lq" else 3
        display_name = "Gif LQ" if gif_level == "lq" else "Gif MQ"
    else:
        profile_id = int(parts[2]) if action == "enc" else store.get_default_profile(chat_id)
        display_name = f"Compression Level: {6 - profile_id}"
    if profile_id not in PROFILES:
        profile_id = DEFAULT_PROFILE_ID
        display_name = f"Compression Level: {6 - profile_id}"
    profile = PROFILES[profile_id]
    pending_videos.pop(token, None)
    await query.edit_message_text(f"Preparing {display_name}...")
    await process_video(pending, profile, query.message, context,
                        include_audio=include_audio, display_name=display_name)

async def process_video(pending, profile, status_message,
                        context: ContextTypes.DEFAULT_TYPE,
                        include_audio=True, display_name=None):
    _, file_id, original_message = pending
    async with encoding_semaphore:
        try:
            await status_message.edit_text("Downloading the original video...")
            await context.bot.send_chat_action(chat_id=status_message.chat_id,
                                                action=ChatAction.TYPING)
            with tempfile.TemporaryDirectory(prefix="anyvid_") as temporary_dir:
                work_dir = Path(temporary_dir)
                input_path = work_dir / "input_video"
                output_path = work_dir / f"anyvid_profile{profile.profile_id}.mp4"
                telegram_file = await context.bot.get_file(file_id)
                await telegram_file.download_to_drive(custom_path=str(input_path))
                if input_path.stat().st_size > MAX_INPUT_BYTES:
                    raise EncodingError("The downloaded file is larger than 20 MB.")
                await status_message.edit_text("Analyzing the video...")
                status_text = (f"Encoding... {display_name}" if display_name
                               else f"Encoding... Compression Level: {6 - profile.profile_id}")
                await status_message.edit_text(status_text)
                source_info, output_info, _ = await encode_profile(
                    str(input_path), str(output_path),
                    ffmpeg_path=FFMPEG_PATH, ffprobe_path=FFPROBE_PATH,
                    target_kib_per_30_seconds=profile.target_kib_per_30_seconds,
                    use_two_pass=profile.use_two_pass,
                    max_dimension=profile.max_dimension,
                    audio_bitrate_kbps=profile.audio_bitrate_kbps,
                    include_audio=include_audio)
                await status_message.edit_text("Encoding complete. Uploading the result...")
                caption = _caption(profile, source_info, output_info, display_name)
                try:
                    with output_path.open("rb") as output_file:
                        await original_message.reply_video(
                            video=InputFile(output_file, filename=f"anyvid_{display_name or profile.name}.mp4".replace(" ", "_")),
                            caption=caption, parse_mode=ParseMode.HTML,
                            reply_parameters=ReplyParameters(message_id=original_message.message_id),
                            supports_streaming=True, read_timeout=300,
                            write_timeout=300, connect_timeout=60)
                except (BadRequest, TelegramError) as send_error:
                    logger.warning("sendVideo failed; retrying as document: %s", send_error)
                    with output_path.open("rb") as output_file:
                        await original_message.reply_document(
                            document=InputFile(output_file, filename=f"anyvid_{display_name or profile.name}.mp4".replace(" ", "_")),
                            caption=caption, parse_mode=ParseMode.HTML,
                            reply_parameters=ReplyParameters(message_id=original_message.message_id),
                            read_timeout=300, write_timeout=300, connect_timeout=60)
                await status_message.edit_text("Encoding and upload completed successfully.")
        except Exception as exc:
            logger.exception("Video processing failed")
            message = str(exc).strip() or "Unknown error."
            if len(message) > 1200:
                message = message[-1200:]
            try:
                await status_message.edit_text(f"Processing failed:\n{message}")
            except TelegramError:
                pass

async def post_init(application: Application):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    application.bot_data["store"] = SettingsStore(str(DATABASE_PATH))
    await application.bot.set_my_commands([
        BotCommand("start", "Start AnyVid"),
        BotCommand("menu", "Choose default compression level"),
        BotCommand("help", "Show help"),
    ])
    await application.bot.set_chat_menu_button(menu_button=MenuButtonCommands())

def main():
    if not BOT_TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is missing. Set it in your environment variables.")
    application = (Application.builder().token(BOT_TOKEN).post_init(post_init).build())
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("menu", show_menu))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CallbackQueryHandler(handle_callback))
    application.add_handler(MessageHandler(filters.VIDEO | filters.Document.VIDEO, receive_video))
    logger.info("AnyVid bot is starting.")
    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
