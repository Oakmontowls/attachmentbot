import json

import discord
from discord import app_commands
from discord.ext import commands

from core.database import db
from core.feature_cog import attach_feature_cog, detach_feature_cog
from core.logger import log
from core.permissions import require_manager
from core.pressure import pressure_moderator
from core.responses import send_json_chunks


class PressureCog(
	commands.GroupCog,
	group_name="pressure",
	group_description="Manage pressure-based moderation.",
):
	def __init__(self, bot):
		self.bot = bot

	async def cog_unload(self):
		detach_feature_cog(self)

	@commands.Cog.listener()
	async def on_message(self, message: discord.Message):
		await self.process_message(message)

	@commands.Cog.listener()
	async def on_message_edit(self, before: discord.Message, after: discord.Message):
		if after.edited_at is not None and after.edited_at != before.edited_at:
			await self.process_message(after, edited=True)

	@commands.Cog.listener()
	async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent):
		if payload.cached_message is not None or payload.guild_id is None:
			return
		if payload.message_id not in pressure_moderator.message_scores:
			return
		if not payload.data.get("edited_timestamp") or not {"content", "attachments"} & payload.data.keys():
			return

		channel = self.bot.get_channel(payload.channel_id)
		if channel is None:
			channel = self.bot.get_partial_messageable(payload.channel_id, guild_id=payload.guild_id)
		try:
			message = await channel.fetch_message(payload.message_id)
		except (discord.NotFound, discord.Forbidden):
			return
		except discord.HTTPException as exc:
			log.info(f"[PRESSURE EDIT FETCH ERROR] message={payload.message_id} error={exc}")
			return
		await self.process_message(message, edited=True)

	async def process_message(
		self, message: discord.Message, *, edited: bool = False, sender: discord.Member | None = None,
	):
		if not message.guild or (sender is None and message.author.bot):
			return
		shared = db.get_shared_settings(message.guild.id)
		if not shared:
			return
		config = {**shared, "pressure": db.get_pressure_settings(message.guild.id)}
		return await pressure_moderator.process_message(
			self.bot, message, config, edited=edited, sender=sender,
		)

	@app_commands.command(name="status", description="Show pressure moderation settings.")
	async def pressure_status(self, interaction: discord.Interaction):
		if not await require_manager(interaction):
			return
		settings = db.get_pressure_settings(interaction.guild_id)
		current = dict(settings)
		current["channel_thresholds"] = {
			str(channel_id): threshold
			for channel_id, threshold in settings["channel_thresholds"].items()
		}
		await send_json_chunks(
			interaction,
			"Current pressure settings:",
			json.dumps(current, indent=2, sort_keys=True),
		)

	@app_commands.command(name="view", description="View a member's current pressure.")
	@app_commands.describe(member="The member whose pressure should be shown.")
	async def pressure_view(self, interaction: discord.Interaction, member: discord.Member):
		if not await require_manager(interaction):
			return
		settings = db.get_pressure_settings(interaction.guild_id)
		channel_pressures = pressure_moderator.current_channel_pressures_for_guild(
			interaction.guild, member.id
		)
		pressure_text = "None"
		if channel_pressures:
			pressure_text = "\n".join(
				f"<#{channel_id}>: {current}/{threshold}"
				for channel_id, current, threshold in channel_pressures
			)
		embed = discord.Embed(
			title="Pressure Status",
			color=discord.Color.orange(),
			description=f"Member: {member.mention}",
		)
		embed.add_field(name="Pressure Enabled", value=str(settings["enabled"]), inline=True)
		embed.add_field(name="Decay", value=f"{settings['decay_per_second']:g}/sec", inline=True)
		embed.add_field(name="Channel Pressure", value=pressure_text[:1024], inline=False)
		await interaction.response.send_message(embed=embed, ephemeral=True)

	@app_commands.command(name="set", description="Update pressure settings.")
	@app_commands.describe(
		enabled="Enable pressure moderation.",
		threshold="Global pressure threshold.",
		decay="Pressure removed per second.",
		base="Pressure for every message.",
		first_image="Pressure for the first image.",
		additional_image="Pressure for each additional image.",
		embed="Pressure per embed.",
		mention="Pressure per mention.",
		link="Pressure when a message contains a link.",
		duplicate="Pressure for repeating the previous message.",
		line="Pressure per newline.",
		solo_emote="Pressure when a message contains only an emote.",
		gif="Pressure per GIF.",
		banned_word="Pressure per banned-word match.",
		new_member="Pressure during the new-member window.",
		new_member_hours="Length of the new-member window in hours.",
		delete_message="Delete messages at or above the threshold.",
		give_role="Assign the timeout role at threshold.",
		role_duration_seconds="Timeout-role duration in seconds; 0 is permanent.",
		log_channel="Channel for pressure logs.",
		channel="Channel whose threshold is changed.",
		channel_threshold="Override threshold; omit it to remove the override.",
	)
	async def pressure_set(
		self,
		interaction: discord.Interaction,
		enabled: bool | None = None,
		threshold: app_commands.Range[int, 1, 10000] | None = None,
		decay: app_commands.Range[float, 0.0, 10000.0] | None = None,
		base: app_commands.Range[int, 0, 10000] | None = None,
		first_image: app_commands.Range[int, 0, 10000] | None = None,
		additional_image: app_commands.Range[int, 0, 10000] | None = None,
		embed: app_commands.Range[int, 0, 10000] | None = None,
		mention: app_commands.Range[int, 0, 10000] | None = None,
		link: app_commands.Range[int, 0, 10000] | None = None,
		duplicate: app_commands.Range[int, 0, 10000] | None = None,
		line: app_commands.Range[int, 0, 10000] | None = None,
		solo_emote: app_commands.Range[int, 0, 10000] | None = None,
		gif: app_commands.Range[int, 0, 10000] | None = None,
		banned_word: app_commands.Range[int, 0, 10000] | None = None,
		new_member: app_commands.Range[int, 0, 10000] | None = None,
		new_member_hours: app_commands.Range[int, 0, 8760] | None = None,
		delete_message: bool | None = None,
		give_role: bool | None = None,
		role_duration_seconds: app_commands.Range[int, 0, 604800] | None = None,
		log_channel: discord.TextChannel | None = None,
		channel: discord.TextChannel | discord.ForumChannel | None = None,
		channel_threshold: app_commands.Range[int, 1, 10000] | None = None,
	):
		if not await require_manager(interaction):
			return
		updates = {
			"enabled": enabled,
			"threshold": threshold,
			"decay_per_second": decay,
			"base_pressure": base,
			"attachment_pressure": first_image,
			"additional_image_pressure": additional_image,
			"embed_pressure": embed,
			"mention_pressure": mention,
			"link_pressure": link,
			"duplicate_pressure": duplicate,
			"line_pressure": line,
			"solo_emote_pressure": solo_emote,
			"gif_pressure": gif,
			"banned_word_pressure": banned_word,
			"new_member_pressure": new_member,
			"new_member_hours": new_member_hours,
			"delete_message": delete_message,
			"give_role": give_role,
			"role_duration_seconds": role_duration_seconds,
		}
		updates = {key: value for key, value in updates.items() if value is not None}
		changes = []
		if updates:
			db.update_pressure_settings(interaction.guild_id, **updates)
			changes.extend(key.replace("_", " ") for key in updates)
		if log_channel:
			db.update_pressure_settings(interaction.guild_id, log_channel_id=log_channel.id)
			changes.append(f"pressure log channel {log_channel.mention}")
		if enabled is False:
			pressure_moderator.reset_guild(interaction.guild_id)
		if channel_threshold is not None:
			if not channel:
				await interaction.response.send_message(
					"Choose a channel when setting a channel threshold.", ephemeral=True,
				)
				return
			db.set_pressure_channel_threshold(interaction.guild_id, channel.id, channel_threshold)
			changes.append(f"{channel.mention} threshold")
		elif channel:
			db.remove_pressure_channel_threshold(interaction.guild_id, channel.id)
			changes.append(f"removed {channel.mention} override")
		if not changes:
			await interaction.response.send_message("No pressure settings were changed.", ephemeral=True)
			return
		await interaction.response.send_message(f"Updated: {', '.join(changes)}.", ephemeral=True)

	@app_commands.command(name="reset", description="Clear tracked pressure for a user or the whole server.")
	@app_commands.describe(member="Optional member whose pressure should be cleared.")
	async def pressure_reset(self, interaction: discord.Interaction, member: discord.Member | None = None):
		if not await require_manager(interaction):
			return
		if member:
			pressure_moderator.reset_user(interaction.guild_id, member.id)
			await interaction.response.send_message(f"Cleared pressure for {member.mention}.", ephemeral=True)
			return
		pressure_moderator.reset_guild(interaction.guild_id)
		await interaction.response.send_message("Cleared pressure for this server.", ephemeral=True)

	@app_commands.command(name="channel-thresholds", description="List channel-specific pressure thresholds.")
	async def pressure_channel_threshold_list(self, interaction: discord.Interaction):
		if not await require_manager(interaction):
			return
		thresholds = db.get_pressure_channel_thresholds(interaction.guild_id)
		if not thresholds:
			await interaction.response.send_message("No channel-specific pressure thresholds are set.", ephemeral=True)
			return
		lines = [f"<#{channel_id}>: {threshold:g}" for channel_id, threshold in sorted(thresholds.items())]
		await interaction.response.send_message("\n".join(lines)[:1900], ephemeral=True)

	@app_commands.command(name="banned-word", description="Add, remove, or print pressure banned words.")
	@app_commands.describe(
		action="What to do with the pressure banned-word list.",
		word="Regex entry to add/remove, or full pipe-separated regex list for set.",
	)
	@app_commands.choices(action=[
		app_commands.Choice(name="add", value="add"),
		app_commands.Choice(name="remove", value="remove"),
		app_commands.Choice(name="set", value="set"),
		app_commands.Choice(name="print", value="print"),
	])
	async def pressure_banned_word(self, interaction: discord.Interaction, action: str, word: str | None = None):
		if not await require_manager(interaction):
			return
		if action == "print":
			await send_json_chunks(
				interaction,
				"Current pressure banned words:",
				json.dumps(db.get_pressure_banned_words(interaction.guild_id), indent=2, sort_keys=True),
			)
			return
		if not word:
			await interaction.response.send_message(
				"Choose a regex entry or pipe-separated list with `word`.", ephemeral=True,
			)
			return
		if action == "set":
			words = [entry.strip() for entry in word.split("|") if entry.strip()]
			try:
				db.set_pressure_banned_words(interaction.guild_id, words)
			except ValueError as exc:
				await interaction.response.send_message(str(exc), ephemeral=True)
				return
			await interaction.response.send_message(
				f"Pressure banned-word regex list replaced with {len(words)} entrie(s).", ephemeral=True,
			)
			return
		if action == "add":
			try:
				db.add_pressure_banned_word(interaction.guild_id, word)
			except ValueError as exc:
				await interaction.response.send_message(str(exc), ephemeral=True)
				return
			await interaction.response.send_message(
				f"Pressure banned-word regex `{word.strip()}` added.", ephemeral=True,
			)
			return
		db.remove_pressure_banned_word(interaction.guild_id, word)
		await interaction.response.send_message(
			f"Pressure banned-word regex `{word.strip()}` removed.", ephemeral=True,
		)


async def setup(bot):
	await attach_feature_cog(bot, PressureCog(bot))
