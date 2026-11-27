import argparse
import os
from pathlib import Path

import discord

from config import TOKEN as CONFIG_TOKEN
from core.database import db


def load_token() -> str:
	for environment_name in ("SUFFIX_AUDIT_BOT_TOKEN", "DISCORD_TOKEN"):
		token = os.getenv(environment_name)
		if token:
			return token
	if CONFIG_TOKEN and CONFIG_TOKEN != "redacted":
		return CONFIG_TOKEN
	token_file = Path("testbottoken.txt")
	if token_file.exists():
		return token_file.read_text(encoding="utf-8").strip()
	raise RuntimeError(
		"Set SUFFIX_AUDIT_BOT_TOKEN or DISCORD_TOKEN before running the audit."
	)


def matching_suffix(member: discord.Member, rules: list[dict]) -> tuple[str, set[int]] | None:
	if not member.nick:
		return None
	candidates = {}
	for rule in rules:
		candidates.setdefault(rule["suffix"], set()).add(rule["role_id"])

	matches = [
		(suffix, required_roles)
		for suffix, required_roles in candidates.items()
		if member.nick.endswith(f" {suffix}")
	]
	return max(matches, key=lambda item: len(item[0])) if matches else None


def base_nickname(member: discord.Member, suffix: str) -> str | None:
	base = member.nick[:-(len(suffix) + 1)].rstrip()
	return None if base == member.name else (base or None)


def write_report(output_path: Path, lines: list[str]):
	output_path.parent.mkdir(parents=True, exist_ok=True)
	output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


async def audit_guild(
	client: discord.Client,
	guild_id: int,
	adopt: bool,
	output_path: Path,
):
	guild = client.get_guild(guild_id)
	if not guild:
		raise RuntimeError(f"The bot cannot access guild {guild_id}.")
	if not guild.chunked:
		await guild.chunk(cache=True)

	rules = db.get_suffix_rules(guild.id)
	if not rules:
		write_report(output_path, ["No suffix rules are configured for this guild."])
		print(f"Wrote suffix audit report to {output_path.resolve()}")
		return

	lines = [f"Suffix audit for guild {guild.id} ({guild.name})", ""]
	found = 0
	adopted = 0
	for member in sorted(guild.members, key=lambda item: item.id):
		if member.bot or db.get_suffix_member_state(guild.id, member.id):
			continue
		match = matching_suffix(member, rules)
		if not match:
			continue
		suffix, configured_role_ids = match
		member_role_ids = {role.id for role in member.roles}
		has_matching_role = bool(configured_role_ids & member_role_ids)
		status = (
			"SUFFIX_AND_CORRECT_ROLE"
			if has_matching_role
			else "SUFFIX_WITHOUT_CORRECT_ROLE"
		)
		found += 1
		lines.append(
			f"user={member} id={member.id} nick={member.nick!r} "
			f"suffix={suffix!r} suffix_and_correct_role={has_matching_role} "
			f"status={status} "
			f"configured_roles={sorted(configured_role_ids)}"
		)
		if adopt and has_matching_role:
			db.set_suffix_member_state(
				guild.id,
				member.id,
				base_nickname(member, suffix),
				member.nick,
				suffix,
			)
			adopted += 1

	lines.extend(["", f"Found {found} unmanaged suffix member(s)."])
	if adopt:
		lines.append(f"Adopted {adopted} member(s) with matching roles.")
	else:
		lines.append(
			"No database changes made. Run again with --adopt to adopt eligible members."
		)
	write_report(output_path, lines)
	print(f"Wrote suffix audit report to {output_path.resolve()}")


def main():
	parser = argparse.ArgumentParser(
		description="Audit and optionally adopt existing role-based nickname suffixes.",
	)
	parser.add_argument("guild_id", type=int, help="Discord server ID to audit")
	parser.add_argument(
		"--adopt",
		action="store_true",
		help="Record unmanaged suffixes when the member has a matching role",
	)
	parser.add_argument(
		"--output",
		type=Path,
		help="Report path; defaults to suffix_audit_SERVER_ID.txt",
	)
	args = parser.parse_args()
	output_path = args.output or Path(f"suffix_audit_{args.guild_id}.txt")

	intents = discord.Intents.none()
	intents.guilds = True
	intents.members = True
	client = discord.Client(intents=intents)

	@client.event
	async def on_ready():
		try:
			await audit_guild(client, args.guild_id, args.adopt, output_path)
		finally:
			await client.close()

	client.run(load_token())


if __name__ == "__main__":
	main()
