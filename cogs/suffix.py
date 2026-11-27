import json

import discord
from discord import app_commands
from discord.ext import commands

from core.database import db
from core.feature_cog import attach_feature_cog, detach_feature_cog
from core.permissions import require_manager
from core.responses import send_json_chunks
from core.suffix import suffix_service


class SuffixCog(
	commands.GroupCog,
	group_name="suffix",
	group_description="Configure role-based nickname suffixes.",
):
	def __init__(self, bot):
		self.bot = bot

	async def cog_load(self):
		suffix_service.start(self.bot)

	async def cog_unload(self):
		detach_feature_cog(self)
		await suffix_service.stop()

	@commands.Cog.listener()
	async def on_member_update(self, before: discord.Member, after: discord.Member):
		if before.roles != after.roles or before.nick != after.nick:
			await suffix_service.apply_member(after)

	@commands.Cog.listener()
	async def on_member_join(self, member: discord.Member):
		await suffix_service.apply_member(member)

	@commands.Cog.listener()
	async def on_member_remove(self, member: discord.Member):
		db.remove_suffix_member_state(member.guild.id, member.id)

	@commands.Cog.listener()
	async def on_guild_role_delete(self, role: discord.Role):
		if db.remove_suffix_role_rule(role.guild.id, role.id):
			await suffix_service.reconcile_guild(role.guild)

	@app_commands.command(name="enabled", description="Enable or disable role suffixes.")
	async def suffix_enabled(self, interaction: discord.Interaction, enabled: bool):
		if not await require_manager(interaction):
			return
		await interaction.response.defer(ephemeral=True, thinking=True)
		db.set_suffix_enabled(interaction.guild_id, enabled)
		await suffix_service.reconcile_guild(interaction.guild)
		await interaction.followup.send(
			f"Role suffixes are now {'enabled' if enabled else 'disabled'}.",
			ephemeral=True,
		)

	@app_commands.command(name="set", description="Set the suffix assigned by a role.")
	@app_commands.describe(
		role="Role that grants the suffix.",
		suffix="Suffix appended to matching members' nicknames.",
	)
	async def suffix_set(
		self,
		interaction: discord.Interaction,
		role: discord.Role,
		suffix: app_commands.Range[str, 1, 30],
	):
		if not await require_manager(interaction):
			return
		try:
			rule_id = db.set_suffix_role_rule(interaction.guild_id, role.id, suffix)
		except ValueError as exc:
			await interaction.response.send_message(str(exc), ephemeral=True)
			return
		await interaction.response.defer(ephemeral=True, thinking=True)
		for member in role.members:
			await suffix_service.apply_member(member)
		await interaction.followup.send(
			f"Rule `{rule_id}` now maps {role.mention} to suffix `{suffix.strip()}`.",
			ephemeral=True,
		)

	@app_commands.command(name="remove", description="Remove a role's suffix rule.")
	async def suffix_remove(
		self,
		interaction: discord.Interaction,
		role: discord.Role,
	):
		if not await require_manager(interaction):
			return
		removed = db.remove_suffix_role_rule(interaction.guild_id, role.id)
		if removed:
			await interaction.response.defer(ephemeral=True, thinking=True)
			await suffix_service.reconcile_guild(interaction.guild)
			await interaction.followup.send(
				f"Removed the suffix rule for {role.mention}.", ephemeral=True,
			)
			return
		await interaction.response.send_message(
			f"{role.mention} does not have a suffix rule.", ephemeral=True,
		)

	@app_commands.command(name="list", description="List role suffix rules.")
	async def suffix_list(self, interaction: discord.Interaction):
		if not await require_manager(interaction):
			return
		settings = db.get_suffix_settings(interaction.guild_id)
		await send_json_chunks(
			interaction,
			f"Role suffixes ({'enabled' if settings['enabled'] else 'disabled'}):",
			json.dumps(settings["rules"], indent=2, ensure_ascii=True),
		)

	@app_commands.command(name="sync", description="Reapply suffixes to current members.")
	async def suffix_sync(self, interaction: discord.Interaction):
		if not await require_manager(interaction):
			return
		await interaction.response.defer(ephemeral=True, thinking=True)
		await suffix_service.reconcile_guild(interaction.guild)
		await interaction.followup.send("Role suffix synchronization completed.", ephemeral=True)


async def setup(bot):
	await attach_feature_cog(bot, SuffixCog(bot))
