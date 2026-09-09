#!/bin/sh
# TrueNAS ZFS dataset creation and permission script for Galiximix
# Run on TrueNAS shell as root. Adjust UID/GID if your container uses different user.

POOL=Tank
ROOT=${POOL}/galiximix

echo "Creating datasets under ${POOL}/galiximix..."
zfs create ${ROOT}
zfs create ${ROOT}/app
zfs create ${ROOT}/data
zfs create ${ROOT}/data/Global
zfs create ${ROOT}/data/Servers
zfs create ${ROOT}/media
zfs create ${ROOT}/media/ffmpeg
zfs create ${ROOT}/media/poppler-25.11.0
zfs create ${ROOT}/media/bgmusic
zfs create ${ROOT}/uploads
zfs create ${ROOT}/logs
zfs create ${ROOT}/backups
zfs create ${ROOT}/config

echo "Applying recommended dataset settings..."
zfs set compression=lz4 ${ROOT}
zfs set atime=off ${ROOT}

echo "Setting ownership so container UID 1000 can write (appuser)..."
chown -R 1000:1000 /mnt/${POOL}/galiximix/data/Global
chown -R 1000:1000 /mnt/${POOL}/galiximix/data/Servers
chown -R 1000:1000 /mnt/${POOL}/galiximix/logs
chown -R 1000:1000 /mnt/${POOL}/galiximix/backups

echo "Securing config directory (root only)..."
chown -R 0:0 /mnt/${POOL}/galiximix/config || true
chmod -R 700 /mnt/${POOL}/galiximix/config || true

echo "Done. Verify datasets with: zfs list | grep ${POOL}"
