"""AnyVoice: a second Telegram bot sharing AnyVid's allowlist and usage."""
import asyncio
import json
import logging
import os
import tempfile
import uuid
from pathlib import Path

from telegram import (BotCommand, InlineKeyboardButton, InlineKeyboardMarkup,
                      InputFile, MessageEntity, ReplyParameters, Update)
from telegram.error import TelegramError
from telegram.request import HTTPXRequest
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,
                          ContextTypes, MessageHandler, TypeHandler, filters)

import bot as shared
from storage import SettingsStore
from recaption import recaption_command, remember_output
from delete_files import (TrackingBot, init_deletions, observe, bind_output, delete_command, delete_keyboard, delete_files_callback, resolve_retry_source)

log = logging.getLogger("anyvoice")
LEVELS = (15, 25, 40, 60)
TOKEN = os.getenv("ANYVOICE_BOT_TOKEN", "").strip()


def keyboard(prefix, selected=None):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(("✓ " if n == selected else "") + str(n),
                             callback_data=f"{prefix}:{n}") for n in LEVELS
    ]])


class VoiceStore:
    def __init__(self, path):
        admins = shared._parse_allowed_user_ids(os.getenv("BOT_ADMIN_IDS", ""))
        if not admins:
            first = next((int(x.strip()) for x in os.getenv("ALLOWED_USER_IDS", "").split(",")
                          if x.strip().isdigit() and int(x.strip()) > 0), None)
            admins = {first} if first else set()
        self.shared = SettingsStore(str(path), initial_user_ids=shared.ALLOWED_USER_IDS,
                                    admin_user_ids=admins)
        self.db = self.shared._connection
        self.db.execute("CREATE TABLE IF NOT EXISTS voice_defaults (chat_id INTEGER PRIMARY KEY, level INTEGER NOT NULL)")
        self.db.execute("""CREATE TABLE IF NOT EXISTS voice_jobs (
            id TEXT PRIMARY KEY, chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            file_id TEXT NOT NULL, unique_id TEXT, filename TEXT, size INTEGER,
            message_id INTEGER NOT NULL, status_id INTEGER, caption TEXT, entities TEXT,
            level INTEGER, state TEXT NOT NULL DEFAULT 'pending', created INTEGER NOT NULL DEFAULT (unixepoch()),
            source_message_id INTEGER
        )""")
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(voice_jobs)")}
        if "source_message_id" not in columns:
            self.db.execute("ALTER TABLE voice_jobs ADD COLUMN source_message_id INTEGER")
        self.db.commit()

    def caption_type(self, chat):
        self.db.execute("CREATE TABLE IF NOT EXISTS voice_caption_types (chat_id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
        row = self.db.execute("SELECT value FROM voice_caption_types WHERE chat_id=?", (chat,)).fetchone()
        return row[0] if row and row[0] in ("specs", "original", "none") else "original"

    def set_caption_type(self, chat, value):
        if value not in ("specs", "original", "none"):
            raise ValueError("Invalid caption type")
        self.caption_type(chat)
        self.db.execute("INSERT OR REPLACE INTO voice_caption_types VALUES (?,?)", (chat, value))
        self.db.commit()

    def level(self, chat):
        row = self.db.execute("SELECT level FROM voice_defaults WHERE chat_id=?", (chat,)).fetchone()
        return row[0] if row and row[0] in LEVELS else 15

    def set_level(self, chat, level):
        if level not in LEVELS:
            raise ValueError("Invalid level")
        self.db.execute("INSERT INTO voice_defaults VALUES (?,?) ON CONFLICT(chat_id) DO UPDATE SET level=excluded.level", (chat, level))
        self.db.commit()

    def add(self, job):
        job = dict(job)
        job.setdefault("source_message_id", job.get("message_id"))
        self.db.execute("""INSERT INTO voice_jobs
            (id,chat_id,user_id,file_id,unique_id,filename,size,message_id,status_id,caption,entities,source_message_id)
            VALUES (:id,:chat_id,:user_id,:file_id,:unique_id,:filename,:size,:message_id,:status_id,:caption,:entities,:source_message_id)""", job)
        self.db.commit()

    def select(self, key, chat, user, level):
        if level not in LEVELS:
            return False
        cur = self.db.execute("UPDATE voice_jobs SET level=? WHERE id=? AND chat_id=? AND user_id=? AND state='pending'",
                              (level, key, chat, user))
        self.db.commit()
        return cur.rowcount > 0

    def jobs(self):
        cur = self.db.execute("SELECT * FROM voice_jobs WHERE state IN ('pending','processing') ORDER BY rowid")
        names = [col[0] for col in cur.description]
        return [dict(zip(names, row)) for row in cur.fetchall()]

    def state(self, key, state):
        self.db.execute("UPDATE voice_jobs SET state=? WHERE id=?", (state, key))
        self.db.commit()


def media(message):
    for obj in (message.audio, message.video, message.voice, message.video_note):
        if obj:
            return obj
    if message.document:
        return message.document
    return None


async def authorized(update, context):
    user = update.effective_user
    if user and context.bot_data["voice_store"].shared.is_allowed(user.id):
        return True
    if update.callback_query:
        await update.callback_query.answer("Access denied.", show_alert=True)
    elif update.effective_message:
        await update.effective_message.reply_text("Access denied. This is a private bot.")
    return False


async def start(update, context):
    if await authorized(update, context):
        await update.effective_message.reply_text("AnyVoice\nSend an audio or video file to extract Opus audio.\n/options — Default encode level\n/monthly — Railway usage")


async def options(update, context):
    if not await authorized(update, context):
        return
    level = context.bot_data["voice_store"].level(update.effective_chat.id)
    rows = list(keyboard("default", level).inline_keyboard)
    rows.append([InlineKeyboardButton("Captions Types", callback_data="voicecaption:menu")])
    rows.append([InlineKeyboardButton("Delete Files", callback_data="voicedelete:menu")])
    rows.append([InlineKeyboardButton("Help", callback_data="voicehelp:menu")])
    rows.append([InlineKeyboardButton("❌ Close", callback_data="voiceclose")])
    await update.effective_message.reply_text(f"Default encode level: {level} kbps", reply_markup=InlineKeyboardMarkup(rows))


async def captions_types(update, context):
    if not await authorized(update, context):
        return
    store = context.bot_data["voice_store"]
    current = store.caption_type(update.effective_chat.id)
    choices = (("specs", "Video's Specs"), ("original", "Original Video's Caption"), ("none", "No Caption"))
    rows = [[InlineKeyboardButton(("✓ " if current == value else "") + label,
             callback_data="voicecaption:" + value)] for value, label in choices]
    rows.append([InlineKeyboardButton("⬅️ Back", callback_data="voicecaption:back")])
    await update.effective_message.reply_text("Captions Types\nChoose the caption for encoded audio:", reply_markup=InlineKeyboardMarkup(rows))


async def callback(update, context):
    if not await authorized(update, context):
        return
    q = update.callback_query
    parts = (q.data or "").split(":")
    store = context.bot_data["voice_store"]
    chat = update.effective_chat.id
    if parts[0] == "fileaction":
        from delete_files import file_action_callback
        await file_action_callback(update, context, again_command)
        return
    if parts[0] == "voiceclose":
        await q.answer()
        await q.delete_message()
        return
    if parts[0] == "voicehelp":
        await q.answer()
        rows = list(keyboard("default", store.level(chat)).inline_keyboard)
        rows.append([InlineKeyboardButton("Captions Types", callback_data="voicecaption:menu")])
        rows.append([InlineKeyboardButton("Delete Files", callback_data="voicedelete:menu")])
        rows.append([InlineKeyboardButton("Help", callback_data="voicehelp:menu")])
        rows.append([InlineKeyboardButton("❌ Close", callback_data="voiceclose")])
        await q.edit_message_text("Send an audio or video file to encode it as Opus. Use the /again and /delete commands shown in each output caption; /recaption is shown when Video's Specs is selected.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="voicedelete:back")]]))
        return
    if parts[0] == "deletefiles":
        await q.answer()
        await delete_files_callback(update, context, InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="voicedelete:back")]]))
        return
    if parts[0] == "voicedelete":
        await q.answer()
        if len(parts) == 2 and parts[1] == "menu":
            await q.edit_message_text("Delete Files — select the number of recent bot messages:", reply_markup=delete_keyboard())
        elif len(parts) == 2 and parts[1] == "back":
            rows = list(keyboard("default", store.level(chat)).inline_keyboard)
            rows.append([InlineKeyboardButton("Captions Types", callback_data="voicecaption:menu")])
            rows.append([InlineKeyboardButton("Delete Files", callback_data="voicedelete:menu")])
            rows.append([InlineKeyboardButton("Help", callback_data="voicehelp:menu")])
            rows.append([InlineKeyboardButton("❌ Close", callback_data="voiceclose")])
            await q.edit_message_text("AnyVoice Options", reply_markup=InlineKeyboardMarkup(rows))
        else:
            # callback helper uses deletefiles: prefix only for its numeric suffix
            await delete_files_callback(update, context, InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Back", callback_data="voicedelete:back")]]))
        return
    if parts[0] == "voicecaption":
        await q.answer()
        if len(parts) != 2:
            return
        if parts[1] == "back":
            level = store.level(chat)
            rows = list(keyboard("default", level).inline_keyboard)
            rows.append([InlineKeyboardButton("Captions Types", callback_data="voicecaption:menu")])
            rows.append([InlineKeyboardButton("Delete Files", callback_data="voicedelete:menu")])
            rows.append([InlineKeyboardButton("Help", callback_data="voicehelp:menu")])
            rows.append([InlineKeyboardButton("❌ Close", callback_data="voiceclose")])
            await q.edit_message_text(f"Default encode level: {level} kbps", reply_markup=InlineKeyboardMarkup(rows))
        elif parts[1] in ("menu", "specs", "original", "none"):
            if parts[1] != "menu":
                store.set_caption_type(chat, parts[1])
            current = store.caption_type(chat)
            choices = (("specs", "Video's Specs"), ("original", "Original Video's Caption"), ("none", "No Caption"))
            rows = [[InlineKeyboardButton(("✓ " if current == value else "") + label,
                     callback_data="voicecaption:" + value)] for value, label in choices]
            rows.append([InlineKeyboardButton("⬅️ Back", callback_data="voicecaption:back")])
            await q.edit_message_text("Captions Types\nChoose the caption for encoded audio:", reply_markup=InlineKeyboardMarkup(rows))
        return
    if len(parts) < 2 or not parts[-1].isdigit() or int(parts[-1]) not in LEVELS:
        await q.answer()
        return
    level = int(parts[-1])
    store = context.bot_data["voice_store"]
    chat = update.effective_chat.id
    if parts[0] == "default" and len(parts) == 2:
        store.set_level(chat, level)
        await q.answer()
        await q.edit_message_text(f"Default encode level: {level} kbps", reply_markup=None)
    elif parts[0] == "job" and len(parts) == 3:
        ok = store.select(parts[1], chat, update.effective_user.id, level)
        await q.answer("Selected." if ok else "This job has already started.")
        if ok:
            await q.edit_message_text(f"⌛️ Waiting in queue... {level} kbps")


async def receive(update, context, original=None, source_message_id=None):
    if not await authorized(update, context):
        return
    msg = original or update.effective_message
    obj = media(msg)
    if not obj:
        return
    if obj.file_size and obj.file_size > shared.MAX_INPUT_BYTES:
        await msg.reply_text("❌ File exceeds the 20 MB input limit.")
        return
    key = uuid.uuid4().hex[:16]
    status = await msg.reply_text("Choose the audio bitrate:", reply_markup=keyboard(f"job:{key}"))
    store = context.bot_data["voice_store"]
    root_source_id = source_message_id or msg.message_id
    store.shared.remember_original_source(update.effective_chat.id, root_source_id,
                                          update.effective_user.id)
    store.add(dict(id=key, chat_id=update.effective_chat.id, user_id=update.effective_user.id,
                   file_id=obj.file_id, unique_id=obj.file_unique_id,
                   filename=getattr(obj, "file_name", None), size=obj.file_size,
                   message_id=msg.message_id, status_id=status.message_id, caption=msg.caption,
                   entities=json.dumps([e.to_dict() for e in (msg.caption_entities or [])]),
                   source_message_id=root_source_id))
    context.bot_data["wake"].set()


async def again_command(update, context):
    if not await authorized(update, context):
        return
    message = update.effective_message
    chat_id, user_id = update.effective_chat.id, update.effective_user.id
    args = getattr(context, "args", []) or []
    from delete_files import resolve_action_source, resolve_retry_source
    store = context.bot_data["voice_store"].shared
    source_id = (resolve_action_source(store, chat_id, args[0], user_id) if args else
                 resolve_retry_source(store, chat_id, message.reply_to_message, user_id)
                 if message.reply_to_message else None)
    if source_id is None and not args:
        await message.reply_text("Reply to the encoded file with /again, or use its Again button.")
        return
    if source_id is None:
        await message.reply_text("Original file not found, or it does not belong to your account.")
        return
    try:
        original = await context.bot.forward_message(
            chat_id=chat_id, from_chat_id=chat_id, message_id=source_id)
    except TelegramError:
        await message.reply_text("Could not resend the original file. It may have been deleted.")
        return
    await receive(update, context, original=original, source_message_id=source_id)


async def edit(app, row, text):
    try:
        await app.bot.edit_message_text(chat_id=row["chat_id"], message_id=row["status_id"], text=text)
    except TelegramError:
        pass


async def encode(source, output, level):
    proc = await asyncio.create_subprocess_exec(
        shared.FFMPEG_PATH, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(source), "-map", "0:a:0", "-vn", "-c:a", "libopus",
        "-b:a", f"{level}k", "-vbr", "on", "-f", "ogg", str(output),
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode:
        raise RuntimeError(err.decode(errors="replace")[-500:] or "FFmpeg failed")


async def process(app, store, row):
    level = row["level"] or store.level(row["chat_id"])
    store.state(row["id"], "processing")
    await edit(app, row, f"📥 Downloading the original file...\nOpus: {level} kbps")
    with tempfile.TemporaryDirectory(prefix="anyvoice-") as tmp:
        source, output = Path(tmp) / "source", Path(tmp) / "audio.ogg"
        file = await app.bot.get_file(row["file_id"])
        await file.download_to_drive(custom_path=source, read_timeout=300, write_timeout=300, connect_timeout=60)
        await edit(app, row, f"🗜 Encoding... Opus {level} kbps")
        await encode(source, output, level)
        await edit(app, row, "📤 Encoding complete. Uploading the result...")
        kwargs = dict(chat_id=row["chat_id"], reply_parameters=ReplyParameters(message_id=row["message_id"]),
                      read_timeout=300, write_timeout=300, connect_timeout=60)
        caption_type = store.caption_type(row["chat_id"])
        source_id = row.get("source_message_id") or row["message_id"]
        action_caption = f"/again_{source_id} · /delete_{source_id}"
        if caption_type == "specs":
            kwargs["caption"] = f"Opus: {level} kbps\n/again_{source_id} · /recaption_{source_id} · /delete_{source_id}"
        elif caption_type == "original" and row["caption"]:
            kwargs["caption"] = row["caption"] + "\n" + action_caption
            entities = json.loads(row["entities"] or "[]")
            if entities:
                kwargs["caption_entities"] = [MessageEntity.de_json(e, app.bot) for e in entities]
        else:
            kwargs["caption"] = action_caption
        filename = Path(row["filename"] or "audio").stem + ".ogg"
        try:
            with output.open("rb") as f:
                sent = await app.bot.send_voice(voice=InputFile(f, filename=filename), **kwargs)
        except TelegramError:
            with output.open("rb") as f:
                sent = await app.bot.send_document(document=InputFile(f, filename=filename), **kwargs)
    bind_output(store.shared, row["chat_id"], sent.message_id,
                 row.get("source_message_id") or row["message_id"], row["user_id"], app.bot.id)
    if caption_type == "specs":
        remember_output(store.shared, sent, row["user_id"], row["caption"],
                        json.loads(row["entities"] or "[]"))
    store.state(row["id"], "done")
    try:
        await app.bot.delete_message(chat_id=row["chat_id"], message_id=row["status_id"])
    except TelegramError:
        pass


async def worker(app):
    store = app.bot_data["voice_store"]
    while True:
        app.bot_data["wake"].clear()
        rows = store.jobs()
        if not rows:
            await app.bot_data["wake"].wait()
            continue
        row = rows[0]
        if row["state"] == "pending" and row["level"] is None:
            # Give the selection menu seven seconds, then check again before starting.
            await asyncio.sleep(7)
            rows = store.jobs()
            row = next((r for r in rows if r["id"] == row["id"]), row)
        try:
            await process(app, store, row)
        except Exception:
            log.exception("Audio job failed")
            store.state(row["id"], "failed")
            await edit(app, row, "❌ Processing failed. Please send the file again.")


async def init(app):
    store = VoiceStore(shared.DATABASE_PATH)
    app.bot_data["voice_store"] = store
    app.bot_data["store"] = store.shared
    init_deletions(store.shared)
    shared.USER_STORE = store.shared
    app.bot_data["wake"] = asyncio.Event()
    await app.bot.set_my_commands([BotCommand("start", "Start AnyVoice"),
                                   BotCommand("options", "Default encode level"),
                                   BotCommand("monthly", "Monthly Usage")])
    app.create_task(worker(app))


def main():
    if not TOKEN:
        raise SystemExit("ANYVOICE_BOT_TOKEN is missing.")
    app = (Application.builder().bot(TrackingBot(token=TOKEN,
                get_updates_request=HTTPXRequest(read_timeout=40, write_timeout=30,
                                                 connect_timeout=15, pool_timeout=15))).post_init(init).build())
    app.add_handler(CommandHandler("captions_types", captions_types))
    async def indexed_actions(update, context):
        from delete_files import indexed_command
        await indexed_command(update, context, again_command)
    app.add_handler(MessageHandler(filters.Regex(r"^/(again|recaption|delete)_[0-9]+(?:@\w+)?(?:\s|$)"), indexed_actions))
    app.add_handler(CommandHandler("again", again_command))
    app.add_handler(CommandHandler("recaption", recaption_command))
    app.add_handler(CommandHandler("delete", delete_command))
    app.add_handler(TypeHandler(Update, observe), group=-1)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("options", options))
    app.add_handler(CommandHandler("monthly", shared.monthly_usage))
    app.add_handler(CallbackQueryHandler(callback))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, receive))
    app.run_polling(allowed_updates=Update.ALL_TYPES, timeout=30, bootstrap_retries=-1, drop_pending_updates=False)


if __name__ == "__main__":
    main()
