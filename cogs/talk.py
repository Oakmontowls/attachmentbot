import discord
from discord import app_commands
from discord.ext import commands

from core.database import MODERATION_PERMISSION_TALK, db
from core.logger import log
from core.permissions import require_moderator


class TalkCog(commands.Cog):
	def __init__(self, bot):
		self.bot = bot

	@app_commands.command(name="talk", description="Post a message through the bot with your name attached.")
	@app_commands.guild_only()
	@app_commands.describe(message="Text to post in this channel.")
	async def talk(self, interaction: discord.Interaction, message: app_commands.Range[str, 1, 2000]):
		level = db.get_moderation_permission_level(interaction.guild_id, MODERATION_PERMISSION_TALK)
		if not await require_moderator(interaction, level):
			return

		sender = interaction.user
		settings = db.get_shared_settings(interaction.guild_id)
		timeout_role_id = settings["role_id"] if settings else None
		if sender.is_timed_out() or any(role.id == timeout_role_id for role in sender.roles):
			await interaction.response.send_message("You cannot use /talk while timed out.", ephemeral=True)
			return

		channel = interaction.channel
		if not message.strip() or not isinstance(channel, discord.abc.Messageable):
			await interaction.response.send_message("Enter text in a channel that supports messages.", ephemeral=True)
			return

		attribution = f"\n-# Sent by {sender.mention}"
		max_length = 2000 - len(attribution)
		if len(message) > max_length:
			await interaction.response.send_message(
				f"Use at most {max_length} characters to leave room for your name.", ephemeral=True,
			)
			return

		await interaction.response.defer(ephemeral=True, thinking=True)
		try:
			post = await channel.send(
				content=message + attribution,
				allowed_mentions=discord.AllowedMentions.none(),
			)
		except discord.HTTPException as exc:
			log.info(f"[TALK SEND ERROR] channel={channel.id} error={exc}")
			await interaction.edit_original_response(content="The bot could not post in this channel.")
			return

		pressure = self.bot.get_cog("PressureCog")
		if pressure:
			await pressure.process_message(post, sender=sender)
		await interaction.edit_original_response(content="Message sent.")


async def setup(bot):
	await bot.add_cog(TalkCog(bot))
