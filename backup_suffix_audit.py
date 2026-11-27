import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import discord

from core.database import db
from suffix_audit import load_token


def split_configured_suffixes(nickname: str | None, rules: list[dict]) -> tuple[str | None, list[str]]:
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


def audit_record(entry: discord.AuditLogEntry, rules: list[dict]) -> dict | None:
	before_nickname = getattr(entry.before, "nick", None)
	after_nickname = getattr(entry.after, "nick", None)
	if before_nickname == after_nickname:
		return None
	base_nickname, former_suffixes = split_configured_suffixes(before_nickname, rules)
	if not former_suffixes:
		return None
	target = entry.target
	actor = entry.user
	return {
		"audit_entry_id": entry.id,
		"created_at_utc": entry.created_at.isoformat(),
		"member_id": getattr(target, "id", None),
		"member": str(target) if target else None,
		"before_nickname": before_nickname,
		"after_nickname": after_nickname,
		"inferred_base_nickname": base_nickname,
		"former_suffixes": former_suffixes,
		"actor_id": getattr(actor, "id", None),
		"actor": str(actor) if actor else None,
		"reason": entry.reason,
	}


async def create_backup(
	client: discord.Client,
	guild_id: int,
	limit: int | None,
	include_all_actors: bool,
	output_path: Path,
):
	guild = client.get_guild(guild_id)
	if not guild:
		raise RuntimeError(f"The bot cannot access guild {guild_id}.")
	rules = db.get_suffix_rules(guild.id)
	if not rules:
		raise RuntimeError("No suffix rules are configured for this guild.")

	records = []
	async for entry in guild.audit_logs(
		limit=limit,
		action=discord.AuditLogAction.member_update,
		oldest_first=False,
	):
		if (
			not include_all_actors
			and (not entry.user or entry.user.id != client.user.id)
		):
			continue
		record = audit_record(entry, rules)
		if record:
			records.append(record)

	latest_by_member = {}
	for record in records:
		member_id = record["member_id"]
		if member_id is not None and str(member_id) not in latest_by_member:
			latest_by_member[str(member_id)] = {
				"member": record["member"],
				"former_nickname": record["before_nickname"],
				"inferred_base_nickname": record["inferred_base_nickname"],
				"former_suffixes": record["former_suffixes"],
				"audit_entry_id": record["audit_entry_id"],
				"created_at_utc": record["created_at_utc"],
			}

	backup = {
		"guild_id": guild.id,
		"guild_name": guild.name,
		"created_at_utc": datetime.now(timezone.utc).isoformat(),
		"actor_filter": "all" if include_all_actors else "current_bot",
		"audit_entry_limit": limit,
		"member_count": len(latest_by_member),
		"change_count": len(records),
		"latest_former_suffixes_by_member": latest_by_member,
		"nickname_change_history": records,
	}
	output_path.parent.mkdir(parents=True, exist_ok=True)
	output_path.write_text(
		json.dumps(backup, indent=2, ensure_ascii=False) + "\n",
		encoding="utf-8",
	)
	entry_word = "entry" if len(records) == 1 else "entries"
	print(
		f"Backed up {len(records)} suffix-changing audit {entry_word} "
		f"for {len(latest_by_member)} member(s) to {output_path.resolve()}"
	)


def main():
	parser = argparse.ArgumentParser(
		description="Back up former nickname suffixes from Discord's audit log.",
	)
	parser.add_argument("guild_id", type=int, help="Discord server ID")
	parser.add_argument(
		"--limit",
		type=int,
		default=1000,
		help="Maximum audit entries to inspect; 0 scans all available entries",
	)
	parser.add_argument(
		"--all-actors",
		action="store_true",
		help="Include nickname changes made by users and other bots",
	)
	parser.add_argument("--output", type=Path, help="Destination JSON file")
	args = parser.parse_args()
	if args.limit < 0:
		parser.error("--limit cannot be negative")
	limit = args.limit or None
	output_path = args.output or Path(f"discord_suffix_audit_{args.guild_id}.json")

	intents = discord.Intents.none()
	intents.guilds = True
	client = discord.Client(intents=intents)

	@client.event
	async def on_ready():
		try:
			await create_backup(
				client,
				args.guild_id,
				limit,
				args.all_actors,
				output_path,
			)
		finally:
			await client.close()

	client.run(load_token())


if __name__ == "__main__":
	main()
