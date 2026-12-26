# AttachmentBot

AttachmentBot is a Discord moderation bot focused on detecting image-based scam messages and controlling message spam. Each server has its own settings, keywords, channels, roles, and moderation options stored in SQLite.

## Features

### OCR image scanning

- Scans messages containing two or more image attachments.
- Also checks messages edited to add image attachments, using the same scan rules.
- Scans images and thumbnails in Discord link previews, including previews that appear after an edit. A single preview image qualifies for scanning.
- Can also scan single-image messages from low-activity users.
- Uses Tesseract OCR to extract text from images.
- Scores detected text against configurable keywords and aliases.
- Logs detections to a configured Discord channel.
- Reuploads detected images in a separate log message.
- Saves images under `detected images/` if Discord rejects the reupload.
- Can delete detected messages and assign the configured timeout role.
- Can send persistent, role-gated moderation review messages with Ban, Kick with message, and Ignore buttons, while limiting each detected user to one pending review at a time.
- Review messages can use a separate channel or fall back to the OCR detection log channel.
- Review messages link back to the corresponding OCR detection log entry.
- Can automatically ban detected accounts or DM and remove them with a ban/unban action.
- OCR bans preserve message history and use `Compromised or hacked account` as the audit-log reason.
- Supports channel blacklists.

### Pressure moderation

- Tracks pressure separately for each member and channel.
- Adds separately configurable pressure for the first image and each additional image, along with mentions, links, repeated messages, line breaks, solo emotes, GIFs, and banned words.
- Gradually reduces pressure over time.
- Rescores edits to recently tracked messages and adds only the increase above the highest score already charged for that message.
- Supports a global threshold and per-channel threshold overrides, including forum channels and their threads.
- Can delete messages posted at or above the threshold.
- Can temporarily assign the timeout role and remove it after a configurable duration.
- Restores expired temporary-role state after the bot has been offline.
- Supports a separate pressure log channel with fallback to the shared server log channel.

### Server configuration

- Settings are stored per server in `attachmentbot.sqlite3`.
- New servers receive disabled default OCR and pressure settings with a built-in keyword configuration.
- Administrators can designate manager roles that are allowed to configure the bot.
- Multiple moderator roles can be assigned permission levels without receiving configuration access. Level 1 is highest, and lower-numbered levels inherit access to features requiring higher-numbered levels.
- Moderation features are structured separately so additional moderation systems can reuse shared settings and temporary-role handling.

### Manual timeouts

- `/nameless` lets Administrators, manager roles, and moderator roles meeting its configured permission level assign the timeout role.
- Accepts a duration in minutes, with `-1` representing an indefinite timeout, and a required reason.
- Logs the member, moderator, duration, and reason to a separately configured timeout log channel.
- Persists finite and indefinite assignments and reconciles expired or stale role records when the bot starts.

### Territory tracking

- Tracks each user's message count separately in every channel over a rolling 24-hour window.
- Builds the initial counts from accessible message history when the bot starts.
- Updates counts as new messages are posted and excludes bot messages.
- Provides a top-five channel leaderboard through `/territory leaderboard`.
- Can be explicitly enabled to maintain a territory line at the top of each text channel topic.
- Uses `Unclaimed territory` when a channel has no user messages in the rolling window.
- Preserves existing topic text below the managed line and removes bot-created lines when disabled.
- Supports a channel blacklist and a configurable update interval that defaults to 60 minutes.

### Recycle duplicate detection

- Can monitor one configured text channel per server when explicitly enabled.
- Builds a persistent index using a configurable rolling repost window from 1 to 365 days, defaulting to 30.
- Detects normalized duplicate links and perceptually similar image attachments.
- Perceptually hashes a representative frame from video attachments using FFmpeg.
- Treats Twitter/X and Instagram embed-fixer domains as the same underlying post link.
- Ignores Tenor, Klipy, and Giphy links.
- Can avoid flagging reply messages while still indexing them for future repost matches.
- Logs historical and new matches to the console.
- Adds Discord's standard `:recycle:` reaction to new duplicate-image and duplicate-link messages.
- Can reply with `:recycle:` and ping the author when Discord rejects the reaction.
- Resumes from its saved checkpoint instead of repeating completed history scans.

### News relay

- Relays new messages from a configured text or announcement channel into an existing forum post thread.
- Supports source channels in another server when the bot and configuring manager have access to both servers.
- Copies message text, embeds, and downloadable attachments without forwarding user, role, or everyone mentions.
- Handles attachment and embed limits with follow-up batches.
- Attempts to reopen archived forum posts and records deliveries to prevent duplicate relays.
- Supports multiple source-to-thread routes per destination server and is disabled by default.
- Relays only messages received after a route is configured; it does not backfill channel history.

### Automatic responses

- Sends configurable responses when a message contains a literal trigger, matches a regular expression, or contains a configured Discord sticker ID.
- Supports multiple triggers for one response, a per-trigger response chance from 0 through 1, and persistent cooldowns in seconds.
- Can automatically delete each response after its configured duration; `0` keeps it.
- Can respond even when another moderation module deletes the triggering message.
- Prevents configured responses from creating user, role, or everyone mentions.
- Is disabled by default and can be removed independently of the other feature modules.

### Role-based nickname suffixes

- Maps Discord roles to suffixes appended to matching members' nicknames.
- Uses the suffix belonging to the member's highest-positioned configured role.
- Restores the original nickname when roles are removed or the feature is disabled.
- Reconciles configured members at startup and can be manually synchronized.
- Is disabled by default and requires Manage Nicknames plus sufficient role hierarchy.

Use `suffix_audit.py SERVER_ID` to report members whose nickname already ends in a
configured suffix but who are not in the managed-state table. The report shows
whether each member has a matching role. Run it again with `--adopt` to record only
members with matching roles without changing their nickname:

```powershell
python suffix_audit.py 123456789012345678
python suffix_audit.py 123456789012345678 --adopt
```

Reports are written as UTF-8 to `suffix_audit_SERVER_ID.txt`. Use
`--output path/to/report.txt` to choose another location.

Back up former suffixes from Discord's server audit log with:

```powershell
python backup_suffix_audit.py 123456789012345678
```

This reads nickname-change audit entries made by the current bot, extracts configured
suffixes from the previous nickname, and writes
`discord_suffix_audit_SERVER_ID.json`. The bot needs View Audit Log. Use
`--all-actors` to include changes by administrators and other bots, `--limit 0` to
scan every available entry, or `--output` to choose another path.

Restore missing roles from current configured nickname suffixes with a dry run,
review its JSON report, and then explicitly apply the changes:

```powershell
python restore_suffix_roles.py 123456789012345678
python restore_suffix_roles.py 123456789012345678 --apply
```

The bot needs the Server Members intent, Manage Roles, and a role above every role
it assigns and every member it updates. If a legacy nickname has multiple suffixes
and at least one already matches a role the member holds, the highest-positioned
matching role's suffix is kept and the extras are removed. If none of the suffixes
have matching roles, each unambiguous corresponding role is restored.

## Slash commands

All commands begin with `/ab`.

- `/ab status` shows the server configuration.
- `/ab manager` manages roles allowed to configure the bot.
- `/ab timeout-role` selects the role used for moderation timeouts.
- `/ab moderator-role` adds, updates, or removes moderator roles and their permission levels.
- `/ab permission-level` sets the moderator permission level required for OCR review moderation, `/nameless`, or `/talk`.
- `/talk message` posts through the bot with a “Sent by” mention. It defaults to level 1 and blocks members with a Discord timeout or the configured timeout role. When pressure moderation is active, the sender receives the message pressure without extra points for the attribution embed. Mentions do not send notifications.
- `/ab timeoutlogchannel` selects the channel used for manual timeout audit logs.
- `/nameless` assigns the configured timeout role for a specified number of minutes or indefinitely.
- `/ab ocr` contains OCR settings, keyword and alias management, channel blacklists, moderation actions, and single-image scanning settings.
- `/ab pressure` contains pressure settings, channel thresholds, banned words, current-pressure viewing, and pressure resets.
- `/territory leaderboard` shows the public rolling 24-hour message leaderboard.
- `/ab territory` contains manager-only territory-description settings.
- `/ab recycle` enables duplicate detection and selects its monitored channel.
- `/ab relay` enables news relaying and manages source-to-forum-thread routes.
- `/ab respond` manages automatic responses, triggers, cooldowns, and deletion timing.
- `/ab suffix` manages role-based nickname suffixes.

Configuration commands require either the Discord Administrator permission or a manager role configured by an administrator.

OCR moderation reviews are configured through `/ab ocr moderation`. Add moderator roles with `/ab moderator-role`, set the OCR requirement with `/ab permission-level`, set the direct message, optionally set a separate review channel, and then enable review messages. Administrators and manager roles bypass moderator permission levels. Omitting the review channel when using `review-channel` restores fallback to the OCR log channel. Automatic Ban and Automatic Kick with message disable interactive review mode, while enabling review mode disables either automatic action.

## Optional modules

OCR, pressure, territory, recycle, relay, respond, and suffix are independent optional cogs. They share database, permission, activity-cache, and temporary-role services from `core/`, but none imports or requires another feature cog.

All seven modules load by default. Set `ATTACHMENTBOT_MODULES` to a comma-separated subset to run only selected features:

```powershell
$env:ATTACHMENTBOT_MODULES="ocr,pressure"
python main.py
```

The available names are `ocr`, `pressure`, `territory`, `recycle`, `relay`, `respond`, and `suffix`. A module omitted from this setting is not loaded and its `/ab` command group is not registered. Optional-module load failures are logged without stopping the other modules. The shared `base` and `activity` cogs remain loaded because they provide `/ab`, permissions, and the rolling message cache.

### Configuring a news relay

Copy the source channel ID using Discord Developer Mode, then create and enable a route from the destination server:

```text
/ab relay add source_channel_id:123456789012345678 target_thread:#existing-forum-post
/ab relay enabled enabled:true
```

Use `/ab relay list` to view route IDs and `/ab relay remove` to delete one. For a cross-server source, the configuring user must be an Administrator or approved AttachmentBot manager in both servers. The bot needs View Channel access in the source, plus View Channel, Send Messages in Threads, Embed Links, and Attach Files in the destination. Manage Threads is needed to reopen an archived forum post automatically.

## Running the bot

The bot requires Python, the packages imported by the project, and a working Tesseract OCR installation. Recycle video hashing also requires the `ffmpeg` executable to be available on `PATH`.

Set the bot token using the `DISCORD_TOKEN` environment variable. A token can also be placed in `config.py` as `TOKEN`, though an environment variable is preferred.

```powershell
$env:DISCORD_TOKEN="your-token"
python main.py
```

Invite the bot with the `bot` and `applications.commands` OAuth scopes. It needs access to read channel history and messages, send messages and attachments, embed links, manage messages, ban members when OCR account-removal actions are enabled, manage nicknames when suffixes are enabled, and manage the configured timeout role. The bot's role must be above the timeout role and any members whose nickname or roles it needs to manage in Discord's role hierarchy.

Do not commit bot tokens, the SQLite database, logs, or locally saved detected images.

## Standalone message statistics bot

[`message_stats_bot/README.md`](message_stats_bot/README.md) documents the separate,
collection-only statistics bot for a backend viewer. It records message activity in
regular channels, threads, and forum posts, including parent forum IDs for rollups.
It exposes no Discord commands, does not track voice or game activity, and does not
read or store message content.

The same directory also contains a local, read-only web dashboard for server,
channel, member, forum, and individual forum-thread reporting.

## Standalone duplicate detector

`duplicate_link_filename_bot.py` is a separate bot for indexing one channel and detecting repeated links or perceptually similar image attachments. Its initial scan covers the last 30 days, runs oldest-to-newest, prints historical duplicates with links to both messages, saves progress in SQLite, and resumes from its last checkpoint after a restart. Historical matches are console-only. New messages with duplicate images are logged and receive a reaction; URL-only duplicates are only logged. Tenor and Klipy links are ignored.

```powershell
$env:DUPLICATE_BOT_TOKEN="your-separate-bot-token"
$env:DUPLICATE_CHANNEL_ID="123456789012345678"
python duplicate_link_filename_bot.py
```

Set `DUPLICATE_DATABASE` to change the index database path. `DUPLICATE_PHASH_DISTANCE` controls image similarity from `0` (identical pHash) through `7`; it defaults to `6`. `DUPLICATE_REACTION` changes the reaction and defaults to Discord's standard `:recycle:` reaction. The bot needs View Channel, Read Message History, Add Reactions, and the Message Content intent for the target channel.
