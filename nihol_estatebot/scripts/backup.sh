#!/usr/bin/env bash
# Kunlik zaxira: baza (siqilgan) + media ro'yxati. 14 kundan eskilari o'chiriladi.
# Cron:  15 3 * * *  /opt/nihol_estatebot/scripts/backup.sh >> /var/log/nihol-backup.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p backups
STAMP=$(date +%Y%m%d_%H%M)

docker compose exec -T db pg_dump -U nihol -d nihol --format=custom --compress=9 > "backups/db_${STAMP}.dump"
echo "$(date '+%F %T') baza zaxiralandi: backups/db_${STAMP}.dump ($(du -h "backups/db_${STAMP}.dump" | cut -f1))"

find backups -name 'db_*.dump' -mtime +14 -delete

# Serverdan tashqariga nusxa (tavsiya etiladi). rclone sozlangan bo'lsa izohni oching:
# rclone copy backups remote:nihol-backups --max-age 25h
