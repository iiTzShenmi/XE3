"""Keep UI values and exception bodies out of discord.py's default error logs."""
import logging

import discord


logger = logging.getLogger(__name__)


class InteractionErrorHandler:
    async def on_error(self, interaction: discord.Interaction, error: Exception, item=None) -> None:
        # A modal may contain credentials and a view item may contain a command.
        logger.error("discord_ui_callback_failed view=%s type=%s", type(self).__name__, type(error).__name__)
        try:
            send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
            await send("⚠️ 操作失敗，請稍後再試。", ephemeral=True)
        except discord.DiscordException as exc:
            logger.warning("discord_ui_error_reply_failed type=%s", type(exc).__name__)


class SafeLayoutView(InteractionErrorHandler, discord.ui.LayoutView):
    pass
