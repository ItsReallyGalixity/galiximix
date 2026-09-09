# Galiximix Ubuntu VPS Setup

These scripts mirror the Windows `start.bat` / installer flow for an Ubuntu or Debian VPS.

## First Run

From the bot folder on your VPS:

```bash
chmod +x install_ubuntu.sh setup_lavalink_ubuntu.sh start_bot_ubuntu.sh start_ubuntu.sh
./install_ubuntu.sh
```

If `.env` was created from `.env.example`, edit it before starting the bot:

```bash
nano .env
```

Then open the launcher:

```bash
./start_ubuntu.sh
```

## Scripts

- `install_ubuntu.sh` installs apt packages, creates `.venv`, installs Python requirements, prepares logs, and downloads/configures Lavalink.
- `setup_lavalink_ubuntu.sh` installs/checks Java 17, downloads the latest Lavalink jar, writes `lavalink/application.yml`, and can start Lavalink.
- `start_bot_ubuntu.sh` runs `bot.py` in a restart loop.
- `start_ubuntu.sh` is the VPS menu for start, restart, stop, install/update, Lavalink, status, and logs.

## Common Commands

Start menu:

```bash
./start_ubuntu.sh
```

Run bot in the foreground:

```bash
./start_bot_ubuntu.sh
```

Run bot once without restart loop:

```bash
./start_bot_ubuntu.sh --once
```

Start Lavalink only:

```bash
./setup_lavalink_ubuntu.sh --background
```

Configure Lavalink without starting:

```bash
./setup_lavalink_ubuntu.sh --no-start
```

## Logs

Bot background log:

```bash
tail -f logs/galiximix_bot.out
```

Lavalink background log:

```bash
tail -f lavalink/logs/lavalink.out
```
