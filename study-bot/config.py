import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent


def load_dotenv(path=BASE_DIR / ".env"):
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


load_dotenv()


DISCORD_TOKEN = os.environ.get("DISCORD_TOKEN", "").strip()
DATABASE_PATH = os.environ.get("DATABASE_PATH", str(BASE_DIR / "study.sqlite3")).strip()
STUDY_CATEGORY_NAME = os.environ.get("STUDY_CATEGORY_NAME", "private-studies").strip()
DEFAULT_RECRUIT_CHANNEL_ID = os.environ.get("DEFAULT_RECRUIT_CHANNEL_ID", "").strip()
SYNC_COMMANDS_ON_START = os.environ.get("SYNC_COMMANDS_ON_START", "true").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}


def default_recruit_channel_id():
    if not DEFAULT_RECRUIT_CHANNEL_ID:
        return None
    return int(DEFAULT_RECRUIT_CHANNEL_ID)
