"""Small, time-limited cache for Telegram source videos."""
import hashlib
import os
import tempfile
import time
from pathlib import Path

CACHE_TTL_SECONDS = 30 * 60
CACHE_DIR = Path(os.getenv("ANYVID_CACHE_DIR", str(Path(tempfile.gettempdir()) / "anyvid_cache")))


def _cache_path(file_unique_id, file_id, cache_dir=None):
    key = str(file_unique_id or file_id)
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return Path(cache_dir or CACHE_DIR) / f"{digest}.bin"


def cleanup_expired_cache(cache_dir=None, ttl_seconds=CACHE_TTL_SECONDS, now=None):
    directory = Path(cache_dir or CACHE_DIR)
    if not directory.exists():
        return 0
    current = time.time() if now is None else float(now)
    removed = 0
    for path in directory.iterdir():
        if not path.is_file():
            continue
        try:
            if current - path.stat().st_mtime >= ttl_seconds:
                path.unlink()
                removed += 1
        except FileNotFoundError:
            pass
        except OSError:
            continue
    return removed


async def get_cached_telegram_file(bot, file_id, file_unique_id=None,
                                   cache_dir=None, ttl_seconds=CACHE_TTL_SECONDS):
    """Return (local_path, cache_hit); expiry is measured from initial download."""
    directory = Path(cache_dir or CACHE_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    path = _cache_path(file_unique_id, file_id, directory)
    if path.exists():
        try:
            if time.time() - path.stat().st_mtime < ttl_seconds and path.stat().st_size > 0:
                return path, True
        except OSError:
            pass
        path.unlink(missing_ok=True)
    partial = path.with_suffix(".part")
    partial.unlink(missing_ok=True)
    try:
        telegram_file = await bot.get_file(file_id)
        await telegram_file.download_to_drive(custom_path=str(partial))
        if not partial.exists() or partial.stat().st_size == 0:
            raise OSError("Telegram download completed without creating a source file.")
        os.replace(partial, path)
        return path, False
    except Exception:
        partial.unlink(missing_ok=True)
        raise
