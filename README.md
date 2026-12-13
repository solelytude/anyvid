# AnyVid

A Telegram video compression bot powered by FFmpeg.

## Features
- Accepts Telegram videos up to 20 MiB.
- Offers five encoding profiles and per-chat default profile settings.
- Sends the encoded video as a reply to the original message whenever Telegram accepts video delivery.
- Displays source and output resolution, video bitrate, audio codec/bitrate, and file size in a monospace caption.
- Uses H.264 video, Opus audio, and MP4 output.
- Never upscales the source video.
- Analyzes motion from low-resolution samples and adjusts the target size modestly.
- Stores each chat's default profile in SQLite.

## Encoding profiles

| Profile | Resolution limit | Audio | Target per 30 seconds | Method |
|---|---:|---:|---:|---|
| 1 | 640 px long edge (360p class) | Opus 20 kbps | 800 KiB | Single-pass |
| 2 | 640 px long edge (360p class) | Opus 20 kbps | 800 KiB | Two-pass |
| 3 | 854 px long edge (480p class) | Opus 20 kbps | 1,200 KiB | Single-pass |
| 4 | 854 px long edge (480p class) | Opus 40 kbps | 1,800 KiB | Single-pass |
| 5 | 996 px long edge (560p class) | Opus 40 kbps | 2,600 KiB | Single-pass |

Profiles 1 and 2 intentionally share all encoding settings so their pass strategies can be compared directly. Profiles 3-5 progressively allocate more data to video and audio. Target sizes are planning values, not guaranteed final sizes; motion analysis can adjust them by up to 20%.

## Requirements
- Python 3.11+
- FFmpeg with libx264 and libopus
- FFprobe
- A Telegram bot token from https://t.me/BotFather

## Environment variables
- TELEGRAM_BOT_TOKEN (required)
- FFMPEG_PATH (default: ffmpeg)
- FFPROBE_PATH (default: ffprobe)
- DATA_DIR (default: data)
- LOG_LEVEL (default: INFO)

## Local setup

```powershell
git clone https://github.com/solelytude/anyvid.git
cd anyvid
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
python bot.py
```

Set TELEGRAM_BOT_TOKEN in .env before running. Never commit the bot token or share it in logs.

## Bot commands
- /start — Start the bot
- /menu — View or change the default encoding profile
- /help — Show help

Send or forward a video, select a profile, and wait for the encoded reply.

## Tests

```powershell
python -m unittest discover -s tests -v
```

GitHub Actions runs tests and Python syntax checks on pushes and pull requests.
