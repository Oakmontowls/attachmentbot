import asyncio
from collections import defaultdict

import discord

from core.database import db
from core.logger import log


MAX_NICKNAME_LENGTH = 32


class SuffixService:
	def __init__(self):
		self.bot = None
		self._locks = defaultdict(asyncio.Lock)
		self._startup_task = None

	def start(self, bot):
		self.bot = bot
		self._startup_task = asyncio.create_task(self._startup_reconcile())

	async def stop(self):
		if self._startup_task:
			self._startup_task.cancel()
			await asyncio.gather(self._startup_task, return_exceptions=True)
		self._startup_task = None
		self._locks.clear()
		self.bot = None

	async def _startup_reconcile(self):
		await self.bot.wait_until_ready()
		for guild in self.bot.guilds:
			await self.reconcile_guild(guild)

	def _suffix_for_member(self, member: discord.Member) -> str:
		settings = db.get_suffix_settings(member.guild.id)
		if not settings["enabled"]:
			return ""
		rules_by_role = {rule["role_id"]: rule for rule in settings["rules"]}
		matching_roles = [role for role in member.roles if role.id in rules_by_role]
		if not matching_roles:
			return ""
		highest_role = max(matching_roles, key=lambda role: (role.position, role.id))
		return rules_by_role[highest_role.id]["suffix"]

	def _strip_configured_suffixes(
		self,
		member: discord.Member,
		nickname: str | None,
	) -> str | None:
		if not nickname:
			return nickname
		remaining = nickname
		suffixes = sorted(
			{rule["suffix"] for rule in db.get_suffix_rules(member.guild.id)},
			key=len,
			reverse=True,
		)
		while True:
			match = next(
				(suffix for suffix in suffixes if remaining.endswith(f" {suffix}")),
				None,
			)
			if not match:
				break
			remaining = remaining[:-(len(match) + 1)].rstrip()
		return None if remaining == member.name else (remaining or None)

	def _base_nickname(self, member: discord.Member, state: dict | None) -> str | None:
		if not state:
			candidate = member.nick
		elif member.nick == state["managed_nickname"]:
			candidate = state["base_nickname"]
		else:
			marker = f" {state['applied_suffix']}"
			if member.nick and member.nick.endswith(marker):
				candidate = member.nick[:-len(marker)].rstrip() or None
			else:
				candidate = member.nick
		return self._strip_configured_suffixes(member, candidate)

	async def apply_member(self, member: discord.Member):
		if member.bot or member == member.guild.owner:
			return
		key = (member.guild.id, member.id)
		async with self._locks[key]:
			state = db.get_suffix_member_state(*key)
			base_nickname = self._base_nickname(member, state)
			suffix = self._suffix_for_member(member)

			if not suffix:
				if not state:
					return
				current_is_managed = (
					member.nick == state["managed_nickname"]
					or (
						member.nick is not None
						and member.nick.endswith(f" {state['applied_suffix']}")
					)
				)
				if current_is_managed and member.nick != base_nickname:
					try:
						await member.edit(
							nick=base_nickname,
							reason="AttachmentBot suffix no longer applies",
						)
					except discord.DiscordException as exc:
						log.info(
							f"[SUFFIX REMOVE ERROR] guild={member.guild.id} "
							f"user={member.id} error={exc}"
						)
						return
				db.remove_suffix_member_state(*key)
				return

			base_display = base_nickname if base_nickname is not None else member.name
			available = MAX_NICKNAME_LENGTH - len(suffix) - 1
			if available < 1:
				log.info(
					f"[SUFFIX SKIP] guild={member.guild.id} user={member.id} "
					"suffix leaves no room for a nickname"
				)
				return
			managed_nickname = f"{base_display[:available].rstrip()} {suffix}"
			if member.nick != managed_nickname:
				try:
					await member.edit(
						nick=managed_nickname,
						reason="AttachmentBot role suffix update",
					)
				except discord.DiscordException as exc:
					log.info(
						f"[SUFFIX APPLY ERROR] guild={member.guild.id} "
						f"user={member.id} error={exc}"
					)
					return
			db.set_suffix_member_state(
				member.guild.id,
				member.id,
				base_nickname,
				managed_nickname,
				suffix,
			)

	async def reconcile_guild(self, guild: discord.Guild):
		settings = db.get_suffix_settings(guild.id)
		member_ids = {
			state["user_id"] for state in db.get_suffix_member_states(guild.id)
		}
		if settings["enabled"]:
			for rule in settings["rules"]:
				role = guild.get_role(rule["role_id"])
				if role:
					member_ids.update(member.id for member in role.members)

		for user_id in member_ids:
			member = guild.get_member(user_id)
			if member:
				await self.apply_member(member)
			else:
				db.remove_suffix_member_state(guild.id, user_id)


suffix_service = SuffixService()
