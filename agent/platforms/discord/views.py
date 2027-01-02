from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import discord

from .interaction_errors import InteractionErrorHandler

from agent.features.e3.reminder.payloads import COUNTDOWN_HOUR_OPTIONS, DEFAULT_COUNTDOWN_HOURS, NOTIFICATION_TYPE_LABELS

MAX_SELECT_OPTIONS = 25

ScheduleCommandFn = Callable[[list[str]], str]
RunCommandFn = Callable[[discord.Interaction, int, str], Awaitable[None]]
RunUriActionFn = Callable[[discord.Interaction, int, dict[str, str], str, str], Awaitable[None]]
RunTestReminderFn = Callable[[discord.Interaction, int], Awaitable[None]]
RunLoginModalFn = Callable[[discord.Interaction, str, str], Awaitable[None]]


@dataclass(frozen=True)
class DiscordViewCallbacks:
    run_command: RunCommandFn
    run_uri_action: RunUriActionFn
    run_test_reminder: RunTestReminderFn
    run_login_modal: RunLoginModalFn
    schedule_command_for_slots: ScheduleCommandFn


class ReminderToggleButton(discord.ui.Button):
    def __init__(self, callbacks: DiscordViewCallbacks, user_id: int, enabled: bool):
        self.callbacks = callbacks
        self.user_id = user_id
        command_text = "e3 remind off" if enabled else "e3 remind on"
        label = "關閉提醒" if enabled else "開啟提醒"
        style = discord.ButtonStyle.danger if enabled else discord.ButtonStyle.success
        super().__init__(label=label, style=style)
        self.command_text = command_text

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("這個提醒開關不是你的操作介面。")
            return
        await self.callbacks.run_command(interaction, self.user_id, self.command_text)


class ReminderTestButton(discord.ui.Button):
    def __init__(self, callbacks: DiscordViewCallbacks, user_id: int):
        self.callbacks = callbacks
        self.user_id = user_id
        super().__init__(label="測試提醒", style=discord.ButtonStyle.secondary)

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("這個測試按鈕不是你的操作介面。")
            return
        await self.callbacks.run_test_reminder(interaction, self.user_id)


class ReminderScheduleSelect(discord.ui.Select):
    _SCHEDULE_PRESETS: list[tuple[str, str, list[str]]] = [
        ("09:00 + 21:00", "早晚各提醒一次", ["09:00", "21:00"]),
        ("僅 09:00", "只接收早安摘要", ["09:00"]),
        ("僅 21:00", "只接收晚間整理", ["21:00"]),
    ]

    def __init__(self, callbacks: DiscordViewCallbacks, user_id: int, schedule: list[str]):
        self.callbacks = callbacks
        self.user_id = user_id
        normalized = list(schedule or [])
        options = []
        for label, description, slots in self._SCHEDULE_PRESETS:
            options.append(
                discord.SelectOption(
                    label=label,
                    description=description,
                    value="|".join(slots),
                    default=normalized == slots,
                )
            )
        super().__init__(placeholder="調整提醒時段", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("這個提醒設定不是你的操作介面。")
            return
        slots = [slot for slot in str(self.values[0]).split("|") if slot]
        await self.callbacks.run_command(
            interaction,
            self.user_id,
            self.callbacks.schedule_command_for_slots(slots),
        )


def countdown_command_for_hours(hours: list[int]) -> str:
    if not hours:
        return "e3 remind before off"
    return "e3 remind before " + ",".join(f"{value}h" for value in sorted(set(hours), reverse=True))


class ReminderCountdownSelect(discord.ui.Select):
    def __init__(self, callbacks: DiscordViewCallbacks, user_id: int, countdown_hours: list[int] | None):
        self.callbacks = callbacks
        self.user_id = user_id
        selected = set(DEFAULT_COUNTDOWN_HOURS if countdown_hours is None else countdown_hours)
        options = [
            discord.SelectOption(
                label=f"截止前 {hours} 小時",
                value=str(hours),
                default=hours in selected,
            )
            for hours in COUNTDOWN_HOUR_OPTIONS
        ]
        super().__init__(
            placeholder="勾選截止倒數提醒（全部取消＝關閉）",
            min_values=0,
            max_values=len(options),
            options=options,
        )

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("這個提醒設定不是你的操作介面。")
            return
        hours = [int(value) for value in self.values]
        await self.callbacks.run_command(interaction, self.user_id, countdown_command_for_hours(hours))


def notify_command_for_types(enabled_types: list[str]) -> str:
    if not enabled_types:
        return "e3 remind type none"
    ordered = [key for key in NOTIFICATION_TYPE_LABELS if key in enabled_types]
    if len(ordered) == len(NOTIFICATION_TYPE_LABELS):
        return "e3 remind type all"
    return "e3 remind type " + ",".join(ordered)


class ReminderNotifySelect(discord.ui.Select):
    def __init__(self, callbacks: DiscordViewCallbacks, user_id: int, enabled_types: list[str] | None):
        self.callbacks = callbacks
        self.user_id = user_id
        selected = set(NOTIFICATION_TYPE_LABELS if enabled_types is None else enabled_types)
        options = [
            discord.SelectOption(label=label, value=key, default=key in selected)
            for key, label in NOTIFICATION_TYPE_LABELS.items()
        ]
        super().__init__(
            placeholder="勾選要接收的通知類型（全部取消＝都不接收）",
            min_values=0,
            max_values=len(options),
            options=options,
        )

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("這個提醒設定不是你的操作介面。")
            return
        await self.callbacks.run_command(interaction, self.user_id, notify_command_for_types(list(self.values)))


class ReminderToggleView(InteractionErrorHandler, discord.ui.View):
    def __init__(
        self,
        callbacks: DiscordViewCallbacks,
        user_id: int,
        enabled: bool,
        schedule: list[str] | None = None,
        countdown_hours: list[int] | None = None,
        notify_types: list[str] | None = None,
        timeout: float = 600,
    ):
        super().__init__(timeout=timeout)
        self.add_item(ReminderToggleButton(callbacks, user_id, enabled))
        self.add_item(ReminderTestButton(callbacks, user_id))
        self.add_item(ReminderScheduleSelect(callbacks, user_id, schedule or ["09:00", "21:00"]))
        self.add_item(ReminderCountdownSelect(callbacks, user_id, countdown_hours))
        self.add_item(ReminderNotifySelect(callbacks, user_id, notify_types))


class MessageCommandButton(discord.ui.Button):
    def __init__(
        self,
        callbacks: DiscordViewCallbacks,
        user_id: int,
        label: str,
        command_text: str,
        *,
        style: discord.ButtonStyle = discord.ButtonStyle.primary,
    ):
        super().__init__(label=label, style=style)
        self.callbacks = callbacks
        self.user_id = user_id
        self.command_text = command_text

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("這個按鈕不是你的操作介面。")
            return
        await self.callbacks.run_command(interaction, self.user_id, self.command_text)


class UriActionButton(discord.ui.Button):
    def __init__(
        self,
        callbacks: DiscordViewCallbacks,
        user_id: int,
        action: dict[str, str],
        description: str,
        label: str,
    ):
        super().__init__(label=label[:80], style=discord.ButtonStyle.secondary)
        self.callbacks = callbacks
        self.user_id = user_id
        self.action = action
        self.description = description
        self.selected_label = label

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("這個檔案按鈕不是你的操作介面。", ephemeral=True)
            return
        await self.callbacks.run_uri_action(
            interaction,
            self.user_id,
            self.action,
            self.description,
            self.selected_label,
        )


class CommandButtonView(InteractionErrorHandler, discord.ui.View):
    def __init__(self, callbacks: DiscordViewCallbacks, user_id: int, actions: list[dict[str, str]], timeout: float = 600):
        super().__init__(timeout=timeout)
        for action in actions[:5]:
            kind = action.get("kind")
            label = action.get("label") or "開啟"
            if kind == "uri":
                self.add_item(discord.ui.Button(label=label[:80], url=action.get("value") or "https://discord.com"))
            elif kind == "message":
                self.add_item(MessageCommandButton(callbacks, user_id, label[:80], action.get("value") or ""))


class CommandSelect(discord.ui.Select):
    def __init__(
        self,
        callbacks: DiscordViewCallbacks,
        user_id: int,
        entries: list[tuple[str, str, dict[str, str]]],
        *,
        placeholder: str = "選擇一個項目",
    ):
        self.entries = entries[:MAX_SELECT_OPTIONS]
        self.callbacks = callbacks
        self.user_id = user_id
        options = []
        for idx, (label, desc, action) in enumerate(self.entries):
            emoji = _select_option_emoji(action)
            clean_label = str(label or "項目").strip()
            if emoji and clean_label.startswith(emoji):
                clean_label = clean_label[len(emoji) :].strip(" ｜")
            options.append(
                discord.SelectOption(
                    label=clean_label[:100],
                    description=(desc[:100] if desc else None),
                    emoji=emoji,
                    value=str(idx),
                )
            )
        super().__init__(placeholder=placeholder[:150], min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message("這個下拉選單不是你的操作介面。")
            return
        selected_label, desc, action = self.entries[int(self.values[0])]
        if action.get("kind") == "message":
            await self.callbacks.run_command(interaction, self.user_id, action.get("value") or "")
            return
        await self.callbacks.run_uri_action(
            interaction,
            self.user_id,
            action,
            desc,
            selected_label or action.get("label") or "開啟檔案",
        )


class CommandSelectView(InteractionErrorHandler, discord.ui.View):
    def __init__(self, callbacks: DiscordViewCallbacks, user_id: int, entries: list[tuple[str, str, dict[str, str]]], timeout: float = 600):
        super().__init__(timeout=timeout)
        self.add_item(CommandSelect(callbacks, user_id, entries))


def _select_option_emoji(action: dict[str, str]) -> str | None:
    meta = action.get("xe3_meta") if isinstance(action.get("xe3_meta"), dict) else {}
    if str(meta.get("entry_kind") or "") == "navigation":
        return "↩️"
    event_type = str(meta.get("event_type") or "")
    if event_type == "exam":
        return "⚠️"
    if event_type == "homework":
        return "📝"
    if event_type == "calendar":
        return "🗓️"
    role = str(meta.get("file_role_label") or "")
    if role == "已繳檔案":
        return "📤"
    if role:
        return "📎"
    selector_kind = str(meta.get("selector_kind") or "")
    if selector_kind.startswith("grade"):
        return "📊"
    if selector_kind.startswith("course"):
        return "📚"
    if selector_kind == "news_item":
        return "📰"
    if selector_kind in {"file", "file_folder"}:
        return "📎"
    return None


class E3LoginModal(InteractionErrorHandler, discord.ui.Modal, title="NYCU Portal 登入 E3"):
    account = discord.ui.TextInput(label="NYCU Portal 帳號", placeholder="請輸入單一入口帳號", max_length=128)
    password = discord.ui.TextInput(
        label="NYCU Portal 密碼（輸入時可見）",
        placeholder="請輸入單一入口密碼，勿填驗證碼",
        style=discord.TextStyle.short,
        max_length=128,
    )

    def __init__(self, callbacks: DiscordViewCallbacks):
        super().__init__()
        self.callbacks = callbacks

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.callbacks.run_login_modal(interaction, self.account.value.strip(), self.password.value)
