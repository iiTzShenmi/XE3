"""Only synthetic data. Check formatted messages and unformatted logging records."""
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
import pytest

from agent.features.e3 import handler
from agent.features.e3.reminder import worker
from agent.features.e3.services import client
from agent.platforms.discord import bot, command_helpers, components_v2


SECRET = "fixture-only private phrase"
COMMAND = f"e3 login sample-user {SECRET}"


def assert_safe(caplog, operation, error_type):
    records = [record for record in caplog.records if operation in record.getMessage()]
    assert records and error_type in records[-1].getMessage()
    assert SECRET not in caplog.text and "sample-user" not in caplog.text
    for record in records:
        assert record.exc_info is None
        assert SECRET not in repr(record.args)


def interaction():
    return SimpleNamespace(
        user=SimpleNamespace(id=123), message=Mock(), response=Mock(is_done=Mock(return_value=True)),
        followup=AsyncMock(), namespace=SimpleNamespace(course=SECRET),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", [True, False])
async def test_view_edit_does_not_log_command_or_discord_response(missing, caplog, monkeypatch):
    caplog.set_level(logging.INFO)
    error = (discord.NotFound(Mock(status=404, reason="missing"), SECRET)
             if missing else discord.DiscordException(SECRET))
    monkeypatch.setattr(bot, "handle_e3_command", Mock(return_value="reply"))
    monkeypatch.setattr(bot, "_edit_message_from_payload", AsyncMock(side_effect=error))
    send = AsyncMock()
    monkeypatch.setattr(bot, "_send_payload", send)
    await bot._run_command_from_view(interaction(), Mock(), 123, COMMAND)
    send.assert_awaited_once()
    operation = "discord_interaction_message_missing" if missing else "discord_interaction_command_edit_failed"
    assert_safe(caplog, operation, type(error).__name__)


@pytest.mark.asyncio
async def test_prefix_and_slash_command_errors_hide_wrapped_exception(caplog, monkeypatch):
    monkeypatch.setattr(bot, "discord_guild_id", lambda: None)
    monkeypatch.setattr(bot, "_send_text_chunks", AsyncMock())
    instance = bot._create_bot()
    error = ValueError(COMMAND)
    await instance.on_command_error(Mock(), bot.commands.CommandInvokeError(error))
    await instance.tree.on_error(interaction(), discord.app_commands.CommandInvokeError(Mock(), error))
    for operation in ("discord_prefix_command_failed", "discord_app_command_failed"):
        assert_safe(caplog, operation, "ValueError")


@pytest.mark.asyncio
async def test_discord_ui_callback_errors_do_not_log_modal_or_item(caplog):
    modal = bot.E3LoginModal(bot._view_callbacks(Mock()))
    modal.password._value = SECRET
    await modal.on_error(interaction(), ValueError(COMMAND))
    layout = components_v2.build_text_layout("demo")
    await layout.on_error(interaction(), ValueError(COMMAND), discord.ui.Button(label=SECRET))
    assert_safe(caplog, "E3LoginModal", "ValueError")
    assert_safe(caplog, "LayoutView", "ValueError")


@pytest.mark.asyncio
async def test_homework_autocomplete_hides_course_and_error(monkeypatch, caplog):
    monkeypatch.setattr(command_helpers, "list_assignment_targets", Mock(side_effect=ValueError(COMMAND)))
    result = await command_helpers.autocomplete_course_homework(
        interaction(), "", user_key_builder=bot._platform_user_key, logger=bot.logger,
    )
    assert result == []
    assert_safe(caplog, "discord_homework_autocomplete_failed", "ValueError")


@pytest.mark.parametrize("portal", [False, True])
def test_failed_login_does_not_persist_exception_message(monkeypatch, caplog, portal):
    save = Mock()
    monkeypatch.setattr(handler, "upsert_e3_account", save)
    monkeypatch.setattr(handler, "encrypt_secret", lambda _: "encrypted-fixture")
    monkeypatch.setattr(handler.headless_portal, "sign_in", Mock(side_effect=ValueError(COMMAND)))
    monkeypatch.setattr(handler, "login_and_sync", Mock(side_effect=ValueError(COMMAND)))
    reply = handler._link_account(1, "discord:123", "sample-user", SECRET, bot.logger, portal=portal)
    assert SECRET not in reply
    if portal:
        save.assert_not_called()
    else:
        assert SECRET not in save.call_args.kwargs["error"]
    assert_safe(caplog, "discord_portal_login_failed" if portal else "e3_login_failed", "ValueError")


def test_relogin_keeps_retry_classification_without_sensitive_text(monkeypatch, caplog):
    monkeypatch.setattr(handler, "_require_line_user", lambda _: (1, None))
    monkeypatch.setattr(handler, "get_e3_account_by_user_id", lambda _: {
        "encrypted_password": "fixture", "e3_account": "sample-user",
    })
    monkeypatch.setattr(handler, "decrypt_secret", lambda _: SECRET)
    monkeypatch.setattr(handler, "login_and_sync", Mock(side_effect=RuntimeError("read timed out " + COMMAND)))
    update = Mock()
    monkeypatch.setattr(handler, "update_login_state", update)
    handler._relogin(bot.logger, "discord:123")
    _, status, detail = update.call_args.args
    assert status == "error" and SECRET not in detail
    assert worker._login_status_allows_cached_reminders({"login_status": status, "last_error": detail})
    assert_safe(caplog, "e3_relogin_failed", "RuntimeError")


def test_failed_sync_status_omits_raw_exception(tmp_path, monkeypatch):
    monkeypatch.setattr(client, "get_runtime_root", lambda: tmp_path)
    monkeypatch.setattr(client.scraper_get_user_data, "get_user_data", Mock(side_effect=ValueError(COMMAND)))
    with pytest.raises(ValueError):
        client.login_and_sync("sample-user", SECRET, "discord_123")
    status = client.read_sync_status(tmp_path / "discord_123")
    assert status["state"] == "failed" and status["error"] == "ValueError"


@pytest.mark.parametrize("failure", [ValueError, TimeoutError])
def test_periodic_sync_failure_preserves_retry_behavior(failure, monkeypatch, caplog):
    monkeypatch.setattr(worker, "get_e3_account_by_user_id", lambda _: {
        "encrypted_password": "fixture", "e3_account": "sample-user",
    })
    monkeypatch.setattr(worker, "has_cached_e3_events", lambda _: False)
    monkeypatch.setattr(worker, "decrypt_secret", lambda _: SECRET)
    monkeypatch.setattr(worker, "login_and_sync", Mock(side_effect=failure(COMMAND)))
    update = Mock()
    monkeypatch.setattr(worker, "update_login_state", update)
    row = {"user_id": 1, "line_user_id": "discord:123"}
    assert worker.sync_user_snapshot(row, bot.logger) == ([], False)
    if failure is TimeoutError:
        update.assert_not_called()
    else:
        update.assert_called_once_with(1, "error", "ValueError")
    assert_safe(caplog, "e3_periodic_sync_failed", failure.__name__)


@pytest.mark.asyncio
async def test_attachment_failure_keeps_tracking_id_without_filename(monkeypatch, caplog):
    monkeypatch.setattr(bot, "discord_guild_id", lambda: None)
    monkeypatch.setattr(bot, "_is_e3_upload_user", AsyncMock(return_value=True))
    monkeypatch.setattr(bot, "_remember_interaction_target", AsyncMock())
    monkeypatch.setattr(bot, "uuid4", lambda: SimpleNamespace(hex="aabbccddeeff"))
    upload = bot._create_bot().tree.get_command("e3").get_command("upload")
    request = interaction()
    request.response.defer = AsyncMock()
    file = SimpleNamespace(filename=SECRET + ".pdf", size=12, read=AsyncMock(side_effect=discord.DiscordException(COMMAND)))
    await upload.callback(request, SECRET, SECRET, file)
    assert_safe(caplog, "discord_e3_upload_attachment_read_failed", "DiscordException")
    assert "operation_id=aabbccddeeff" in caplog.text
    assert request.followup.send.await_args.kwargs["ephemeral"] is True
