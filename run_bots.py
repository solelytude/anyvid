"""Run both bots in one Railway service, with a shared data directory."""
import os
import signal
import subprocess
import sys
import time

children = []
stopping = False


def stop(signum=None, frame=None):
    global stopping
    stopping = True
    for child in children:
        if child.poll() is None:
            child.terminate()


def main():
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    # Complete schema migrations before either process opens the shared database.
    import bot
    from storage import SettingsStore
    admins = bot._parse_allowed_user_ids(os.getenv("BOT_ADMIN_IDS", ""))
    if not admins:
        first = next((int(x.strip()) for x in os.getenv("ALLOWED_USER_IDS", "").split(",")
                      if x.strip().isdigit() and int(x.strip()) > 0), None)
        admins = {first} if first else set()
    store = SettingsStore(str(bot.DATABASE_PATH), initial_user_ids=bot.ALLOWED_USER_IDS,
                          admin_user_ids=admins)
    store.close()
    children.append(subprocess.Popen([sys.executable, "bot.py"]))
    if os.getenv("ANYVOICE_BOT_TOKEN", "").strip():
        children.append(subprocess.Popen([sys.executable, "anyvoice.py"]))
    else:
        print("AnyVoice disabled: set ANYVOICE_BOT_TOKEN to enable it.", flush=True)
    try:
        while not stopping:
            for child in children:
                if child.poll() is not None:
                    print(f"Bot process exited with status {child.returncode}", flush=True)
                    return 1
            time.sleep(0.5)
        return 0
    finally:
        stop()
        for child in children:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    sys.exit(main())
