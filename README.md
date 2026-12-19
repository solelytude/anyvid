# AnyVid

A private Telegram video compression bot powered by FFmpeg.

## Features
- Accepts Telegram videos up to 20 MiB.
- Restricts bot use to an SQLite-backed allowlist; the administrator can add and remove users from Telegram.
- Offers five standard encoding profiles, a per-chat custom encoding profile, and per-chat default profile settings.
- Sends the encoded video as a reply to the original message whenever Telegram accepts video delivery.
- Displays source and output resolution, video bitrate, audio codec/bitrate, and file size in a monospace caption.
- Uses H.264/H.265 video, Opus audio, and MP4 output.
- Lets each chat define and save a custom profile with x264/x265, a target video bitrate, resolution, Opus bitrate, encoder preset, and one- or two-pass mode.
- Automatically retries a failed two-pass encode as single-pass with the same encoding settings.
- Never upscales the source video.
- Analyzes motion from low-resolution samples and adjusts the target size modestly.
- Stores each chat's default profile, authorized-user list, and persistent video queue in SQLite.
- Restores unfinished queue jobs after a process restart and processes only one video at a time.
- Shows the compression menu for seven seconds; an exact level digit (0–5) in the Telegram forward comment immediately before a single video selects that level directly. Level 0 selects the saved custom profile.
- Supports /cancel, /cancel_remainings, and /cancel_all for queue control.
- Displays /options with command descriptions and /help with diagnostic explanations.
- Lets each chat choose encoded-video captions: Video's Specs, Original Video's Caption, or No Caption.
- Uses inline monospace formatting for generated specifications without a preformatted code-block container.
- Provides Railway workspace resource usage and billing-cycle reset information through /monthly.
- Uses predefined diagnostic codes for common download, encoding, validation, and upload failures.

## Encoding profiles

| Profile | Resolution limit | Audio | Target per 30 seconds | Method |
|---|---:|---:|---:|---|
| 5 | 426 px long edge (240p class) | Opus 20 kbps | 560 KiB | Two-pass |
| 4 | 640 px long edge (360p class) | Opus 20 kbps | 800 KiB | Single-pass (default) |
| 3 | 854 px long edge (480p class) | Opus 20 kbps | 1,200 KiB | Single-pass |
| 2 | 854 px long edge (480p class) | Opus 40 kbps | 1,800 KiB | Single-pass |
| 1 | 960 px long edge (540p class) | Opus 40 kbps | 2,600 KiB | Single-pass |

Level 5 targets 30% less data than Level 4 and uses two-pass encoding. Target sizes are planning values, not guaranteed final sizes; motion analysis can adjust them by up to 20%.

## Custom encoding profile

Use `/custum_level` from `/options` to configure the custom profile. Each setting row is presented in its own message and edits that same message when a new option is selected. The profile is saved only when **💾 Save** is pressed. The custom profile is stored per chat and appears as **0 Custom** beside Gif LQ and Gif MQ in the video menu. A forward comment containing exactly `0` selects it directly.

The custom menu offers x264 or x265; video bitrates of approximately 150, 200, 270, or 350 kbps; 240p, 360p, 480p, 540p, or 720p; Opus 20 or 40 kbps; Fast, Medium, Slow, Slower, or Placebo; and one- or two-pass encoding. The selected video bitrate is applied directly to the video stream; audio bitrate is separate.

## Caption types

Open Captions Types from /options to select the output caption for the current chat:
- **Video's Specs** — generated source/output specifications in inline monospace formatting (not a preformatted code block).
- **Original Video's Caption** — copies the original video's caption and Telegram formatting entities to the encoded output.
- **No Caption** — sends the encoded video without a caption.

The default is **Video's Specs**. This preference is stored per chat in SQLite. Original caption text and formatting entities are stored with queued jobs so the selected mode also works after a bot restart.

## Requirements
- Python 3.11+
- FFmpeg with libx264, libx265, and libopus
- FFprobe
- Railway CLI (installed by the Dockerfile for Railway deployments)
- A Telegram bot token from https://t.me/BotFather

## Environment variables

- TELEGRAM_BOT_TOKEN — required Telegram bot token.
- ALLOWED_USER_IDS — comma-separated numeric Telegram user IDs imported into SQLite once when the database is first initialized. Keep the administrator ID here during the first deployment of this update.
- BOT_ADMIN_IDS — optional comma-separated administrator IDs. If omitted, the smallest valid ID in ALLOWED_USER_IDS is selected as the initial administrator.
- RAILWAY_API_TOKEN — workspace/account token used by /monthly; never share or log it.
- RAILWAY_WORKSPACE_NAME — Railway workspace name; defaults to My Projects.
- RAILWAY_CLI_PATH — Railway CLI executable; defaults to railway.
- FFMPEG_PATH — defaults to ffmpeg.
- FFPROBE_PATH — defaults to ffprobe.
- DATA_DIR — defaults to data.
- LOG_LEVEL — defaults to INFO.

The monthly usage command reports the workspace's measured resource usage, estimated usage when available, and the exact billing-period end returned by Railway. The Railway usage summary does not reliably identify the account's plan or remaining promotional/free credit, so AnyVid does not guess those values.

## Local setup

Clone the repository, create a Python 3.11 virtual environment, install requirements.txt, copy .env.example to .env, then run python bot.py.

Set TELEGRAM_BOT_TOKEN and ALLOWED_USER_IDS in .env before running. For local /monthly support, also install Railway CLI and set RAILWAY_API_TOKEN and RAILWAY_WORKSPACE_NAME. Never commit tokens or share them in logs.

## Bot commands

- /start — Start AnyVid.
- /options — List available bot commands.
- /default_compression — View or change the default encoding profile (under /options).
- /monthly — View Railway workspace usage and billing-cycle reset date.
- /manage_users — Open the administrator-only user management panel (under /options).
- /help — List common processing errors and their causes (under /options).
- /custum_level — Placeholder for future custom compression settings (under /options).
- /cancel — Cancel the current user's active or next queued video.
- /cancel_remainings — Cancel queued videos while allowing the active video to finish.
- /cancel_all — Cancel active and queued videos.

## Private access

On the first deployment with the user-management panel, keep the administrator's numeric ID in ALLOWED_USER_IDS so it is imported into SQLite. Set BOT_ADMIN_IDS to the administrator's ID (recommended) to make the role explicit. The first valid ALLOWED_USER_IDS entry is used as the administrator only when BOT_ADMIN_IDS is empty. After initialization, add and remove ordinary users with /manage_users; the SQLite list is then authoritative. The administrator cannot remove themselves.

## Tests

Run: python -m unittest discover -s tests -v

GitHub Actions runs tests and Python syntax checks on pushes and pull requests.


## Persistent storage on Railway

The user list, chat preferences (including caption type), custom encoding profile (`/custum_level`), predefined level overrides (`/Levels_Editor`), and pending video queue are stored in `/app/data/settings.sqlite3`. The queue is recovered after a process restart, and interrupted jobs restart from the original Telegram file. Railway deployments without a mounted persistent volume may lose this database on redeploy or instance replacement. For durability across deployments, attach a Railway volume to the AnyVid service with mount path `/app/data`. Before attaching it, back up the existing `/app/data/settings.sqlite3`: mounting a volume at that path hides files already present in the container, so existing settings do not automatically move into the new volume. Restore the backup into the mounted volume before relying on it. Because the Docker image runs as a non-root user, set the Railway service variable `RAILWAY_RUN_UID=0` so the mounted volume is writable. Railway documents a 0.5 GB volume allowance on Free and Trial plans and bills used volume storage at its published per-GB rate; verify the current plan and usage-credit impact before attaching.


## Original filenames and source cache

Encoded output keeps the original filename stem and uses the `.mp4` extension required by the output container. The caption remains independent and is not changed to carry the filename.

Downloaded Telegram source files are cached in the container's temporary directory for 30 minutes, keyed by Telegram's `file_unique_id`. Re-sending the same Telegram file during that window reuses the cached source rather than downloading it again. A background cleanup task removes expired files approximately once per minute. The cache is intentionally ephemeral and is cleared if the container is replaced or restarted; it does not require a persistent volume.

Polling uses Telegram long polling with a 30-second `getUpdates` wait and a longer HTTP read timeout. The repeated outbound Telegram requests keep a Railway Free-plan service active under Railway's outbound-inactivity sleep policy. No synthetic health-check traffic or additional service is required.


## AnyVoice

The same Docker service can run AnyVid and AnyVoice together. Set
`ANYVOICE_BOT_TOKEN` to the new bot's BotFather token in Railway Variables
(never commit it). AnyVid continues to use `TELEGRAM_BOT_TOKEN`. Both bots
share the same SQLite allowlist, managed through AnyVid's User management,
and the same workspace-wide /monthly usage query and Railway API token.
The existing DATA_DIR and persistent volume must be shared; without a
persistent volume the database can be lost on redeploy. No extra service is
created by this configuration.

AnyVoice accepts Telegram audio, voice, video, video notes and documents
(up to 20 MiB). FFmpeg extracts the first audio stream to Ogg/Opus at
15, 25, 40 or 60 kbps. Files without audio cannot be converted.
The default is 15 kbps; /options changes the per-chat default. A seven-second
selection menu also allows a one-off choice. The result is sent as a Telegram
voice message, or as an Ogg document if voice delivery fails, replying to
the original message and preserving its caption and caption entities.
Queued jobs and defaults are stored in the shared database. The bots have
independent workers; simultaneous jobs may consume resources concurrently.
