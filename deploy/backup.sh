#!/bin/sh
# Copies the database and the stored files into backups/, and removes copies older than 14 days.
# Copy the folder to another place too, and keep ENCRYPTION_KEYS somewhere else: without them
# the copies cannot be read. With STORAGE_BACKEND=s3, the files are in the bucket and not in here.
set -eu
umask 077
cd "$(dirname "$0")/.."
mkdir -p backups
name="backups/jobpilot-$(date -u +%Y%m%d-%H%M%S)"

# Written under another name first, so that a file with the final name is always complete.
sh deploy/compose.sh exec -T postgres pg_dump -U jobpilot -Fc jobpilot > "$name.dump.part"
sh deploy/compose.sh exec -T backend sh -c 'mkdir -p /data/storage && tar -C /data -czf - storage' > "$name.files.part"
mv "$name.files.part" "$name.files.tar.gz"
mv "$name.dump.part" "$name.dump"

find backups -maxdepth 1 -type f -name 'jobpilot-*' -mtime +14 -delete
echo "Saved $name.dump and $name.files.tar.gz"
