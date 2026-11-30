#!/usr/bin/env bash
# Kunlik zaxira: SQLite bazaning izchil nusxasi data/backups/ ga (14 kundan eskilari o'chiriladi).
# Cron:  15 3 * * *  /opt/nihol_estatebot/scripts/backup.sh >> /var/log/nihol-backup.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/.."

if docker compose ps --status running web >/dev/null 2>&1 && [ -n "$(docker compose ps -q web)" ]; then
  docker compose exec -T web python -m nihol.cli backup
else
  PYTHONPATH=src python -m nihol.cli backup
fi
echo "$(date '+%F %T') zaxira tayyor"

# Serverdan tashqariga nusxa (tavsiya etiladi). rclone sozlangan bo'lsa izohni oching:
# rclone copy data/backups remote:nihol-backups --max-age 25h
# rclone sync data/media remote:nihol-media
