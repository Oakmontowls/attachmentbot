import sqlite3
import time
import re
from pathlib import Path
from typing import Optional

from core.defaults import (
	DEFAULT_DETECTION_THRESHOLD,
	DEFAULT_OCR_SINGLE_IMAGE_LOOKBACK_DAYS,
	DEFAULT_OCR_SINGLE_IMAGE_MAX_MESSAGES,
	DEFAULT_OCR_KEYWORDS,
	DEFAULT_PRESSURE_BANNED_WORDS,
	DEFAULT_PRESSURE_SETTINGS,
)

DB_PATH = Path("attachmentbot.sqlite3")

FEATURE_OCR_GIVE_ROLE = "ocr_give_role"
FEATURE_OCR_DELETE_MESSAGE = "ocr_delete_message"
MODERATION_PERMISSION_OCR_REVIEW = "ocr_review"
MODERATION_PERMISSION_NAMELESS = "nameless"
MODERATION_PERMISSION_TALK = "talk"
DEFAULT_MODERATION_PERMISSION_LEVEL = 1

class BotDatabase:
	def __init__(self, path: Path = DB_PATH):
		self.path = path
		self.conn = sqlite3.connect(self.path)
		self.conn.row_factory = sqlite3.Row
		self.conn.execute("PRAGMA foreign_keys = ON")
		self.setup()
		self.migrate_pressure_scale()

	def setup(self):
		self.conn.executescript(
			"""
			CREATE TABLE IF NOT EXISTS guild_settings (
				guild_id INTEGER PRIMARY KEY,
				enabled INTEGER NOT NULL DEFAULT 0,
				log_channel_id INTEGER,
				role_id INTEGER,
				moderator_role_id INTEGER,
				timeout_log_channel_id INTEGER,
				detection_threshold INTEGER NOT NULL DEFAULT 10,
				created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
				updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
			);

			CREATE TABLE IF NOT EXISTS manager_roles (
				guild_id INTEGER NOT NULL,
				role_id INTEGER NOT NULL,
				PRIMARY KEY (guild_id, role_id),
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS moderator_roles (
				guild_id INTEGER NOT NULL,
				role_id INTEGER NOT NULL,
				permission_level INTEGER NOT NULL CHECK (permission_level >= 1),
				PRIMARY KEY (guild_id, role_id),
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS moderation_permission_levels (
				guild_id INTEGER NOT NULL,
				feature TEXT NOT NULL,
				permission_level INTEGER NOT NULL DEFAULT 1 CHECK (permission_level >= 1),
				PRIMARY KEY (guild_id, feature),
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS channel_blacklist (
				guild_id INTEGER NOT NULL,
				channel_id INTEGER NOT NULL,
				PRIMARY KEY (guild_id, channel_id),
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS guild_keywords (
				id INTEGER PRIMARY KEY AUTOINCREMENT,
				guild_id INTEGER NOT NULL,
				keyword TEXT NOT NULL,
				points INTEGER NOT NULL,
				UNIQUE (guild_id, keyword),
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS keyword_aliases (
				id INTEGER PRIMARY KEY AUTOINCREMENT,
				keyword_id INTEGER NOT NULL,
				alias TEXT NOT NULL,
				UNIQUE (keyword_id, alias),
				FOREIGN KEY (keyword_id) REFERENCES guild_keywords(id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS guild_feature_flags (
				guild_id INTEGER NOT NULL,
				feature TEXT NOT NULL,
				enabled INTEGER NOT NULL DEFAULT 0,
				PRIMARY KEY (guild_id, feature),
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS ocr_moderation_settings (
				guild_id INTEGER PRIMARY KEY,
				review_enabled INTEGER NOT NULL DEFAULT 0,
				review_channel_id INTEGER,
				automatic_action TEXT NOT NULL DEFAULT 'none'
					CHECK (automatic_action IN ('none', 'ban', 'kick_with_message')),
				direct_message TEXT,
				updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS ocr_moderation_reviews (
				review_id INTEGER PRIMARY KEY AUTOINCREMENT,
				guild_id INTEGER NOT NULL,
				target_user_id INTEGER NOT NULL,
				source_message_id INTEGER NOT NULL,
				source_channel_id INTEGER NOT NULL,
				review_message_id INTEGER NOT NULL UNIQUE,
				review_channel_id INTEGER NOT NULL,
				status TEXT NOT NULL DEFAULT 'pending',
				action TEXT,
				acted_by INTEGER,
				created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
				acted_at TEXT,
				UNIQUE (guild_id, source_message_id),
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS schema_metadata (
				key TEXT PRIMARY KEY,
				value TEXT NOT NULL
			);

			CREATE TABLE IF NOT EXISTS pressure_settings (
				guild_id INTEGER PRIMARY KEY,
				enabled INTEGER NOT NULL DEFAULT 0,
				log_channel_id INTEGER,
				threshold INTEGER NOT NULL DEFAULT 100,
				decay_per_second REAL NOT NULL DEFAULT 3.3,
				base_pressure INTEGER NOT NULL DEFAULT 10,
				attachment_pressure INTEGER NOT NULL DEFAULT 15,
				additional_image_pressure INTEGER NOT NULL DEFAULT 15,
				embed_pressure INTEGER NOT NULL DEFAULT 15,
				mention_pressure INTEGER NOT NULL DEFAULT 10,
				link_pressure INTEGER NOT NULL DEFAULT 15,
				duplicate_pressure INTEGER NOT NULL DEFAULT 35,
				new_member_pressure INTEGER NOT NULL DEFAULT 20,
				line_pressure INTEGER NOT NULL DEFAULT 5,
				solo_emote_pressure INTEGER NOT NULL DEFAULT 30,
				gif_pressure INTEGER NOT NULL DEFAULT 50,
				banned_word_pressure INTEGER NOT NULL DEFAULT 500,
				new_member_hours INTEGER NOT NULL DEFAULT 24,
				delete_message INTEGER NOT NULL DEFAULT 0,
				give_role INTEGER NOT NULL DEFAULT 0,
				updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS pressure_channel_thresholds (
				guild_id INTEGER NOT NULL,
				channel_id INTEGER NOT NULL,
				threshold INTEGER NOT NULL,
				PRIMARY KEY (guild_id, channel_id),
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS pressure_banned_words (
				guild_id INTEGER NOT NULL,
				word TEXT NOT NULL,
				PRIMARY KEY (guild_id, word),
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS temporary_roles (
				guild_id INTEGER NOT NULL,
				user_id INTEGER NOT NULL,
				role_id INTEGER NOT NULL,
				expires_at INTEGER NOT NULL,
				reason TEXT NOT NULL DEFAULT '',
				created_at INTEGER NOT NULL,
				PRIMARY KEY (guild_id, user_id, role_id)
			);

			CREATE TABLE IF NOT EXISTS territory_settings (
				guild_id INTEGER PRIMARY KEY,
				enabled INTEGER NOT NULL DEFAULT 0,
				update_interval_minutes INTEGER NOT NULL DEFAULT 60,
				updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS territory_channel_blacklist (
				guild_id INTEGER NOT NULL,
				channel_id INTEGER NOT NULL,
				PRIMARY KEY (guild_id, channel_id),
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS territory_channel_state (
				guild_id INTEGER NOT NULL,
				channel_id INTEGER NOT NULL,
				last_managed_line TEXT NOT NULL,
				line_created INTEGER NOT NULL DEFAULT 0,
				PRIMARY KEY (guild_id, channel_id),
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS recycle_settings (
				guild_id INTEGER PRIMARY KEY,
				enabled INTEGER NOT NULL DEFAULT 0,
				channel_id INTEGER,
				checkpoint_message_id INTEGER,
				reply_fallback INTEGER NOT NULL DEFAULT 0,
				ignore_replies INTEGER NOT NULL DEFAULT 0,
				history_days INTEGER NOT NULL DEFAULT 30,
				updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS recycle_url_signatures (
				guild_id INTEGER NOT NULL,
				channel_id INTEGER NOT NULL,
				signature TEXT NOT NULL,
				first_message_id INTEGER NOT NULL,
				PRIMARY KEY (guild_id, channel_id, signature)
			);

			CREATE TABLE IF NOT EXISTS recycle_image_hashes (
				guild_id INTEGER NOT NULL,
				channel_id INTEGER NOT NULL,
				phash TEXT NOT NULL,
				first_message_id INTEGER NOT NULL,
				PRIMARY KEY (guild_id, channel_id, phash)
			);

			CREATE TABLE IF NOT EXISTS recycle_image_hash_buckets (
				guild_id INTEGER NOT NULL,
				channel_id INTEGER NOT NULL,
				bucket_index INTEGER NOT NULL,
				bucket_value TEXT NOT NULL,
				phash TEXT NOT NULL,
				PRIMARY KEY (guild_id, channel_id, bucket_index, bucket_value, phash)
			);

			CREATE INDEX IF NOT EXISTS recycle_image_hash_bucket_lookup
			ON recycle_image_hash_buckets (
				guild_id, channel_id, bucket_index, bucket_value
			);

			CREATE TABLE IF NOT EXISTS recycle_processed_messages (
				guild_id INTEGER NOT NULL,
				channel_id INTEGER NOT NULL,
				message_id INTEGER NOT NULL,
				PRIMARY KEY (guild_id, channel_id, message_id)
			);

			CREATE TABLE IF NOT EXISTS relay_settings (
				guild_id INTEGER PRIMARY KEY,
				enabled INTEGER NOT NULL DEFAULT 0,
				updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS relay_routes (
				route_id INTEGER PRIMARY KEY AUTOINCREMENT,
				guild_id INTEGER NOT NULL,
				source_guild_id INTEGER NOT NULL,
				source_channel_id INTEGER NOT NULL,
				target_thread_id INTEGER NOT NULL,
				created_by INTEGER NOT NULL,
				created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
				UNIQUE (guild_id, source_channel_id, target_thread_id),
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE INDEX IF NOT EXISTS relay_route_source_lookup
			ON relay_routes (source_channel_id);

			CREATE TABLE IF NOT EXISTS relay_deliveries (
				route_id INTEGER NOT NULL,
				source_message_id INTEGER NOT NULL,
				target_message_id INTEGER NOT NULL,
				delivered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
				PRIMARY KEY (route_id, source_message_id),
				FOREIGN KEY (route_id) REFERENCES relay_routes(route_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS respond_settings (
				guild_id INTEGER PRIMARY KEY,
				enabled INTEGER NOT NULL DEFAULT 0,
				updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS auto_responses (
				response_id INTEGER PRIMARY KEY AUTOINCREMENT,
				guild_id INTEGER NOT NULL,
				response_text TEXT NOT NULL,
				delete_after_seconds INTEGER NOT NULL DEFAULT 0
					CHECK (delete_after_seconds >= 0),
				created_by INTEGER NOT NULL,
				created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE INDEX IF NOT EXISTS auto_response_guild_lookup
			ON auto_responses (guild_id);

			CREATE TABLE IF NOT EXISTS auto_response_triggers (
				trigger_id INTEGER PRIMARY KEY AUTOINCREMENT,
				response_id INTEGER NOT NULL,
				trigger_text TEXT NOT NULL,
				is_regex INTEGER NOT NULL DEFAULT 0,
				response_chance REAL NOT NULL DEFAULT 1.0
					CHECK (response_chance >= 0.0 AND response_chance <= 1.0),
				cooldown_seconds INTEGER NOT NULL DEFAULT 0 CHECK (cooldown_seconds >= 0),
				last_responded_at REAL,
				created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
				UNIQUE (response_id, trigger_text, is_regex),
				FOREIGN KEY (response_id) REFERENCES auto_responses(response_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS auto_response_sticker_triggers (
				sticker_trigger_id INTEGER PRIMARY KEY AUTOINCREMENT,
				response_id INTEGER NOT NULL,
				sticker_id INTEGER NOT NULL,
				response_chance REAL NOT NULL DEFAULT 1.0
					CHECK (response_chance >= 0.0 AND response_chance <= 1.0),
				cooldown_seconds INTEGER NOT NULL DEFAULT 0 CHECK (cooldown_seconds >= 0),
				last_responded_at REAL,
				created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
				UNIQUE (response_id, sticker_id),
				FOREIGN KEY (response_id) REFERENCES auto_responses(response_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS suffix_settings (
				guild_id INTEGER PRIMARY KEY,
				enabled INTEGER NOT NULL DEFAULT 0,
				updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS suffix_rules (
				rule_id INTEGER PRIMARY KEY AUTOINCREMENT,
				guild_id INTEGER NOT NULL,
				suffix TEXT NOT NULL,
				role_id INTEGER NOT NULL,
				created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
				UNIQUE (guild_id, role_id),
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);

			CREATE TABLE IF NOT EXISTS suffix_member_state (
				guild_id INTEGER NOT NULL,
				user_id INTEGER NOT NULL,
				base_nickname TEXT,
				managed_nickname TEXT NOT NULL,
				applied_suffix TEXT NOT NULL,
				PRIMARY KEY (guild_id, user_id),
				FOREIGN KEY (guild_id) REFERENCES guild_settings(guild_id) ON DELETE CASCADE
			);
			"""
		)
		self.add_missing_guild_columns()
		self.migrate_ocr_review_role()
		self.migrate_moderator_roles()
		self.seed_moderation_permission_levels()
		self.prepare_ocr_review_deduplication()
		self.add_missing_pressure_columns()
		self.add_missing_territory_columns()
		self.add_missing_recycle_columns()
		self.add_missing_respond_columns()
		self.conn.commit()

	def add_missing_guild_columns(self):
		rows = self.conn.execute("PRAGMA table_info(guild_settings)").fetchall()
		existing = {row["name"] for row in rows}
		columns = {
			"single_image_max_messages": "INTEGER NOT NULL DEFAULT 0",
			"single_image_lookback_days": "INTEGER NOT NULL DEFAULT 7",
			"moderator_role_id": "INTEGER",
			"timeout_log_channel_id": "INTEGER",
		}
		for column, definition in columns.items():
			if column not in existing:
				self.conn.execute(f"ALTER TABLE guild_settings ADD COLUMN {column} {definition}")

	def migrate_ocr_review_role(self):
		rows = self.conn.execute("PRAGMA table_info(ocr_moderation_settings)").fetchall()
		if "review_role_id" not in {row["name"] for row in rows}:
			return
		self.conn.execute(
			"""
			UPDATE guild_settings
			SET moderator_role_id = (
				SELECT review_role_id FROM ocr_moderation_settings
				WHERE ocr_moderation_settings.guild_id = guild_settings.guild_id
			)
			WHERE moderator_role_id IS NULL
				AND EXISTS (
					SELECT 1 FROM ocr_moderation_settings
					WHERE ocr_moderation_settings.guild_id = guild_settings.guild_id
						AND review_role_id IS NOT NULL
				)
			"""
		)
		self.conn.execute(
			"UPDATE ocr_moderation_settings SET review_role_id = NULL"
		)

	def migrate_moderator_roles(self):
		self.conn.execute(
			"""
			INSERT OR IGNORE INTO moderator_roles (guild_id, role_id, permission_level)
			SELECT guild_id, moderator_role_id, 1
			FROM guild_settings
			WHERE moderator_role_id IS NOT NULL
			"""
		)
		self.conn.execute(
			"UPDATE guild_settings SET moderator_role_id = NULL"
		)

	def seed_moderation_permission_levels(self):
		for feature in (
			MODERATION_PERMISSION_OCR_REVIEW,
			MODERATION_PERMISSION_NAMELESS,
			MODERATION_PERMISSION_TALK,
		):
			self.conn.execute(
				"""
				INSERT OR IGNORE INTO moderation_permission_levels (
					guild_id, feature, permission_level
				)
				SELECT guild_id, ?, ? FROM guild_settings
				""",
				(feature, DEFAULT_MODERATION_PERMISSION_LEVEL),
			)

	def prepare_ocr_review_deduplication(self):
		self.conn.execute(
			"""
			UPDATE ocr_moderation_reviews
			SET status = 'superseded', action = 'deduplicated'
			WHERE status = 'pending'
				AND review_id NOT IN (
					SELECT MIN(review_id)
					FROM ocr_moderation_reviews
					WHERE status = 'pending'
					GROUP BY guild_id, target_user_id
				)
			"""
		)
		self.conn.execute(
			"""
			CREATE UNIQUE INDEX IF NOT EXISTS ocr_pending_review_per_user
			ON ocr_moderation_reviews (guild_id, target_user_id)
			WHERE status = 'pending'
			"""
		)

	def add_missing_pressure_columns(self):
		rows = self.conn.execute("PRAGMA table_info(pressure_settings)").fetchall()
		existing = {row["name"] for row in rows}
		columns = {
			"log_channel_id": "INTEGER",
			"additional_image_pressure": "INTEGER NOT NULL DEFAULT 15",
			"line_pressure": "INTEGER NOT NULL DEFAULT 5",
			"solo_emote_pressure": "INTEGER NOT NULL DEFAULT 30",
			"gif_pressure": "INTEGER NOT NULL DEFAULT 50",
			"banned_word_pressure": "INTEGER NOT NULL DEFAULT 500",
			"role_duration_seconds": "INTEGER NOT NULL DEFAULT 3600",
		}
		for column, definition in columns.items():
			if column not in existing:
				self.conn.execute(f"ALTER TABLE pressure_settings ADD COLUMN {column} {definition}")
				if column == "additional_image_pressure":
					self.conn.execute(
						"UPDATE pressure_settings "
						"SET additional_image_pressure = attachment_pressure"
					)

	def add_missing_territory_columns(self):
		rows = self.conn.execute("PRAGMA table_info(territory_settings)").fetchall()
		existing = {row["name"] for row in rows}
		if "enabled" not in existing:
			self.conn.execute(
				"ALTER TABLE territory_settings ADD COLUMN enabled INTEGER NOT NULL DEFAULT 0"
			)

	def add_missing_recycle_columns(self):
		rows = self.conn.execute("PRAGMA table_info(recycle_settings)").fetchall()
		existing = {row["name"] for row in rows}
		columns = {
			"reply_fallback": "INTEGER NOT NULL DEFAULT 0",
			"ignore_replies": "INTEGER NOT NULL DEFAULT 0",
			"history_days": "INTEGER NOT NULL DEFAULT 30",
		}
		for column, definition in columns.items():
			if column not in existing:
				self.conn.execute(
					f"ALTER TABLE recycle_settings ADD COLUMN {column} {definition}"
				)
		if "history_days" not in existing:
			for table in (
				"recycle_url_signatures",
				"recycle_image_hashes",
				"recycle_image_hash_buckets",
				"recycle_processed_messages",
			):
				self.conn.execute(f"DELETE FROM {table}")
			self.conn.execute("UPDATE recycle_settings SET checkpoint_message_id = NULL")

	def add_missing_respond_columns(self):
		rows = self.conn.execute("PRAGMA table_info(auto_responses)").fetchall()
		existing = {row["name"] for row in rows}
		if "delete_after_seconds" not in existing:
			self.conn.execute(
				"ALTER TABLE auto_responses ADD COLUMN "
				"delete_after_seconds INTEGER NOT NULL DEFAULT 0"
			)

	def get_metadata(self, key: str) -> Optional[str]:
		row = self.conn.execute(
			"SELECT value FROM schema_metadata WHERE key = ?",
			(key,),
		).fetchone()
		return row["value"] if row else None

	def set_metadata(self, key: str, value: str):
		self.conn.execute(
			"""
			INSERT INTO schema_metadata (key, value)
			VALUES (?, ?)
			ON CONFLICT(key) DO UPDATE SET value = excluded.value
			""",
			(key, value),
		)
		self.conn.commit()

	def migrate_pressure_scale(self):
		if self.get_metadata("pressure_scale") == "whole_v1":
			self.migrate_pressure_defaults()
			return

		pressure_columns = [
			"threshold",
			"base_pressure",
			"attachment_pressure",
			"additional_image_pressure",
			"embed_pressure",
			"mention_pressure",
			"link_pressure",
			"duplicate_pressure",
			"new_member_pressure",
		]
		for column in pressure_columns:
			self.conn.execute(
				f"UPDATE pressure_settings SET {column} = CAST(ROUND({column} * 10) AS INTEGER)"
			)
		self.conn.execute(
			"UPDATE pressure_channel_thresholds SET threshold = CAST(ROUND(threshold * 10) AS INTEGER)"
		)
		self.set_metadata("pressure_scale", "whole_v1")
		self.migrate_pressure_defaults()

	def migrate_pressure_defaults(self):
		if self.get_metadata("pressure_defaults") == "spec_v2":
			return

		self.conn.execute(
			"""
			UPDATE pressure_settings
			SET
				threshold = 100,
				decay_per_second = 3.3,
				base_pressure = 10,
				attachment_pressure = 15,
				additional_image_pressure = 15,
				embed_pressure = 15,
				mention_pressure = 10,
				link_pressure = 15,
				duplicate_pressure = 35,
				line_pressure = 5,
				solo_emote_pressure = 30,
				gif_pressure = 50,
				banned_word_pressure = 500,
				role_duration_seconds = 3600
			"""
		)
		self.set_metadata("pressure_defaults", "spec_v2")

	def ensure_guild(self, guild_id: int, seed_defaults: bool = True):
		result = self.conn.execute(
			"INSERT OR IGNORE INTO guild_settings (guild_id) VALUES (?)",
			(guild_id,),
		)
		created = result.rowcount > 0
		self.conn.execute(
			"INSERT OR IGNORE INTO pressure_settings (guild_id) VALUES (?)",
			(guild_id,),
		)
		self.conn.execute(
			"INSERT OR IGNORE INTO territory_settings (guild_id) VALUES (?)",
			(guild_id,),
		)
		self.conn.execute(
			"INSERT OR IGNORE INTO recycle_settings (guild_id) VALUES (?)",
			(guild_id,),
		)
		self.conn.execute(
			"INSERT OR IGNORE INTO relay_settings (guild_id) VALUES (?)",
			(guild_id,),
		)
		self.conn.execute(
			"INSERT OR IGNORE INTO respond_settings (guild_id) VALUES (?)",
			(guild_id,),
		)
		self.conn.execute(
			"INSERT OR IGNORE INTO suffix_settings (guild_id) VALUES (?)",
			(guild_id,),
		)
		self.conn.execute(
			"INSERT OR IGNORE INTO ocr_moderation_settings (guild_id) VALUES (?)",
			(guild_id,),
		)
		for feature in (
			MODERATION_PERMISSION_OCR_REVIEW,
			MODERATION_PERMISSION_NAMELESS,
			MODERATION_PERMISSION_TALK,
		):
			self.conn.execute(
				"""
				INSERT OR IGNORE INTO moderation_permission_levels (
					guild_id, feature, permission_level
				) VALUES (?, ?, ?)
				""",
				(guild_id, feature, DEFAULT_MODERATION_PERMISSION_LEVEL),
			)
		if created and seed_defaults:
			self.seed_default_guild(guild_id)
		self.conn.commit()

	def seed_default_guild(self, guild_id: int):
		self.conn.execute(
			"""
			UPDATE guild_settings
			SET enabled = 0,
				log_channel_id = NULL,
				role_id = NULL,
				detection_threshold = ?,
				single_image_max_messages = ?,
				single_image_lookback_days = ?,
				updated_at = CURRENT_TIMESTAMP
			WHERE guild_id = ?
			""",
			(
				DEFAULT_DETECTION_THRESHOLD,
				DEFAULT_OCR_SINGLE_IMAGE_MAX_MESSAGES,
				DEFAULT_OCR_SINGLE_IMAGE_LOOKBACK_DAYS,
				guild_id,
			),
		)

		pressure_updates = {
			key: int(bool(value)) if key in {"enabled", "delete_message", "give_role"} else value
			for key, value in DEFAULT_PRESSURE_SETTINGS.items()
		}
		assignments = ", ".join(f"{key} = ?" for key in pressure_updates)
		self.conn.execute(
			f"UPDATE pressure_settings SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE guild_id = ?",
			[*pressure_updates.values(), guild_id],
		)

		for keyword, data in DEFAULT_OCR_KEYWORDS.items():
			self.insert_keyword(guild_id, keyword, data["points"], data.get("aliases", []))

		for word in DEFAULT_PRESSURE_BANNED_WORDS:
			self.conn.execute(
				"INSERT OR IGNORE INTO pressure_banned_words (guild_id, word) VALUES (?, ?)",
				(guild_id, word),
			)

	def update_guild_settings(self, guild_id: int, **values):
		self.ensure_guild(guild_id)
		allowed = {
			"enabled",
			"log_channel_id",
			"role_id",
			"timeout_log_channel_id",
			"detection_threshold",
			"single_image_max_messages",
			"single_image_lookback_days",
		}
		updates = {key: value for key, value in values.items() if key in allowed}
		if not updates:
			return

		for key in ("enabled",):
			if key in updates:
				updates[key] = int(bool(updates[key]))

		assignments = ", ".join(f"{key} = ?" for key in updates)
		params = list(updates.values()) + [guild_id]
		self.conn.execute(
			f"UPDATE guild_settings SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE guild_id = ?",
			params,
		)
		self.conn.commit()

	def get_guild_settings(self, guild_id: int) -> Optional[dict]:
		row = self.conn.execute(
			"SELECT * FROM guild_settings WHERE guild_id = ?",
			(guild_id,),
		).fetchone()
		if not row:
			return None

		return {
			"guild_id": row["guild_id"],
			"enabled": bool(row["enabled"]),
			"log_channel_id": row["log_channel_id"],
			"role_id": row["role_id"],
			"timeout_log_channel_id": row["timeout_log_channel_id"],
			"detection_threshold": row["detection_threshold"],
			"single_image_max_messages": row["single_image_max_messages"],
			"single_image_lookback_days": row["single_image_lookback_days"],
			"channel_blacklist": self.get_blacklisted_channels(guild_id),
			"keywords": self.get_keywords(guild_id),
			"features": self.get_feature_flags(guild_id),
			"ocr_moderation": self.get_ocr_moderation_settings(guild_id),
			"manager_roles": self.get_manager_roles(guild_id),
			"moderator_roles": self.get_moderator_roles(guild_id),
			"moderation_permission_levels": self.get_moderation_permission_levels(guild_id),
			"pressure": self.get_pressure_settings(guild_id),
			"territory": self.get_territory_settings(guild_id),
			"recycle": self.get_recycle_settings(guild_id),
			"relay": self.get_relay_settings(guild_id),
			"respond": self.get_respond_settings(guild_id),
			"suffix": self.get_suffix_settings(guild_id),
		}

	def get_shared_settings(self, guild_id: int) -> Optional[dict]:
		row = self.conn.execute(
			"SELECT guild_id, log_channel_id, role_id, "
			"timeout_log_channel_id "
			"FROM guild_settings WHERE guild_id = ?",
			(guild_id,),
		).fetchone()
		if not row:
			return None
		return dict(row)

	def get_ocr_settings(self, guild_id: int) -> Optional[dict]:
		row = self.conn.execute(
			"""
			SELECT guild_id, enabled, log_channel_id, role_id, detection_threshold,
			       single_image_max_messages, single_image_lookback_days
			FROM guild_settings WHERE guild_id = ?
			""",
			(guild_id,),
		).fetchone()
		if not row:
			return None
		return {
			**dict(row),
			"enabled": bool(row["enabled"]),
			"channel_blacklist": self.get_blacklisted_channels(guild_id),
			"keywords": self.get_keywords(guild_id),
			"features": self.get_feature_flags(guild_id),
			"moderation": self.get_ocr_moderation_settings(guild_id),
		}

	def get_ocr_moderation_settings(self, guild_id: int) -> dict:
		self.ensure_guild(guild_id)
		row = self.conn.execute(
			"""
			SELECT review_enabled, review_channel_id,
				automatic_action, direct_message
			FROM ocr_moderation_settings WHERE guild_id = ?
			""",
			(guild_id,),
		).fetchone()
		return {
			"review_enabled": bool(row["review_enabled"]),
			"review_channel_id": row["review_channel_id"],
			"automatic_action": row["automatic_action"],
			"direct_message": row["direct_message"],
		}

	def update_ocr_moderation_settings(self, guild_id: int, **values):
		self.ensure_guild(guild_id)
		allowed = {
			"review_enabled",
			"review_channel_id",
			"automatic_action",
			"direct_message",
		}
		updates = {key: value for key, value in values.items() if key in allowed}
		if not updates:
			return
		if "review_enabled" in updates:
			updates["review_enabled"] = int(bool(updates["review_enabled"]))
		if "automatic_action" in updates and updates["automatic_action"] not in {
			"none", "ban", "kick_with_message",
		}:
			raise ValueError("Unknown OCR automatic moderation action.")
		assignments = ", ".join(f"{key} = ?" for key in updates)
		self.conn.execute(
			f"""
			UPDATE ocr_moderation_settings
			SET {assignments}, updated_at = CURRENT_TIMESTAMP
			WHERE guild_id = ?
			""",
			[*updates.values(), guild_id],
		)
		self.conn.commit()

	def create_ocr_moderation_review(
		self,
		guild_id: int,
		target_user_id: int,
		source_message_id: int,
		source_channel_id: int,
		review_message_id: int,
		review_channel_id: int,
	) -> int:
		result = self.conn.execute(
			"""
			INSERT INTO ocr_moderation_reviews (
				guild_id, target_user_id, source_message_id, source_channel_id,
				review_message_id, review_channel_id
			) VALUES (?, ?, ?, ?, ?, ?)
			ON CONFLICT(guild_id, source_message_id) DO UPDATE SET
				target_user_id = excluded.target_user_id,
				source_channel_id = excluded.source_channel_id,
				review_message_id = excluded.review_message_id,
				review_channel_id = excluded.review_channel_id,
				status = 'pending', action = NULL, acted_by = NULL, acted_at = NULL
			""",
			(
				guild_id, target_user_id, source_message_id, source_channel_id,
				review_message_id, review_channel_id,
			),
		)
		self.conn.commit()
		return result.lastrowid

	def get_ocr_moderation_review(self, review_message_id: int) -> Optional[dict]:
		row = self.conn.execute(
			"""
			SELECT review_id, guild_id, target_user_id, source_message_id,
				source_channel_id, review_message_id, review_channel_id,
				status, action, acted_by, created_at, acted_at
			FROM ocr_moderation_reviews WHERE review_message_id = ?
			""",
			(review_message_id,),
		).fetchone()
		return dict(row) if row else None

	def get_pending_ocr_moderation_review(
		self,
		guild_id: int,
		target_user_id: int,
	) -> Optional[dict]:
		row = self.conn.execute(
			"""
			SELECT review_id, guild_id, target_user_id, source_message_id,
				source_channel_id, review_message_id, review_channel_id,
				status, action, acted_by, created_at, acted_at
			FROM ocr_moderation_reviews
			WHERE guild_id = ? AND target_user_id = ? AND status = 'pending'
			ORDER BY review_id
			LIMIT 1
			""",
			(guild_id, target_user_id),
		).fetchone()
		return dict(row) if row else None

	def complete_ocr_moderation_review(
		self,
		review_id: int,
		action: str,
		acted_by: int,
	) -> bool:
		result = self.conn.execute(
			"""
			UPDATE ocr_moderation_reviews
			SET status = 'completed', action = ?, acted_by = ?, acted_at = CURRENT_TIMESTAMP
			WHERE review_id = ? AND status = 'pending'
			""",
			(action, acted_by, review_id),
		)
		self.conn.commit()
		return result.rowcount > 0

	def get_recycle_settings(self, guild_id: int) -> dict:
		self.ensure_guild(guild_id)
		row = self.conn.execute(
			"""
			SELECT enabled, channel_id, checkpoint_message_id, reply_fallback,
				ignore_replies, history_days
			FROM recycle_settings WHERE guild_id = ?
			""",
			(guild_id,),
		).fetchone()
		return {
			"enabled": bool(row["enabled"]),
			"channel_id": row["channel_id"],
			"checkpoint_message_id": row["checkpoint_message_id"],
			"reply_fallback": bool(row["reply_fallback"]),
			"ignore_replies": bool(row["ignore_replies"]),
			"history_days": row["history_days"],
		}

	def set_recycle_enabled(self, guild_id: int, enabled: bool):
		self.ensure_guild(guild_id)
		self.conn.execute(
			"""
			UPDATE recycle_settings
			SET enabled = ?, updated_at = CURRENT_TIMESTAMP
			WHERE guild_id = ?
			""",
			(int(bool(enabled)), guild_id),
		)
		self.conn.commit()

	def set_recycle_reply_fallback(self, guild_id: int, enabled: bool):
		self.ensure_guild(guild_id)
		self.conn.execute(
			"""
			UPDATE recycle_settings
			SET reply_fallback = ?, updated_at = CURRENT_TIMESTAMP
			WHERE guild_id = ?
			""",
			(int(bool(enabled)), guild_id),
		)
		self.conn.commit()

	def set_recycle_ignore_replies(self, guild_id: int, enabled: bool):
		self.ensure_guild(guild_id)
		self.conn.execute(
			"""
			UPDATE recycle_settings
			SET ignore_replies = ?, updated_at = CURRENT_TIMESTAMP
			WHERE guild_id = ?
			""",
			(int(bool(enabled)), guild_id),
		)
		self.conn.commit()

	def clear_recycle_index(self, guild_id: int):
		for table in (
			"recycle_url_signatures",
			"recycle_image_hashes",
			"recycle_image_hash_buckets",
			"recycle_processed_messages",
		):
			self.conn.execute(f"DELETE FROM {table} WHERE guild_id = ?", (guild_id,))

	def set_recycle_history_days(self, guild_id: int, days: int) -> bool:
		if days < 1:
			raise ValueError("Recycle history must be at least one day.")
		self.ensure_guild(guild_id)
		if self.get_recycle_settings(guild_id)["history_days"] == days:
			return False
		self.clear_recycle_index(guild_id)
		self.conn.execute(
			"""
			UPDATE recycle_settings
			SET history_days = ?, checkpoint_message_id = NULL,
				updated_at = CURRENT_TIMESTAMP
			WHERE guild_id = ?
			""",
			(days, guild_id),
		)
		self.conn.commit()
		return True

	def set_recycle_channel(self, guild_id: int, channel_id: int):
		self.ensure_guild(guild_id)
		current = self.get_recycle_settings(guild_id)
		if current["channel_id"] == channel_id:
			return
		self.clear_recycle_index(guild_id)
		self.conn.execute(
			"""
			UPDATE recycle_settings
			SET channel_id = ?, checkpoint_message_id = NULL,
				updated_at = CURRENT_TIMESTAMP
			WHERE guild_id = ?
			""",
			(channel_id, guild_id),
		)
		self.conn.commit()

	def update_recycle_checkpoint(self, guild_id: int, message_id: int):
		self.ensure_guild(guild_id)
		self.conn.execute(
			"""
			UPDATE recycle_settings
			SET checkpoint_message_id = CASE
					WHEN checkpoint_message_id IS NULL OR checkpoint_message_id < ? THEN ?
					ELSE checkpoint_message_id
				END,
				updated_at = CURRENT_TIMESTAMP
			WHERE guild_id = ?
			""",
			(message_id, message_id, guild_id),
		)
		self.conn.commit()

	def get_relay_settings(self, guild_id: int) -> dict:
		self.ensure_guild(guild_id)
		row = self.conn.execute(
			"SELECT enabled FROM relay_settings WHERE guild_id = ?",
			(guild_id,),
		).fetchone()
		return {
			"enabled": bool(row["enabled"]),
			"routes": self.get_relay_routes(guild_id),
		}

	def set_relay_enabled(self, guild_id: int, enabled: bool):
		self.ensure_guild(guild_id)
		self.conn.execute(
			"""
			UPDATE relay_settings
			SET enabled = ?, updated_at = CURRENT_TIMESTAMP
			WHERE guild_id = ?
			""",
			(int(bool(enabled)), guild_id),
		)
		self.conn.commit()

	def get_relay_routes(self, guild_id: int) -> list[dict]:
		rows = self.conn.execute(
			"""
			SELECT route_id, guild_id, source_guild_id, source_channel_id,
				target_thread_id, created_by, created_at
			FROM relay_routes
			WHERE guild_id = ?
			ORDER BY route_id
			""",
			(guild_id,),
		).fetchall()
		return [dict(row) for row in rows]

	def get_active_relay_routes(self, source_channel_id: int) -> list[dict]:
		rows = self.conn.execute(
			"""
			SELECT r.route_id, r.guild_id, r.source_guild_id, r.source_channel_id,
				r.target_thread_id, r.created_by, r.created_at
			FROM relay_routes r
			JOIN relay_settings s ON s.guild_id = r.guild_id
			WHERE r.source_channel_id = ? AND s.enabled = 1
			ORDER BY r.route_id
			""",
			(source_channel_id,),
		).fetchall()
		return [dict(row) for row in rows]

	def add_relay_route(
		self,
		guild_id: int,
		source_guild_id: int,
		source_channel_id: int,
		target_thread_id: int,
		created_by: int,
	) -> int:
		self.ensure_guild(guild_id)
		try:
			result = self.conn.execute(
				"""
				INSERT INTO relay_routes (
					guild_id, source_guild_id, source_channel_id,
					target_thread_id, created_by
				) VALUES (?, ?, ?, ?, ?)
				""",
				(
					guild_id, source_guild_id, source_channel_id,
					target_thread_id, created_by,
				),
			)
		except sqlite3.IntegrityError as exc:
			raise ValueError("That relay route already exists.") from exc
		self.conn.commit()
		return result.lastrowid

	def remove_relay_route(self, guild_id: int, route_id: int) -> bool:
		result = self.conn.execute(
			"DELETE FROM relay_routes WHERE guild_id = ? AND route_id = ?",
			(guild_id, route_id),
		)
		self.conn.commit()
		return result.rowcount > 0

	def relay_delivery_exists(self, route_id: int, source_message_id: int) -> bool:
		row = self.conn.execute(
			"""
			SELECT 1 FROM relay_deliveries
			WHERE route_id = ? AND source_message_id = ?
			""",
			(route_id, source_message_id),
		).fetchone()
		return row is not None

	def mark_relay_delivery(
		self,
		route_id: int,
		source_message_id: int,
		target_message_id: int,
	):
		self.conn.execute(
			"""
			INSERT OR IGNORE INTO relay_deliveries (
				route_id, source_message_id, target_message_id
			) VALUES (?, ?, ?)
			""",
			(route_id, source_message_id, target_message_id),
		)
		self.conn.commit()

	def get_respond_settings(self, guild_id: int) -> dict:
		self.ensure_guild(guild_id)
		row = self.conn.execute(
			"SELECT enabled FROM respond_settings WHERE guild_id = ?",
			(guild_id,),
		).fetchone()
		return {
			"enabled": bool(row["enabled"]),
			"responses": self.get_auto_responses(guild_id),
		}

	def set_respond_enabled(self, guild_id: int, enabled: bool):
		self.ensure_guild(guild_id)
		self.conn.execute(
			"""
			UPDATE respond_settings
			SET enabled = ?, updated_at = CURRENT_TIMESTAMP
			WHERE guild_id = ?
			""",
			(int(bool(enabled)), guild_id),
		)
		self.conn.commit()

	def add_auto_response(
		self,
		guild_id: int,
		response_text: str,
		created_by: int,
		delete_after_seconds: int = 0,
	) -> int:
		if delete_after_seconds < 0:
			raise ValueError("Response delete duration cannot be negative.")
		self.ensure_guild(guild_id)
		result = self.conn.execute(
			"""
			INSERT INTO auto_responses (
				guild_id, response_text, delete_after_seconds, created_by
			) VALUES (?, ?, ?, ?)
			""",
			(guild_id, response_text, delete_after_seconds, created_by),
		)
		self.conn.commit()
		return result.lastrowid

	def update_auto_response(
		self,
		guild_id: int,
		response_id: int,
		response_text: Optional[str] = None,
		delete_after_seconds: Optional[int] = None,
	) -> bool:
		if delete_after_seconds is not None and delete_after_seconds < 0:
			raise ValueError("Response delete duration cannot be negative.")
		updates = {}
		if response_text is not None:
			updates["response_text"] = response_text
		if delete_after_seconds is not None:
			updates["delete_after_seconds"] = delete_after_seconds
		if not updates:
			return False
		assignments = ", ".join(f"{key} = ?" for key in updates)
		result = self.conn.execute(
			f"UPDATE auto_responses SET {assignments} "
			"WHERE guild_id = ? AND response_id = ?",
			[*updates.values(), guild_id, response_id],
		)
		self.conn.commit()
		return result.rowcount > 0

	def remove_auto_response(self, guild_id: int, response_id: int) -> bool:
		result = self.conn.execute(
			"DELETE FROM auto_responses WHERE guild_id = ? AND response_id = ?",
			(guild_id, response_id),
		)
		self.conn.commit()
		return result.rowcount > 0

	def get_auto_responses(self, guild_id: int) -> list[dict]:
		response_rows = self.conn.execute(
			"""
			SELECT response_id, response_text, delete_after_seconds,
				created_by, created_at
			FROM auto_responses WHERE guild_id = ? ORDER BY response_id
			""",
			(guild_id,),
		).fetchall()
		responses = []
		for row in response_rows:
			response = dict(row)
			trigger_rows = self.conn.execute(
				"""
				SELECT trigger_id, trigger_text, is_regex, response_chance,
					cooldown_seconds, last_responded_at
				FROM auto_response_triggers
				WHERE response_id = ? ORDER BY trigger_id
				""",
				(row["response_id"],),
			).fetchall()
			response["triggers"] = [
				{
					**dict(trigger),
					"is_regex": bool(trigger["is_regex"]),
				}
				for trigger in trigger_rows
			]
			sticker_rows = self.conn.execute(
				"""
				SELECT sticker_trigger_id, sticker_id, response_chance,
					cooldown_seconds, last_responded_at
				FROM auto_response_sticker_triggers
				WHERE response_id = ? ORDER BY sticker_trigger_id
				""",
				(row["response_id"],),
			).fetchall()
			response["sticker_triggers"] = [dict(trigger) for trigger in sticker_rows]
			responses.append(response)
		return responses

	def add_auto_response_trigger(
		self,
		guild_id: int,
		response_id: int,
		trigger_text: str,
		is_regex: bool,
		response_chance: float,
		cooldown_seconds: int,
	) -> int:
		response = self.conn.execute(
			"SELECT 1 FROM auto_responses WHERE guild_id = ? AND response_id = ?",
			(guild_id, response_id),
		).fetchone()
		if not response:
			raise ValueError("That response does not exist in this server.")
		try:
			result = self.conn.execute(
				"""
				INSERT INTO auto_response_triggers (
					response_id, trigger_text, is_regex,
					response_chance, cooldown_seconds
				) VALUES (?, ?, ?, ?, ?)
				""",
				(
					response_id, trigger_text, int(bool(is_regex)),
					response_chance, cooldown_seconds,
				),
			)
		except sqlite3.IntegrityError as exc:
			raise ValueError("That trigger is already assigned to this response.") from exc
		self.conn.commit()
		return result.lastrowid

	def update_auto_response_trigger(
		self,
		guild_id: int,
		trigger_id: int,
		**values,
	) -> bool:
		allowed = {"trigger_text", "is_regex", "response_chance", "cooldown_seconds"}
		updates = {key: value for key, value in values.items() if key in allowed and value is not None}
		if not updates:
			return False
		if "is_regex" in updates:
			updates["is_regex"] = int(bool(updates["is_regex"]))
		assignments = ", ".join(f"{key} = ?" for key in updates)
		try:
			result = self.conn.execute(
				f"""
				UPDATE auto_response_triggers SET {assignments}
				WHERE trigger_id = ? AND response_id IN (
					SELECT response_id FROM auto_responses WHERE guild_id = ?
				)
				""",
				[*updates.values(), trigger_id, guild_id],
			)
		except sqlite3.IntegrityError as exc:
			raise ValueError("That trigger is already assigned to this response.") from exc
		self.conn.commit()
		return result.rowcount > 0

	def remove_auto_response_trigger(self, guild_id: int, trigger_id: int) -> bool:
		result = self.conn.execute(
			"""
			DELETE FROM auto_response_triggers
			WHERE trigger_id = ? AND response_id IN (
				SELECT response_id FROM auto_responses WHERE guild_id = ?
			)
			""",
			(trigger_id, guild_id),
		)
		self.conn.commit()
		return result.rowcount > 0

	def get_active_response_triggers(self, guild_id: int) -> list[dict]:
		rows = self.conn.execute(
			"""
			SELECT t.trigger_id, t.trigger_text, t.is_regex, t.response_chance,
				t.cooldown_seconds, t.last_responded_at,
				r.response_id, r.response_text, r.delete_after_seconds
			FROM auto_response_triggers t
			JOIN auto_responses r ON r.response_id = t.response_id
			JOIN respond_settings s ON s.guild_id = r.guild_id
			WHERE r.guild_id = ? AND s.enabled = 1
			ORDER BY t.trigger_id
			""",
			(guild_id,),
		).fetchall()
		return [
			{**dict(row), "is_regex": bool(row["is_regex"])}
			for row in rows
		]

	def claim_auto_response_trigger(self, trigger_id: int, responded_at: float) -> bool:
		result = self.conn.execute(
			"""
			UPDATE auto_response_triggers
			SET last_responded_at = ?
			WHERE trigger_id = ?
				AND (
					last_responded_at IS NULL
					OR last_responded_at <= ? - cooldown_seconds
				)
			""",
			(responded_at, trigger_id, responded_at),
		)
		self.conn.commit()
		return result.rowcount > 0

	def add_auto_response_sticker_trigger(
		self,
		guild_id: int,
		response_id: int,
		sticker_id: int,
		response_chance: float,
		cooldown_seconds: int,
	) -> int:
		response = self.conn.execute(
			"SELECT 1 FROM auto_responses WHERE guild_id = ? AND response_id = ?",
			(guild_id, response_id),
		).fetchone()
		if not response:
			raise ValueError("That response does not exist in this server.")
		try:
			result = self.conn.execute(
				"""
				INSERT INTO auto_response_sticker_triggers (
					response_id, sticker_id, response_chance, cooldown_seconds
				) VALUES (?, ?, ?, ?)
				""",
				(response_id, sticker_id, response_chance, cooldown_seconds),
			)
		except sqlite3.IntegrityError as exc:
			raise ValueError("That sticker is already assigned to this response.") from exc
		self.conn.commit()
		return result.lastrowid

	def update_auto_response_sticker_trigger(
		self,
		guild_id: int,
		sticker_trigger_id: int,
		**values,
	) -> bool:
		allowed = {"sticker_id", "response_chance", "cooldown_seconds"}
		updates = {key: value for key, value in values.items() if key in allowed and value is not None}
		if not updates:
			return False
		assignments = ", ".join(f"{key} = ?" for key in updates)
		try:
			result = self.conn.execute(
				f"""
				UPDATE auto_response_sticker_triggers SET {assignments}
				WHERE sticker_trigger_id = ? AND response_id IN (
					SELECT response_id FROM auto_responses WHERE guild_id = ?
				)
				""",
				[*updates.values(), sticker_trigger_id, guild_id],
			)
		except sqlite3.IntegrityError as exc:
			raise ValueError("That sticker is already assigned to this response.") from exc
		self.conn.commit()
		return result.rowcount > 0

	def remove_auto_response_sticker_trigger(
		self,
		guild_id: int,
		sticker_trigger_id: int,
	) -> bool:
		result = self.conn.execute(
			"""
			DELETE FROM auto_response_sticker_triggers
			WHERE sticker_trigger_id = ? AND response_id IN (
				SELECT response_id FROM auto_responses WHERE guild_id = ?
			)
			""",
			(sticker_trigger_id, guild_id),
		)
		self.conn.commit()
		return result.rowcount > 0

	def get_active_response_sticker_triggers(self, guild_id: int) -> list[dict]:
		rows = self.conn.execute(
			"""
			SELECT t.sticker_trigger_id, t.sticker_id, t.response_chance,
				t.cooldown_seconds, t.last_responded_at,
				r.response_id, r.response_text, r.delete_after_seconds
			FROM auto_response_sticker_triggers t
			JOIN auto_responses r ON r.response_id = t.response_id
			JOIN respond_settings s ON s.guild_id = r.guild_id
			WHERE r.guild_id = ? AND s.enabled = 1
			ORDER BY t.sticker_trigger_id
			""",
			(guild_id,),
		).fetchall()
		return [dict(row) for row in rows]

	def claim_auto_response_sticker_trigger(
		self,
		sticker_trigger_id: int,
		responded_at: float,
	) -> bool:
		result = self.conn.execute(
			"""
			UPDATE auto_response_sticker_triggers
			SET last_responded_at = ?
			WHERE sticker_trigger_id = ?
				AND (
					last_responded_at IS NULL
					OR last_responded_at <= ? - cooldown_seconds
				)
			""",
			(responded_at, sticker_trigger_id, responded_at),
		)
		self.conn.commit()
		return result.rowcount > 0

	def get_suffix_settings(self, guild_id: int) -> dict:
		self.ensure_guild(guild_id)
		row = self.conn.execute(
			"SELECT enabled FROM suffix_settings WHERE guild_id = ?",
			(guild_id,),
		).fetchone()
		return {
			"enabled": bool(row["enabled"]),
			"rules": self.get_suffix_rules(guild_id),
		}

	def set_suffix_enabled(self, guild_id: int, enabled: bool):
		self.ensure_guild(guild_id)
		self.conn.execute(
			"""
			UPDATE suffix_settings
			SET enabled = ?, updated_at = CURRENT_TIMESTAMP
			WHERE guild_id = ?
			""",
			(int(bool(enabled)), guild_id),
		)
		self.conn.commit()

	def _validate_suffix(self, suffix: str) -> str:
		suffix = suffix.strip()
		if not suffix:
			raise ValueError("Suffix cannot be empty.")
		if len(suffix) > 30:
			raise ValueError("Suffix cannot exceed 30 characters.")
		return suffix

	def add_suffix_role_rule(self, guild_id: int, role_id: int, suffix: str) -> int:
		self.ensure_guild(guild_id)
		suffix = self._validate_suffix(suffix)
		try:
			result = self.conn.execute(
				"""
				INSERT INTO suffix_rules (guild_id, suffix, role_id)
				VALUES (?, ?, ?)
				""",
				(guild_id, suffix, role_id),
			)
		except sqlite3.IntegrityError as exc:
			raise ValueError("That role already has a suffix rule.") from exc
		self.conn.commit()
		return result.lastrowid

	def set_suffix_role_rule(self, guild_id: int, role_id: int, suffix: str) -> int:
		self.ensure_guild(guild_id)
		suffix = self._validate_suffix(suffix)
		row = self.conn.execute(
			"SELECT rule_id FROM suffix_rules WHERE guild_id = ? AND role_id = ?",
			(guild_id, role_id),
		).fetchone()
		if row:
			self.conn.execute(
				"UPDATE suffix_rules SET suffix = ? WHERE rule_id = ?",
				(suffix, row["rule_id"]),
			)
			self.conn.commit()
			return row["rule_id"]
		return self.add_suffix_role_rule(guild_id, role_id, suffix)

	def get_suffix_rules(self, guild_id: int) -> list[dict]:
		rows = self.conn.execute(
			"""
			SELECT rule_id, guild_id, suffix, role_id, created_at
			FROM suffix_rules WHERE guild_id = ? ORDER BY rule_id
			""",
			(guild_id,),
		).fetchall()
		return [dict(row) for row in rows]

	def get_suffix_rule(self, guild_id: int, rule_id: int) -> Optional[dict]:
		row = self.conn.execute(
			"""
			SELECT rule_id, guild_id, suffix, role_id, created_at
			FROM suffix_rules WHERE guild_id = ? AND rule_id = ?
			""",
			(guild_id, rule_id),
		).fetchone()
		return dict(row) if row else None

	def remove_suffix_rule(self, guild_id: int, rule_id: int) -> bool:
		result = self.conn.execute(
			"DELETE FROM suffix_rules WHERE guild_id = ? AND rule_id = ?",
			(guild_id, rule_id),
		)
		self.conn.commit()
		return result.rowcount > 0

	def remove_suffix_role_rule(self, guild_id: int, role_id: int) -> bool:
		result = self.conn.execute(
			"DELETE FROM suffix_rules WHERE guild_id = ? AND role_id = ?",
			(guild_id, role_id),
		)
		self.conn.commit()
		return result.rowcount > 0

	def get_suffix_member_state(self, guild_id: int, user_id: int) -> Optional[dict]:
		row = self.conn.execute(
			"""
			SELECT guild_id, user_id, base_nickname, managed_nickname, applied_suffix
			FROM suffix_member_state WHERE guild_id = ? AND user_id = ?
			""",
			(guild_id, user_id),
		).fetchone()
		return dict(row) if row else None

	def set_suffix_member_state(
		self,
		guild_id: int,
		user_id: int,
		base_nickname: Optional[str],
		managed_nickname: str,
		applied_suffix: str,
	):
		self.ensure_guild(guild_id)
		self.conn.execute(
			"""
			INSERT INTO suffix_member_state (
				guild_id, user_id, base_nickname, managed_nickname, applied_suffix
			) VALUES (?, ?, ?, ?, ?)
			ON CONFLICT(guild_id, user_id) DO UPDATE SET
				base_nickname = excluded.base_nickname,
				managed_nickname = excluded.managed_nickname,
				applied_suffix = excluded.applied_suffix
			""",
			(guild_id, user_id, base_nickname, managed_nickname, applied_suffix),
		)
		self.conn.commit()

	def remove_suffix_member_state(self, guild_id: int, user_id: int):
		self.conn.execute(
			"DELETE FROM suffix_member_state WHERE guild_id = ? AND user_id = ?",
			(guild_id, user_id),
		)
		self.conn.commit()

	def get_suffix_member_states(self, guild_id: int) -> list[dict]:
		rows = self.conn.execute(
			"""
			SELECT guild_id, user_id, base_nickname, managed_nickname, applied_suffix
			FROM suffix_member_state WHERE guild_id = ? ORDER BY user_id
			""",
			(guild_id,),
		).fetchall()
		return [dict(row) for row in rows]

	def get_territory_settings(self, guild_id: int) -> dict:
		self.ensure_guild(guild_id)
		row = self.conn.execute(
			"SELECT enabled, update_interval_minutes FROM territory_settings WHERE guild_id = ?",
			(guild_id,),
		).fetchone()
		return {
			"enabled": bool(row["enabled"]),
			"update_interval_minutes": row["update_interval_minutes"],
			"channel_blacklist": self.get_territory_blacklist(guild_id),
		}

	def set_territory_enabled(self, guild_id: int, enabled: bool):
		self.ensure_guild(guild_id)
		self.conn.execute(
			"""
			UPDATE territory_settings
			SET enabled = ?, updated_at = CURRENT_TIMESTAMP
			WHERE guild_id = ?
			""",
			(int(bool(enabled)), guild_id),
		)
		self.conn.commit()

	def set_territory_update_interval(self, guild_id: int, minutes: int):
		if minutes < 1:
			raise ValueError("Territory update interval must be at least one minute.")
		self.ensure_guild(guild_id)
		self.conn.execute(
			"""
			UPDATE territory_settings
			SET update_interval_minutes = ?, updated_at = CURRENT_TIMESTAMP
			WHERE guild_id = ?
			""",
			(minutes, guild_id),
		)
		self.conn.commit()

	def get_territory_blacklist(self, guild_id: int) -> set[int]:
		rows = self.conn.execute(
			"SELECT channel_id FROM territory_channel_blacklist WHERE guild_id = ?",
			(guild_id,),
		).fetchall()
		return {row["channel_id"] for row in rows}

	def add_territory_blacklist(self, guild_id: int, channel_id: int):
		self.ensure_guild(guild_id)
		self.conn.execute(
			"INSERT OR IGNORE INTO territory_channel_blacklist (guild_id, channel_id) VALUES (?, ?)",
			(guild_id, channel_id),
		)
		self.conn.commit()

	def remove_territory_blacklist(self, guild_id: int, channel_id: int):
		self.conn.execute(
			"DELETE FROM territory_channel_blacklist WHERE guild_id = ? AND channel_id = ?",
			(guild_id, channel_id),
		)
		self.conn.commit()

	def get_territory_channel_state(self, guild_id: int, channel_id: int) -> Optional[dict]:
		row = self.conn.execute(
			"""
			SELECT last_managed_line, line_created
			FROM territory_channel_state
			WHERE guild_id = ? AND channel_id = ?
			""",
			(guild_id, channel_id),
		).fetchone()
		if not row:
			return None
		return {
			"last_managed_line": row["last_managed_line"],
			"line_created": bool(row["line_created"]),
		}

	def get_territory_channel_states(self, guild_id: int) -> dict[int, dict]:
		rows = self.conn.execute(
			"""
			SELECT channel_id, last_managed_line, line_created
			FROM territory_channel_state WHERE guild_id = ?
			""",
			(guild_id,),
		).fetchall()
		return {
			row["channel_id"]: {
				"last_managed_line": row["last_managed_line"],
				"line_created": bool(row["line_created"]),
			}
			for row in rows
		}

	def set_territory_channel_state(
		self,
		guild_id: int,
		channel_id: int,
		last_managed_line: str,
		line_created: bool,
	):
		self.ensure_guild(guild_id)
		self.conn.execute(
			"""
			INSERT INTO territory_channel_state (
				guild_id, channel_id, last_managed_line, line_created
			) VALUES (?, ?, ?, ?)
			ON CONFLICT(guild_id, channel_id) DO UPDATE SET
				last_managed_line = excluded.last_managed_line,
				line_created = excluded.line_created
			""",
			(guild_id, channel_id, last_managed_line, int(bool(line_created))),
		)
		self.conn.commit()

	def remove_territory_channel_state(self, guild_id: int, channel_id: int):
		self.conn.execute(
			"DELETE FROM territory_channel_state WHERE guild_id = ? AND channel_id = ?",
			(guild_id, channel_id),
		)
		self.conn.commit()

	def set_pressure_channel_threshold(self, guild_id: int, channel_id: int, threshold: int):
		self.ensure_guild(guild_id)
		self.conn.execute(
			"""
			INSERT INTO pressure_channel_thresholds (guild_id, channel_id, threshold)
			VALUES (?, ?, ?)
			ON CONFLICT(guild_id, channel_id) DO UPDATE SET threshold = excluded.threshold
			""",
			(guild_id, channel_id, threshold),
		)
		self.conn.commit()

	def remove_pressure_channel_threshold(self, guild_id: int, channel_id: int):
		self.conn.execute(
			"DELETE FROM pressure_channel_thresholds WHERE guild_id = ? AND channel_id = ?",
			(guild_id, channel_id),
		)
		self.conn.commit()

	def get_pressure_channel_threshold(self, guild_id: int, channel_id: int) -> Optional[int]:
		row = self.conn.execute(
			"SELECT threshold FROM pressure_channel_thresholds WHERE guild_id = ? AND channel_id = ?",
			(guild_id, channel_id),
		).fetchone()
		return row["threshold"] if row else None

	def get_pressure_channel_thresholds(self, guild_id: int) -> dict[int, int]:
		rows = self.conn.execute(
			"SELECT channel_id, threshold FROM pressure_channel_thresholds WHERE guild_id = ? ORDER BY channel_id",
			(guild_id,),
		).fetchall()
		return {row["channel_id"]: row["threshold"] for row in rows}

	def get_pressure_settings(self, guild_id: int) -> dict:
		self.ensure_guild(guild_id)
		row = self.conn.execute(
			"SELECT * FROM pressure_settings WHERE guild_id = ?",
			(guild_id,),
		).fetchone()
		if not row:
			return DEFAULT_PRESSURE_SETTINGS.copy()

		settings = dict(DEFAULT_PRESSURE_SETTINGS)
		for key in settings:
			value = row[key]
			if key in {"enabled", "delete_message", "give_role"}:
				settings[key] = bool(value)
			elif key == "log_channel_id":
				settings[key] = value
			elif key == "decay_per_second":
				settings[key] = float(value)
			elif key in {"new_member_hours", "role_duration_seconds"}:
				settings[key] = int(value)
			else:
				settings[key] = int(round(value))
		settings["channel_thresholds"] = self.get_pressure_channel_thresholds(guild_id)
		settings["banned_words"] = self.get_pressure_banned_words(guild_id)
		return settings

	def update_pressure_settings(self, guild_id: int, **values):
		self.ensure_guild(guild_id)
		allowed = set(DEFAULT_PRESSURE_SETTINGS)
		updates = {key: value for key, value in values.items() if key in allowed}
		if not updates:
			return

		for key in ("enabled", "delete_message", "give_role"):
			if key in updates:
				updates[key] = int(bool(updates[key]))
		for key in updates:
			if key == "log_channel_id":
				continue
			if key == "decay_per_second":
				updates[key] = float(updates[key])
			elif key not in {"enabled", "delete_message", "give_role"}:
				updates[key] = int(updates[key])

		assignments = ", ".join(f"{key} = ?" for key in updates)
		params = list(updates.values()) + [guild_id]
		self.conn.execute(
			f"UPDATE pressure_settings SET {assignments}, updated_at = CURRENT_TIMESTAMP WHERE guild_id = ?",
			params,
		)
		self.conn.commit()

	def add_temporary_role(self, guild_id: int, user_id: int, role_id: int, expires_at: int, reason: str):
		created_at = int(time.time())
		self.conn.execute(
			"""
			INSERT INTO temporary_roles (guild_id, user_id, role_id, expires_at, reason, created_at)
			VALUES (?, ?, ?, ?, ?, ?)
			ON CONFLICT(guild_id, user_id, role_id)
			DO UPDATE SET expires_at = excluded.expires_at, reason = excluded.reason
			""",
			(guild_id, user_id, role_id, expires_at, reason, created_at),
		)
		self.conn.commit()

	def remove_temporary_role(self, guild_id: int, user_id: int, role_id: int):
		self.conn.execute(
			"DELETE FROM temporary_roles WHERE guild_id = ? AND user_id = ? AND role_id = ?",
			(guild_id, user_id, role_id),
		)
		self.conn.commit()

	def get_due_temporary_roles(self, now: int) -> list[dict]:
		rows = self.conn.execute(
			"SELECT guild_id, user_id, role_id, expires_at, reason "
			"FROM temporary_roles WHERE expires_at > 0 AND expires_at <= ? "
			"ORDER BY expires_at",
			(now,),
		).fetchall()
		return [dict(row) for row in rows]

	def get_temporary_roles(self) -> list[dict]:
		rows = self.conn.execute(
			"""
			SELECT guild_id, user_id, role_id, expires_at, reason
			FROM temporary_roles ORDER BY guild_id, role_id, user_id
			"""
		).fetchall()
		return [dict(row) for row in rows]

	def add_pressure_banned_word(self, guild_id: int, word: str):
		self.ensure_guild(guild_id)
		word = word.strip()
		if not word:
			raise ValueError("Banned word cannot be empty.")
		self.validate_pressure_banned_words([*self.get_pressure_banned_words(guild_id), word])
		self.conn.execute(
			"INSERT OR IGNORE INTO pressure_banned_words (guild_id, word) VALUES (?, ?)",
			(guild_id, word),
		)
		self.conn.commit()

	def set_pressure_banned_words(self, guild_id: int, words: list[str]):
		self.ensure_guild(guild_id)
		words = [word.strip() for word in words if word.strip()]
		self.validate_pressure_banned_words(words)

		self.conn.execute(
			"DELETE FROM pressure_banned_words WHERE guild_id = ?",
			(guild_id,),
		)
		self.conn.executemany(
			"INSERT OR IGNORE INTO pressure_banned_words (guild_id, word) VALUES (?, ?)",
			[(guild_id, word) for word in words],
		)
		self.conn.commit()

	def validate_pressure_banned_words(self, words: list[str]):
		if not words:
			return
		try:
			re.compile("(" + "|".join(words) + ")")
		except re.error as exc:
			raise ValueError(f"Banned word regex is invalid: {exc}") from exc

	def remove_pressure_banned_word(self, guild_id: int, word: str):
		self.conn.execute(
			"DELETE FROM pressure_banned_words WHERE guild_id = ? AND word = ?",
			(guild_id, word.strip()),
		)
		self.conn.commit()

	def get_pressure_banned_words(self, guild_id: int) -> list[str]:
		rows = self.conn.execute(
			"SELECT word FROM pressure_banned_words WHERE guild_id = ? ORDER BY word",
			(guild_id,),
		).fetchall()
		return [row["word"] for row in rows]

	def set_feature_enabled(self, guild_id: int, feature: str, enabled: bool):
		self.ensure_guild(guild_id)
		self.conn.execute(
			"""
			INSERT INTO guild_feature_flags (guild_id, feature, enabled)
			VALUES (?, ?, ?)
			ON CONFLICT(guild_id, feature) DO UPDATE SET enabled = excluded.enabled
			""",
			(guild_id, feature, int(enabled)),
		)
		self.conn.commit()

	def is_feature_enabled(self, guild_id: int, feature: str) -> bool:
		row = self.conn.execute(
			"SELECT enabled FROM guild_feature_flags WHERE guild_id = ? AND feature = ?",
			(guild_id, feature),
		).fetchone()
		return bool(row["enabled"]) if row else False

	def get_feature_flags(self, guild_id: int) -> dict:
		rows = self.conn.execute(
			"SELECT feature, enabled FROM guild_feature_flags WHERE guild_id = ?",
			(guild_id,),
		).fetchall()
		return {row["feature"]: bool(row["enabled"]) for row in rows}

	def add_manager_role(self, guild_id: int, role_id: int):
		self.ensure_guild(guild_id)
		self.conn.execute(
			"INSERT OR IGNORE INTO manager_roles (guild_id, role_id) VALUES (?, ?)",
			(guild_id, role_id),
		)
		self.conn.commit()

	def remove_manager_role(self, guild_id: int, role_id: int):
		self.conn.execute(
			"DELETE FROM manager_roles WHERE guild_id = ? AND role_id = ?",
			(guild_id, role_id),
		)
		self.conn.commit()

	def get_manager_roles(self, guild_id: int) -> set[int]:
		rows = self.conn.execute(
			"SELECT role_id FROM manager_roles WHERE guild_id = ?",
			(guild_id,),
		).fetchall()
		return {row["role_id"] for row in rows}

	def set_moderator_role(self, guild_id: int, role_id: int, permission_level: int):
		if permission_level < 1:
			raise ValueError("Moderator permission level must be at least 1.")
		self.ensure_guild(guild_id)
		self.conn.execute(
			"""
			INSERT INTO moderator_roles (guild_id, role_id, permission_level)
			VALUES (?, ?, ?)
			ON CONFLICT(guild_id, role_id)
			DO UPDATE SET permission_level = excluded.permission_level
			""",
			(guild_id, role_id, permission_level),
		)
		self.conn.commit()

	def remove_moderator_role(self, guild_id: int, role_id: int) -> bool:
		result = self.conn.execute(
			"DELETE FROM moderator_roles WHERE guild_id = ? AND role_id = ?",
			(guild_id, role_id),
		)
		self.conn.commit()
		return result.rowcount > 0

	def get_moderator_roles(self, guild_id: int) -> dict[int, int]:
		rows = self.conn.execute(
			"""
			SELECT role_id, permission_level FROM moderator_roles
			WHERE guild_id = ? ORDER BY permission_level, role_id
			""",
			(guild_id,),
		).fetchall()
		return {row["role_id"]: row["permission_level"] for row in rows}

	def set_moderation_permission_level(
		self,
		guild_id: int,
		feature: str,
		permission_level: int,
	):
		if permission_level < 1:
			raise ValueError("Moderation permission level must be at least 1.")
		if feature not in {
			MODERATION_PERMISSION_OCR_REVIEW,
			MODERATION_PERMISSION_NAMELESS,
			MODERATION_PERMISSION_TALK,
		}:
			raise ValueError("Unknown moderation permission feature.")
		self.ensure_guild(guild_id)
		self.conn.execute(
			"""
			INSERT INTO moderation_permission_levels (guild_id, feature, permission_level)
			VALUES (?, ?, ?)
			ON CONFLICT(guild_id, feature)
			DO UPDATE SET permission_level = excluded.permission_level
			""",
			(guild_id, feature, permission_level),
		)
		self.conn.commit()

	def get_moderation_permission_level(self, guild_id: int, feature: str) -> int:
		self.ensure_guild(guild_id)
		row = self.conn.execute(
			"""
			SELECT permission_level FROM moderation_permission_levels
			WHERE guild_id = ? AND feature = ?
			""",
			(guild_id, feature),
		).fetchone()
		return row["permission_level"] if row else DEFAULT_MODERATION_PERMISSION_LEVEL

	def get_moderation_permission_levels(self, guild_id: int) -> dict[str, int]:
		self.ensure_guild(guild_id)
		rows = self.conn.execute(
			"""
			SELECT feature, permission_level FROM moderation_permission_levels
			WHERE guild_id = ? ORDER BY feature
			""",
			(guild_id,),
		).fetchall()
		return {row["feature"]: row["permission_level"] for row in rows}

	def add_blacklisted_channel(self, guild_id: int, channel_id: int):
		self.ensure_guild(guild_id)
		self.conn.execute(
			"INSERT OR IGNORE INTO channel_blacklist (guild_id, channel_id) VALUES (?, ?)",
			(guild_id, channel_id),
		)
		self.conn.commit()

	def remove_blacklisted_channel(self, guild_id: int, channel_id: int):
		self.conn.execute(
			"DELETE FROM channel_blacklist WHERE guild_id = ? AND channel_id = ?",
			(guild_id, channel_id),
		)
		self.conn.commit()

	def get_blacklisted_channels(self, guild_id: int) -> set[int]:
		rows = self.conn.execute(
			"SELECT channel_id FROM channel_blacklist WHERE guild_id = ?",
			(guild_id,),
		).fetchall()
		return {row["channel_id"] for row in rows}

	def insert_keyword(self, guild_id: int, keyword: str, points: int, aliases=None):
		keyword = keyword.strip().lower()
		if not keyword:
			raise ValueError("Keyword cannot be empty.")

		self.conn.execute(
			"""
			INSERT INTO guild_keywords (guild_id, keyword, points)
			VALUES (?, ?, ?)
			ON CONFLICT(guild_id, keyword) DO UPDATE SET points = excluded.points
			""",
			(guild_id, keyword, points),
		)

		for alias in aliases or []:
			keyword_id = self.get_keyword_id(guild_id, keyword)
			alias = alias.strip().lower()
			if alias and keyword_id:
				self.conn.execute(
					"INSERT OR IGNORE INTO keyword_aliases (keyword_id, alias) VALUES (?, ?)",
					(keyword_id, alias),
				)

	def add_keyword(self, guild_id: int, keyword: str, points: int, aliases=None):
		self.ensure_guild(guild_id)
		self.insert_keyword(guild_id, keyword, points, aliases)
		self.conn.commit()

	def remove_keyword(self, guild_id: int, keyword: str):
		self.conn.execute(
			"DELETE FROM guild_keywords WHERE guild_id = ? AND keyword = ?",
			(guild_id, keyword.strip().lower()),
		)
		self.conn.commit()

	def add_alias(self, guild_id: int, keyword: str, alias: str):
		keyword_id = self.get_keyword_id(guild_id, keyword)
		if not keyword_id:
			raise ValueError("Keyword does not exist.")

		alias = alias.strip().lower()
		if not alias:
			raise ValueError("Alias cannot be empty.")

		self.conn.execute(
			"INSERT OR IGNORE INTO keyword_aliases (keyword_id, alias) VALUES (?, ?)",
			(keyword_id, alias),
		)
		self.conn.commit()

	def remove_alias(self, guild_id: int, keyword: str, alias: str):
		keyword_id = self.get_keyword_id(guild_id, keyword)
		if not keyword_id:
			return

		self.conn.execute(
			"DELETE FROM keyword_aliases WHERE keyword_id = ? AND alias = ?",
			(keyword_id, alias.strip().lower()),
		)
		self.conn.commit()

	def get_keyword_id(self, guild_id: int, keyword: str) -> Optional[int]:
		row = self.conn.execute(
			"SELECT id FROM guild_keywords WHERE guild_id = ? AND keyword = ?",
			(guild_id, keyword.strip().lower()),
		).fetchone()
		return row["id"] if row else None

	def get_keywords(self, guild_id: int) -> dict:
		rows = self.conn.execute(
			"SELECT id, keyword, points FROM guild_keywords WHERE guild_id = ?",
			(guild_id,),
		).fetchall()
		keywords = {}

		for row in rows:
			aliases = self.conn.execute(
				"SELECT alias FROM keyword_aliases WHERE keyword_id = ? ORDER BY alias",
				(row["id"],),
			).fetchall()
			keywords[row["keyword"]] = {
				"points": row["points"],
				"aliases": [alias["alias"] for alias in aliases],
			}

		return keywords


db = BotDatabase()
