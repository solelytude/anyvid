"""Track Telegram messages and delete only messages belonging to the requesting user."""
import logging
import os
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ExtBot
from telegram.error import TelegramError, RetryAfter
import asyncio

log = logging.getLogger(__name__)
_store = None


def init_deletions(store):
    global _store
    _store = store
    db = store._connection
    db.execute("""CREATE TABLE IF NOT EXISTS deletion_messages (
        chat INTEGER, message INTEGER, owner INTEGER, parent INTEGER, outgoing INTEGER,
        PRIMARY KEY(chat,message))""")
    # Bot API message IDs are scoped to a bot's chat. Both bots share this DB.
    db.execute("""CREATE TABLE IF NOT EXISTS bot_message_history (
        bot_id INTEGER NOT NULL, chat INTEGER NOT NULL, message INTEGER NOT NULL,
        owner INTEGER, outgoing INTEGER NOT NULL,
        PRIMARY KEY(bot_id, chat, message))""")
    db.execute("""CREATE TABLE IF NOT EXISTS recaption_outputs (
        chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
        file_id TEXT NOT NULL, kind TEXT NOT NULL, caption TEXT, entities TEXT,
        PRIMARY KEY(chat_id, message_id, user_id))""")
    db.commit()


def record(chat, message, owner, parent=None, outgoing=False):
    if _store is None or not chat or not message:
        return
    db = _store._connection
    db.execute("""INSERT OR REPLACE INTO deletion_messages VALUES (?,?,?,?,?)""",
               (chat, message, owner, parent, int(outgoing)))
    db.commit()


def record_bot_message(bot_id, chat, message, owner=None, outgoing=False):
    """Keep separate histories for each bot, even when chat/message IDs overlap."""
    if _store is None or not bot_id or not chat or not message:
        return
    db = _store._connection
    db.execute("""INSERT INTO bot_message_history
        (bot_id, chat, message, owner, outgoing) VALUES (?,?,?,?,?)
        ON CONFLICT(bot_id,chat,message) DO UPDATE SET
        owner=CASE WHEN excluded.outgoing=1 THEN COALESCE(excluded.owner,bot_message_history.owner)
                   ELSE bot_message_history.owner END,
        outgoing=MAX(bot_message_history.outgoing,excluded.outgoing)""",
        (bot_id, chat, message, owner, int(outgoing)))
    db.commit()


class TrackingBot(ExtBot):
    # Track all message-producing Bot API methods, including media albums and copies.
    _MESSAGE_ENDPOINTS = {
        "sendMessage", "sendPhoto", "sendAudio", "sendDocument", "sendVideo",
        "sendAnimation", "sendVoice", "sendVideoNote", "sendMediaGroup",
        "sendLocation", "sendVenue", "sendContact", "sendPoll", "sendDice",
        "sendSticker", "copyMessage", "copyMessages", "forwardMessage",
        "forwardMessages", "sendPaidMedia", "sendGame",
    }

    async def _post(self, endpoint, data=None, **kwargs):
        result = await super()._post(endpoint, data=data, **kwargs)
        if endpoint not in self._MESSAGE_ENDPOINTS or _store is None:
            return result
        payload = data or {}
        reply = payload.get("reply_parameters")
        parent = (getattr(reply, "message_id", None)
                  or (reply.get("message_id") if isinstance(reply, dict) else None)
                  or payload.get("reply_to_message_id"))
        messages = result if isinstance(result, list) else [result]
        for message in messages:
            if not isinstance(message, dict):
                continue
            message_id = message.get("message_id")
            chat_data = message.get("chat") or {}
            chat_id = chat_data.get("id") if isinstance(chat_data, dict) else None
            if not message_id or not chat_id:
                continue
            owner = None
            if parent:
                row = _store._connection.execute(
                    "SELECT owner FROM bot_message_history WHERE bot_id=? AND chat=? AND message=?",
                    (self.id, chat_id, parent),
                ).fetchone()
                if row:
                    owner = row[0]
                if owner is None:
                    row = _store._connection.execute(
                        "SELECT user_id FROM retry_sources WHERE chat_id=? AND message_id=?",
                        (chat_id, parent),
                    ).fetchone()
                    if row:
                        owner = row[0]
            record(chat_id, message_id, owner, parent, True)
            record_bot_message(self.id, chat_id, message_id, owner, True)
        return result


def recover_legacy_history(bot_id, chat):
    """Import old outgoing records only when this deployment has one bot.

    The legacy table has no bot ID. With multiple bots, importing it could
    delete a different bot's messages (or a user's message with the same ID).
    """
    if _store is None or not bot_id:
        return
    if os.getenv("ANYVOICE_BOT_TOKEN", "").strip():
        return
    db = _store._connection
    db.execute("""INSERT OR IGNORE INTO bot_message_history
        (bot_id, chat, message, owner, outgoing)
        SELECT ?, chat, message, owner, 1 FROM deletion_messages
        WHERE chat=? AND outgoing=1""", (bot_id, chat))
    db.commit()


def observe_bot_message(bot, message):
    """Recover a bot-authored message exposed by a reply or callback."""
    if not message or not getattr(message, "from_user", None):
        return
    if message.from_user.id != bot.id:
        return
    db = _store._connection if _store is not None else None
    if db is not None:
        db.execute("""INSERT OR IGNORE INTO bot_message_history
            (bot_id, chat, message, owner, outgoing) VALUES (?,?,?,?,1)""",
            (bot.id, message.chat_id, message.message_id, None))
        db.commit()


async def observe(update, context):
    msg = update.effective_message
    if not msg or not update.effective_user or not update.effective_chat:
        return
    # Callback queries expose the bot menu as effective_message; never relabel it as user input.
    if getattr(update, "callback_query", None):
        observe_bot_message(context.bot, msg)
        return
    if getattr(getattr(msg, "from_user", None), "id", None) == context.bot.id:
        observe_bot_message(context.bot, msg)
        return
    parent = msg.reply_to_message
    observe_bot_message(context.bot, parent)
    record(update.effective_chat.id, msg.message_id, update.effective_user.id,
           parent.message_id if parent else None, False)
    record_bot_message(context.bot.id, update.effective_chat.id, msg.message_id,
                       update.effective_user.id, False)
    log.debug("Tracked incoming Telegram message bot=%s chat=%s message=%s user=%s",
              context.bot.id, update.effective_chat.id, msg.message_id,
              update.effective_user.id)


def bind_output(store, chat, output, source, owner, bot_id=None):
    store.remember_retry_source(chat, output, source, owner)
    record(chat, output, owner, source, True)
    record(chat, source, owner)
    if bot_id is not None:
        record_bot_message(bot_id, chat, output, owner, True)


def resolve_retry_source(store, chat, message, owner):
    """Resolve the exact source behind a replied-to bot message.

    Follow the recorded reply-parent chain so replies to status messages also
    resolve to their own source instead of silently falling back to the latest file.
    """
    if message is None:
        return store.latest_retry_source(chat, owner)
    message_id = getattr(message, "message_id", None)
    seen = set()
    db = store._connection
    for _ in range(8):
        if not message_id or message_id in seen:
            break
        seen.add(message_id)
        source = store.retry_source(chat, message_id, owner)
        if source is not None:
            return source
        row = db.execute(
            "SELECT parent FROM deletion_messages WHERE chat=? AND message=? AND owner=?",
            (chat, message_id, owner),
        ).fetchone()
        if not row or not row[0]:
            break
        message_id = row[0]
    return None


def resolve_action_source(store, chat, source_value, owner):
    """Resolve an explicit source-message ID from a file caption, scoped to its owner."""
    try:
        source_id = int(str(source_value).strip())
    except (TypeError, ValueError):
        return None
    if source_id <= 0:
        return None
    row = store._connection.execute(
        "SELECT source_id FROM retry_sources WHERE chat_id=? AND message_id=? AND user_id=?",
        (int(chat), source_id, int(owner)),
    ).fetchone()
    return row[0] if row and int(row[0]) == source_id else None


def delete_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(str(n), callback_data=f"deletefiles:{n}")]
        for n in (10, 24, 50, 100)
    ] + [[InlineKeyboardButton("⬅️ Back", callback_data="deletefiles:back")]])


def _forget_ids(chat, ids, bot_id=None):
    """Remove tracking only after Telegram accepts the deletion."""
    db = _store._connection
    for mid in ids:
        if bot_id is not None:
            db.execute("DELETE FROM bot_message_history WHERE bot_id=? AND chat=? AND message=?",
                       (bot_id, chat, mid))
        db.execute("DELETE FROM deletion_messages WHERE chat=? AND message=?", (chat, mid))
        db.execute("DELETE FROM recaption_outputs WHERE chat_id=? AND message_id=?", (chat, mid))
        db.execute("DELETE FROM retry_sources WHERE chat_id=? AND (message_id=? OR source_id=?)",
                   (chat, mid, mid))
    db.commit()


async def _delete_with_retry(method, **kwargs):
    # Telegram may rate-limit a burst of deletes. Respect its requested delay.
    for attempt in range(3):
        try:
            return await method(**kwargs)
        except RetryAfter as exc:
            if attempt == 2:
                raise
            delay = exc.retry_after
            if hasattr(delay, "total_seconds"):
                delay = delay.total_seconds()
            await asyncio.sleep(float(delay) + 0.1)


async def remove_ids(bot, chat, ids, *, bulk=False):
    ids = sorted(set(ids), reverse=True)
    removed = failed = 0
    # deleteMessages silently skips missing IDs, so it cannot confirm how many
    # messages were actually deleted. Use deleteMessage for each ID instead.
    for mid in ids:
        try:
            accepted = await _delete_with_retry(bot.delete_message, chat_id=chat, message_id=mid)
            if not accepted:
                failed += 1
                continue
        except TelegramError as exc:
            log.warning("Could not delete message %s in chat %s: %s", mid, chat, exc)
            failed += 1
            continue
        _forget_ids(chat, [mid], getattr(bot, "id", None))
        removed += 1
    return removed, failed


async def delete_command(update, context):
    msg = update.effective_message
    store = context.bot_data.get("store")
    user = update.effective_user
    if not store or not user or not store.is_allowed(user.id):
        return
    chat, owner = update.effective_chat.id, user.id
    db = store._connection
    args = getattr(context, "args", []) or []
    source = resolve_action_source(store, chat, args[0], owner) if args else None
    if source is None and not args and msg.reply_to_message:
        source = resolve_retry_source(store, chat, msg.reply_to_message, owner)
    if source is None:
        # A reply to an old bot message is authoritative even when no history was saved.
        replied = getattr(msg, "reply_to_message", None)
        sender = getattr(replied, "from_user", None)
        if not args and sender and sender.id == context.bot.id:
            await remove_ids(context.bot, chat, [replied.message_id, msg.message_id])
        return
    ids = {source}
    ids.update(r[0] for r in db.execute(
        "SELECT message_id FROM retry_sources WHERE chat_id=? AND source_id=? AND user_id=?",
        (chat, source, owner)))
    # Include direct replies to the original, including status and user replies.
    ids.update(r[0] for r in db.execute(
        "SELECT message FROM deletion_messages WHERE chat=? AND parent=?", (chat, source)))
    ids.add(msg.message_id)
    ok, failed = await remove_ids(context.bot, chat, ids)


async def delete_files_callback(update, context, back):
    q = update.callback_query
    chat, owner = update.effective_chat.id, update.effective_user.id
    action = q.data.split(":")[-1]
    if action == "back":
        await q.edit_message_text("Options", reply_markup=back)
        return
    if action not in ("10", "24", "50", "100"):
        return
    db = context.bot_data["store"]._connection
    observe_bot_message(context.bot, q.message)
    if update.effective_chat.type == "private":
        recover_legacy_history(context.bot.id, chat)
    # Include every recorded message in this chat; Telegram enforces delete permissions.
    rows = db.execute("SELECT message FROM bot_message_history WHERE bot_id=? AND chat=? "
                      "AND message!=? ORDER BY message DESC LIMIT ?",
                      (context.bot.id, chat, q.message.message_id, int(action))).fetchall()
    log.info("Delete Files request bot=%s chat=%s limit=%s candidates=%s",
             context.bot.id, chat, action, len(rows))
    ok, failed = await remove_ids(context.bot, chat, [r[0] for r in rows], bulk=True)
    text = (f"Deleted {ok} bot message(s)." if rows else
            "No recorded bot messages found for this chat.")
    if failed:
        text += (f" Could not delete {failed}. Telegram may restrict deletion "
                 "of older or unavailable messages.")
    await q.edit_message_text(text, reply_markup=delete_keyboard())

def action_keyboard(source, specs):
    actions = [("Again", "again")]
    if specs:
        actions.append(("Recaption", "recaption"))
    actions.append(("Delete", "delete"))
    return InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data=f"fileaction:{action}:{source}")
                                  for label, action in actions]])


async def file_action_callback(update, context, again_handler):
    from types import SimpleNamespace
    from recaption import recaption_command
    q = update.callback_query
    store = context.bot_data.get("store")
    user = update.effective_user
    parts = (q.data or "").split(":")
    if not store or not user or not store.is_allowed(user.id) or len(parts) != 3:
        await q.answer("Access denied.", show_alert=True)
        return
    source = resolve_action_source(store, update.effective_chat.id, parts[2], user.id)
    handlers = {"again": again_handler, "delete": delete_command, "recaption": recaption_command}
    if source is None or parts[1] not in handlers:
        await q.answer("Original file not found.", show_alert=True)
        return
    await q.answer()
    proxy = SimpleNamespace(args=[str(source)], bot_data=context.bot_data,
                            bot=context.bot, application=context.application)
    await handlers[parts[1]](update, proxy)

async def indexed_command(update, context, again_handler):
    """Handle a clickable command such as /again_123 without a reply."""
    import re
    from types import SimpleNamespace
    from recaption import recaption_command
    msg = update.effective_message
    match = re.fullmatch(r"/(again|recaption|delete)_([0-9]+)(?:@\w+)?", (msg.text or "").split()[0])
    if not match:
        return
    handlers = {"again": again_handler, "recaption": recaption_command, "delete": delete_command}
    proxy = SimpleNamespace(args=[match.group(2)], bot_data=context.bot_data,
                            bot=context.bot, application=context.application)
    await handlers[match.group(1)](update, proxy)
