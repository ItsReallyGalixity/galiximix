#!/bin/sh
set -e

# copy_opus_to_media.sh
# Usage: ./copy_opus_to_media.sh [source_dir]
# Defaults to /tmp/opus-out when no argument provided.

SRC="${1:-/tmp/opus-out}"
DEST="/mnt/Tank/galiximix/media/lib"

if [ ! -d "$SRC" ]; then
  echo "Source directory $SRC does not exist. Exiting." >&2
  exit 2
fi

mkdir -p "$DEST"
echo "Copying libopus files from $SRC to $DEST"
cp -v "$SRC"/libopus.so* "$DEST" || true

# Ensure correct ownership for container user mapping
chown -R 1000:1000 "$DEST" || true
chmod 644 "$DEST"/libopus.so* || true

echo "Done. Restart your stack and verify discord.opus.is_loaded() inside the container."
