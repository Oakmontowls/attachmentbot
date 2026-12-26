import discord
from discord.ext import commands
import asyncio
import os
from pathlib import Path
from core.logger import LOG_FILE, setup_logger
from config import TOKEN as CONFIG_TOKEN

log = setup_logger()

REQUIRED_EXTENSIONS = ("cogs.base", "cogs.activity", "cogs.timeouts", "cogs.talk")
OPTIONAL_MODULES = (
	"ocr", "pressure", "territory", "recycle", "relay", "respond", "suffix",
)

intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True
intents.messages = True
intents.members = True

def load_token():
	env_token = os.getenv("DISCORD_TOKEN")
	if env_token:
		return env_token

	if CONFIG_TOKEN and CONFIG_TOKEN != "redacted":
		return CONFIG_TOKEN

	token_file = Path("testbottoken.txt")
	if token_file.exists():
		return token_file.read_text(encoding="utf-8").strip()

	return CONFIG_TOKEN

class AttachmentBot(commands.Bot):
	def __init__(self):
		super().__init__(command_prefix="!", intents=intents)
		self.guild_command_sync_complete = False

	async def setup_hook(self):
		for extension in REQUIRED_EXTENSIONS:
			await self.load_extension(extension)

		configured_modules = os.getenv(
			"ATTACHMENTBOT_MODULES", ",".join(OPTIONAL_MODULES)
		)
		requested_modules = {
			name.strip().lower()
			for name in configured_modules.split(",")
			if name.strip()
		}
		for name in OPTIONAL_MODULES:
			if name not in requested_modules:
				log.info(f"Module disabled by configuration: {name}")
				continue

			extension = f"cogs.{name}"
			try:
				await self.load_extension(extension)
			except commands.ExtensionError as exc:
				log.error(f"Optional module failed to load ({name}): {exc}")

		unknown_modules = requested_modules.difference(OPTIONAL_MODULES)
		for name in sorted(unknown_modules):
			log.error(f"Unknown module in ATTACHMENTBOT_MODULES: {name}")

		synced = await self.tree.sync()
		log.info(f"Synced {len(synced)} slash command(s)")

		from core.temporary_roles import start_temporary_role_worker
		asyncio.create_task(start_temporary_role_worker(self))

bot = AttachmentBot()

@bot.event
async def on_ready():
	log.info(f"Logged in as {bot.user}")
	log.info(f"Log file: {LOG_FILE}")
	log.info(f"Working directory: {Path.cwd()}")
	if bot.guild_command_sync_complete:
		return

	for guild in bot.guilds:
		try:
			bot.tree.clear_commands(guild=guild)
			synced = await bot.tree.sync(guild=guild)
			log.info(f"Cleared guild-specific slash commands for guild {guild.id}; {len(synced)} remain")
		except discord.DiscordException as exc:
			log.info(f"Guild command sync failed for {guild.id}: {exc}")

	bot.guild_command_sync_complete = True

bot.run(load_token())
