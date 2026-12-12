from pathlib import Path
import ast

ROOT = Path(__file__).resolve().parents[1]

def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")

def test_protection_handlers_and_relay_gates_exist():
    src = read("src/modules/protection.py")
    for symbol in (
        "async def set_flood", "async def captcha_callback", "async def on_new_member_protection",
        "async def blocklist_command", "async def report", "async def new_federation",
        "async def configure_relay", "async def forwarder_control",
    ):
        assert symbol in src
    assert '"enabled": True' in src
    assert 'CommandHandler("relaynotice"' in src
    assert "source_notice" in src and "dest_notice" in src
    assert "_is_admin(context.bot" in src

def test_handlers_are_registered_in_separate_groups():
    src = read("src/__main__.py")
    assert "app.add_handlers(protection_command_handlers)" in src
    assert "group=GROUP_PROTECTION_MESSAGES" in src
    assert "group=GROUP_PROTECTION_MEMBERS" in src

def test_privileged_handlers_check_specific_telegram_rights():
    src = read("src/utils/decorators.py")
    assert "def admin_right_only(required_right: str)" in src
    assert "get_chat_member" in src and "getattr(member, required_right" in src
    management = read("src/modules/management.py")
    assert '@admin_right_only("can_promote_members")' in management
    assert 'rights_args = context.args[1:]' in management and 'requested = [arg.lower() for arg in rights_args] or ["delete"]' in management

def test_motor_dependency_removed_for_pymongo_async():
    requirements = read("requirements.txt")
    db = read("src/database/db_core.py")
    assert "motor" not in requirements.lower()
    assert "from pymongo import AsyncMongoClient" in db
    assert "await client.close()" in db


def test_captcha_callbacks_are_bound_to_real_challenge_message():
    src = read("src/modules/protection.py")
    assert '"challenge_message_id": int(sent.message_id)' in src
    assert 'challenge_message.chat.id != chat_id' in src
    assert 'challenge_message.from_user.is_bot' in src
    assert 'int(state.get("attempts", 0)) >= 2' in src


def test_relay_respects_content_locks_and_moderation_order():
    src = read("src/modules/protection.py")
    assert "def _matches_group_locks" in src
    assert "if _matches_group_locks(msg, locks):" in src
    assert "# Relay only after automatic moderation has had a chance to reject content." in src
    assert 'key.startswith(group_prefix)' in src


def test_help_command_uses_safe_html_and_escapes_dynamic_config():
    ui = read("src/modules/ui_menu.py")
    help_src = ui.split("async def help_cmd(", 1)[1].split("\ndef _grade", 1)[0]
    assert 'parse_mode="HTML"' in help_src
    assert 'html.escape(BOT_NAME)' in help_src
    assert 'html.escape(SUPPORT_USERNAME)' in help_src
    assert 'html.escape(GROUP_1)' in help_src
    assert 'html.escape(GROUP_2)' in help_src
    assert "GROUP_ID" in help_src and "USER_ID" in help_src
    assert "<b>Authorized Relay</b>" in help_src
