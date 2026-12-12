"""POPPY ROSE V2 group protection, community utilities and authorized relay.

All automated moderation is opt-in per group. The relay only operates when
admins have enabled a visible notice in BOTH source and destination groups.
"""
from __future__ import annotations

import asyncio
import html
import ipaddress
import logging
import random
import re
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ChatPermissions, Update
from telegram.error import TelegramError
from telegram.ext import (
    CallbackQueryHandler, ChatMemberHandler, CommandHandler, ContextTypes, MessageHandler, filters,
)

from src.database.db_core import db, get_group_setting, save_group_setting, add_warning
from src.utils.decorators import admin_only, admin_right_only, admin_verify_callback

log = logging.getLogger("poppy_rose.protection")

_stats = db["group_message_stats"]
_relays = db["relay_configs"]
_relay_notices = db["relay_notices"]
_federations = db["federations"]
_captchas = db["pending_captchas"]
_flood_windows: dict[tuple[int, int], deque[float]] = defaultdict(deque)
_join_windows: dict[int, deque[float]] = defaultdict(deque)

FLOOD_DEFAULT_COUNT = 6
FLOOD_DEFAULT_SECONDS = 8
FLOOD_MUTE_SECONDS = 60
RAID_COUNT = 8
RAID_SECONDS = 20

SHORTENERS = {
    "bit.ly", "tinyurl.com", "t.co", "is.gd", "cutt.ly", "rb.gy",
    "shorturl.at", "rebrand.ly", "tiny.cc", "lnkd.in",
}


def _chat(update: Update):
    return update.effective_chat


def _msg(update: Update):
    return update.effective_message


async def _is_admin(bot, chat_id: int, user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id, user_id)
        return member.status in {"creator", "administrator"}
    except TelegramError:
        return False


async def _is_approved(chat_id: int, user_id: int) -> bool:
    approved = await get_group_setting(chat_id, "approved_users", []) or []
    return int(user_id) in {int(x) for x in approved}


async def _log_action(context, chat_id: int, text: str):
    log_chat = await get_group_setting(chat_id, "log_chat_id")
    if not log_chat:
        return
    try:
        await context.bot.send_message(
            chat_id=int(log_chat), text=f"🛡 <b>POPPY moderation log</b>\n{html.escape(text)}",
            parse_mode="HTML", disable_web_page_preview=True,
        )
    except TelegramError as exc:
        log.warning("Moderation log delivery failed | chat=%s | error=%s", chat_id, type(exc).__name__)


async def _increment_stat(chat_id: int, field: str, amount: int = 1):
    if field not in {"messages", "joins", "deleted"}:
        return
    try:
        await _stats.update_one({"chat_id": int(chat_id)}, {"$inc": {field: int(amount)}}, upsert=True)
    except Exception:
        log.exception("Group statistics update failed | field=%s", field)


def _extract_urls(message) -> list[str]:
    entities = list(message.entities or []) + list(message.caption_entities or [])
    text = message.text or message.caption or ""
    urls = []
    for entity in entities:
        if entity.type == "url":
            urls.append(text[entity.offset: entity.offset + entity.length])
        elif entity.type == "text_link" and entity.url:
            urls.append(entity.url)
    # Also catch bare URLs when Telegram entities are unavailable.
    urls.extend(re.findall(r"https?://[^\s<>]+", text, flags=re.I))
    return list(dict.fromkeys(urls))


def _is_suspicious_url(raw: str) -> bool:
    try:
        parsed = urlparse(raw if "://" in raw else "https://" + raw)
        host = (parsed.hostname or "").lower().rstrip(".")
        if not host:
            return False
        if host in SHORTENERS or host.startswith("xn--") or ".xn--" in host:
            return True
        try:
            ipaddress.ip_address(host)
            return True
        except ValueError:
            return False
    except Exception:
        return False


@admin_only
async def set_flood(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg:
        return
    if not context.args or context.args[0].lower() in {"off", "disable"}:
        await save_group_setting(chat.id, "anti_flood", {"enabled": False})
        return await msg.reply_text("✅ Anti-flood disabled.")
    try:
        count = int(context.args[0])
        seconds = int(context.args[1]) if len(context.args) > 1 else FLOOD_DEFAULT_SECONDS
        if not (3 <= count <= 30 and 3 <= seconds <= 60):
            raise ValueError
    except ValueError:
        return await msg.reply_text("Use `/setflood 6 8` (3–30 messages, 3–60 seconds) or `/setflood off`.")
    await save_group_setting(chat.id, "anti_flood", {"enabled": True, "count": count, "seconds": seconds})
    await msg.reply_text(f"✅ Anti-flood enabled: {count} messages per {seconds} seconds.")


@admin_only
async def set_antiscam(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg:
        return
    enabled = bool(context.args and context.args[0].lower() in {"on", "yes", "enable"})
    await save_group_setting(chat.id, "anti_scam", enabled)
    await msg.reply_text("✅ Anti-scam URL checks enabled." if enabled else "✅ Anti-scam URL checks disabled.")


@admin_only
async def set_antichannel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg:
        return
    enabled = bool(context.args and context.args[0].lower() in {"on", "yes", "enable"})
    await save_group_setting(chat.id, "anti_channel", enabled)
    await msg.reply_text("✅ Anti-channel enabled." if enabled else "✅ Anti-channel disabled.")


@admin_only
async def blocklist_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg:
        return
    args = context.args
    terms = await get_group_setting(chat.id, "blocklist", []) or []
    if not args:
        display = "\n".join(f"• {html.escape(x)}" for x in terms) or "No blocked terms configured."
        return await msg.reply_text(f"<b>Blocked terms</b>\n{display}", parse_mode="HTML")
    action = args[0].lower()
    if action in {"add", "remove", "del", "delete"} and len(args) >= 2:
        term = " ".join(args[1:]).strip().casefold()[:80]
        if not term:
            return await msg.reply_text("Provide a word or phrase.")
        if action == "add":
            if term not in terms:
                terms.append(term)
        else:
            terms = [x for x in terms if x.casefold() != term]
        await save_group_setting(chat.id, "blocklist", terms[:200])
        return await msg.reply_text("✅ Blocklist updated.")
    await msg.reply_text("Use `/blocklist`, `/blocklist add phrase`, or `/blocklist remove phrase`.")


@admin_only
async def set_block_action(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg:
        return
    action = context.args[0].lower() if context.args else ""
    if action not in {"delete", "warn", "mute", "kick", "ban"}:
        return await msg.reply_text("Use `/blockaction delete|warn|mute|kick|ban`. Choose actions carefully to avoid false-positive removals.")
    await save_group_setting(chat.id, "blocklist_action", action)
    await msg.reply_text(f"✅ Blocklist action set to {action}.")


@admin_only
async def filters_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg:
        return
    args = context.args
    items = await get_group_setting(chat.id, "custom_filters", {}) or {}
    if not args:
        names = sorted(items)
        return await msg.reply_text("Filters: " + (", ".join(names) if names else "none") + "\nUse `/filter trigger reply` or `/stop trigger`.")
    trigger = args[0].casefold()[:50]
    reply = " ".join(args[1:]).strip()[:1000]
    if not reply:
        return await msg.reply_text("Use `/filter trigger reply text`.")
    items[trigger] = reply
    await save_group_setting(chat.id, "custom_filters", items)
    await msg.reply_text(f"✅ Filter `{html.escape(trigger)}` saved.", parse_mode="HTML")


@admin_only
async def stop_filter(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg or not context.args:
        return await msg.reply_text("Use `/stop trigger`.")
    items = await get_group_setting(chat.id, "custom_filters", {}) or {}
    items.pop(context.args[0].casefold(), None)
    await save_group_setting(chat.id, "custom_filters", items)
    await msg.reply_text("✅ Filter removed.")


@admin_only
async def approvals(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg:
        return
    if not msg.reply_to_message or not msg.reply_to_message.from_user:
        return await msg.reply_text("Reply to a member and use `/approve` or `/unapprove`.")
    uid = int(msg.reply_to_message.from_user.id)
    values = await get_group_setting(chat.id, "approved_users", []) or []
    values = [int(x) for x in values]
    command = (msg.text or "").split()[0].split("@", 1)[0].lstrip("/").lower()
    if command == "approve":
        if uid not in values: values.append(uid)
    else:
        values = [x for x in values if x != uid]
    await save_group_setting(chat.id, "approved_users", values)
    await msg.reply_text("✅ Member approved." if command == "approve" else "✅ Approval removed.")


@admin_only
async def set_log_chat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg:
        return
    if not context.args:
        return await msg.reply_text("Use `/setlog CHAT_ID` (the bot must be able to post there).")
    try:
        target = int(context.args[0])
        await context.bot.send_message(target, "✅ POPPY ROSE moderation logs connected.")
    except (ValueError, TelegramError) as exc:
        return await msg.reply_text(f"❌ Could not connect the log destination: {type(exc).__name__}.")
    await save_group_setting(chat.id, "log_chat_id", target)
    await msg.reply_text("✅ Moderation log destination saved.")


@admin_only
async def unset_log_chat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if chat and msg:
        await save_group_setting(chat.id, "log_chat_id", None)
        await msg.reply_text("✅ Moderation logs disabled.")


async def report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = _msg(update); chat = _chat(update); user = update.effective_user
    if not msg or not chat or not user or not msg.reply_to_message:
        return await msg.reply_text("Reply to the message you want admins to review, then use `/report reason`.")
    if await _is_admin(context.bot, chat.id, user.id):
        return await msg.reply_text("Admins do not need to report messages.")
    reason = " ".join(context.args)[:300] or "No reason supplied"
    log_chat = await get_group_setting(chat.id, "log_chat_id")
    text = (f"🚩 <b>Member report</b>\nChat: <code>{chat.id}</code>\n"
            f"Reporter: <code>{user.id}</code>\nMessage: <code>{msg.reply_to_message.message_id}</code>\n"
            f"Reason: {html.escape(reason)}")
    destination = int(log_chat) if log_chat else chat.id
    try:
        await context.bot.send_message(destination, text, parse_mode="HTML")
        await msg.reply_text("✅ Report sent to the group moderators.")
    except TelegramError:
        await msg.reply_text("❌ I couldn't deliver the report. Please contact a group admin.")


@admin_only
async def group_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg:
        return
    doc = await _stats.find_one({"chat_id": int(chat.id)}) or {}
    await msg.reply_text(
        f"📊 <b>Group activity</b>\nMessages counted: <code>{int(doc.get('messages', 0))}</code>\n"
        f"Members joined: <code>{int(doc.get('joins', 0))}</code>\n"
        f"Messages removed: <code>{int(doc.get('deleted', 0))}</code>", parse_mode="HTML",
    )


@admin_only
async def captcha_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg:
        return
    enabled = bool(context.args and context.args[0].lower() in {"on", "yes", "enable"})
    await save_group_setting(chat.id, "captcha_enabled", enabled)
    await msg.reply_text("✅ Join verification enabled." if enabled else "✅ Join verification disabled.")


async def challenge_member(chat_id: int, user, context):
    if await _captchas.find_one({"chat_id": int(chat_id), "user_id": int(user.id)}):
        return
    a, b = random.randint(2, 9), random.randint(1, 9)
    correct = a + b
    # Use a larger, randomized choice set and a strict attempt limit. This is
    # a basic friction check against drive-by bots, not a high-assurance identity
    # check; admins can reset verification when a genuine member needs help.
    choices = [correct] + random.sample([n for n in range(1, 31) if n != correct], 7)
    random.shuffle(choices)
    await _captchas.update_one(
        {"chat_id": int(chat_id), "user_id": int(user.id)},
        {"$set": {"answer": int(correct), "attempts": 0, "created_at": datetime.now(timezone.utc)}},
        upsert=True,
    )
    buttons = [
        [InlineKeyboardButton(str(n), callback_data=f"poppycap:{chat_id}:{user.id}:{n}") for n in choices[i:i + 4]]
        for i in range(0, len(choices), 4)
    ]
    try:
        sent = await context.bot.send_message(
            chat_id, f"🧩 <a href=\"tg://user?id={user.id}\">{html.escape(user.full_name)}</a>, verify you're human: <b>{a} + {b} = ?</b>\nSolve this challenge before sending messages. Unverified messages will be removed.",
            parse_mode="HTML", reply_markup=InlineKeyboardMarkup(buttons),
        )
        await _captchas.update_one(
            {"chat_id": int(chat_id), "user_id": int(user.id)},
            {"$set": {"challenge_message_id": int(sent.message_id)}},
        )
    except TelegramError:
        await _captchas.delete_one({"chat_id": int(chat_id), "user_id": int(user.id)})


async def captcha_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query:
        return
    try:
        _, chat_s, user_s, answer_s = query.data.split(":", 3)
        chat_id, user_id, answer = int(chat_s), int(user_s), int(answer_s)
    except Exception:
        return await query.answer("Invalid verification.", show_alert=True)
    if query.from_user.id != user_id:
        return await query.answer("This verification belongs to another member.", show_alert=True)
    state = await _captchas.find_one({"chat_id": int(chat_id), "user_id": int(user_id)})
    if not state:
        return await query.answer("This verification is no longer active. Please ask an admin for help.", show_alert=True)
    challenge_message = query.message
    if (
        not challenge_message
        or challenge_message.chat.id != chat_id
        or not challenge_message.from_user
        or not challenge_message.from_user.is_bot
        or int(state.get("challenge_message_id", 0)) != int(challenge_message.message_id)
    ):
        return await query.answer("This is not the active POPPY verification message.", show_alert=True)
    if int(state.get("attempts", 0)) >= 2:
        return await query.answer("Verification attempts used. Ask an admin to reset verification.", show_alert=True)
    if answer != state["answer"]:
        await _captchas.update_one({"chat_id": int(chat_id), "user_id": int(user_id)}, {"$inc": {"attempts": 1}})
        return await query.answer("Incorrect answer. One attempt remains." if int(state.get("attempts", 0)) == 0 else "Incorrect answer. Ask an admin to reset verification.", show_alert=True)
    await _captchas.delete_one({"chat_id": int(chat_id), "user_id": int(user_id)})
    await query.answer("Verified!")
    try:
        await query.edit_message_text("✅ Member verified. Welcome!")
    except TelegramError:
        pass


async def on_new_member_protection(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update)
    if not chat or chat.type == "private":
        return
    message = _msg(update)
    members = message.new_chat_members if message and message.new_chat_members else []
    if update.chat_member:
        member = update.chat_member.new_chat_member
        if member.status in {"member", "restricted"} and update.chat_member.old_chat_member.status in {"left", "kicked"}:
            members = [member.user]
    if not members:
        return
    now = time.monotonic()
    seen = context.application.bot_data.setdefault("poppy_join_seen", {})
    recent_users = context.application.bot_data.setdefault("poppy_recent_join_users", {})
    window = _join_windows[chat.id]
    unique_members = []
    for user in members:
        event_key = f"{chat.id}:{user.id}"
        if now - seen.get(event_key, 0) < 5:
            continue
        seen[event_key] = now
        if len(seen) > 10000:
            seen.pop(next(iter(seen)))
        window.append(now)
        recent_users[event_key] = (now, user)
        unique_members.append(user)
    while window and now - window[0] > RAID_SECONDS:
        window.popleft()
    for user_key, (joined_at, _joined_user) in list(recent_users.items()):
        if now - joined_at > RAID_SECONDS:
            recent_users.pop(user_key, None)
    while len(recent_users) > 10000:
        recent_users.pop(next(iter(recent_users)))
    if not unique_members:
        return
    await _increment_stat(chat.id, "joins", len(unique_members))
    raid = len(window) >= RAID_COUNT and bool(await get_group_setting(chat.id, "anti_raid", False))
    if raid:
        await _log_action(context, chat.id, f"Possible join raid detected ({len(window)} joins in {RAID_SECONDS}s).")
        try:
            await context.bot.send_message(chat.id, "🚨 Possible join raid detected. New-member verification is being applied.")
        except TelegramError:
            pass
    captcha_enabled = bool(await get_group_setting(chat.id, "captcha_enabled", False))
    anti_bot_enabled = bool(await get_group_setting(chat.id, "anti_bot", False))
    if captcha_enabled or raid:
        group_prefix = f"{chat.id}:"
        candidates = (
            [member for key, (joined_at, member) in recent_users.items()
             if key.startswith(group_prefix) and now - joined_at <= RAID_SECONDS]
            if raid else unique_members
        )
        handled = set()
        for user in candidates:
            if user.id in handled:
                continue
            handled.add(user.id)
            if user.is_bot:
                await _log_action(context, chat.id, f"New bot account joined: {user.id}")
                continue
            if not await _is_approved(chat.id, user.id):
                await challenge_member(chat.id, user, context)
    elif anti_bot_enabled:
        for user in unique_members:
            if user.is_bot:
                await _log_action(context, chat.id, f"Bot account joined; review recommended: {user.id}")


async def protection_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = _msg(update); chat = _chat(update); user = update.effective_user
    if not msg or not chat or chat.type == "private":
        return

    if user and user.is_bot:
        if await get_group_setting(chat.id, "anti_bot", False) and not await _is_admin(context.bot, chat.id, user.id):
            try: await msg.delete(); await _increment_stat(chat.id, "deleted")
            except TelegramError: pass
            await _log_action(context, chat.id, f"Message from non-admin bot account removed: {user.id}")
        return
    if user:
        await _increment_stat(chat.id, "messages")

    # Captcha-pending members cannot send messages until the challenge is solved.
    if user:
        state = await _captchas.find_one({"chat_id": int(chat.id), "user_id": int(user.id)})
        if state:
            try: await msg.delete(); await _increment_stat(chat.id, "deleted")
            except TelegramError: pass
            return

    if await get_group_setting(chat.id, "anti_channel", False) and getattr(msg, "sender_chat", None):
        try: await msg.delete(); await _increment_stat(chat.id, "deleted")
        except TelegramError: pass
        await _log_action(context, chat.id, f"Channel-sent message removed in chat {chat.id}.")
        return

    if not user or await _is_admin(context.bot, chat.id, user.id) or await _is_approved(chat.id, user.id):
        # Even admins and approved members can be relayed, but only after the
        # relay-side lock check below confirms this content is not restricted.
        await _relay_message(update, context)
        return

    # Anti-flood
    flood = await get_group_setting(chat.id, "anti_flood", {}) or {}
    if flood.get("enabled"):
        key = (chat.id, user.id); now = time.monotonic(); q = _flood_windows[key]
        if len(_flood_windows) > 20000:
            _flood_windows.pop(next(iter(_flood_windows)))
        q.append(now)
        period = int(flood.get("seconds", FLOOD_DEFAULT_SECONDS)); maximum = int(flood.get("count", FLOOD_DEFAULT_COUNT))
        while q and now - q[0] > period: q.popleft()
        if len(q) > maximum:
            try: await msg.delete(); await _increment_stat(chat.id, "deleted")
            except TelegramError: pass
            try:
                await context.bot.restrict_chat_member(chat.id, user.id,
                    permissions=ChatPermissions(can_send_messages=False),
                    until_date=datetime.now(timezone.utc) + timedelta(seconds=FLOOD_MUTE_SECONDS))
                await _log_action(context, chat.id, f"Anti-flood: muted user {user.id} for {FLOOD_MUTE_SECONDS}s.")
            except TelegramError as exc:
                await _log_action(context, chat.id, f"Anti-flood triggered for {user.id}, but mute failed ({type(exc).__name__}).")
            q.clear()
            return

    # Word/phrase blocklist
    text = (msg.text or msg.caption or "").casefold()
    terms = await get_group_setting(chat.id, "blocklist", []) or []
    username = ("@" + user.username).casefold() if user.username else ""
    media = msg.document or msg.audio or msg.video or msg.animation
    filename = (getattr(media, "file_name", None) or "").casefold()
    custom_emoji_ids = {
        str(getattr(entity, "custom_emoji_id", ""))
        for entity in ((msg.entities or []) + (msg.caption_entities or []))
        if getattr(entity, "custom_emoji_id", None)
    }
    match = None
    for term in terms:
        normalized = str(term).casefold().strip()
        if not normalized:
            continue
        if normalized.startswith("file:") and filename and filename.endswith(normalized[5:]):
            match = term
        elif normalized.startswith("emoji:") and normalized[6:] in custom_emoji_ids:
            match = term
        elif normalized.startswith("@") and username == normalized:
            match = term
        elif normalized in text:
            match = term
        if match:
            break
    if match:
        try: await msg.delete(); await _increment_stat(chat.id, "deleted")
        except TelegramError: pass
        action = await get_group_setting(chat.id, "blocklist_action", "delete")
        if action == "warn":
            warning_count = await add_warning(chat.id, user.id, f"Blocked term: {match}")
            await _log_action(context, chat.id, f"Blocklist matched in message by user {user.id}; warning {warning_count}.")
            try: await msg.reply_text(f"⚠️ Your message contained a blocked term. Warning {warning_count}.")
            except TelegramError: pass
        elif action == "mute":
            try:
                await context.bot.restrict_chat_member(chat.id, user.id,
                    permissions=ChatPermissions(can_send_messages=False),
                    until_date=datetime.now(timezone.utc) + timedelta(minutes=10))
            except TelegramError as exc:
                await _log_action(context, chat.id, f"Blocklist mute failed for {user.id}: {type(exc).__name__}.")
            await _log_action(context, chat.id, f"Blocklist matched; user {user.id} muted for 10 minutes.")
        elif action in {"kick", "ban"}:
            try:
                await context.bot.ban_chat_member(chat.id, user.id)
                if action == "kick":
                    await context.bot.unban_chat_member(chat.id, user.id, only_if_banned=True)
                await _log_action(context, chat.id, f"Blocklist matched; user {user.id} was {action}ed.")
            except TelegramError as exc:
                await _log_action(context, chat.id, f"Blocklist {action} failed for {user.id}: {type(exc).__name__}.")
        else:
            await _log_action(context, chat.id, f"Blocklist matched; message by user {user.id} deleted.")
        return

    # Anti-scam checks deliberately use conservative indicators, not a claim of perfect scam detection.
    if await get_group_setting(chat.id, "anti_scam", False):
        urls = _extract_urls(msg)
        if any(_is_suspicious_url(url) for url in urls):
            try: await msg.delete(); await _increment_stat(chat.id, "deleted")
            except TelegramError: pass
            await _log_action(context, chat.id, f"Suspicious URL removed from user {user.id}.")
            return

    # Custom filters: exact phrase/word trigger, reply text is admin-authored.
    custom = await get_group_setting(chat.id, "custom_filters", {}) or {}
    for trigger, reply in custom.items():
        if trigger and re.search(r"(?<!\w)" + re.escape(trigger) + r"(?!\w)", text):
            try: await msg.reply_text(reply, disable_web_page_preview=True)
            except TelegramError: pass
            break

    # Relay only after automatic moderation has had a chance to reject content.
    await _relay_message(update, context)


async def service_message_filter(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = _msg(update); chat = _chat(update)
    if not msg or not chat or chat.type == "private":
        return
    # Restore a configured permanent pin when an admin replaces it.
    saved_pin = await get_group_setting(chat.id, "permapin_message_id")
    if saved_pin and msg.pinned_message and msg.pinned_message.message_id != int(saved_pin):
        try:
            await context.bot.pin_chat_message(chat.id, int(saved_pin), disable_notification=True)
            await _log_action(context, chat.id, f"Permapin restored: message {saved_pin}.")
        except TelegramError as exc:
            await _log_action(context, chat.id, f"Permapin restore failed: {type(exc).__name__}.")
    if await get_group_setting(chat.id, "anti_service", False):
        service = bool(msg.new_chat_members or msg.left_chat_member or msg.new_chat_title or msg.new_chat_photo or msg.delete_chat_photo or msg.pinned_message)
        if service:
            try: await msg.delete(); await _increment_stat(chat.id, "deleted")
            except TelegramError: pass


@admin_only
async def anti_service(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if chat and msg:
        enabled = bool(context.args and context.args[0].lower() in {"on", "yes", "enable"})
        await save_group_setting(chat.id, "anti_service", enabled)
        await msg.reply_text("✅ Service messages will be removed." if enabled else "✅ Service-message cleanup disabled.")


@admin_only
async def anti_raid_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if chat and msg:
        enabled = bool(context.args and context.args[0].lower() in {"on", "yes", "enable"})
        await save_group_setting(chat.id, "anti_raid", enabled)
        await msg.reply_text("✅ Anti-raid join monitoring enabled." if enabled else "✅ Anti-raid disabled.")


@admin_only
async def anti_bot_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if chat and msg:
        enabled = bool(context.args and context.args[0].lower() in {"on", "yes", "enable"})
        await save_group_setting(chat.id, "anti_bot", enabled)
        await msg.reply_text("✅ Non-admin bot messages will be removed." if enabled else "✅ Anti-bot message filtering disabled.")


@admin_only
async def relay_notice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg:
        return
    enabled = bool(context.args and context.args[0].lower() in {"on", "yes", "enable"})
    await _relay_notices.update_one({"chat_id": int(chat.id)}, {"$set": {"enabled": enabled, "updated_at": datetime.now(timezone.utc)}}, upsert=True)
    if enabled:
        await msg.reply_text("ℹ️ This group has enabled an authorized POPPY relay. Eligible group messages may be copied to a separately configured destination group by the group operator.")
    else:
        await msg.reply_text("✅ Group relay notice disabled. Active relays using this group will stop.")


def _matches_group_locks(msg, locks: dict) -> bool:
    """Keep locked content out of every configured relay destination."""
    if not locks:
        return False
    entities = (msg.entities or []) + (msg.caption_entities or [])
    return bool(
        locks.get("all")
        or (locks.get("forward") and msg.forward_origin)
        or (locks.get("sticker") and msg.sticker)
        or (locks.get("photo") and msg.photo)
        or (locks.get("video") and msg.video)
        or (locks.get("video_note") and msg.video_note)
        or (locks.get("document") and msg.document)
        or (locks.get("audio") and msg.audio)
        or (locks.get("voice") and msg.voice)
        or (locks.get("animation") and msg.animation)
        or (locks.get("contact") and msg.contact)
        or (locks.get("location") and (msg.location or msg.venue))
        or (locks.get("poll") and msg.poll)
        or (locks.get("channel") and msg.sender_chat)
        or (locks.get("url") and any(e.type in {"url", "text_link"} for e in entities))
        or (locks.get("emojis") and msg.text and re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", msg.text))
    )


async def _relay_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = _msg(update); chat = _chat(update)
    if not msg or not chat or msg.is_automatic_forward or msg.sender_chat:
        return
    if msg.text and msg.text.startswith("/"):
        return
    locks = await get_group_setting(chat.id, "locks", {}) or {}
    if _matches_group_locks(msg, locks):
        return
    try:
        source_notice = await _relay_notices.find_one({"chat_id": int(chat.id), "enabled": True})
        if not source_notice:
            return
        cursor = _relays.find({"source_chat": int(chat.id), "enabled": True})
        async for relay in cursor:
            destination = int(relay.get("destination_chat", 0))
            dest_notice = await _relay_notices.find_one({"chat_id": destination, "enabled": True})
            if not destination or not dest_notice:
                continue
            # Verify operator remains an admin in BOTH endpoints for each relay.
            operator_id = int(relay.get("user_id", 0))
            if not await _is_admin(context.bot, int(chat.id), operator_id) or not await _is_admin(context.bot, destination, operator_id):
                await _relays.update_one({"_id": relay["_id"]}, {"$set": {"enabled": False}})
                continue
            try:
                await context.bot.copy_message(chat_id=destination, from_chat_id=chat.id, message_id=msg.message_id)
            except TelegramError as exc:
                log.warning("Authorized relay copy failed | source=%s | destination=%s | error=%s", chat.id, destination, type(exc).__name__)
    except Exception:
        log.exception("Relay processing failed")


async def configure_relay(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = _msg(update); user = update.effective_user; chat = _chat(update)
    if not msg or not user or not chat or chat.type != "private":
        if msg: await msg.reply_text("Configure relay settings in a private chat with the bot.")
        return
    if not context.args:
        return await msg.reply_text("Use `/maingc -100...` or `/dumpgc -100...` in private chat. Both groups must run `/relaynotice on`.")
    try: target = int(context.args[0])
    except ValueError: return await msg.reply_text("Provide a numeric Telegram group ID.")
    command = msg.text.split()[0].split("@", 1)[0].lstrip("/").lower()
    field = "source_chat" if command == "maingc" else "destination_chat"
    if not await _is_admin(context.bot, target, user.id):
        return await msg.reply_text("❌ You must be a Telegram administrator in that group, and the bot must be a member.")
    await _relays.update_one({"user_id": int(user.id)}, {"$set": {field: target, "enabled": False, "updated_at": datetime.now(timezone.utc)}}, upsert=True)
    await msg.reply_text(f"✅ {('Main/source' if field == 'source_chat' else 'Dump/destination')} group saved. Enable `/relaynotice on` in BOTH groups, then use `/forwarder on` here.")


async def forwarder_control(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = _msg(update); user = update.effective_user; chat = _chat(update)
    if not msg or not user or not chat or chat.type != "private":
        if msg: await msg.reply_text("Use this command in a private chat with the bot.")
        return
    action = context.args[0].lower() if context.args else "status"
    relay = await _relays.find_one({"user_id": int(user.id)}) or {}
    if action == "status":
        return await msg.reply_text(f"Relay: {'ON' if relay.get('enabled') else 'OFF'}\nMain group: {relay.get('source_chat', 'not set')}\nDump group: {relay.get('destination_chat', 'not set')}")
    if action not in {"on", "off"}:
        return await msg.reply_text("Use `/forwarder on`, `/forwarder off`, or `/forwarder status`.")
    if action == "off":
        await _relays.update_one({"user_id": int(user.id)}, {"$set": {"enabled": False}}, upsert=True)
        return await msg.reply_text("✅ Relay disabled.")
    source = int(relay.get("source_chat", 0)); destination = int(relay.get("destination_chat", 0))
    if not source or not destination:
        return await msg.reply_text("Set both groups first with `/maingc` and `/dumpgc`.")
    for endpoint in (source, destination):
        if not await _is_admin(context.bot, endpoint, user.id):
            return await msg.reply_text("❌ You must remain an admin in both endpoint groups.")
        if not await _relay_notices.find_one({"chat_id": endpoint, "enabled": True}):
            return await msg.reply_text("❌ Both groups must have `/relaynotice on` enabled first.")
    await _relays.update_one({"user_id": int(user.id)}, {"$set": {"enabled": True, "updated_at": datetime.now(timezone.utc)}}, upsert=True)
    await msg.reply_text("✅ Authorized relay enabled. Messages will be copied only while both group notices remain enabled and you remain an admin in both groups.")


@admin_only
async def admincache(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg:
        return
    try:
        admins = await context.bot.get_chat_administrators(chat.id)
        await msg.reply_text(f"✅ Administrator cache refreshed from Telegram. Current admins: {len(admins)}.")
    except TelegramError as exc:
        await msg.reply_text(f"❌ Could not refresh administrator list: {type(exc).__name__}.")


@admin_only
async def reset_captcha(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = _msg(update); chat = _chat(update)
    if not msg or not chat or not msg.reply_to_message or not msg.reply_to_message.from_user:
        return await msg.reply_text("Reply to a member and use `/resetcaptcha`.")
    uid = msg.reply_to_message.from_user.id
    await _captchas.delete_one({"chat_id": int(chat.id), "user_id": int(uid)})
    await msg.reply_text("✅ Verification hold cleared for this member.")


@admin_only
async def new_federation(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg:
        return
    name = " ".join(context.args).strip()[:50] if context.args else ""
    if not name:
        return await msg.reply_text("Use `/newfed federation_name`.")
    result = await _federations.insert_one({
        "name": name, "creator_id": int(update.effective_user.id),
        "chats": [int(chat.id)], "bans": [], "created_at": datetime.now(timezone.utc),
    })
    await msg.reply_text(f"✅ Federation created. ID: <code>{result.inserted_id}</code>\nShare this ID with administrators of groups you want to join.", parse_mode="HTML")


@admin_only
async def join_federation(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg or not context.args:
        return await msg.reply_text("Use `/joinfed FEDERATION_ID`.")
    from bson import ObjectId
    try: fid = ObjectId(context.args[0])
    except Exception: return await msg.reply_text("Invalid federation ID.")
    result = await _federations.update_one({"_id": fid}, {"$addToSet": {"chats": int(chat.id)}})
    if not result.matched_count:
        return await msg.reply_text("Federation not found.")
    federation = await _federations.find_one({"_id": fid}) or {}
    applied = 0
    for ban_item in federation.get("bans", []):
        try: await context.bot.ban_chat_member(chat.id, int(ban_item["user_id"])); applied += 1
        except (TelegramError, KeyError, TypeError, ValueError): pass
    await msg.reply_text(f"✅ This group joined the federation. Existing shared bans applied: {applied}.")


@admin_only
async def leave_federation(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg or not context.args:
        return await msg.reply_text("Use `/leavefed FEDERATION_ID`.")
    from bson import ObjectId
    try: fid = ObjectId(context.args[0])
    except Exception: return await msg.reply_text("Invalid federation ID.")
    await _federations.update_one({"_id": fid}, {"$pull": {"chats": int(chat.id)}})
    await msg.reply_text("✅ This group left the federation.")


@admin_only
@admin_right_only("can_restrict_members")
async def federation_ban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg or not context.args:
        return await msg.reply_text("Use `/fedban FEDERATION_ID` while replying to a member, or supply their ID after the federation ID.")
    from bson import ObjectId
    try: fid = ObjectId(context.args[0])
    except Exception: return await msg.reply_text("Invalid federation ID.")
    uid = msg.reply_to_message.from_user.id if msg.reply_to_message and msg.reply_to_message.from_user else (int(context.args[1]) if len(context.args)>1 and context.args[1].isdigit() else 0)
    if uid <= 0: return await msg.reply_text("Target user not found.")
    fed = await _federations.find_one({"_id": fid, "chats": int(chat.id)})
    if not fed: return await msg.reply_text("This group has not joined that federation.")
    ban_item = {"user_id": uid, "by": int(update.effective_user.id), "at": datetime.now(timezone.utc)}
    await _federations.update_one({"_id": fid}, {"$pull": {"bans": {"user_id": uid}}})
    await _federations.update_one({"_id": fid}, {"$push": {"bans": ban_item}})
    succeeded = 0
    for target_chat in fed.get("chats", []):
        try: await context.bot.ban_chat_member(int(target_chat), uid); succeeded += 1
        except TelegramError: pass
    await msg.reply_text(f"✅ Federation ban recorded for <code>{uid}</code>. Applied in {succeeded}/{len(fed.get('chats', []))} groups where the bot has permission.", parse_mode="HTML")


@admin_only
@admin_right_only("can_restrict_members")
async def federation_unban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg or len(context.args) < 2:
        return await msg.reply_text("Use `/fedunban FEDERATION_ID USER_ID`.")
    from bson import ObjectId
    try: fid = ObjectId(context.args[0]); uid = int(context.args[1])
    except Exception: return await msg.reply_text("Invalid federation ID or user ID.")
    fed = await _federations.find_one({"_id": fid, "chats": int(chat.id)})
    if not fed: return await msg.reply_text("This group has not joined that federation.")
    await _federations.update_one({"_id": fid}, {"$pull": {"bans": {"user_id": uid}}})
    succeeded = 0
    for target_chat in fed.get("chats", []):
        try: await context.bot.unban_chat_member(int(target_chat), uid, only_if_banned=True); succeeded += 1
        except TelegramError: pass
    await msg.reply_text(f"✅ Federation unban applied in {succeeded}/{len(fed.get('chats', []))} groups.")


@admin_only
async def locktypes(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _msg(update).reply_text("Available lock types: all, url, forward, emojis, sticker, photo, video, document, audio, voice, animation, contact, location, poll, video_note, channel, service")


@admin_only
async def protection_preset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = _chat(update); msg = _msg(update)
    if not chat or not msg:
        return
    preset = context.args[0].lower() if context.args else "help"
    if preset == "balanced":
        await save_group_setting(chat.id, "anti_flood", {"enabled": True, "count": 6, "seconds": 8})
        await save_group_setting(chat.id, "anti_raid", True)
        await save_group_setting(chat.id, "captcha_enabled", True)
        await save_group_setting(chat.id, "anti_scam", True)
        await save_group_setting(chat.id, "anti_bot", False)
        await save_group_setting(chat.id, "anti_channel", False)
        await save_group_setting(chat.id, "anti_service", False)
        await save_group_setting(chat.id, "blocklist_action", "delete")
        bot_member = None
        try:
            bot_user = await context.bot.get_me()
            bot_member = await context.bot.get_chat_member(chat.id, bot_user.id)
        except TelegramError:
            pass
        permissions_ok = bool(bot_member and bot_member.status == "administrator" and bot_member.can_delete_messages and bot_member.can_restrict_members)
        status_note = "Bot permissions look sufficient." if permissions_ok else "Warning: promote the bot with Delete Messages and Restrict Members permissions or some protections cannot enforce actions."
        return await msg.reply_text("✅ Balanced protection enabled: anti-flood 6/8s, anti-raid monitoring, join CAPTCHA and conservative suspicious-link filtering. Bot/channel/service filters remain off to avoid disrupting legitimate integrations.\n\n" + status_note)
    if preset in {"off", "disable"}:
        for key, value in (("anti_flood", {"enabled": False}), ("anti_raid", False), ("captcha_enabled", False), ("anti_scam", False), ("anti_bot", False), ("anti_channel", False), ("anti_service", False)):
            await save_group_setting(chat.id, key, value)
        return await msg.reply_text("✅ Automatic protection modules disabled. Existing locks, blocklists, filters and federations are unchanged.")
    if preset == "strict":
        await save_group_setting(chat.id, "anti_flood", {"enabled": True, "count": 4, "seconds": 6})
        await save_group_setting(chat.id, "anti_raid", True)
        await save_group_setting(chat.id, "captcha_enabled", True)
        await save_group_setting(chat.id, "anti_scam", True)
        return await msg.reply_text("✅ Strict baseline enabled (4 messages / 6 seconds, anti-raid, CAPTCHA and URL heuristics). Review false positives before enabling additional locks.")
    await msg.reply_text("Use `/protection balanced`, `/protection strict`, or `/protection off`. New features start disabled until configured.")


protection_command_handlers = [
    CommandHandler("setflood", set_flood), CommandHandler("antiscam", set_antiscam),
    CommandHandler("antichannel", set_antichannel), CommandHandler("blocklist", blocklist_command),
    CommandHandler("blockaction", set_block_action), CommandHandler("filter", filters_command),
    CommandHandler("stop", stop_filter), CommandHandler("approve", approvals),
    CommandHandler("unapprove", approvals), CommandHandler("setlog", set_log_chat),
    CommandHandler("unsetlog", unset_log_chat), CommandHandler("report", report),
    CommandHandler("groupstats", group_stats), CommandHandler("captcha", captcha_toggle),
    CommandHandler("antiraid", anti_raid_toggle), CommandHandler("antiservice", anti_service),
    CommandHandler("antibot", anti_bot_toggle), CommandHandler("admincache", admincache),
    CommandHandler("resetcaptcha", reset_captcha), CommandHandler("newfed", new_federation),
    CommandHandler("joinfed", join_federation), CommandHandler("leavefed", leave_federation),
    CommandHandler("fedban", federation_ban), CommandHandler("fedunban", federation_unban),
    CommandHandler("relaynotice", relay_notice), CommandHandler("maingc", configure_relay),
    CommandHandler("dumpgc", configure_relay), CommandHandler("forwarder", forwarder_control),
    CommandHandler("locktypes", locktypes), CommandHandler("protection", protection_preset),
]
protection_message_handlers = [
    MessageHandler(filters.ALL & ~filters.StatusUpdate.ALL & ~filters.COMMAND, protection_message, block=False),
    MessageHandler(filters.StatusUpdate.ALL, service_message_filter, block=False),
]
protection_member_handlers = [
    ChatMemberHandler(on_new_member_protection, ChatMemberHandler.CHAT_MEMBER),
    MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, on_new_member_protection, block=False),
]
protection_callback_handlers = [
    CallbackQueryHandler(captcha_callback, pattern=r"^poppycap:"),
    CallbackQueryHandler(admin_verify_callback, pattern=r"^poppyadmin:"),
]
