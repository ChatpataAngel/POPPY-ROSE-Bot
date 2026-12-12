"""POPPY ROSE - permission and access control.

Handles normal administrators, group creators, anonymous administrators,
and multiple global bot owners.
"""

from functools import wraps
import logging
import html
import secrets
import time
from types import SimpleNamespace

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from telegram import Update
from telegram.error import TelegramError
from telegram.ext import ContextTypes

from src.database.db_core import get_owner_ids, is_owner
from src.utils.localization import t

log = logging.getLogger("poppy_rose.permissions")

# Telegram's special anonymous-admin identity.
GROUP_ANONYMOUS_BOT_ID = 1087968824


async def is_global_owner(user_id: int) -> bool:
    try:
        return await is_owner(int(user_id))
    except (TypeError, ValueError):
        return False
    except Exception:
        log.exception("Global owner check failed | user=%s", user_id)
        return False


async def get_telegram_status(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    """Return the real user's Telegram member status when available."""
    user = update.effective_user
    chat = update.effective_chat

    if not user or not chat:
        return None

    # Telegram represents an anonymous administrator as the special
    # GroupAnonymousBot account. Do NOT ask Telegram whether that special
    # account is a member; it is not the actual administrator.
    if is_anonymous_admin(update):
        return "administrator"

    try:
        member = await context.bot.get_chat_member(
            chat_id=chat.id,
            user_id=user.id,
        )

        log.info(
            "TELEGRAM PERMISSION CHECK | user=%s | chat=%s | status=%s",
            user.id,
            chat.id,
            member.status,
        )
        return member.status

    except TelegramError as exc:
        log.warning(
            "TELEGRAM PERMISSION ERROR | user=%s | chat=%s | error=%s",
            user.id,
            chat.id,
            exc,
        )
        return None
    except Exception:
        log.exception(
            "Unexpected permission error | user=%s | chat=%s",
            user.id,
            chat.id,
        )
        return None


def is_anonymous_admin(update: Update) -> bool:
    """Detect Telegram's anonymous administrator message format.

    When an admin uses 'Remain Anonymous', Telegram sends the message as the
    group itself and exposes GroupAnonymousBot as `from_user`. The actual
    account ID is intentionally unavailable to bots.
    """
    message = update.effective_message
    chat = update.effective_chat
    user = update.effective_user

    if not message or not chat or not user:
        return False

    sender_chat = getattr(message, "sender_chat", None)

    if user.id != GROUP_ANONYMOUS_BOT_ID:
        return False

    if not sender_chat or sender_chat.id != chat.id:
        return False

    return chat.type in {"group", "supergroup"}


async def is_group_admin(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> bool:
    user = update.effective_user
    chat = update.effective_chat

    if not user or not chat:
        return False

    # A normal global owner has admin access everywhere.
    if await is_global_owner(user.id):
        log.info("GLOBAL OWNER ACCESS GRANTED | user=%s", user.id)
        return True

    if chat.type == "private":
        # Group-admin commands have nothing to act on in a private chat.
        # The global owner was already accepted above, so deny everyone
        # else here instead of granting *all* private users admin access.
        return False

    # Anonymous administrators cannot be resolved to their personal ID.
    # However, a message sent as the current group is an anonymous-admin
    # message and should be treated as a group-admin command.
    if is_anonymous_admin(update):
        log.info(
            "ANONYMOUS ADMIN ACCESS GRANTED | chat=%s | user=%s",
            chat.id,
            user.id,
        )
        return True

    status = await get_telegram_status(update, context)

    if status in {"creator", "administrator"}:
        log.info(
            "GROUP ADMIN ACCESS GRANTED | user=%s | chat=%s | status=%s",
            user.id,
            chat.id,
            status,
        )
        return True

    log.warning(
        "GROUP ADMIN ACCESS DENIED | user=%s | chat=%s | status=%s",
        user.id,
        chat.id,
        status,
    )
    return False


def owner_only(func):
    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user

        # Anonymous admins cannot be identified as global owners. Do not
        # accidentally treat GroupAnonymousBot as an owner.
        if user and not is_anonymous_admin(update):
            if await is_global_owner(user.id):
                return await func(update, context)

        if update.effective_message:
            try:
                user_id = user.id if user else 0
                message = await t(user_id, "owner_only")
            except Exception:
                message = "👑 POPPY owner access required."

            await update.effective_message.reply_text(message)

    return wrapper


def admin_only(func):
    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_user or not update.effective_chat:
            return

        if await is_group_admin(update, context):
            return await func(update, context)

        if update.effective_message:
            status = await get_telegram_status(update, context)
            await update.effective_message.reply_text(
                "🚫 *Admin access required.*\n\n"
                f"🆔 Your ID: `{update.effective_user.id}`\n"
                f"💬 Chat ID: `{update.effective_chat.id}`\n"
                f"📌 Telegram status: `{status or 'unknown'}`",
                parse_mode="Markdown",
            )

    return wrapper


_ADMIN_VERIFY_TTL = 180
_ADMIN_RIGHT_LABELS = {
    "can_promote_members": "Add New Admins",
    "can_restrict_members": "Ban / Restrict Members",
    "can_delete_messages": "Delete Messages",
    "can_pin_messages": "Pin Messages",
    "can_invite_users": "Invite Users",
    "can_change_info": "Change Group Info",
    "can_manage_chat": "Manage Group",
    "can_manage_video_chats": "Manage Video Chats",
}


def _pending_admin_checks(context):
    return context.bot_data.setdefault("poppy_pending_admin_checks", {})


async def admin_verify_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Verify the real person who pressed the button for an anonymous-admin command.

    Telegram hides the identity of anonymous administrators in their command
    message. The callback click supplies a real user ID; we re-fetch that
    user's current Telegram membership and required right before running the
    original command as that verified user.
    """
    query = update.callback_query
    if not query or not query.data or not query.data.startswith("poppyadmin:"):
        return
    token = query.data.split(":", 1)[1]
    pending = _pending_admin_checks(context).get(token)
    if not pending:
        await query.answer("This verification has expired. Send the command again.", show_alert=True)
        return
    clicked_message = query.message
    if (
        not clicked_message
        or clicked_message.chat_id != pending.get("prompt_chat_id")
        or clicked_message.message_id != pending.get("prompt_message_id")
    ):
        await query.answer("This button is not attached to the active verification request.", show_alert=True)
        return
    if time.monotonic() - pending["created_at"] > _ADMIN_VERIFY_TTL:
        _pending_admin_checks(context).pop(token, None)
        await query.answer("This verification has expired. Send the command again.", show_alert=True)
        return

    chat_id = int(pending["chat_id"])
    clicker = query.from_user
    try:
        member = await context.bot.get_chat_member(chat_id, clicker.id)
    except TelegramError as exc:
        log.warning("Anonymous admin verification lookup failed | chat=%s | user=%s | error=%s", chat_id, clicker.id, type(exc).__name__)
        return await query.answer("Could not verify you. Ensure POPPY is an administrator in this group.", show_alert=True)

    required_right = pending["required_right"]
    is_creator = member.status == "creator"
    is_admin = member.status == "administrator"
    permitted = is_creator or (is_admin and bool(getattr(member, required_right, False)))
    if not (is_creator or is_admin):
        return await query.answer("You are not a group administrator. Only a current admin can verify this request.", show_alert=True)
    if not permitted:
        label = _ADMIN_RIGHT_LABELS.get(required_right, required_right)
        return await query.answer(f"Missing permission: {label}.", show_alert=True)

    _pending_admin_checks(context).pop(token, None)
    await query.answer("Admin verified. Running command…")
    original_message = pending["message"]
    chat = pending["chat"]
    handler = pending["handler"]
    args = list(pending["args"])
    label = _ADMIN_RIGHT_LABELS.get(required_right, required_right)
    try:
        await query.edit_message_text(
            f"✅ Verified {clicker.full_name} as a group administrator. Permission confirmed: {label}. Executing the requested command…"
        )
        # Run the protected command using the actual clicker's identity while
        # preserving the original command message/reply target and arguments.
        verified_update = SimpleNamespace(
            effective_user=clicker,
            effective_chat=chat,
            effective_message=original_message,
        )
        verified_context = SimpleNamespace(
            bot=context.bot,
            args=args,
            bot_data=context.bot_data,
            user_data=context.user_data,
            chat_data=context.chat_data,
            application=context.application,
            job_queue=context.job_queue,
        )
        await handler(verified_update, verified_context)
    except Exception:
        log.exception("Verified anonymous-admin command failed | chat=%s | user=%s", chat_id, clicker.id)
        try:
            await context.bot.send_message(chat_id, "❌ Verification succeeded, but the command could not be completed. Check the bot logs.")
        except TelegramError:
            pass


def admin_right_only(required_right: str):
    """Require a current Telegram admin with the permission for this action.

    Anonymous-admin messages use a Rose-style one-time verification button:
    the real person who clicks is looked up with getChatMember, and the
    original command is run only if that person currently has the required
    right. The button itself never grants or caches privileges.
    """
    allowed = set(_ADMIN_RIGHT_LABELS)
    if required_right not in allowed:
        raise ValueError(f"Unsupported administrator right: {required_right}")

    def decorator(func):
        @wraps(func)
        async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
            user = update.effective_user
            chat = update.effective_chat
            message = update.effective_message
            if not user or not chat or chat.type == "private":
                if message:
                    await message.reply_text("🚫 This command requires a group administrator.")
                return

            if is_anonymous_admin(update):
                token = secrets.token_urlsafe(9)
                pending_checks = _pending_admin_checks(context)
                now = time.monotonic()
                for old_token, old_check in list(pending_checks.items()):
                    if now - old_check.get("created_at", 0) > _ADMIN_VERIFY_TTL:
                        pending_checks.pop(old_token, None)
                command = (message.text or message.caption or "the requested command").splitlines()[0][:180]
                pending_checks[token] = {
                    "created_at": time.monotonic(),
                    "chat_id": int(chat.id),
                    "chat": chat,
                    "message": message,
                    "handler": func,
                    "args": list(context.args or []),
                    "required_right": required_right,
                }
                keyboard = InlineKeyboardMarkup([[
                    InlineKeyboardButton("🔎 Verify admin & run", callback_data=f"poppyadmin:{token}")
                ]])
                sent = await message.reply_text(
                    "🛡 <b>Administrator verification required</b>\n\n"
                    "Telegram hides the account behind this anonymous admin message. "
                    "A group administrator must press the button below. POPPY will "
                    "check that person's current status and required permission, "
                    "then run this command only if the check succeeds.\n\n"
                    f"<code>{html.escape(command)}</code>\n"
                    f"Required permission: <b>{_ADMIN_RIGHT_LABELS[required_right]}</b>",
                    parse_mode="HTML",
                    reply_markup=keyboard,
                )
                pending_checks[token]["prompt_chat_id"] = int(sent.chat_id)
                pending_checks[token]["prompt_message_id"] = int(sent.message_id)
                return

            try:
                member = await context.bot.get_chat_member(chat.id, user.id)
                permitted = member.status == "creator" or (
                    member.status == "administrator" and bool(getattr(member, required_right, False))
                )
            except TelegramError as exc:
                log.warning("Telegram admin-right lookup failed | user=%s | chat=%s | error=%s", user.id, chat.id, type(exc).__name__)
                permitted = False
            if not permitted:
                label = _ADMIN_RIGHT_LABELS[required_right]
                await message.reply_text(
                    f"🚫 <b>Permission required: {label}</b>\n\n"
                    "Your current Telegram administrator rights do not allow this action. "
                    "Ask the group owner to grant the permission, then retry. "
                    "Use /admincache after changing admin rights if the result looks outdated.",
                    parse_mode="HTML",
                )
                return
            return await func(update, context)
        return wrapper
    return decorator

