import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import discord

from core.database import db
from suffix_audit import load_token


def split_nickname_suffixes(
	nickname: str | None,
	rules: list[dict],
) -> tuple[str | None, list[str]]:
	if not nickname:
		return nickname, []
	remaining = nickname
	found = []
	suffixes = sorted({rule["suffix"] for rule in rules}, key=len, reverse=True)
	while True:
		match = next(
			(suffix for suffix in suffixes if remaining.endswith(f" {suffix}")),
			None,
		)
		if not match:
			break
		found.append(match)
		remaining = remaining[:-(len(match) + 1)].rstrip()
	return remaining or None, list(reversed(found))


def suffixes_in_nickname(nickname: str | None, rules: list[dict]) -> list[str]:
	return split_nickname_suffixes(nickname, rules)[1]


async def restore_roles(
	client: discord.Client,
	guild_id: int,
	apply_changes: bool,
	output_path: Path,
):
	guild = client.get_guild(guild_id)
	if not guild:
		raise RuntimeError(f"The bot cannot access guild {guild_id}.")
	if not guild.chunked:
		await guild.chunk(cache=True)

	rules = db.get_suffix_rules(guild.id)
	if not rules:
		raise RuntimeError("No suffix rules are configured for this guild.")
	suffix_roles = {}
	for rule in rules:
		suffix_roles.setdefault(rule["suffix"], []).append(rule["role_id"])

	results = []
	for member in sorted(guild.members, key=lambda item: item.id):
		if member.bot:
			continue
		member_role_ids = {role.id for role in member.roles}
		base_nickname, detected_suffixes = split_nickname_suffixes(member.nick, rules)
		held_suffix_roles = []
		for suffix in detected_suffixes:
			role_ids = suffix_roles[suffix]
			if len(role_ids) != 1 or role_ids[0] not in member_role_ids:
				continue
			role = guild.get_role(role_ids[0])
			if role:
				held_suffix_roles.append((suffix, role))

		if len(detected_suffixes) > 1 and held_suffix_roles:
			kept_suffix, kept_role = max(
				held_suffix_roles,
				key=lambda item: (item[1].position, item[1].id),
			)
			base_display = base_nickname or member.name
			desired_nickname = f"{base_display} {kept_suffix}"
			result = {
				"member_id": member.id,
				"member": str(member),
				"nickname": member.nick,
				"detected_suffixes": detected_suffixes,
				"kept_suffix": kept_suffix,
				"kept_role_id": kept_role.id,
				"new_nickname": desired_nickname,
				"status": "NICKNAME_CLEANUP_PLANNED" if not apply_changes else "PENDING",
				"error": None,
			}
			if apply_changes:
				try:
					await member.edit(
						nick=desired_nickname,
						reason="Remove extra configured nickname suffixes",
					)
					db.set_suffix_member_state(
						guild.id,
						member.id,
						None if base_display == member.name else base_display,
						desired_nickname,
						kept_suffix,
					)
					result["status"] = "NICKNAME_CLEANED"
				except discord.DiscordException as exc:
					result["status"] = "NICKNAME_CLEANUP_FAILED"
					result["error"] = str(exc)
			results.append(result)
			continue

		for suffix in detected_suffixes:
			role_ids = suffix_roles[suffix]
			if len(role_ids) != 1:
				results.append(
					{
						"member_id": member.id,
						"member": str(member),
						"nickname": member.nick,
						"suffix": suffix,
						"role_ids": role_ids,
						"status": "AMBIGUOUS_SUFFIX",
						"error": "Suffix maps to more than one role.",
					}
				)
				continue
			role_id = role_ids[0]
			if role_id in member_role_ids:
				continue
			role = guild.get_role(role_id)
			result = {
				"member_id": member.id,
				"member": str(member),
				"nickname": member.nick,
				"suffix": suffix,
				"role_id": role_id,
				"role": role.name if role else None,
				"status": "PLANNED" if not apply_changes else "PENDING",
				"error": None,
			}
			if not role:
				result["status"] = "ROLE_NOT_FOUND"
				result["error"] = "Configured role no longer exists."
			elif role.managed or role.is_default():
				result["status"] = "ROLE_NOT_ASSIGNABLE"
				result["error"] = "Discord does not allow this role to be assigned."
			elif apply_changes:
				try:
					await member.add_roles(
						role,
						reason="Restore role from configured nickname suffix",
					)
					result["status"] = "APPLIED"
				except discord.DiscordException as exc:
					result["status"] = "FAILED"
					result["error"] = str(exc)
			results.append(result)

	summary = {}
	for result in results:
		summary[result["status"]] = summary.get(result["status"], 0) + 1
	report = {
		"guild_id": guild.id,
		"guild_name": guild.name,
		"created_at_utc": datetime.now(timezone.utc).isoformat(),
		"mode": "apply" if apply_changes else "dry_run",
		"summary": summary,
		"results": results,
	}
	output_path.parent.mkdir(parents=True, exist_ok=True)
	output_path.write_text(
		json.dumps(report, indent=2, ensure_ascii=False) + "\n",
		encoding="utf-8",
	)
	print(
		f"Suffix role {'restore' if apply_changes else 'dry-run'} complete: "
		f"{summary or {'NO_CHANGES': 0}}. Report: {output_path.resolve()}"
	)


def main():
	parser = argparse.ArgumentParser(
		description="Restore Discord roles from configured nickname suffixes.",
	)
	parser.add_argument("guild_id", type=int, help="Discord server ID")
	parser.add_argument(
		"--apply",
		action="store_true",
		help="Actually add missing roles; without this flag the script is a dry-run",
	)
	parser.add_argument("--output", type=Path, help="Destination JSON report")
	args = parser.parse_args()
	mode = "apply" if args.apply else "dry_run"
	output_path = args.output or Path(
		f"suffix_role_restore_{args.guild_id}_{mode}.json"
	)

	intents = discord.Intents.none()
	intents.guilds = True
	intents.members = True
	client = discord.Client(intents=intents)

	@client.event
	async def on_ready():
		try:
			await restore_roles(
				client,
				args.guild_id,
				args.apply,
				output_path,
			)
		finally:
			await client.close()

	client.run(load_token())


if __name__ == "__main__":
	main()
