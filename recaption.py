"""Resend an encoded Telegram file with its original caption (no re-encoding)."""
from telegram import MessageEntity, ReplyParameters
from telegram.error import TelegramError
import json


def remember_output(store, sent, user_id, caption, entities):
    """Persist the encoded Telegram file ID and original caption, scoped to its owner."""
    media = next(((kind, getattr(sent, kind, None))
                  for kind in ("video", "audio", "voice", "document")
                  if getattr(sent, kind, None)), None)
    if not media:
        return
    kind, file = media
    db = store._connection
    db.execute("""CREATE TABLE IF NOT EXISTS recaption_outputs (
        chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
        file_id TEXT NOT NULL, kind TEXT NOT NULL, caption TEXT, entities TEXT,
        PRIMARY KEY(chat_id, message_id, user_id))""")
    db.execute("INSERT OR REPLACE INTO recaption_outputs VALUES (?,?,?,?,?,?,?)",
               (sent.chat_id, sent.message_id, user_id, file.file_id, kind, caption,
                json.dumps([e.to_dict() if hasattr(e, "to_dict") else e for e in (entities or [])])))
    db.commit()


async def recaption_command(update, context):
    # Use the running application’s store, not a second import of bot.py
    # (the video bot may be running as __main__).
    store = context.bot_data.get("store")
    user = update.effective_user
    if not user or store is None or not store.is_allowed(user.id):
        await update.effective_message.reply_text("Access denied. This is a private bot.")
        return
    message = update.effective_message
    store = context.bot_data["store"]
    voice_store = context.bot_data.get("voice_store")
    if (voice_store.caption_type(update.effective_chat.id) if voice_store else store.get_caption_type(update.effective_chat.id)) != "specs":
        await message.reply_text("Recaption is available only when Video\'s Specs is selected in Captions Types.")
        return
    chat_id, user_id = update.effective_chat.id, update.effective_user.id
    reply = message.reply_to_message
    db = context.bot_data["store"]._connection
    # The table may not exist yet, including after an upgrade.
    db.execute("""CREATE TABLE IF NOT EXISTS recaption_outputs (
        chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
        file_id TEXT NOT NULL, kind TEXT NOT NULL, caption TEXT, entities TEXT,
        PRIMARY KEY(chat_id, message_id, user_id))""")
    source_id = None
    args = getattr(context, "args", []) or []
    if args:
        from delete_files import resolve_action_source
        source_id = resolve_action_source(store, chat_id, args[0], user_id)
        row = db.execute(
            "SELECT r.file_id,r.kind,r.caption,r.entities FROM recaption_outputs r "
            "JOIN retry_sources s ON s.chat_id=r.chat_id AND s.message_id=r.message_id "
            "AND s.user_id=r.user_id WHERE r.chat_id=? AND r.user_id=? AND s.source_id=? "
            "ORDER BY r.rowid DESC LIMIT 1",
            (chat_id, user_id, source_id)).fetchone() if source_id is not None else None
    elif reply:
        source_id = store.retry_source(chat_id, reply.message_id, user_id)
        row = db.execute("SELECT file_id,kind,caption,entities FROM recaption_outputs "
                         "WHERE chat_id=? AND message_id=? AND user_id=?",
                         (chat_id, reply.message_id, user_id)).fetchone()
    else:
        row = db.execute("SELECT file_id,kind,caption,entities FROM recaption_outputs "
                         "WHERE chat_id=? AND user_id=? ORDER BY rowid DESC LIMIT 1",
                         (chat_id, user_id)).fetchone()
        if row:
            latest = db.execute(
                "SELECT source_id FROM retry_sources WHERE chat_id=? AND user_id=? "
                "AND message_id!=source_id ORDER BY rowid DESC LIMIT 1",
                (chat_id, user_id)).fetchone()
            source_id = latest[0] if latest else None
    if not row:
        await message.reply_text("Encoded file not found. Use /recaption with the source ID shown in the encoded file caption.")
        return
    file_id, kind, caption, entities = row
    caption, entities = clean_caption(caption, entities)
    kwargs = dict(chat_id=chat_id, caption=caption or "",
                  reply_parameters=ReplyParameters(message_id=message.message_id),
                  read_timeout=300, write_timeout=300, connect_timeout=60)
    if entities:
        parsed = json.loads(entities)
        if parsed:
            kwargs["caption_entities"] = [MessageEntity.de_json(e, context.bot) for e in parsed]
    try:
        if kind == "document":
            kwargs["disable_content_type_detection"] = True
        sent = await getattr(context.bot, "send_" + kind)(**{kind: file_id}, **kwargs)
    except TelegramError:
        await message.reply_text("Could not resend the encoded file. Please encode it again.")
        return
    from delete_files import bind_output
    store = context.bot_data["store"]
    if source_id is not None:
        bind_output(store, chat_id, sent.message_id, source_id, user_id)
    remember_output(store, sent, user_id, caption, json.loads(entities or "[]"))

def clean_caption(caption, entities):
    """Remove @-prefixed tokens, adjusting Telegram UTF-16 entity offsets."""
    import re
    caption = caption or ""
    spans = list(re.finditer(r"(?<!\\S)@\\S+", caption))
    if not spans:
        return caption, entities
    def units(t):
        return len(t.encode("utf-16-le")) // 2
    ranges = [(units(caption[:m.start()]), units(caption[:m.end()])) for m in spans]
    cleaned = re.sub(r"(?<!\\S)@\\S+", "", caption)
    adjusted = []
    for e in json.loads(entities or "[]"):
        start, end = e["offset"], e["offset"] + e["length"]
        if any(start < b and end > a for a, b in ranges):
            continue
        e = dict(e)
        e["offset"] -= sum(b-a for a,b in ranges if b <= start)
        adjusted.append(e)
    return cleaned, json.dumps(adjusted)
