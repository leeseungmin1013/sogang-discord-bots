#!/usr/bin/env bash
set -euo pipefail

APP_USER="seungminlee1013"
APP_GROUP="seungminlee1013"
APP_DIR="/home/${APP_USER}/discord-study-bot"
SERVICE_NAME="discord-study-bot.service"

install -d -o "${APP_USER}" -g "${APP_GROUP}" -m 750 "${APP_DIR}"
install -d -o "${APP_USER}" -g "${APP_GROUP}" -m 750 "${APP_DIR}/backups"

if [[ -f "${APP_DIR}/study.sqlite3" ]]; then
  cp -a "${APP_DIR}/study.sqlite3" "${APP_DIR}/backups/study-$(date +%Y%m%d%H%M%S).sqlite3"
fi

install -o "${APP_USER}" -g "${APP_GROUP}" -m 644 /tmp/study-bot/bot.py "${APP_DIR}/bot.py"
install -o "${APP_USER}" -g "${APP_GROUP}" -m 644 /tmp/study-bot/config.py "${APP_DIR}/config.py"
install -o "${APP_USER}" -g "${APP_GROUP}" -m 644 /tmp/study-bot/study_db.py "${APP_DIR}/study_db.py"
install -o "${APP_USER}" -g "${APP_GROUP}" -m 644 /tmp/study-bot/study_service.py "${APP_DIR}/study_service.py"
install -o "${APP_USER}" -g "${APP_GROUP}" -m 644 /tmp/study-bot/requirements.txt "${APP_DIR}/requirements.txt"
install -o "${APP_USER}" -g "${APP_GROUP}" -m 755 /tmp/study-bot/verify-remote.sh "${APP_DIR}/verify-remote.sh"
install -o root -g root -m 644 /tmp/study-bot/discord-study-bot.service "/etc/systemd/system/${SERVICE_NAME}"

if [[ -f /tmp/study-bot/.env ]]; then
  install -o "${APP_USER}" -g "${APP_GROUP}" -m 600 /tmp/study-bot/.env "${APP_DIR}/.env"
fi

if [[ -x "${APP_DIR}/.venv/bin/python" ]] && ! "${APP_DIR}/.venv/bin/python" -m pip --version >/dev/null 2>&1; then
  rm -rf "${APP_DIR}/.venv"
fi

if [[ ! -x "${APP_DIR}/.venv/bin/python" ]]; then
  python3 -m venv "${APP_DIR}/.venv"
  chown -R "${APP_USER}:${APP_GROUP}" "${APP_DIR}/.venv"
fi

sudo -u "${APP_USER}" "${APP_DIR}/.venv/bin/python" -m pip install --upgrade pip
sudo -u "${APP_USER}" "${APP_DIR}/.venv/bin/python" -m pip install -r "${APP_DIR}/requirements.txt"

systemctl daemon-reload
systemctl enable "${SERVICE_NAME}"
systemctl restart "${SERVICE_NAME}"
sleep 3
systemctl --no-pager --full status "${SERVICE_NAME}"
