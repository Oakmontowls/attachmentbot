from dataclasses import dataclass
from urllib.parse import urlsplit

import discord


DISCORD_IMAGE_HOSTS = {"cdn.discordapp.com", "media.discordapp.net"}


@dataclass(frozen=True)
class EmbeddedImage:
	url: str
	filename: str


def embedded_images(embeds: list[discord.Embed]) -> list[EmbeddedImage]:
	images = {}
	for embed in embeds:
		for media in (embed.image, embed.thumbnail):
			for url in (media.proxy_url, media.url):
				if not url:
					continue
				try:
					parsed = urlsplit(url)
				except ValueError:
					continue
				if parsed.scheme != "https" or parsed.netloc.lower() not in DISCORD_IMAGE_HOSTS:
					continue
				if not parsed.path.startswith(("/external/", "/attachments/", "/ephemeral-attachments/")):
					continue
				images.setdefault(parsed.path, EmbeddedImage(url, parsed.path.rsplit("/", 1)[-1]))
				break
	return list(images.values())


def message_images(message: discord.Message) -> list[discord.Attachment | EmbeddedImage]:
	attachments = [
		attachment for attachment in message.attachments
		if (attachment.content_type or "").startswith("image/")
	]
	attachment_paths = {urlsplit(attachment.url).path for attachment in attachments}
	return attachments + [
		image for image in embedded_images(message.embeds)
		if urlsplit(image.url).path not in attachment_paths
	]


def image_key(image: discord.Attachment | EmbeddedImage) -> tuple[str, int | str]:
	if isinstance(image, EmbeddedImage):
		return ("embed", urlsplit(image.url).path)
	return ("attachment", image.id)
