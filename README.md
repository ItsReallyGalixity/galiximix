# 🤖 Discord Bot + Video Platform — Galiximix

A feature-rich Discord bot with music playback, AI chat, OAuth verification, and an integrated YouTube-alternative video platform.

---

## ✨ Features

### 🔐 Advanced Authentication (NEW!)
- **Complete web-based user management** - Create and manage all accounts via browser
- Email/password authentication with bcrypt hashing
- **Password reset system** with secure time-limited tokens
- Two-Factor Authentication (TOTP) with QR codes
- **Mandatory 2FA for developers** (cannot be disabled)
- Optional 2FA for regular users
- Role-based access (Admin, Developer, User)
- Secure session management with auto-expiry
- Account locking after failed attempts
- Modern login/register interface
- Access login: `galixity.online/auth/login`
- Manage users: `galixity.online/admin/users`
- Reset password: `galixity.online/auth/reset-password`

### 🛠️ Admin Dashboard
- Comprehensive developer control panel
- **Web-based user management** - Create devs/admins via browser
- Real-time system health monitoring (CPU, RAM, disk)
- Video management (view, delete, analytics)
- Bot statistics (servers, users, uptime)
- OAuth verification monitor
- Database backup system
- Secure authentication with 2FA
- Access at: `galixity.online/galiximix/admin`

### 🎬 Video Platform
- YouTube-alternative built into the same server
- Video upload with metadata (title, description, categories)
- Video streaming and playback
- Category filtering and search
- View counter and engagement tracking
- Modern dark theme UI
- Access at: `galixity.online/watch/`

### 🎵 Music Bot
- Play music from YouTube, Spotify, SoundCloud
- Queue management (add, remove, shuffle, loop)
- Playback controls (play, pause, skip, seek, volume)
- Interactive controller with buttons
- Playlist support
- Song history and forward/back navigation
- Auto-resume on restart
- Persistent queues and playback position

### 🔐 OAuth Verification
- Discord OAuth2 verification system
- Secure token encryption and storage
- Cloudflare Tunnel HTTPS hosting
- Customizable verification page
- Admin panel with authentication
- Token revocation webhook support
- Access at: `galixity.online/galiximix/`

### 🤖 AI Chat
- Powered by Ollama (Self-hosted, no rate limits!)
- Context-aware conversations (per-user conversation history)
- Interactive `/ai` panel with buttons
- Works in DMs without mentions
- Auto-responds to conversations naturally
- Per-user conversation tracking
- Configurable conversation history limits

### 🛡️ Rate Limiting Protection
- **5-layer rate limiting system** prevents Discord API rate limits
- Global rate limiting (1.0s between all messages)
- Per-channel rate limiting (respects Discord's 5/5s limit)
- Music-specific rate limiting
- Optimized controller updates (every 3 seconds)
- Per-user cooldowns for AI commands

---

## 🚀 Quick Setup (5 Minutes)

### Step 1: Install Dependencies
```bash
pip install -r requirements.txt
```

### Step 2: Basic Configuration (.env)
Minimum required settings:
```env
DISCORD_TOKEN=your_discord_bot_token_here
PREFIX=!
OAUTH_CLIENT_ID=your_discord_app_id
OAUTH_CLIENT_SECRET=your_discord_app_secret
OAUTH_REDIRECT_URI=https://galixity.online/galiximix/oauth/callback
```

**Get Discord credentials:** https://discord.com/developers/applications

### Step 3: Start Everything
```bash
# Terminal 1: Start Discord bot
py bot.py

# Terminal 2: Start web server
py oauth_server.py
```

### Step 4: Setup Admin Account (First Time Only)
```bash
# Create your first admin account
py create_admin.py
```
- Choose option 1 (Admin)
- Enter your email and password
- **Save the 2FA secret displayed!**
- Setup in Google Authenticator/Authy

### Step 5: Login & Start Using
- **Bot:** Running in Discord with your commands
- **Dashboard:** http://localhost:8080/galiximix/admin
- **User Management:** http://localhost:8080/admin/users
- **Video Platform:** http://localhost:8080/watch/

**That's it!** 🎉

---

## 📦 Transporting This Project To Another PC

Use this checklist when copying the folder to a new machine:

1. Copy the project folder (or clone it) to the new machine.
2. Do not reuse old virtual environment folders from another PC (`.venv`, `.venv-1`, `venv`, `venv_new`).
3. Run `install.bat` from the project root to install dependencies with the local Python installation.
4. Run `setup_ai.bat` if you use Ollama-based AI features.
5. Start with `start.bat` or `start_bot.bat`.

Notes:
- Startup scripts auto-detect Python from local venvs first, then fallback to `py -3` or `python`.
- Ollama scripts auto-detect `ollama.exe` from PATH or common install locations.
- Keep `.env` and bot data files backed up separately before moving.

---

## 📧 Optional: Email Setup (Automated Notifications)

Run the interactive setup wizard:
```bash
py setup_email.py
```

The wizard will:
1. Guide you through Gmail/Outlook/Yahoo setup
2. Show you how to get App Passwords
3. Test the connection
4. Update your .env automatically
5. Send a test email

**After setup, emails are sent automatically for:**
- Password resets
- New account welcome
- 2FA enabled
- Password changes
- Account locks

**Skip this if testing locally - emails will show links on screen instead.**

---

## 🎯 What You Can Do Now

### For Admins/Developers:
1. **Login:** http://localhost:8080/auth/login
2. **Create team members:** Go to User Management
3. **Monitor system:** Check dashboard stats
4. **Manage videos:** View and delete uploads
5. **Customize OAuth page:** /galiximix/oauth/customize

### For Users:
1. **Register account:** http://localhost:8080/auth/login → Register tab
2. **Upload videos:** http://localhost:8080/watch/upload
3. **Browse content:** http://localhost:8080/watch/
4. **Enable 2FA:** Account settings (optional)

### In Discord:
- `!help` - See all commands
- `!play <song>` - Play music
- `!ai <message>` - Chat with AI
- `/verification` - Setup OAuth verification

---

## 📁 File Structure
AI_MAX_HISTORY=20
AI_SYSTEM_PROMPT=You are Galiximix, a vibrant and charismatic AI bot with a cosmic personality! 🌌✨

# Optional: Rate Limiting (for Discord, not AI!)
GLOBAL_RATE_LIMIT_DELAY=1.0
CHAT_COOLDOWN_SECONDS=5
CHAT_MAX_USES_PER_MINUTE=10
```

### 3. Install Ollama (If using self-hosted AI)

**Windows:**
1. Download installer from https://ollama.com/download
2. Run the installer
3. Open PowerShell and pull a model:
```powershell
ollama pull llama3.2:1b
```

**Linux/Mac:**
```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull llama3.2:1b
```

**Verify it's running:**
```bash
ollama list
```

### 4. Run the Bot
```bash
python bot.py
```

---

## 🎮 Commands

### Music Commands
- `/play <song>` - Play a song or add to queue
- `/pause` - Pause playback
- `/resume` - Resume playback
- `/skip` - Skip current song
- `/queue` - Show current queue
- `/clear` - Clear the queue
- `/shuffle` - Shuffle the queue
- `/loop` - Toggle loop mode
- `/volume <0-100>` - Set volume
- `/seek <seconds>` - Seek to position
- `/back` - Play previous song
- `/forward` - Play next song from history
- `/nowplaying` - Show current song
- `/disconnect` - Disconnect bot from voice

### AI Chat Commands
- `/chat <message>` - Chat with the AI
- `/resetconvo` - Reset your conversation history
- `/convoinfo` - View your conversation stats
- `/aiconfig` - View AI configuration (admin only)
- `@BotName <message>` - Chat by mentioning the bot

### Economy/Leveling Commands
- `/boosts` - View your active XP/coin boosts (cleans up expired boosts)

### Utility Commands
- `/ratelimit` - View rate limiting status

---

## ⚙️ Configuration

### Environment Variables

#### Required:
- `DISCORD_TOKEN` - Your Discord bot token
- `OLLAMA_MODEL` - Ollama model to use (default: `llama3.2:1b`)
- `OLLAMA_URL` - Ollama server endpoint (default: `http://localhost:11434`)

#### Ollama Model Options:
- `llama3.2:1b` - 1 billion params, very fast, low memory (~1GB) **← Recommended**
- `llama3.2:3b` - 3 billion params, balanced performance (~2GB)
- `phi3:mini` - 3.8B params, high quality, Microsoft model (~2.5GB)
- `mistral:7b` - 7 billion params, powerful, slower (~4GB)

**Benefits:** No rate limits, completely free, private, fast

#### General AI Settings:
- `AI_MAX_HISTORY` - Max messages remembered per user (default: `20`)
- `AI_SYSTEM_PROMPT` - Custom system prompt (optional)

#### Rate Limiting:
- `GLOBAL_RATE_LIMIT_DELAY` - Delay between all messages in seconds (default: `1.0`)
- `CHANNEL_RATE_LIMIT_DELAY` - Per-channel delay (default: `0.2`)
- `CHAT_COOLDOWN_SECONDS` - Cooldown between AI commands (default: `5`)
- `CHAT_MAX_USES_PER_MINUTE` - Max AI uses per user per minute (default: `10`)

---

## 🦙 Ollama Setup Guide (Self-Hosted AI)

**Why Ollama?**
- ✅ **No rate limits** - Use as much as you want
- ✅ **Completely free** - No API costs
- ✅ **Private** - Your conversations never leave your machine
- ✅ **Fast** - Local inference, no network latency
- ✅ **Easy** - Simple installation and setup

### Installation

**Windows:**
1. Download from https://ollama.com/download
2. Run the installer (installs to `C:\Users\<username>\AppData\Local\Programs\Ollama`)
3. Ollama automatically starts as a service

**Linux:**
```bash
curl -fsSL https://ollama.com/install.sh | sh
```

**macOS:**
```bash
brew install ollama
```

### Quick Start

**1. Verify Ollama is running:**
```bash
ollama --version
```

**2. Pull a lightweight model:**
```bash
# Fastest, lowest memory (recommended for testing)
ollama pull llama3.2:1b

# Balanced performance
ollama pull phi3:mini

# High quality (needs more RAM)
ollama pull mistral:7b
```

**3. Test it works:**
```bash
ollama run llama3.2:1b
# Type a message and press Enter. Press Ctrl+D to exit.
```

**4. Update your `.env`:**
```env
USE_OLLAMA=true
OLLAMA_MODEL=llama3.2:1b
OLLAMA_URL=http://localhost:11434
```

**5. Start your bot:**
```bash
python bot.py
```

You should see: `🦙 AI Backend: Ollama (llama3.2:1b) at http://localhost:11434`

### Model Comparison

| Model | Size | Memory | Speed | Quality | Best For |
|-------|------|--------|-------|---------|----------|
| `llama3.2:1b` | 1B | ~1GB | ⚡️ Fast | Good | Testing, quick responses |
| `llama3.2:3b` | 3B | ~2GB | Fast | Better | General chat |
| `phi3:mini` | 3.8B | ~2.5GB | Fast | Great | High quality chat |
| `mistral:7b` | 7B | ~4GB | Slower | Excellent | Best quality |

### Troubleshooting

**"Can't connect to Ollama":**
```bash
# Check if Ollama is running
ollama list

# If not running, start it manually
ollama serve
```

**Slow responses:**
- Use a smaller model: `ollama pull llama3.2:1b`
- Update `.env`: `OLLAMA_MODEL=llama3.2:1b`

**Out of memory:**
- Close other programs
- Use `llama3.2:1b` (only needs ~1GB RAM)

---

## 🛡️ Rate Limiting System

This bot includes a comprehensive 5-layer rate limiting system to prevent Discord API rate limits:

### Layer 1: Global Monkey-Patching
- Wraps ALL Discord `send()` and `edit()` methods
- Enforces 1.0 second delay between all messages
- Tracks per-channel message history
- Prevents exceeding Discord's 5 messages/5 seconds limit

### Layer 2: Music-Specific Rate Limiting
- Additional 0.5 second delay for music messages
- Per-guild tracking
- Prevents music command spam

### Layer 3: Controller Update Optimization
- Controller updates every 3 seconds (instead of 1 second)
- Reduces API calls by 66%
- Applies rate limiting before each update

### Layer 4: Log Message Delays
- 0.1 second delay before log messages
- Prevents log spam

### Layer 5: Per-User Cooldowns
- 5 second cooldown for AI commands
- Prevents individual user spam

## Docker (optional)

You can run the bot in Docker (useful for TrueNAS/TrueNAS SCALE deployments).

Build and run with Docker:

```bash
docker build -t galiximix:latest .
docker run -e DISCORD_TOKEN="<your token>" -v "$(pwd)/Global:/app/Global" -v "$(pwd)/Servers:/app/Servers" --restart unless-stopped galiximix:latest
```

Recommended: use docker-compose (supported on TrueNAS SCALE):

```bash
export DISCORD_TOKEN="<your token>"
docker-compose up -d --build
```

Notes:
- The `Dockerfile` installs system packages required by `weasyprint` and `pdf2image` (poppler, cairo, pango, ffmpeg).
- Mount `Global` and `Servers` as volumes to persist runtime state.
- If deploying to TrueNAS SCALE, you can either run the compose stack on the host or import the built image into the Apps/VMs UI.

## TrueNAS dataset layout (Tank example)

If you're using TrueNAS/TrueNAS SCALE with a ZFS pool named `Tank`, create datasets and mount them under `/mnt/Tank/galiximix` so the container can persist data.

Create datasets (run on TrueNAS shell):

```sh
zfs create Tank/galiximix
zfs create Tank/galiximix/app
zfs create Tank/galiximix/data
zfs create Tank/galiximix/data/Global
zfs create Tank/galiximix/data/Servers
zfs create Tank/galiximix/media
zfs create Tank/galiximix/media/ffmpeg
zfs create Tank/galiximix/media/poppler-25.11.0
zfs create Tank/galiximix/media/bgmusic
zfs create Tank/galiximix/uploads
zfs create Tank/galiximix/logs
zfs create Tank/galiximix/backups
zfs create Tank/galiximix/config

zfs set compression=lz4 Tank/galiximix
zfs set atime=off Tank/galiximix
```

Set filesystem ownership so the container's non-root user (UID 1000) can write:

```sh
chown -R 1000:1000 /mnt/Tank/galiximix/data/Global
chown -R 1000:1000 /mnt/Tank/galiximix/data/Servers
chown -R 1000:1000 /mnt/Tank/galiximix/logs
chown -R 1000:1000 /mnt/Tank/galiximix/backups

# secure config (root-only)
chown -R 0:0 /mnt/Tank/galiximix/config
chmod -R 700 /mnt/Tank/galiximix/config
```

You can also run the provided helper script `tru_nas_setup.sh` on the TrueNAS shell to perform these steps automatically.


**Result:** No more rate limit errors, even with music + AI running simultaneously!

---

## 📁 Project Structure

```
.
├── bot.py                          # Main bot file (music + AI integrated)
├── config.py                       # Configuration
├── .env                            # Environment variables
├── requirements.txt                # Python dependencies
├── modules/
│   ├── Administration.py           # Admin tools, per-guild settings
│   ├── BotServerManager.py         # SubBot manager
│   ├── GreetingsAndGoodbyes.py     # Join/leave messages (per-guild)
│   ├── leveling.py                 # Economy and leveling (per-guild)
│   ├── music.py                    # Music cog (per-guild state)
│   ├── VCManager.py                # Voice channel manager (per-guild)
│   ├── SubBotManager.py            # SubBot manager with tokens
│   └── help.py                     # Centralized help system
├── Servers/                        # Server-specific data (per-guild JSON)
│   └── {guild_id}/                 # Per-guild storage
├── Global/                         # Global caches/play counts
└── README.md                       # This file
```

---

## 🔧 Requirements

- Python 3.8+
- FFmpeg (for music playback)
- discord.py v2
- yt-dlp (for YouTube)
- aiohttp, python-dotenv, cryptography
- Other dependencies in `requirements.txt`

---

## 📝 Notes

### Music Playback
- Requires FFmpeg to be installed and in PATH
- Supports YouTube, Spotify, SoundCloud, and direct URLs
- Queues and playback state persist across restarts
- Controller embeds update every 3 seconds

### AI Chat
- Each user has their own conversation history
- Conversations are tracked per-user (not per-channel)
- History is kept in memory (resets on bot restart)
- Rate limited to prevent spam and API costs

### Data Storage (Per-Guild)
- All module data and configs are stored under `Servers/{guild_id}/`.
- On first run with this version, legacy global JSONs are migrated per-guild and the originals are archived to `Servers/_legacy/`.
- Modules migrated: Administration, Greetings/Goodbyes, VCManager, Leveling (data/config/shop/blackmarket), Music (state, music channel lock, log channel).

### Rate Limiting
- All messages are automatically rate limited
- Controller updates are optimized to reduce API calls
- No configuration needed - works out of the box
- Can be adjusted via `.env` if needed

---

## 🐛 Troubleshooting

### "Rate limit exceeded" errors
- This should not happen with the current setup
- If it does, increase `GLOBAL_RATE_LIMIT_DELAY` in `.env` to `1.5` or `2.0`
- Restart the bot

### Music not playing
- Ensure FFmpeg is installed and in PATH
- Check voice channel permissions
- Try `/disconnect` and `/play` again

### AI not responding
- Check `GEMINI_API_KEY` in `.env`
- Verify your Google Gemini API key is valid
- Check console for error messages

### Bot is slow
- This is intentional to prevent rate limits
- Messages have a 1 second delay between them
- Can be reduced to `0.7` in `.env` (not recommended)

---

## 📚 Additional Documentation

- **[ADMIN_DASHBOARD.md](ADMIN_DASHBOARD.md)** - Complete admin dashboard guide
- **[VIDEO_PLATFORM.md](VIDEO_PLATFORM.md)** - Video platform documentation
- **[QUICK_START_VIDEO.md](QUICK_START_VIDEO.md)** - Quick start for video platform
- **[CLOUDFLARE_SETUP.md](CLOUDFLARE_SETUP.md)** - Cloudflare Tunnel setup
- **[OLLAMA_SETUP.md](OLLAMA_SETUP.md)** - Ollama AI setup guide
- **[QUICKSTART.md](QUICKSTART.md)** - General quick start guide

---

## 🎉 Features Summary

✅ Full music bot with queue management
✅ AI chat with conversation memory
✅ Interactive controller with buttons
✅ Playlist support
✅ Auto-resume on restart
✅ Comprehensive rate limiting (no more Discord bans!)
✅ Per-user conversation tracking
✅ Spotify/YouTube/SoundCloud support
✅ Persistent queues and state
✅ Admin controls
✅ Highly configurable
✅ **YouTube-alternative video platform**
✅ **Comprehensive admin dashboard**
✅ **System health monitoring**
✅ **OAuth verification system**

---

## ⚖️ Legal, Terms of Service & Privacy Policy

### Verification Links (Discord Developer Portal)
* **Terms of Service**: [https://gmix.galixityservices.xyz/terms](https://gmix.galixityservices.xyz/terms) (or [TERMS_OF_SERVICE.md](TERMS_OF_SERVICE.md))
* **Privacy Policy**: [https://gmix.galixityservices.xyz/privacy](https://gmix.galixityservices.xyz/privacy) (or [PRIVACY_POLICY.md](PRIVACY_POLICY.md))

### Terms of Service & Legal Disclaimer
**Important:** Use, execution, hosting, and deployment of this software is strictly governed by our **[Terms of Service & Legal Disclaimer](TERMS_OF_SERVICE.md)** and **[Privacy Policy](PRIVACY_POLICY.md)**.

By downloading, cloning, compiling, running, hosting, or interacting with this bot or its codebase in any manner, you expressly agree that the author and developers bear **zero legal, financial, or operational liability** for any damages, platform actions, server moderation events, message deletions, or data loss. The operator assumes 100% of all risks.

### License
This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

### Disclaimer
**By using this bot, you agree to the following:**

- **No Warranty**: This software is provided "AS IS" without warranty of any kind. The developer is not liable for any damages, data loss, or issues arising from the use of this bot.

- **User Responsibility**: You are solely responsible for:
  - Complying with Discord's Terms of Service and Developer Terms
  - Ensuring music content played through the bot respects copyright laws
  - Any consequences of how you deploy, configure, or use this bot
  - Content generated by AI features or played through music commands

- **Discord Terms of Service**: This bot interacts with Discord's API. You must comply with:
  - [Discord Terms of Service](https://discord.com/terms)
  - [Discord Developer Terms of Service](https://discord.com/developers/docs/policies-and-agreements/developer-terms-of-service)
  - [Discord Developer Policy](https://discord.com/developers/docs/policies-and-agreements/developer-policy)

- **Music & Copyright**: This bot streams music from third-party sources (YouTube, Spotify, etc.). Users are responsible for ensuring they have the right to play this content. The developer is not responsible for copyright violations.

- **AI Content**: AI-generated responses use Google Gemini. The developer is not responsible for AI-generated content, responses, or any issues arising from AI interactions.

- **Third-Party Services**: This bot relies on external services (Discord API, Google Gemini, YouTube, etc.). The developer is not responsible for outages, changes, or issues with these services.

**Use this bot at your own risk. The developer assumes no liability for any damages, legal issues, or consequences resulting from the use of this software.**

---

**Enjoy your fully-featured Discord bot with music and AI chat! 🎵🤖**

