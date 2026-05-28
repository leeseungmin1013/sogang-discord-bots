#!/usr/bin/env bash
set -euo pipefail

APP_DIR="/home/seungminlee1013/discord-study-bot"

cd "${APP_DIR}"
python3 -m py_compile bot.py config.py study_db.py study_service.py
python3 - <<'PY'
import sqlite3
from pathlib import Path

db_path = Path("study.sqlite3")
print(f"db_exists={db_path.exists()}")
if db_path.exists():
    con = sqlite3.connect(db_path)
    studies = con.execute("select count(*) from studies").fetchone()[0]
    members = con.execute("select count(*) from members").fetchone()[0]
    print(f"studies={studies}")
    print(f"members={members}")
PY
systemctl is-active discord-study-bot.service
