"""Group rules and notes, including saved source-message copies."""
from telegram.error import TelegramError
from telegram.ext import CommandHandler
from src.utils.decorators import admin_only
from src.database.db_core import save_group_setting, get_group_setting

@admin_only
async def set_rules(update, context):
    if not context.args: return await update.effective_message.reply_text("Use `/setrules your rules here`")
    await save_group_setting(update.effective_chat.id, "rules", " ".join(context.args)[:4000])
    await update.effective_message.reply_text("📜 Rules saved.")

async def rules(update, context):
    text=await get_group_setting(update.effective_chat.id,"rules")
    await update.effective_message.reply_text(f"📜 <b>Group Rules</b>\n\n{text}" if text else "📜 No rules set yet.", parse_mode="HTML")

@admin_only
async def set_note(update, context):
    message = update.effective_message
    if not context.args: return await message.reply_text("Use `/save note_name text` or reply to a media/message with `/save note_name`.")
    name=context.args[0].lower()[:50]
    notes=await get_group_setting(update.effective_chat.id,"notes",{}) or {}
    if message.reply_to_message and len(context.args)==1:
        notes[name]={"source_chat_id": int(update.effective_chat.id), "source_message_id": int(message.reply_to_message.message_id)}
    elif len(context.args)>=2:
        notes[name]=" ".join(context.args[1:])[:4000]
    else:
        return await message.reply_text("Add note text or reply to a message to save it.")
    await save_group_setting(update.effective_chat.id,"notes",notes)
    await message.reply_text(f"📝 Saved note `{name}`",parse_mode="Markdown")

async def _send_note(update, context, private=False):
    message=update.effective_message
    if not context.args: return await message.reply_text("Use `/get note_name`.")
    notes=await get_group_setting(update.effective_chat.id,"notes",{}) or {}
    value=notes.get(context.args[0].lower())
    if not value: return await message.reply_text("❌ Note not found.")
    if isinstance(value, dict) and value.get("source_chat_id") and value.get("source_message_id"):
        destination = update.effective_user.id if private else update.effective_chat.id
        try:
            await context.bot.copy_message(chat_id=destination, from_chat_id=int(value["source_chat_id"]), message_id=int(value["source_message_id"]))
        except TelegramError as exc:
            await message.reply_text(f"❌ Saved message could not be copied: {type(exc).__name__}.")
        return
    if private:
        try: await context.bot.send_message(update.effective_user.id, str(value))
        except TelegramError: return await message.reply_text("❌ Start a private chat with the bot first, then try again.")
    else:
        await message.reply_text(str(value), disable_web_page_preview=True)

async def get_note(update, context):
    await _send_note(update, context, False)

async def get_private_note(update, context):
    await _send_note(update, context, True)

@admin_only
async def del_note(update, context):
    if not context.args: return await update.effective_message.reply_text("Use `/delnote note_name`.")
    notes=await get_group_setting(update.effective_chat.id,"notes",{}) or {}
    notes.pop(context.args[0].lower(),None)
    await save_group_setting(update.effective_chat.id,"notes",notes)
    await update.effective_message.reply_text("🗑 Note deleted.")

note_handlers=[
    CommandHandler("setrules",set_rules),CommandHandler("rules",rules),
    CommandHandler("save",set_note),CommandHandler("get",get_note),
    CommandHandler("getprivate",get_private_note),CommandHandler("delnote",del_note)
]
