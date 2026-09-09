#!/bin/sh
# Simple host-side rotation: compress logs older than 1 day and move to archive
LOG_DIR="/mnt/Tank/galiximix/logs"
ARCHIVE_DIR="$LOG_DIR/archive"

mkdir -p "$ARCHIVE_DIR"

find "$LOG_DIR" -maxdepth 1 -type f -name '*.log' -mtime +1 -print0 |
  while IFS= read -r -d '' file; do
    gzip -9 "$file" && mv "$file.gz" "$ARCHIVE_DIR/"
  done

# prune archives older than 30 days
find "$ARCHIVE_DIR" -type f -mtime +30 -delete
